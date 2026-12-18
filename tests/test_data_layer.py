"""
Tests for the Phase 1 data layer.

The small DataFrames below are hand-written *test fixtures*: they exist only
to check that cleaning and validation logic behaves correctly. They are never
used by the application as market data.

Run offline tests:  pytest -m "not network"
Run everything:     pytest
"""

import numpy as np
import pandas as pd
import pytest

from data.cache import DiskCache
from data.data_cleaning import clean_price_data
from data.exceptions import (
    DataProviderError,
    InvalidParameterError,
    InvalidTickerError,
)
from data.market_data import MarketDataService
from data.providers import MarketDataProvider
from utils.helpers import normalize_ticker


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def make_raw(rows: list[tuple], tz: str | None = "Asia/Kolkata") -> pd.DataFrame:
    """Build a raw OHLCV frame: rows = (date, open, high, low, close, adj, vol)."""
    idx = pd.DatetimeIndex([r[0] for r in rows], tz=tz, name="Date")
    return pd.DataFrame(
        [r[1:] for r in rows],
        index=idx,
        columns=["Open", "High", "Low", "Close", "Adj Close", "Volume"],
    )


class FakeProvider(MarketDataProvider):
    """Offline provider that counts calls, so we can test caching."""

    name = "fake"

    def __init__(self, frame: pd.DataFrame | None = None, error: Exception | None = None):
        self.frame, self.error, self.calls = frame, error, 0

    def fetch(self, ticker, period, interval):
        self.calls += 1
        if self.error:
            raise self.error
        return self.frame


GOOD_ROWS = [
    ("2024-01-01", 100, 105, 99, 104, 103, 1000),
    ("2024-01-02", 104, 106, 102, 105, 104, 1200),
    ("2024-01-03", 105, 107, 101, 102, 101, 900),
]


# --------------------------------------------------------------------------- #
# normalize_ticker
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("raw, expected", [
    ("reliance", "RELIANCE.NS"),
    ("  RELIANCE.NS ", "RELIANCE.NS"),
    ("m&m", "M&M.NS"),
    ("bajaj-auto", "BAJAJ-AUTO.NS"),
    ("^NSEI", "^NSEI"),
    ("RELIANCE.BO", "RELIANCE.BO"),
])
def test_normalize_ticker(raw, expected):
    assert normalize_ticker(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", "REL IANCE", "RELI$NCE", None])
def test_normalize_ticker_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        normalize_ticker(bad)


# --------------------------------------------------------------------------- #
# clean_price_data
# --------------------------------------------------------------------------- #
def test_clean_keeps_good_data_and_strips_timezone():
    clean, report = clean_price_data(make_raw(GOOD_ROWS))
    assert len(clean) == 3
    assert clean.index.tz is None
    assert clean.index.name == "Date"
    assert list(clean.columns) == ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
    assert report.rows_removed == 0


def test_clean_sorts_and_removes_duplicates_keeping_last():
    rows = [GOOD_ROWS[1], GOOD_ROWS[0], ("2024-01-02", 104, 106, 102, 105.5, 104.5, 1300)]
    clean, report = clean_price_data(make_raw(rows))
    assert clean.index.is_monotonic_increasing
    assert report.duplicates_removed == 1
    assert clean.loc["2024-01-02", "Close"] == 105.5


def test_clean_drops_missing_close_and_impossible_prices():
    rows = GOOD_ROWS + [
        ("2024-01-04", 100, 101, 99, np.nan, np.nan, 500),   # no close
        ("2024-01-05", 100, 95, 99, 97, 97, 500),            # high < low
        ("2024-01-08", 100, 105, 99, 110, 110, 500),         # close > high
        ("2024-01-09", -1, 105, 99, 100, 100, 500),          # negative price
    ]
    clean, report = clean_price_data(make_raw(rows))
    assert len(clean) == 3
    assert report.empty_rows_removed == 1
    assert report.invalid_rows_removed == 3


def test_clean_drops_zero_volume_placeholder_bars_only():
    rows = GOOD_ROWS + [
        ("2024-01-04", 102, 102, 102, 102, 101, 0),      # holiday placeholder
        ("2024-01-05", 102, 104, 101, 103, 102, 0),      # real move, volume 0: kept
    ]
    clean, report = clean_price_data(make_raw(rows))
    assert report.placeholder_rows_removed == 1
    assert pd.Timestamp("2024-01-04") not in clean.index
    assert pd.Timestamp("2024-01-05") in clean.index


def test_clean_fills_missing_adj_close_from_close_and_flags_it():
    raw = make_raw(GOOD_ROWS).drop(columns="Adj Close")
    clean, report = clean_price_data(raw)
    assert report.adj_close_missing
    assert (clean["Adj Close"] == clean["Close"]).all()


def test_clean_rejects_missing_columns():
    with pytest.raises(ValueError):
        clean_price_data(make_raw(GOOD_ROWS).drop(columns="High"))


def test_clean_does_not_modify_input():
    raw = make_raw(GOOD_ROWS)
    before = raw.copy()
    clean_price_data(raw)
    pd.testing.assert_frame_equal(raw, before)


# --------------------------------------------------------------------------- #
# MarketDataService (offline, with FakeProvider)
# --------------------------------------------------------------------------- #
def test_service_uses_cache_on_second_call(tmp_path):
    provider = FakeProvider(make_raw(GOOD_ROWS))
    service = MarketDataService(provider, DiskCache(tmp_path))

    first = service.get_price_history("RELIANCE", "1mo", "1d")
    second = service.get_price_history("RELIANCE", "1mo", "1d")

    assert provider.calls == 1
    assert not first.from_cache and second.from_cache
    pd.testing.assert_frame_equal(first.data, second.data, check_freq=False)


def test_service_force_refresh_bypasses_cache(tmp_path):
    provider = FakeProvider(make_raw(GOOD_ROWS))
    service = MarketDataService(provider, DiskCache(tmp_path))
    service.get_price_history("RELIANCE", "1mo", "1d")
    service.get_price_history("RELIANCE", "1mo", "1d", force_refresh=True)
    assert provider.calls == 2


@pytest.mark.parametrize("period, interval", [("7y", "1d"), ("1y", "1h")])
def test_service_rejects_unsupported_parameters(tmp_path, period, interval):
    service = MarketDataService(FakeProvider(make_raw(GOOD_ROWS)), DiskCache(tmp_path))
    with pytest.raises(InvalidParameterError):
        service.get_price_history("RELIANCE", period, interval)


def test_service_rejects_malformed_ticker_without_calling_provider(tmp_path):
    provider = FakeProvider(make_raw(GOOD_ROWS))
    service = MarketDataService(provider, DiskCache(tmp_path))
    with pytest.raises(InvalidTickerError):
        service.get_price_history("BAD TICKER!", "1mo", "1d")
    assert provider.calls == 0


def test_get_multiple_reports_errors_without_stopping(tmp_path):
    service = MarketDataService(FakeProvider(make_raw(GOOD_ROWS)), DiskCache(tmp_path))
    ok, errors = service.get_multiple(["RELIANCE", "BAD TICKER!", "TCS"], "1mo", "1d")
    assert set(ok) == {"RELIANCE.NS", "TCS.NS"}
    assert "BAD TICKER!" in errors


def test_provider_errors_propagate(tmp_path):
    provider = FakeProvider(error=DataProviderError("network down"))
    service = MarketDataService(provider, DiskCache(tmp_path))
    with pytest.raises(DataProviderError):
        service.get_price_history("RELIANCE", "1mo", "1d")


# --------------------------------------------------------------------------- #
# Live tests (need internet access to Yahoo Finance)
# --------------------------------------------------------------------------- #
@pytest.mark.network
def test_live_reliance_download(tmp_path):
    service = MarketDataService(cache=DiskCache(tmp_path))
    result = service.get_price_history("RELIANCE.NS", "1mo", "1d")
    df = result.data
    assert len(df) >= 15                       # ~20 trading days in a month
    assert (df["High"] >= df["Low"]).all()
    assert df.index.is_unique and df.index.is_monotonic_increasing


@pytest.mark.network
def test_live_invalid_ticker_raises(tmp_path):
    service = MarketDataService(cache=DiskCache(tmp_path))
    with pytest.raises(InvalidTickerError):
        service.get_price_history("NOTAREALTICKER123", "1mo", "1d")
