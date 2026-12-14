import argparse
import json
import logging
import os
import time
from contextlib import contextmanager
from pathlib import Path

import requests

from config import CITIES, CLEAN_DATA, LOG_FILE, RAW_DATA, REJECTED_DATA
from extract import AuthenticationError, extract_weather_data, request_with_retry
from load import LoadError, load_data
from transform import transform_data, validate_data


logger = logging.getLogger("weather_etl")


def configure_logging():
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)sZ | %(levelname)s | %(message)s",
                                  datefmt="%Y-%m-%dT%H:%M:%S")
    formatter.converter = time.gmtime
    handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


@contextmanager
def stage(name):
    logger.info("%s started", name)
    try:
        yield
    except Exception:
        logger.error("%s ended with an error", name)
        raise
    else:
        logger.info("%s ended", name)


def run_pipeline(replay):
    with stage("Extraction"):
        if replay is None:
            api_key = os.getenv("OPENWEATHER_API_KEY")
            if not api_key:
                logger.error("OPENWEATHER_API_KEY is required")
                return 1
            records = extract_weather_data(api_key, RAW_DATA)
        else:
            with replay.open(encoding="utf-8") as stream:
                records = json.load(stream)
            if not isinstance(records, list):
                logger.error("Replay JSON must be an array of observations")
                return 1
            logger.info("Extracted records from saved JSON: %d", len(records))

    if not records:
        logger.error("No observations extracted. Load skipped")
        return 1

    with stage("Transformation"):
        transformed = transform_data(records)
        logger.info("Transformed records: %d", len(transformed))

    with stage("Validation and CSV export"):
        clean, rejected = validate_data(transformed)
        CLEAN_DATA.parent.mkdir(parents=True, exist_ok=True)
        clean.to_csv(CLEAN_DATA, index=False, encoding="utf-8")
        rejected.to_csv(REJECTED_DATA, index=False, encoding="utf-8")
        logger.info("Valid records: %d", len(clean))
        logger.info("Rejected records: %d", len(rejected))

    if clean.empty:
        logger.error("No valid records. Load skipped")
        return 1

    with stage("Load"):
        connection_string = os.getenv("WEATHER_SQL_CONNECTION_STRING")
        if not connection_string:
            logger.error("WEATHER_SQL_CONNECTION_STRING is required")
            return 1
        load_data(clean, connection_string)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="OpenWeather to SQL Server ETL")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path, metavar="JSON", help="Reprocess saved raw JSON")
    mode.add_argument("--explore", action="store_true", help="Display Cairo HTTP status and JSON")
    args = parser.parse_args(argv)
    configure_logging()
    logger.info("ETL pipeline started%s", " (saved JSON replay)" if args.replay else "")
    status = 1
    try:
        if args.explore:
            with stage("API exploration"):
                api_key = os.getenv("OPENWEATHER_API_KEY")
                if not api_key:
                    logger.error("OPENWEATHER_API_KEY is required")
                else:
                    with requests.Session() as session:
                        record = request_with_retry(session, "Cairo", CITIES["Cairo"], api_key)
                    if record is not None:
                        print("HTTP 200")
                        print(json.dumps(record, indent=2, ensure_ascii=False))
                        status = 0
        else:
            status = run_pipeline(args.replay)
    except (AuthenticationError, LoadError):
        pass  # The stage logged the cause without credentials.
    except Exception as exc:
        logger.error("Pipeline error: %s", type(exc).__name__)
    finally:
        if status == 0:
            logger.info("Pipeline completed successfully")
        else:
            logger.error("Pipeline failed. See preceding log entries")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
