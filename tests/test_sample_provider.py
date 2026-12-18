"""Tests for the offline sample-data provider (Phase 6)."""

import pandas as pd
import pytest

from data.data_cleaning import clean_price_data
from data.exceptions import InvalidTickerError
from data.market_data import MarketDataService
from data.sample_provider import SampleDataProvider

END = pd.Timestamp("2026-06-30")


@pytest.fixture
def provider():
    return SampleDataProvider(end=END)


def test_same_ticker_gives_same_prices(provider):
    a = provider.fetch("RELIANCE.NS", "1y", "1d")
    b = provider.fetch("RELIANCE.NS", "1y", "1d")
    pd.testing.assert_frame_equal(a, b)


def test_different_tickers_differ(provider):
    a = provider.fetch("RELIANCE.NS", "1y", "1d")["Close"]
    b = provider.fetch("TCS.NS", "1y", "1d")["Close"]
    assert not a.equals(b)


def test_shorter_period_is_the_tail_of_a_longer_one(provider):
    short = provider.fetch("TCS.NS", "3mo", "1d")["Close"]
    long = provider.fetch("TCS.NS", "2y", "1d")["Close"]
    pd.testing.assert_series_equal(short, long.loc[short.index])


def test_bars_are_consistent_and_survive_cleaning(provider):
    raw = provider.fetch("INFY.NS", "1y", "1d")
    assert raw.index.max() == END
    assert (raw.index.day_of_week < 5).all()                 # weekdays only
    assert (raw["High"] >= raw[["Open", "Close"]].max(axis=1)).all()
    assert (raw["Low"] <= raw[["Open", "Close"]].min(axis=1)).all()
    clean, report = clean_price_data(raw)
    assert len(clean) == len(raw) == report.rows_in


def test_weekly_bars_start_on_monday(provider):
    weekly = provider.fetch("INFY.NS", "1y", "1wk")
    assert (weekly.index.day_of_week == 0).all()
    assert 50 <= len(weekly) <= 54


def test_invalid_ticker_raises(provider):
    with pytest.raises(InvalidTickerError):
        provider.fetch("INVALIDXYZ.NS", "1y", "1d")


def test_works_through_the_data_service():
    service = MarketDataService(provider=SampleDataProvider(end=END), use_cache=False)
    history = service.get_price_history("^NSEI", "6mo", "1d")
    assert history.source == "sample data"
    assert len(history.data) > 100
