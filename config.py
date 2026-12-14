from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_DATA = DATA_DIR / "raw_weather_data.json"
CLEAN_DATA = DATA_DIR / "transformed_weather_data.csv"
REJECTED_DATA = DATA_DIR / "rejected_records.csv"
LOG_FILE = ROOT / "logs" / "etl.log"

WEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"
CITIES = {
    "Alexandria": (31.2001, 29.9187),
    "Cairo": (30.0444, 31.2357),
    "Giza": (30.0131, 31.2089),
    "Tanta": (30.7865, 31.0004),
    "Mansoura": (31.0409, 31.3785),
}
REQUEST_TIMEOUT = 10
RETRY_DELAYS = (2, 4, 8)
MAX_RETRY_AFTER = 60
