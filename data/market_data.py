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

Unfinished bars: during NSE hours (09:15-15:30 IST) Yahoo includes today's bar
while it is still forming (and this week's bar until Friday's close). By
default that bar is left out, so every row is a finished trading period. Pass
include_incomplete=True to keep it, for example to show a live candle; the
result then says so in `includes_incomplete_bar`. See utils/market_hours.py.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from data.cache import DiskCache
from data.data_cleaning import CleaningReport, clean_price_data, split_incomplete_bar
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
    LIVE_CACHE_TTL_SECONDS,
    MARKET_TIMEZONE,
    PERIODS,
)
from utils.helpers import normalize_ticker
from utils.market_hours import is_market_open, last_settled_close, now_ist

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
    retrieved_at: datetime          # when it was downloaded (IST), cache or not
    cleaning: CleaningReport = field(default_factory=CleaningReport)
    # Date of a bar that was still forming when the data was fetched (None if
    # every bar was finished), and whether that bar was kept in `data`.
    incomplete_bar: pd.Timestamp | None = None
    includes_incomplete_bar: bool = False
    # True when the prices are made up (sample provider), never real data.
    synthetic: bool = False

    @property
    def data_kind(self) -> str:
        """
        What kind of prices these are, for labels on screen:

        - "synthetic": made-up sample data
        - "delayed":   the last bar is today's unfinished bar, from a quote
                       that is about QUOTE_DELAY_MINUTES old (never "live")
        - "end-of-day": every bar is a finished trading day or week
        """
        if self.synthetic:
            return "synthetic"
        if self.includes_incomplete_bar:
            return "delayed"
        return "end-of-day"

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
                 use_cache: bool = True,
                 clock: Callable[[], pd.Timestamp] = now_ist) -> None:
        self.provider = provider or YFinanceProvider()
        self.cache = cache or DiskCache()
        self.use_cache = use_cache
        # A function returning "now" in IST. Tests replace it with a fixed time.
        self.clock = clock

    def get_price_history(self, ticker: str, period: str = DEFAULT_PERIOD,
                          interval: str = DEFAULT_INTERVAL,
                          force_refresh: bool = False,
                          include_incomplete: bool = False) -> PriceHistory:
        """
        Fetch clean historical OHLCV data for one ticker.

        Args:
            ticker: e.g. "RELIANCE", "RELIANCE.NS" or "^NSEI".
            period: one of utils.config.PERIODS values ("1mo" ... "5y").
            interval: "1d" (daily) or "1wk" (weekly).
            force_refresh: ignore the cache and download again.
            include_incomplete: keep today's (or this week's) bar even if
                trading is still going on. Default False: finished bars only.

        Raises:
            InvalidTickerError, InvalidParameterError,
            DataUnavailableError, DataProviderError
        """
        symbol = self._validate(ticker, period, interval)
        now = self.clock()
        ttl = CACHE_TTL_SECONDS.get(interval, CACHE_TTL_SECONDS["1d"])
        if include_incomplete and is_market_open(now):
            ttl = min(ttl, LIVE_CACHE_TTL_SECONDS)   # a live bar goes stale fast
        # Anything saved before the last close (plus settle time) is stale.
        saved_after = last_settled_close(now).timestamp()

        # The cache holds every bar, finished or not. The incomplete one is
        # separated afterwards, so the same file serves both choices.
        full = None
        report = None
        from_cache = False
        retrieved_at = now
        if self.use_cache and not force_refresh:
            full = self.cache.get(symbol, period, interval, ttl, saved_after)
            if full is not None:
                logger.info("Cache hit: %s %s %s", symbol, period, interval)
                from_cache = True
                report = CleaningReport(len(full), len(full))
                # When the data was really downloaded: the cache file's time,
                # not "now". Otherwise a 5-hour-old copy would look fresh.
                saved = self.cache.saved_at(symbol, period, interval)
                if saved is not None:
                    retrieved_at = pd.Timestamp(saved, unit="s", tz="UTC").tz_convert(
                        MARKET_TIMEZONE)

        if full is None:
            logger.info("Downloading %s (%s, %s) from %s",
                        symbol, period, interval, self.provider.name)
            raw = self.provider.fetch(symbol, period, interval)
            full, report = clean_price_data(raw)
            if full.empty:
                raise DataUnavailableError(
                    f"'{symbol}' returned data, but none of it was usable after cleaning."
                )
            if self.use_cache:
                self.cache.set(symbol, period, interval, full)

        finished, incomplete = split_incomplete_bar(full, interval, now)
        data = full if include_incomplete else finished
        if incomplete is not None:
            what = (f"week of {incomplete.date()}" if interval == "1wk"
                    else str(incomplete.date()))
            report.notes.append(
                f"The bar for {what} was still forming when downloaded "
                + ("and is shown as live (not final)." if include_incomplete
                   else "and was left out until the market closes.")
            )
        if data.empty:
            raise DataUnavailableError(
                f"'{symbol}' has no finished bars yet for this period and interval."
            )

        return PriceHistory(symbol, period, interval, data, self.provider.name,
                            from_cache, retrieved_at.floor("us").to_pydatetime(), report,
                            incomplete, include_incomplete and incomplete is not None,
                            getattr(self.provider, "synthetic", False))

    def get_multiple(self, tickers: list[str], period: str = DEFAULT_PERIOD,
                     interval: str = DEFAULT_INTERVAL,
                     include_incomplete: bool = False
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
                ph = self.get_price_history(t, period, interval,
                                            include_incomplete=include_incomplete)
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
                      force_refresh: bool = False,
                      include_incomplete: bool = False) -> PriceHistory:
    """Convenience wrapper around a shared MarketDataService."""
    global _default_service
    if _default_service is None:
        _default_service = MarketDataService()
    return _default_service.get_price_history(ticker, period, interval, force_refresh,
                                              include_incomplete)
