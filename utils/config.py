"""
Central configuration for the Financial Market Intelligence Platform.

Every "magic value" (periods, intervals, cache settings, retry limits) lives
here so that the rest of the code never hard-codes them. To change behaviour,
change it in one place.
"""

from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
CACHE_DIR: Path = PROJECT_ROOT / ".cache" / "market_data"

# --------------------------------------------------------------------------- #
# Market settings
# --------------------------------------------------------------------------- #
# Yahoo Finance suffix for National Stock Exchange of India listings.
DEFAULT_EXCHANGE_SUFFIX: str = ".NS"
MARKET_TIMEZONE: str = "Asia/Kolkata"

# User-facing label -> yfinance "period" code.
PERIODS: dict[str, str] = {
    "1 Month": "1mo",
    "3 Months": "3mo",
    "6 Months": "6mo",
    "1 Year": "1y",
    "2 Years": "2y",
    "5 Years": "5y",
}

# User-facing label -> yfinance "interval" code.
INTERVALS: dict[str, str] = {
    "Daily": "1d",
    "Weekly": "1wk",
}

DEFAULT_PERIOD: str = "1y"
DEFAULT_INTERVAL: str = "1d"

# Columns every cleaned price DataFrame is guaranteed to have, in this order.
PRICE_COLUMNS: list[str] = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]

# Corporate-action columns kept for transparency (dividends, splits).
ACTION_COLUMNS: list[str] = ["Dividends", "Stock Splits"]

# --------------------------------------------------------------------------- #
# Caching
# --------------------------------------------------------------------------- #
# How long a cached download stays "fresh" before we fetch again (seconds).
CACHE_TTL_SECONDS: dict[str, int] = {
    "1d": 6 * 60 * 60,        # daily bars: refresh every 6 hours
    "1wk": 24 * 60 * 60,      # weekly bars: refresh once a day
}

# --------------------------------------------------------------------------- #
# Network resilience
# --------------------------------------------------------------------------- #
MAX_RETRIES: int = 3            # attempts per request before giving up
RETRY_BACKOFF_SECONDS: float = 2.0  # wait 2s, 4s, 8s ... between attempts
