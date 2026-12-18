"""
A simple on-disk cache for downloaded price data.

Why cache? Every download costs a network round-trip and counts against
Yahoo's informal rate limits. Historical bars don't change during the day,
so we save each download as a Parquet file and reuse it until it expires.

Parquet is used instead of CSV because it keeps column types and the date
index exactly as they were, and it is fast and compact.
"""

import logging
import time
from pathlib import Path

import pandas as pd

from utils.config import CACHE_DIR

logger = logging.getLogger(__name__)


class DiskCache:
    """Stores one Parquet file per (ticker, period, interval) request."""

    def __init__(self, cache_dir: Path = CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, ticker: str, period: str, interval: str) -> Path:
        safe = ticker.replace("^", "IDX_").replace("&", "AND")
        return self.cache_dir / f"{safe}__{period}__{interval}.parquet"

    def get(self, ticker: str, period: str, interval: str,
            ttl_seconds: int, saved_after: float | None = None) -> pd.DataFrame | None:
        """
        Return the cached DataFrame if it exists and is fresh, else None.

        Args:
            ttl_seconds: maximum age of the file.
            saved_after: optional Unix timestamp. A file written before this
                moment counts as stale whatever its age. The data service
                passes the last market close here, so data saved at 14:00
                (with an unfinished day in it) is not reused at 17:00.
        """
        path = self._path(ticker, period, interval)
        if not path.exists():
            return None
        written = path.stat().st_mtime
        age = time.time() - written
        if age > ttl_seconds:
            logger.debug("Cache expired for %s (%.0fs old).", path.name, age)
            return None
        if saved_after is not None and written < saved_after:
            logger.debug("Cache for %s predates the last market close.", path.name)
            return None
        try:
            return pd.read_parquet(path)
        except Exception as exc:  # noqa: BLE001 - a corrupt cache is not fatal
            logger.warning("Ignoring unreadable cache file %s: %s", path, exc)
            return None

    def saved_at(self, ticker: str, period: str, interval: str) -> float | None:
        """Unix time the cached file was written, or None if there is no file."""
        path = self._path(ticker, period, interval)
        return path.stat().st_mtime if path.exists() else None

    def set(self, ticker: str, period: str, interval: str,
            df: pd.DataFrame) -> None:
        """Save a DataFrame. Failure to write is logged, never raised."""
        try:
            df.to_parquet(self._path(ticker, period, interval))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not write cache for %s: %s", ticker, exc)

    def clear(self) -> int:
        """Delete every cached file. Returns how many were removed."""
        files = list(self.cache_dir.glob("*.parquet"))
        for f in files:
            f.unlink(missing_ok=True)
        return len(files)
