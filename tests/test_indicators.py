"""
Tests for the Phase 3 technical indicators.

As in Phase 2, every fixture is a tiny hand-made series chosen so the right
answer can be worked out on paper (the arithmetic is in the comments). They
are test inputs only, never market data.

Run: pytest tests/test_indicators.py
"""

import math

import numpy as np
import pandas as pd
import pytest

from analysis.indicators import (
    atr,
    bollinger_bands,
    crossovers,
    ema,
    macd,
    rsi,
    sma,
    true_range,
)
from analysis.technical import (
    add_indicators,
    bollinger_position,
    rsi_zone,
    technical_snapshot,
)
from data.market_data import PriceHistory


def series(values, start="2024-01-01", freq="B") -> pd.Series:
    idx = pd.date_range(start, periods=len(values), freq=freq, name="Date")
    return pd.Series(values, index=idx, dtype=float, name="Close")


def ohlc(highs, lows, closes) -> pd.DataFrame:
    idx = series(closes).index
    return pd.DataFrame({"High": highs, "Low": lows, "Close": closes}, index=idx, dtype=float)


# --------------------------------------------------------------------------- #
# Moving averages
# --------------------------------------------------------------------------- #
def test_sma_values_and_warmup():
    s = sma(series([1, 2, 3, 4, 5]), 3)
    assert s.iloc[:2].isna().all()           # not enough history yet
    assert list(s.iloc[2:]) == [2, 3, 4]      # (1+2+3)/3, (2+3+4)/3, (3+4+5)/3
    assert s.name == "SMA 3"


def test_ema_by_hand():
    # window 3 -> alpha = 2/(3+1) = 0.5
    # seed on bar 3 = SMA(2, 4, 6) = 4
    # bar 4: 0.5*8  + 0.5*4 = 6
    # bar 5: 0.5*20 + 0.5*6 = 13
    e = ema(series([2, 4, 6, 8, 20]), 3)
    assert e.iloc[:2].isna().all()
    assert list(e.iloc[2:]) == pytest.approx([4, 6, 13])


def test_ema_reacts_faster_than_sma():
    # Same jump to 20: SMA 3 is (6+8+20)/3 = 11.3, EMA 3 is 13 (closer to 20).
    p = series([2, 4, 6, 8, 20])
    assert ema(p, 3).iloc[-1] > sma(p, 3).iloc[-1]


def test_moving_averages_of_constant_price_are_constant():
    p = series([250.0] * 30)
    assert (sma(p, 10).dropna() == 250).all()
    assert ema(p, 10).dropna().to_numpy() == pytest.approx(250)


def test_window_longer_than_data_gives_all_nan():
    p = series([1, 2, 3])
    assert sma(p, 5).isna().all()
    assert ema(p, 5).isna().all()


def test_output_keeps_input_index():
    p = series(np.linspace(100, 120, 40))
    for out in (sma(p, 5), ema(p, 5), rsi(p), macd(p), bollinger_bands(p)):
        assert out.index.equals(p.index)


@pytest.mark.parametrize("bad", [0, -3, 2.5])
def test_bad_window_rejected(bad):
    with pytest.raises(ValueError):
        sma(series([1, 2, 3]), bad)


def test_missing_prices_rejected_not_filled():
    with pytest.raises(ValueError):
        ema(series([100, np.nan, 102, 103]), 2)


def test_non_series_rejected():
    with pytest.raises(TypeError):
        sma([1, 2, 3], 2)


# --------------------------------------------------------------------------- #
# RSI
# --------------------------------------------------------------------------- #
def test_rsi_by_hand():
    # period 3. Prices 10, 11, 12, 11, 12, 13 -> changes +1, +1, -1, +1, +1
    # bar 4 (first value): avg gain = (1+1+0)/3 = 2/3, avg loss = (0+0+1)/3 = 1/3
    #   RS = 2, RSI = 100 - 100/3 = 66.67
    # bar 5: avg gain = (2/3*2 + 1)/3 = 7/9, avg loss = (1/3*2 + 0)/3 = 2/9
    #   RS = 3.5, RSI = 100 - 100/4.5 = 77.78
    r = rsi(series([10, 11, 12, 11, 12, 13]), period=3)
    assert r.iloc[:3].isna().all()           # needs period + 1 prices
    assert r.iloc[3] == pytest.approx(200 / 3)
    assert r.iloc[4] == pytest.approx(100 - 100 / 4.5)


def test_rsi_extremes():
    assert rsi(series(range(100, 130))).dropna().eq(100).all()       # only gains
    assert rsi(series(range(130, 100, -1))).dropna().eq(0).all()     # only losses


def test_rsi_flat_price_is_undefined_not_fifty():
    assert rsi(series([100.0] * 20)).isna().all()


def test_rsi_stays_between_0_and_100():
    rng = np.random.default_rng(7)
    p = series(100 * np.cumprod(1 + rng.normal(0, 0.02, 300)))
    r = rsi(p).dropna()
    assert len(r) == 300 - 14
    assert r.between(0, 100).all()


# --------------------------------------------------------------------------- #
# MACD
# --------------------------------------------------------------------------- #
def test_macd_on_straight_line_is_exact():
    # On a straight line rising 1 per bar, an SMA-seeded EMA of window n lags
    # the price by exactly (n-1)/2. So
    #   MACD = EMA12 - EMA26 = (26-1)/2 - (12-1)/2 = 7, and the signal line is 7 too.
    m = macd(series(np.arange(100.0, 160.0)))
    assert m["MACD"].dropna().to_numpy() == pytest.approx(7)
    assert m["MACD Signal"].dropna().to_numpy() == pytest.approx(7)
    assert m["MACD Histogram"].dropna().to_numpy() == pytest.approx(0, abs=1e-9)


def test_macd_warmup_lengths():
    m = macd(series(np.arange(100.0, 160.0)))
    assert m["MACD"].first_valid_index() == m.index[25]          # slow - 1
    assert m["MACD Signal"].first_valid_index() == m.index[33]   # slow + signal - 2


def test_macd_histogram_is_line_minus_signal():
    rng = np.random.default_rng(1)
    m = macd(series(100 + rng.normal(0, 1, 80).cumsum())).dropna()
    assert (m["MACD"] - m["MACD Signal"]).to_numpy() == pytest.approx(
        m["MACD Histogram"].to_numpy())


def test_macd_fast_must_be_shorter():
    with pytest.raises(ValueError):
        macd(series(range(1, 50)), fast=26, slow=12)


# --------------------------------------------------------------------------- #
# Bollinger Bands
# --------------------------------------------------------------------------- #
def test_bollinger_by_hand():
    # window 3 on 1, 2, 3: mean 2, population std = sqrt(((1)^2+0+(1)^2)/3) = sqrt(2/3)
    bb = bollinger_bands(series([1, 2, 3]), window=3, num_std=2)
    sigma = math.sqrt(2 / 3)
    last = bb.iloc[-1]
    assert last["BB Middle"] == pytest.approx(2)
    assert last["BB Upper"] == pytest.approx(2 + 2 * sigma)
    assert last["BB Lower"] == pytest.approx(2 - 2 * sigma)
    # close 3 sits 1 above the middle, bands are 4*sigma wide -> %B = 0.5 + 1/(4*sigma)
    assert last["BB %B"] == pytest.approx(0.5 + 1 / (4 * sigma))
    assert last["BB Width"] == pytest.approx(4 * sigma / 2)


def test_bollinger_flat_price_collapses_bands():
    bb = bollinger_bands(series([50.0] * 25)).dropna(subset=["BB Middle"])
    assert (bb["BB Upper"] == bb["BB Lower"]).all()
    assert bb["BB Width"].eq(0).all()
    assert bb["BB %B"].isna().all()          # 0/0: undefined, not invented


# --------------------------------------------------------------------------- #
# True range and ATR
# --------------------------------------------------------------------------- #
def test_true_range_includes_gaps():
    # bar 1: H10 L8                    -> TR = 10-8 = 2 (no previous close)
    # bar 2: H12 L9, prev close 9      -> max(3, |12-9|, |9-9|) = 3
    # bar 3: H15 L14, prev close 11    -> max(1, |15-11|, |14-11|) = 4 (gap up)
    tr = true_range(ohlc([10, 12, 15], [8, 9, 14], [9, 11, 14.5]))
    assert list(tr) == [2, 3, 4]


def test_atr_by_hand():
    # period 2: seed = (2+3)/2 = 2.5, then (2.5*1 + 4)/2 = 3.25
    a = atr(ohlc([10, 12, 15], [8, 9, 14], [9, 11, 14.5]), period=2)
    assert math.isnan(a.iloc[0])
    assert a.iloc[1] == pytest.approx(2.5)
    assert a.iloc[2] == pytest.approx(3.25)


def test_atr_needs_high_low_close():
    with pytest.raises(ValueError):
        atr(pd.DataFrame({"Close": [1.0, 2.0]}))


# --------------------------------------------------------------------------- #
# Crossovers
# --------------------------------------------------------------------------- #
def test_crossovers_up_and_down():
    fast = series([1, 2, 3, 2, 1])
    slow = series([2, 2, 2, 2, 2])
    c = crossovers(fast, slow)
    assert list(c.index) == [fast.index[2], fast.index[3]]
    assert list(c) == [1, -1]                # touching (2 == 2) is not "above"


def test_crossovers_ignore_warmup():
    fast = series([np.nan, np.nan, 5, 6])    # fast line appears already above
    slow = series([1, 1, 1, 1])
    assert crossovers(fast, slow).empty


def test_crossovers_need_same_index():
    with pytest.raises(ValueError):
        crossovers(series([1, 2]), series([1, 2], start="2025-01-01"))


# --------------------------------------------------------------------------- #
# add_indicators and the snapshot
# --------------------------------------------------------------------------- #
def make_history(closes, interval="1d") -> PriceHistory:
    c = series(closes)
    df = pd.DataFrame({
        "Open": c, "High": c * 1.01, "Low": c * 0.99,
        "Close": c, "Adj Close": c, "Volume": 1_000_000,
    })
    return PriceHistory("TEST.NS", "1y", interval, df, "fake", False, pd.Timestamp.now())


def test_add_indicators_adds_columns_without_touching_input():
    h = make_history(np.linspace(100, 150, 60))
    before = h.data.copy()
    table = add_indicators(h.data)
    pd.testing.assert_frame_equal(h.data, before)
    for col in ["SMA 20", "SMA 200", "EMA 20", "RSI 14", "MACD", "BB %B", "ATR 14", "ATR %"]:
        assert col in table.columns
    assert len(table) == 60
    assert table["SMA 200"].isna().all()     # 60 bars < 200


def test_snapshot_uses_close_not_adj_close():
    h = make_history([100.0] * 30)
    h.data["Adj Close"] = np.linspace(50, 80, 30)   # garbage only in Adj Close
    snap = technical_snapshot(h)
    assert snap.close == 100
    assert snap.sma[20] == pytest.approx(100)


def test_snapshot_flags_short_history():
    snap = technical_snapshot(make_history(np.linspace(100, 120, 60)))
    assert snap.sma[200] is None
    assert snap.last_ma_cross is None
    assert any("Only 60 bars" in w for w in snap.warnings)
    assert "n/a" in snap.to_frame().loc["SMA 200", "Reading"]


def test_snapshot_finds_golden_cross():
    # 250 bars falling, then 150 bars rising: SMA 50 ends up crossing above SMA 200.
    closes = list(np.linspace(300, 200, 250)) + list(np.linspace(201, 400, 150))
    snap = technical_snapshot(make_history(closes))
    assert snap.last_ma_cross is not None
    assert snap.last_ma_cross[1] == 1
    # 150 straight up bars. RSI gets very close to 100 but not exactly: Wilder
    # smoothing shrinks the old losses by 13/14 each bar, it never forgets them.
    assert 99.9 < snap.rsi < 100
    assert "golden cross" in snap.to_frame().loc["SMA 50/200 cross", "Reading"]
    assert snap.warnings == []


@pytest.mark.parametrize("value, expected", [
    (75, "overbought"), (70, "overbought"), (50, "neutral"), (30, "oversold"), (12, "oversold"),
])
def test_rsi_zone_labels(value, expected):
    assert expected in rsi_zone(value)


@pytest.mark.parametrize("value, expected", [
    (1.2, "above upper"), (0.9, "near upper"), (0.5, "inside"), (0.1, "near lower"),
    (-0.1, "below lower"),
])
def test_bollinger_position_labels(value, expected):
    assert expected in bollinger_position(value)


# --------------------------------------------------------------------------- #
# Live check (needs internet)
# --------------------------------------------------------------------------- #
@pytest.mark.network
def test_live_snapshot_reliance():
    from data.market_data import get_price_history

    snap = technical_snapshot(get_price_history("RELIANCE", "2y", "1d"))
    assert snap.sma[200] is not None
    assert 0 <= snap.rsi <= 100
    assert snap.atr > 0
