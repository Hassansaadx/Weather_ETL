import logging

import pandas as pd


logger = logging.getLogger(__name__)
FIELD_PATHS = {
    "CityID": ("id",),
    "CityName": ("name",),
    "CountryCode": ("sys", "country"),
    "Latitude": ("coord", "lat"),
    "Longitude": ("coord", "lon"),
    "Temperature": ("main", "temp"),
    "FeelsLike": ("main", "feels_like"),
    "MinTemperature": ("main", "temp_min"),
    "MaxTemperature": ("main", "temp_max"),
    "Humidity": ("main", "humidity"),
    "Pressure": ("main", "pressure"),
    "WindSpeed": ("wind", "speed"),
    "Cloudiness": ("clouds", "all"),
    "WeatherCondition": ("weather", 0, "main"),
    "WeatherDescription": ("weather", 0, "description"),
    "ObservationDateTime": ("dt",),
}
COLUMNS = [*FIELD_PATHS, "LoadDateTime", "TemperatureDifference"]
BUSINESS_KEY = ["CityID", "ObservationDateTime"]
TEXT_COLUMNS = ("CityName", "CountryCode", "WeatherCondition", "WeatherDescription")
INTEGER_COLUMNS = ("CityID", "Humidity", "Pressure", "Cloudiness")


def nested_value(value, path):
    for part in path:
        if isinstance(part, str) and isinstance(value, dict):
            value = value.get(part)
        elif isinstance(part, int) and isinstance(value, list) and part < len(value):
            value = value[part]
        else:
            return None
    return value


def to_numeric(series):
    scalars = series.map(lambda value: value if type(value) in (int, float, str) else None)
    return pd.to_numeric(scalars, errors="coerce").replace([float("inf"), float("-inf")], pd.NA)


def transform_data(records):
    rows = [{column: nested_value(record, path) for column, path in FIELD_PATHS.items()}
            for record in records]
    frame = pd.DataFrame(rows, columns=list(FIELD_PATHS), dtype=object)
    for column in TEXT_COLUMNS:
        frame[column] = (frame[column]
                         .map(lambda value: value.strip() if isinstance(value, str) else None)
                         .astype("string").replace("", pd.NA))
    for column in INTEGER_COLUMNS:
        values = to_numeric(frame[column])
        is_int = values.between(-(2**31), 2**31 - 1) & (values % 1 == 0)
        frame[column] = values.where(is_int).astype("Int64")
    for column in ("Latitude", "Longitude", "Temperature", "FeelsLike", "MinTemperature",
                   "MaxTemperature", "WindSpeed"):
        frame[column] = to_numeric(frame[column]).astype("Float64")
    frame["ObservationDateTime"] = pd.to_datetime(
        to_numeric(frame["ObservationDateTime"]).astype("float64"),
        unit="s", utc=True, errors="coerce",
    )
    frame["LoadDateTime"] = pd.Timestamp.now(tz="UTC").floor("us")
    frame["TemperatureDifference"] = frame["Temperature"] - frame["FeelsLike"]
    return frame


def validate_data(frame):
    rules = {
        "CityID": frame["CityID"].notna(),
        "CityName": frame["CityName"].notna(),
        "CountryCode": frame["CountryCode"].eq("EG"),
        "Temperature": frame["Temperature"].notna(),
        "Humidity": frame["Humidity"].between(0, 100),
        "Cloudiness": frame["Cloudiness"].between(0, 100),
        "WindSpeed": frame["WindSpeed"].ge(0),
        "Latitude": frame["Latitude"].between(-90, 90),
        "Longitude": frame["Longitude"].between(-180, 180),
        "ObservationDateTime": frame["ObservationDateTime"].notna(),
    }
    checks = pd.DataFrame(rules).fillna(False)
    valid = checks.all(axis=1)
    rejected = frame.loc[~valid, COLUMNS].copy()
    rejected["RejectionReason"] = [
        ", ".join(column for column, passed in zip(checks, row) if not passed)
        for row in checks.loc[~valid].itertuples(index=False, name=None)
    ]
    candidates = frame.loc[valid, COLUMNS]
    clean = candidates.drop_duplicates(subset=BUSINESS_KEY)
    logger.info("DataFrame duplicates removed: %d", len(candidates) - len(clean))
    return clean, rejected
