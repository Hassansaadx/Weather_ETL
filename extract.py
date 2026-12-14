import json
import logging
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from config import CITIES, MAX_RETRY_AFTER, REQUEST_TIMEOUT, RETRY_DELAYS, WEATHER_URL


logger = logging.getLogger(__name__)
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class AuthenticationError(Exception):
    """OpenWeather denied access to the pipeline."""


def retry_delay(header, fallback):
    if header is None:
        return fallback
    try:
        seconds = int(header)
        if seconds < 0:
            return fallback
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(header)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            seconds = max(0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return fallback
    return min(seconds, MAX_RETRY_AFTER)


def request_with_retry(session, city, coordinates, api_key):
    latitude, longitude = coordinates
    params = {"lat": latitude, "lon": longitude, "appid": api_key, "units": "metric"}
    attempts = len(RETRY_DELAYS) + 1
    for attempt in range(1, attempts + 1):
        retry_after = None
        try:
            response = session.get(
                WEATHER_URL, params=params, timeout=REQUEST_TIMEOUT, allow_redirects=False
            )
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
            logger.warning("%s attempt %d/%d: %s", city, attempt, attempts, type(exc).__name__)
        except requests.exceptions.RequestException as exc:
            logger.error("%s request failed: %s", city, type(exc).__name__)
            return None
        else:
            status = response.status_code
            if status == 200:
                try:
                    payload = response.json()
                except ValueError:
                    logger.error("%s HTTP 200 contained invalid JSON", city)
                    return None
                if not isinstance(payload, dict):
                    logger.error("%s HTTP 200 JSON was not an object", city)
                    return None
                logger.info("%s HTTP 200 on attempt %d/%d", city, attempt, attempts)
                return payload
            if status in (401, 403):
                logger.error("%s HTTP %d: authentication or access denied", city, status)
                raise AuthenticationError
            if status not in RETRYABLE_STATUSES:
                logger.error("%s HTTP %d: skipping city", city, status)
                return None
            logger.warning("%s HTTP %d on attempt %d/%d", city, status, attempt, attempts)
            if status == 429:
                retry_after = response.headers.get("Retry-After")

        if attempt < attempts:
            delay = retry_delay(retry_after, RETRY_DELAYS[attempt - 1])
            logger.info("%s retry %d/%d in %g seconds", city, attempt, attempts - 1, delay)
            time.sleep(delay)

    logger.error("%s failed after %d attempts: skipping city", city, attempts)
    return None


def extract_weather_data(api_key, output_path):
    records = []
    try:
        with requests.Session() as session:
            for city, coordinates in CITIES.items():
                record = request_with_retry(session, city, coordinates, api_key)
                if record is not None:
                    records.append(record)
    finally:
        # Keep observations retrieved before an authentication failure as well.
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as stream:
            json.dump(records, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        logger.info("Extracted records: %d", len(records))
    return records
