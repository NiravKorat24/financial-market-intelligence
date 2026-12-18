"""
Public entry point for historical market data.

The rest of the application should only ever call get_price_history()
(or MarketDataService directly). It ties together:

    validate input  ->  check cache  ->  download (provider)  ->  clean  ->  cache

Example:
    >>> from data.market_data import get_price_history
    >>> result = get_price_history("RELIANCE", period="1y", interval="1d")
    >>> result.data.tail()

Corporate actions: yfinance returns both "Close" (the price actually traded)
and "Adj Close" (back-adjusted for dividends and splits). Use "Adj Close" for
return/volatility calculations so that a split or dividend does not appear as
a fake price crash. Use OHLC for candlestick charts, since those show what
traders actually saw.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from data.cache import DiskCache
from data.data_cleaning import CleaningReport, clean_price_data
from data.exceptions import (
    DataUnavailableError,
    InvalidParameterError,
    InvalidTickerError,
    MarketDataError,
)
from data.providers import MarketDataProvider, YFinanceProvider
from utils.config import (
    CACHE_TTL_SECONDS,
    DEFAULT_INTERVAL,
    DEFAULT_PERIOD,
    INTERVALS,
    PERIODS,
)
from utils.helpers import normalize_ticker

logger = logging.getLogger(__name__)


@dataclass
class PriceHistory:
    """Clean price data plus information about where it came from."""

    ticker: str
    period: str
    interval: str
    data: pd.DataFrame
    source: str                     # provider name, e.g. "yfinance"
    from_cache: bool
    retrieved_at: datetime
    cleaning: CleaningReport = field(default_factory=CleaningReport)

    @property
    def start(self) -> pd.Timestamp:
        return self.data.index.min()

    @property
    def end(self) -> pd.Timestamp:
        return self.data.index.max()


class MarketDataService:
    """Validates requests, uses the cache, and delegates to a provider."""

    def __init__(self, provider: MarketDataProvider | None = None,
                 cache: DiskCache | None = None,
                 use_cache: bool = True) -> None:
        self.provider = provider or YFinanceProvider()
        self.cache = cache or DiskCache()
        self.use_cache = use_cache

    def get_price_history(self, ticker: str, period: str = DEFAULT_PERIOD,
                          interval: str = DEFAULT_INTERVAL,
                          force_refresh: bool = False) -> PriceHistory:
        """
        Fetch clean historical OHLCV data for one ticker.

        Args:
            ticker: e.g. "RELIANCE", "RELIANCE.NS" or "^NSEI".
            period: one of utils.config.PERIODS values ("1mo" ... "5y").
            interval: "1d" (daily) or "1wk" (weekly).
            force_refresh: ignore the cache and download again.

        Raises:
            InvalidTickerError, InvalidParameterError,
            DataUnavailableError, DataProviderError
        """
        symbol = self._validate(ticker, period, interval)
        ttl = CACHE_TTL_SECONDS.get(interval, CACHE_TTL_SECONDS["1d"])

        if self.use_cache and not force_refresh:
            cached = self.cache.get(symbol, period, interval, ttl)
            if cached is not None:
                logger.info("Cache hit: %s %s %s", symbol, period, interval)
                return PriceHistory(symbol, period, interval, cached,
                                    self.provider.name, True, datetime.now(),
                                    CleaningReport(len(cached), len(cached)))

        logger.info("Downloading %s (%s, %s) from %s",
                    symbol, period, interval, self.provider.name)
        raw = self.provider.fetch(symbol, period, interval)
        clean, report = clean_price_data(raw)

        if clean.empty:
            raise DataUnavailableError(
                f"'{symbol}' returned data, but none of it was usable after cleaning."
            )

        if self.use_cache:
            self.cache.set(symbol, period, interval, clean)

        return PriceHistory(symbol, period, interval, clean, self.provider.name,
                            False, datetime.now(), report)

    def get_multiple(self, tickers: list[str], period: str = DEFAULT_PERIOD,
                     interval: str = DEFAULT_INTERVAL
                     ) -> tuple[dict[str, PriceHistory], dict[str, str]]:
        """
        Fetch several tickers. One bad ticker does not stop the others.

        Returns:
            (successes keyed by symbol, errors keyed by the input ticker)
        """
        results: dict[str, PriceHistory] = {}
        errors: dict[str, str] = {}
        for t in tickers:
            try:
                ph = self.get_price_history(t, period, interval)
                results[ph.ticker] = ph
            except MarketDataError as exc:
                errors[t] = str(exc)
        return results, errors

    @staticmethod
    def _validate(ticker: str, period: str, interval: str) -> str:
        if period not in PERIODS.values():
            raise InvalidParameterError(
                f"Unsupported period '{period}'. Use one of {list(PERIODS.values())}."
            )
        if interval not in INTERVALS.values():
            raise InvalidParameterError(
                f"Unsupported interval '{interval}'. Use one of {list(INTERVALS.values())}."
            )
        try:
            return normalize_ticker(ticker)
        except ValueError as exc:
            raise InvalidTickerError(str(exc)) from exc


# A module-level service so simple scripts can just call get_price_history().
_default_service: MarketDataService | None = None


def get_price_history(ticker: str, period: str = DEFAULT_PERIOD,
                      interval: str = DEFAULT_INTERVAL,
                      force_refresh: bool = False) -> PriceHistory:
    """Convenience wrapper around a shared MarketDataService."""
    global _default_service
    if _default_service is None:
        _default_service = MarketDataService()
    return _default_service.get_price_history(ticker, period, interval, force_refresh)
