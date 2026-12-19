"""
Stage 4: market overview. Hand-made prices and quotes whose answers can be
worked out by hand, plus the page on sample data.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from analysis.market_overview import (
    index_returns,
    market_breadth,
    ranked,
    sector_moves,
    top_movers,
    trend_breadth,
    window_returns,
)
from data.market_snapshot import build_snapshot, snapshot_row
from utils.config import DATA_SOURCE_ENV_VAR, SECTOR_INDICES
from utils.helpers import normalize_ticker
from visualization.charts import breadth_chart, returns_bar_chart
from visualization.theme import LIGHT

APP = str(Path(__file__).resolve().parent.parent / "app.py")
DAY = 1797588000          # 18 Dec 2026, 15:30 IST, as a unix time
EARLIER = DAY - 86400


def closes(values, end="2026-12-18"):
    return pd.Series(np.asarray(values, dtype=float),
                     index=pd.bdate_range(end=end, periods=len(values)))


def quote(symbol, change=1.0, price=100.0, cap=1e12, when=DAY, **over):
    q = {"symbol": symbol, "longName": f"{symbol} Ltd", "regularMarketPrice": price,
         "regularMarketChangePercent": change, "regularMarketVolume": 1e5,
         "fiftyTwoWeekHigh": 150.0, "fiftyTwoWeekLow": 50.0, "marketCap": cap,
         "regularMarketTime": when}
    q.update(over)
    return q


# --------------------------------------------------------------------------- #
# Index returns
# --------------------------------------------------------------------------- #
def test_window_returns_by_hand():
    s = closes(np.arange(100, 400, dtype=float))          # 300 business days, +1 a day
    r = window_returns(s)
    assert r["1D"] == pytest.approx(399 / 398 - 1)
    assert r["1W"] == pytest.approx(399 / 394 - 1)
    assert r["1M"] == pytest.approx(399 / 378 - 1)
    assert r["3M"] == pytest.approx(399 / 336 - 1)
    last_2025 = s[s.index < "2026-01-01"].iloc[-1]
    assert r["YTD"] == pytest.approx(399 / last_2025 - 1)
    year_ago = s[s.index <= "2025-12-18"].iloc[-1]
    assert r["1Y"] == pytest.approx(399 / year_ago - 1)


def test_short_history_gives_nan_not_a_shorter_window():
    r = window_returns(closes([100, 101, 102]))
    assert r["1D"] == pytest.approx(102 / 101 - 1)
    assert np.isnan(r["1W"]) and np.isnan(r["1Y"]) and np.isnan(r["YTD"])
    assert all(np.isnan(v) for v in window_returns(pd.Series(dtype=float)).values())


def test_index_returns_marks_stale_and_ranking_leaves_it_out():
    table = index_returns({"A": closes(np.linspace(100, 110, 30)),
                           "B": closes(np.linspace(100, 90, 30)),
                           "OLD": closes(np.linspace(100, 200, 30), end="2026-12-10"),
                           "EMPTY": pd.Series(dtype=float)},
                          {"A": "Alpha", "B": "Beta", "OLD": "Old"})
    assert list(table.index) == ["A", "B", "OLD"]
    assert table.loc["OLD", "stale"] and not table.loc["A", "stale"]
    order = ranked(table, "1W")
    assert list(order.index) == ["Alpha", "Beta"]


def test_every_sector_index_symbol_is_valid():
    for symbol in SECTOR_INDICES:
        assert normalize_ticker(symbol) == symbol


# --------------------------------------------------------------------------- #
# Breadth, trend breadth, movers
# --------------------------------------------------------------------------- #
def snapshot():
    rows = [snapshot_row(quote("UP1.NS", 2.0), "Energy"),
            snapshot_row(quote("UP2.NS", 0.5, cap=3e12), "Energy"),
            snapshot_row(quote("DOWN.NS", -1.0, cap=2e12), "Technology"),
            snapshot_row(quote("FLAT.NS", 0.0), "Technology"),
            snapshot_row(quote("HIGH.NS", 3.0, price=150.0), None),
            snapshot_row(quote("LOW.NS", -4.0, price=50.0), None),
            snapshot_row(quote("STALE.NS", 9.0, when=EARLIER), None),
            snapshot_row(quote("BONUS.NS", -49.6), None),
            snapshot_row(quote("NIFTYBEES.NS", 5.0, longName="Nifty ETF BeES"), None)]
    return build_snapshot(rows)


def test_market_breadth_counts_one_day_companies_only():
    b = market_breadth(snapshot())
    assert b.date == pd.Timestamp("2026-12-18")
    assert (b.advancing, b.declining, b.unchanged) == (3, 3, 1)
    assert (b.new_highs, b.new_lows) == (1, 1)
    assert b.left_out == 1                                  # STALE; the ETF isn't a company
    assert b.advance_decline_ratio == pytest.approx(1.0)
    assert b.advancing_share == pytest.approx(3 / 7)


def test_trend_breadth():
    up = pd.DataFrame({"Close": np.arange(1, 251, dtype=float)},
                      index=pd.bdate_range(end="2026-12-18", periods=250))
    down = up.assign(Close=up["Close"][::-1].values)
    short = up.tail(60)
    stale = up.copy()
    stale.index = stale.index - pd.Timedelta(days=30)
    out = trend_breadth({"u": up, "d": down, "s": short, "x": stale},
                        pd.Timestamp("2026-12-18"))
    assert out["counted_200"] == 2 and out["above_200"] == pytest.approx(0.5)
    assert out["counted_50"] == 3 and out["above_50"] == pytest.approx(2 / 3)


def test_top_movers_and_sector_moves():
    movers = top_movers(snapshot(), size=10, count=2)
    assert list(movers["gainers"].index) == ["HIGH.NS", "UP1.NS"]
    assert list(movers["losers"].index) == ["LOW.NS", "DOWN.NS"]
    assert "STALE.NS" not in movers["gainers"].index           # yesterday's move
    assert "NIFTYBEES.NS" not in movers["gainers"].index       # not a company
    assert list(movers["suspect"].index) == ["BONUS.NS"]        # -49.6%: a corporate action
    sectors = sector_moves(snapshot(), size=None)
    energy = sectors.loc["Energy"]
    assert energy["stocks"] == 2 and energy["rising"] == 1.0
    # Cap-weighted: (2% x 1 + 0.5% x 3) / 4
    assert energy["weighted_change"] == pytest.approx((0.02 * 1 + 0.005 * 3) / 4)
    assert sectors.loc["Technology", "median_change"] == pytest.approx(-0.005)


def test_charts():
    fig = returns_bar_chart(pd.Series({"IT": 0.02, "Bank": -0.01}), LIGHT, "x")
    bar = fig.data[0]
    assert list(bar.y) == ["Bank", "IT"]                      # best at the top
    assert list(bar.text) == ["-1.0%", "+2.0%"]
    assert list(bar.marker.color) == [LIGHT.down, LIGHT.up]
    with pytest.raises(ValueError):
        returns_bar_chart(pd.Series([np.nan]), LIGHT)
    fig = breadth_chart(5, 3, 2, LIGHT)
    assert [t.x[0] for t in fig.data] == [5, 2, 3]
    with pytest.raises(ValueError):
        breadth_chart(0, 0, 0)


# --------------------------------------------------------------------------- #
# The page (sample data)
# --------------------------------------------------------------------------- #
@pytest.fixture
def home(monkeypatch):
    monkeypatch.setenv(DATA_SOURCE_ENV_VAR, "sample")
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    yield at
    st.cache_data.clear()


def test_overview_page(home):
    at = home
    assert not at.exception and not at.error
    assert at.title[0].value == "Market overview"
    labels = [m.label for m in at.metric]
    assert labels[:5] == ["NIFTY 50", "BSE SENSEX", "NIFTY Bank", "NIFTY Midcap 50", "India VIX"]
    assert "Advance / decline ratio" in labels
    assert any("synthetic sample data" in c for c in at.caption.values)
    for window in ("1W", "1Y"):
        at.segmented_control(key="overview_window").set_value(window).run()
        assert not at.exception
