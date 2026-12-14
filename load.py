import logging
from contextlib import closing

import pandas as pd
import pyodbc

from transform import COLUMNS


logger = logging.getLogger(__name__)
EXISTS_SQL = """
SELECT 1
FROM dbo.WeatherData WITH (UPDLOCK, HOLDLOCK)
WHERE CityID = ? AND ObservationDateTime = ?;
"""
INSERT_SQL = f"""
INSERT INTO dbo.WeatherData ({", ".join(COLUMNS)})
VALUES ({", ".join("?" for _ in COLUMNS)});
"""


class LoadError(Exception):
    """The SQL Server transaction did not complete successfully."""


def sql_value(value):
    if pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.tz_convert("UTC").tz_localize(None).to_pydatetime(warn=False)
    return value.item() if hasattr(value, "item") else value


def load_data(frame, connection_string):
    inserted = skipped = 0
    if frame.empty:
        return inserted, skipped
    try:
        connection = pyodbc.connect(connection_string, timeout=10, autocommit=False)
    except pyodbc.Error as exc:
        logger.error("SQL Server connection failed (%s)", type(exc).__name__)
        raise LoadError from None

    with closing(connection):
        try:
            # Acquire business-key locks in a consistent order for concurrent runs.
            ordered = frame.sort_values(["CityID", "ObservationDateTime"])
            with closing(connection.cursor()) as cursor:
                for row in ordered[COLUMNS].itertuples(index=False):
                    key = sql_value(row.CityID), sql_value(row.ObservationDateTime)
                    if cursor.execute(EXISTS_SQL, key).fetchone() is not None:
                        skipped += 1
                        continue
                    cursor.execute(INSERT_SQL, tuple(map(sql_value, row)))
                    inserted += 1
            connection.commit()
        except Exception as exc:
            logger.error("SQL Server load failed (%s)", type(exc).__name__)
            try:
                connection.rollback()
                logger.info("SQL Server transaction rolled back")
            except pyodbc.Error as rollback_error:
                logger.error("SQL Server rollback failed (%s)", type(rollback_error).__name__)
            raise LoadError from None

    logger.info("Inserted records: %d", inserted)
    logger.info("Skipped database duplicates: %d", skipped)
    return inserted, skipped
