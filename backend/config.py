"""Central configuration for the QuantTrendCurve backend."""
import os
from pathlib import Path

# Project paths -------------------------------------------------------------
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent

# Turso cloud database (optional) ------------------------------------------
# When TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are present, db.py connects to
# the remote Turso (libSQL) database instead of local SQLite.
TURSO_DATABASE_URL = os.environ.get("TURSO_DATABASE_URL")
TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN")
USE_TURSO = bool(TURSO_DATABASE_URL and TURSO_AUTH_TOKEN)

# DATA_DIR can be overridden with QTC_DATA_DIR (useful when the project lives on
# a network/virtual filesystem that doesn't fully support SQLite locking).
DATA_DIR = Path(os.environ.get("QTC_DATA_DIR", PROJECT_DIR / "data"))
# Only create data dir when using local SQLite (Turso doesn't need it).
# On read-only filesystems (Vercel), skip directory creation.
if not USE_TURSO:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

DB_PATH = Path(os.environ.get("QTC_DB_PATH", DATA_DIR / "quanttrend.db"))
UNIVERSE_CACHE = DATA_DIR / "universe.json"

# Official NSE / NIFTY index constituent files ------------------------------
NIFTY_INDEX_FILES = {
    "NIFTY_50": "https://niftyindices.com/IndexConstituent/ind_nifty50list.csv",
    "NIFTY_NEXT_50": "https://niftyindices.com/IndexConstituent/ind_niftynext50list.csv",
    "NIFTY_200": "https://niftyindices.com/IndexConstituent/ind_nifty200list.csv",
}

# Yahoo Finance -------------------------------------------------------------
YAHOO_SUFFIX = ".NS"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "*/*",
}

# Politeness / rate limiting
REQUEST_TIMEOUT = 30
REQUEST_PAUSE = 0.8
MAX_RETRIES = 3
