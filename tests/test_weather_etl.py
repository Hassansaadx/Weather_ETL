import json
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, call, patch

import pandas as pd
import pyodbc
import requests

import main
from config import CITIES, WEATHER_URL
from extract import AuthenticationError, extract_weather_data, request_with_retry
from load import EXISTS_SQL, INSERT_SQL, LoadError, load_data
from transform import COLUMNS, transform_data, validate_data


def observation(city_id=1, city="Cairo", dt=1700000000):
    return {
        "id": city_id, "name": city, "sys": {"country": "EG"},
        "coord": {"lat": 30.04, "lon": 31.24},
        "main": {"temp": 23, "feels_like": 21, "temp_min": 20, "temp_max": 25,
                 "humidity": 40, "pressure": 1015},
        "wind": {"speed": 3}, "clouds": {"all": 25},
        "weather": [{"main": " Clouds ", "description": " scattered clouds "}], "dt": dt,
    }


def response(status, payload=None, retry_after=None):
    result = Mock(status_code=status, headers={})
    result.json.return_value = payload
    if retry_after is not None:
        result.headers["Retry-After"] = retry_after
    return result


class ApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.sleep = stack.enter_context(patch("extract.time.sleep"))
        factory = stack.enter_context(patch("extract.requests.Session"))
        self.session = factory.return_value.__enter__.return_value
        self.raw = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "raw.json"

    def test_TC01_five_cities_and_raw_json(self):
        payloads = [observation(i, city) for i, city in enumerate(CITIES, 1)]
        self.session.get.side_effect = [response(200, row) for row in payloads]
        self.assertEqual(extract_weather_data("test-key", self.raw), payloads)
        self.assertEqual(json.loads(self.raw.read_text(encoding="utf-8")), payloads)
        self.assertEqual(self.session.get.call_args_list, [
            call(WEATHER_URL, params={"lat": lat, "lon": lon, "appid": "test-key", "units": "metric"},
                 timeout=10, allow_redirects=False) for lat, lon in CITIES.values()
        ])

    def test_TC02_authentication_and_access_errors_stop_immediately(self):
        for status in (401, 403):
            with self.subTest(status=status):
                self.session.reset_mock()
                self.session.get.side_effect = [response(200, observation()), response(status)]
                with self.assertLogs("extract", "ERROR") as logs, self.assertRaises(AuthenticationError):
                    extract_weather_data("test-key", self.raw)
                self.assertEqual(self.session.get.call_count, 2)
                self.assertIn(f"HTTP {status}", logs.output[0])
                self.assertEqual(json.loads(self.raw.read_text(encoding="utf-8")), [observation()])
        self.sleep.assert_not_called()

    def test_TC03_invalid_coordinates_and_not_found_skip(self):
        payload = observation()
        self.session.get.side_effect = [response(400), response(404)] + [response(200, payload)] * 3
        with self.assertLogs("extract", "ERROR") as logs:
            self.assertEqual(extract_weather_data("test-key", self.raw), [payload] * 3)
        self.assertEqual(self.session.get.call_count, 5)
        self.assertIn("HTTP 400", logs.output[0])
        self.assertIn("HTTP 404", logs.output[1])
        self.sleep.assert_not_called()

    def test_TC04_rate_limit_uses_retry_after_cap_and_fallback(self):
        self.session.get.side_effect = [
            response(429, retry_after="5"), response(429, retry_after="100"),
            response(429, retry_after="invalid"), response(200, observation()),
        ]
        with self.assertLogs("extract", "INFO"):
            self.assertEqual(self.request_cairo(), observation())
        self.assertEqual(self.sleep.call_args_list, [call(5), call(60), call(8)])
        self.assertEqual(self.session.get.call_count, 4)

    def test_TC04_rate_limit_accepts_http_date(self):
        self.session.get.side_effect = [
            response(429, retry_after="Tue, 14 Nov 2023 22:13:27 GMT"),
            response(200, observation()),
        ]
        with patch("extract.datetime", wraps=datetime) as clock, self.assertLogs("extract", "INFO"):
            clock.now.return_value = datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc)
            self.assertEqual(self.request_cairo(), observation())
        self.sleep.assert_called_once_with(7)

    def test_TC05_server_errors_exhaust_four_attempts_then_continue(self):
        self.session.get.side_effect = [
            response(status) for status in (500, 502, 503, 504)
        ] + [response(200, observation())] * 4
        with self.assertLogs("extract", "WARNING") as logs:
            self.assertEqual(len(extract_weather_data("test-key", self.raw)), 4)
        self.assertEqual(self.sleep.call_args_list, [call(2), call(4), call(8)])
        self.assertEqual(self.session.get.call_count, 8)
        self.assertIn("failed after 4 attempts", logs.output[-1])

    def test_TC06_timeout_and_connection_failure_retry(self):
        self.session.get.side_effect = [
            requests.Timeout("test-key"), requests.ConnectionError("test-key"),
            response(200, observation()),
        ]
        with self.assertLogs("extract", "WARNING") as logs:
            self.assertEqual(self.request_cairo(), observation())
        self.assertEqual(self.sleep.call_args_list, [call(2), call(4)])
        self.assertNotIn("test-key", "\n".join(logs.output))

    def test_TC07_invalid_json_and_other_request_exception_skip(self):
        invalid_json = response(200)
        invalid_json.json.side_effect = ValueError("malformed response")
        self.session.get.side_effect = [
            invalid_json, requests.RequestException("test-key"), response(200, []),
            response(200, observation()), response(200, observation()),
        ]
        with self.assertLogs("extract", "ERROR") as logs:
            self.assertEqual(len(extract_weather_data("test-key", self.raw)), 2)
        self.assertIn("invalid JSON", logs.output[0])
        self.assertNotIn("test-key", "\n".join(logs.output))
        self.sleep.assert_not_called()

    def request_cairo(self):
        return request_with_retry(self.session, "Cairo", CITIES["Cairo"], "test-key")


class DataTests(unittest.TestCase):
    def test_TC07_validation_types_nulls_and_deduplication(self):
        valid = observation()
        valid["name"] = " Cairo "
        valid["main"]["temp"] = "23"
        valid["main"]["pressure"] = None
        invalid = {
            "id": 1.5, "name": "  ", "sys": {"country": "US"},
            "coord": {"lat": -91, "lon": 181},
            "main": {"temp": float("inf"), "humidity": 101},
            "wind": {"speed": -1}, "clouds": {"all": -1},
            "weather": [], "dt": "invalid",
        }
        clean, rejected = validate_data(transform_data([valid, valid, invalid, {}]))
        self.assertEqual(list(clean.columns), COLUMNS)
        self.assertEqual(len(clean), 1)
        row = clean.iloc[0]
        self.assertEqual(row.CityName, "Cairo")
        self.assertEqual(row.WeatherCondition, "Clouds")
        self.assertEqual(row.TemperatureDifference, 2)
        self.assertTrue(pd.isna(row.Pressure))
        self.assertEqual(row.ObservationDateTime, pd.Timestamp("2023-11-14T22:13:20Z"))
        self.assertEqual(str(row.LoadDateTime.tz), "UTC")
        self.assertEqual(len(rejected), 2)
        self.assertEqual(set(rejected.iloc[0].RejectionReason.split(", ")), {
            "CityID", "CityName", "CountryCode", "Latitude", "Longitude", "Temperature",
            "Humidity", "Cloudiness", "WindSpeed", "ObservationDateTime",
        })

    def test_no_extracted_or_valid_rows_never_load(self):
        with tempfile.TemporaryDirectory() as directory, patch("main.load_data") as load:
            raw, clean, rejected = (Path(directory) / name for name in ("raw", "clean", "rejected"))
            with patch.multiple(main, CLEAN_DATA=clean, REJECTED_DATA=rejected):
                with self.assertLogs("weather_etl", "ERROR"):
                    raw.write_text("[]", encoding="utf-8")
                    self.assertEqual(main.run_pipeline(raw), 1)
                    raw.write_text("[{}]", encoding="utf-8")
                    self.assertEqual(main.run_pipeline(raw), 1)
            load.assert_not_called()
            self.assertEqual(list(pd.read_csv(clean).columns), COLUMNS)
            self.assertEqual(len(pd.read_csv(rejected)), 1)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.connect = stack.enter_context(patch("load.pyodbc.connect"))
        self.connection = self.connect.return_value
        self.cursor = self.connection.cursor.return_value
        payload = observation()
        payload["main"]["pressure"] = None
        self.clean, _ = validate_data(transform_data([payload]))

    def test_TC08_replay_three_times_never_reinserts_or_updates(self):
        self.cursor.execute.return_value.fetchone.side_effect = [None, (1,), (1,), (1,)]
        with self.assertLogs("load", "INFO") as logs:
            results = [load_data(self.clean, "test-connection") for _ in range(4)]
        self.assertEqual(results, [(1, 0), (0, 1), (0, 1), (0, 1)])
        writes = [entry.args for entry in self.cursor.execute.call_args_list if entry.args[0] == INSERT_SQL]
        self.assertEqual(len(writes), 1)
        self.assertEqual(len(writes[0][1]), 18)
        self.assertIsNone(writes[0][1][COLUMNS.index("Pressure")])
        self.assertIsNone(writes[0][1][COLUMNS.index("LoadDateTime")].tzinfo)
        self.assertEqual(logs.output.count("INFO:load:Inserted records: 0"), 3)
        self.assertEqual(self.connection.commit.call_count, 4)

    def test_TC09_database_connection_failure_is_sanitized(self):
        self.connect.side_effect = pyodbc.OperationalError("password=test-secret")
        with self.assertLogs("load", "ERROR") as logs, self.assertRaises(LoadError):
            load_data(self.clean, "test-connection")
        self.assertIn("connection failed", logs.output[0])
        self.assertNotIn("test-secret", logs.output[0])
        self.connection.cursor.assert_not_called()

    def test_TC10_insert_failure_rolls_back_and_closes(self):
        self.cursor.execute.side_effect = [self.cursor, pyodbc.IntegrityError("insertion failed")]
        self.cursor.fetchone.return_value = None
        with self.assertLogs("load", "INFO") as logs, self.assertRaises(LoadError):
            load_data(self.clean, "test-connection")
        self.assertEqual([entry.args[0] for entry in self.cursor.execute.call_args_list],
                         [EXISTS_SQL, INSERT_SQL])
        self.assertIn("SQL Server transaction rolled back", "\n".join(logs.output))
        self.connection.commit.assert_not_called()
        self.connection.rollback.assert_called_once()
        self.cursor.close.assert_called_once()
        self.connection.close.assert_called_once()
