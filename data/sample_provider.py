"""
A provider that makes up realistic-looking prices, with no internet needed.

Why have fake data in a real project?

* Tests: the dashboard tests in CI (GitHub Actions) must not depend on Yahoo
  being up, or on today's prices. Fake data that is the same on every run
  makes them fast and repeatable.
* Demos: if Yahoo blocks the cloud server the app is deployed on, the app can
  still be shown working with FMI_DATA_SOURCE=sample.

The prices are a "random walk": each day's return is a small random number,
the same idea behind the volatility maths in Phase 2. The random generator is
seeded from the ticker name, so RELIANCE always gets the same made-up history
and TCS a different one. Nothing here is real market data.
"""

import zlib

import numpy as np
import pandas as pd

from data.exceptions import InvalidTickerError
from data.providers import MarketDataProvider
from utils.config import PERIOD_DAYS
from utils.market_hours import now_ist


class SampleDataProvider(MarketDataProvider):
    """Deterministic synthetic OHLCV data in the same shape yfinance returns."""

    name = "sample data"
    synthetic = True

    def __init__(self, end: pd.Timestamp | None = None) -> None:
        # The last date to generate. Default: yesterday in India, so every bar
        # is a finished one whatever the time of day.
        self.end = end

    def fetch(self, ticker: str, period: str, interval: str) -> pd.DataFrame:
        if "INVALID" in ticker.upper():
            # Lets tests check the "unknown ticker" message without the network.
            raise InvalidTickerError(f"'{ticker}' was not found (sample data).")
        end = self.end or (now_ist().tz_localize(None).normalize() - pd.Timedelta(days=1))
        start = end - pd.Timedelta(days=PERIOD_DAYS.get(period, 365))
        dates = pd.bdate_range(start, end)

        rng = np.random.default_rng(zlib.crc32(ticker.encode()))
        # The index moves less than single stocks, like the real NIFTY 50.
        daily_vol = 0.009 if ticker.startswith("^") else rng.uniform(0.012, 0.022)
        drift = 0.0003 if ticker.startswith("^") else rng.uniform(-0.0003, 0.0008)
        # Price ten years before `end` (the walk starts there).
        start_price = 10_000.0 if ticker.startswith("^") else rng.uniform(150, 1_500)

        # Always draw ten years of random numbers and keep the last `n`, so a
        # shorter period is the tail end of the longer one, as with real data.
        full_days = len(pd.bdate_range(end - pd.Timedelta(days=PERIOD_DAYS["10y"]), end))
        n = len(dates)

        def draw(scale: float) -> np.ndarray:
            return rng.normal(0, scale, full_days)[-n:]

        walk = np.cumsum(rng.normal(drift, daily_vol, full_days))
        close = start_price * np.exp(walk)[-n:]
        open_ = close * np.exp(draw(daily_vol / 3))
        high = np.maximum(open_, close) * (1 + np.abs(draw(daily_vol / 2)))
        low = np.minimum(open_, close) * (1 - np.abs(draw(daily_vol / 2)))
        volume = rng.integers(1_000_000, 20_000_000, full_days)[-n:]

        df = pd.DataFrame({
            "Open": open_, "High": high, "Low": low, "Close": close,
            "Adj Close": close, "Volume": volume.astype("int64"),
            "Dividends": 0.0, "Stock Splits": 0.0,
        }, index=pd.DatetimeIndex(dates, name="Date"))

        if interval == "1wk":
            df = df.resample("W-MON", label="left", closed="left").agg({
                "Open": "first", "High": "max", "Low": "min", "Close": "last",
                "Adj Close": "last", "Volume": "sum", "Dividends": "sum",
                "Stock Splits": "sum",
            }).dropna()
        return df
