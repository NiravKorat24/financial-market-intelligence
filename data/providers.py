"""
Market-data providers.

A "provider" is anything that can return raw OHLCV data for a ticker.
Today we only have Yahoo Finance (via yfinance), but the rest of the app
talks to the abstract MarketDataProvider interface. To add another source
later (e.g. a paid NSE API), write a new subclass with a fetch() method;
nothing else in the project has to change. This is the "Strategy" pattern.
"""

import logging
import time
from abc import ABC, abstractmethod

import pandas as pd

from data.exceptions import DataProviderError, InvalidTickerError
from utils.config import MAX_RETRIES, RETRY_BACKOFF_SECONDS

logger = logging.getLogger(__name__)


class MarketDataProvider(ABC):
    """Interface every data source must implement."""

    name: str = "abstract"
    # True for made-up data (the sample provider). The dashboard labels it.
    synthetic: bool = False

    @abstractmethod
    def fetch(self, ticker: str, period: str, interval: str) -> pd.DataFrame:
        """
        Return raw OHLCV data with a date index.

        Must raise InvalidTickerError for unknown symbols and
        DataProviderError for network/service failures.
        """


class YFinanceProvider(MarketDataProvider):
    """Historical prices from Yahoo Finance using the yfinance library."""

    name = "yfinance"
    label = "Yahoo Finance (via yfinance)"

    def __init__(self, max_retries: int = MAX_RETRIES,
                 backoff_seconds: float = RETRY_BACKOFF_SECONDS) -> None:
        # Imported here so the rest of the project (and the tests) can be
        # used without yfinance installed, e.g. with a different provider.
        import yfinance as yf

        self._yf = yf
        # By default yfinance swallows errors and returns an empty table, so
        # "Yahoo is down" looks the same as "ticker doesn't exist". Asking it
        # to raise lets us tell those two situations apart.
        yf.config.debug.hide_exceptions = False
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds

    def fetch(self, ticker: str, period: str, interval: str) -> pd.DataFrame:
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            try:
                df = self._yf.Ticker(ticker).history(
                    period=period,
                    interval=interval,
                    # auto_adjust=False keeps BOTH the raw Close and the
                    # dividend/split-adjusted "Adj Close" columns.
                    auto_adjust=False,
                    actions=True,
                )
            except Exception as exc:  # noqa: BLE001 - classified below
                if self._is_invalid_ticker_error(exc):
                    raise InvalidTickerError(
                        f"'{ticker}' was not found on Yahoo Finance. "
                        "Check the symbol (NSE stocks end in .NS)."
                    ) from exc
                last_error = exc
                logger.warning("Attempt %d/%d for %s failed: %s",
                               attempt, self.max_retries, ticker, exc)
            else:
                if df is None or df.empty:
                    raise InvalidTickerError(
                        f"No price data returned for '{ticker}'. "
                        "The symbol may be wrong or delisted."
                    )
                return df

            # Exponential backoff: 2s, 4s, 8s ... gentle on rate limits.
            if attempt < self.max_retries:
                time.sleep(self.backoff_seconds * 2 ** (attempt - 1))

        raise DataProviderError(
            f"Could not download '{ticker}' after {self.max_retries} attempts: "
            f"{last_error}"
        ) from last_error

    def _is_invalid_ticker_error(self, exc: Exception) -> bool:
        """True when the error means 'bad symbol' rather than 'network issue'."""
        yf_exc = self._yf.exceptions
        if isinstance(exc, (yf_exc.YFTickerMissingError, yf_exc.YFTzMissingError)):
            return True
        # Yahoo answers unknown symbols with HTTP 404.
        return "404" in str(exc) or "not found" in str(exc).lower()
