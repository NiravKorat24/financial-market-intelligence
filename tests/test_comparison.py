"""
Tests for Phase 4: comparing stocks, correlation, beta and trend summaries.

As in earlier phases, every fixture is a tiny hand-made series chosen so the
right answer can be worked out on paper (the arithmetic is in the comments).
They are test inputs only, never market data.

Run: pytest tests/test_comparison.py
"""

import math

import numpy as np
import pandas as pd
import pytest

from analysis.comparison import (
    align_prices,
    compare_performance,
    dates_dropped,
    format_comparison,
    normalize_prices,
    relative_performance,
)
from analysis.correlation import (
    beta,
    correlation_matrix,
    correlation_pairs,
    correlation_strength,
    returns_table,
    rolling_correlation,
)
from analysis.trend import assess_trend, label_for_score, trend_summary
from data.market_data import PriceHistory


def series(values, start="2024-01-01", freq="B", name=None) -> pd.Series:
    idx = pd.date_range(start, periods=len(values), freq=freq, name="Date")
    return pd.Series(values, index=idx, dtype=float, name=name)


def prices_from_returns(returns, start_price=100.0) -> list[float]:
    """Turn a list of returns into prices: 100, 100*(1+r1), ..."""
    out = [start_price]
    for r in returns:
        out.append(out[-1] * (1 + r))
    return out


def table(**columns) -> pd.DataFrame:
    n = len(next(iter(columns.values())))
    idx = pd.date_range("2024-01-01", periods=n, freq="B", name="Date")
    return pd.DataFrame(columns, index=idx, dtype=float)


# --------------------------------------------------------------------------- #
# Aligning and normalising
# --------------------------------------------------------------------------- #
def test_align_keeps_only_shared_dates_and_never_fills():
    a = series([10, 11, 12, 13, 14])                   # Mon 1 Jan .. Fri 5 Jan 2024
    b = series([20, 21, 22, 23, 24]).drop(a.index[2])  # B has no Wednesday
    aligned = align_prices({"A": a, "B": b}, min_common_bars=2)

    assert list(aligned.columns) == ["A", "B"]         # order as given
    assert len(aligned) == 4                            # Wednesday dropped, not filled
    assert a.index[2] not in aligned.index
    assert not aligned.isna().any().any()
    assert dates_dropped({"A": a, "B": b}, aligned) == {"A": 1, "B": 0}


def test_align_accepts_price_history_and_uses_adj_close():
    idx = series([1, 2, 3]).index
    df = pd.DataFrame({"Close": [10, 10, 10], "Adj Close": [9, 9.5, 10]}, index=idx)
    h = PriceHistory("X.NS", "1y", "1d", df, "fake", False, pd.Timestamp.now())
    aligned = align_prices({"X": h, "Y": series([1, 2, 3])}, min_common_bars=2)
    assert list(aligned["X"]) == [9, 9.5, 10]


def test_align_refusals():
    a = series([1, 2, 3])
    with pytest.raises(ValueError, match="at least two"):
        align_prices({"A": a})
    with pytest.raises(ValueError, match="Only 0 dates"):
        align_prices({"A": a, "B": series([1, 2, 3], start="2030-01-01")})
    with pytest.raises(TypeError):
        align_prices({"A": a, "B": [1, 2, 3]}, min_common_bars=1)


def test_normalize_prices_by_hand():
    prices = pd.DataFrame({"A": [50, 60, 45], "B": [200, 210, 180]}, dtype=float)
    out = normalize_prices(prices)
    # A: 60/50 = 1.2 -> 120, 45/50 = 0.9 -> 90.  B: 210/200 -> 105, 180/200 -> 90
    assert list(out["A"]) == pytest.approx([100, 120, 90])
    assert list(out["B"]) == pytest.approx([100, 105, 90])
    assert list(normalize_prices(prices, base=1)["A"]) == pytest.approx([1, 1.2, 0.9])


def test_normalize_refuses_gaps():
    with pytest.raises(ValueError, match="missing"):
        normalize_prices(pd.DataFrame({"A": [1, np.nan, 2]}))


def test_relative_performance_by_hand():
    prices = pd.DataFrame({"Stock": [100, 132], "Index": [50, 60]}, dtype=float)
    rel = relative_performance(prices, "Index")
    # stock grew 1.32x, index 1.20x: 1.32 / 1.20 - 1 = +10%
    assert list(rel.columns) == ["Stock"]
    assert rel["Stock"].iloc[0] == pytest.approx(0)
    assert rel["Stock"].iloc[1] == pytest.approx(0.10)
    with pytest.raises(KeyError):
        relative_performance(prices, "NIFTY")


# --------------------------------------------------------------------------- #
# Returns table and correlation
# --------------------------------------------------------------------------- #
def test_returns_table_drops_first_row():
    rets = returns_table(pd.DataFrame({"A": [100, 110, 99], "B": [10, 10, 12]}, dtype=float))
    # A: 110/100-1 = +10%, 99/110-1 = -10%.  B: 0%, +20%
    assert len(rets) == 2
    assert list(rets["A"]) == pytest.approx([0.10, -0.10])
    assert list(rets["B"]) == pytest.approx([0.0, 0.20])


def test_returns_table_refuses_gaps():
    with pytest.raises(ValueError, match="missing"):
        returns_table(pd.DataFrame({"A": [1, 2, np.nan, 4], "B": [1, 2, 3, 4]}))


def test_correlation_by_hand():
    # x = 1, 2, 3 and y = 1, 3, 2 (used directly as "returns")
    # deviations from the mean (2): x -1, 0, 1   y -1, 1, 0
    # sum of products = 1 + 0 + 0 = 1; sum of squares = 2 and 2
    # r = 1 / sqrt(2 * 2) = 0.5
    rets = pd.DataFrame({"x": [1, 2, 3], "y": [1, 3, 2]}, dtype=float)
    m = correlation_matrix(rets)
    assert m.at["x", "y"] == pytest.approx(0.5)
    assert m.at["y", "x"] == pytest.approx(0.5)     # symmetric
    assert list(np.diag(m)) == pytest.approx([1, 1])


def test_perfect_positive_and_negative_correlation():
    market = [0.01, -0.02, 0.03, 0.01, -0.01]
    rets = pd.DataFrame({
        "Market": market,
        "Double": [2 * r for r in market],    # always twice the move -> r = +1
        "Mirror": [-r for r in market],       # always the opposite move -> r = -1
    })
    m = correlation_matrix(rets)
    assert m.at["Market", "Double"] == pytest.approx(1)
    assert m.at["Market", "Mirror"] == pytest.approx(-1)


def test_price_correlation_is_misleading():
    # A gains 2% on odd days, B gains 2% on even days. Their *returns* are exact
    # opposites in pattern (r = -1), but both price lines climb, so their
    # *prices* look almost perfectly correlated (about +0.99). Always correlate returns.
    a_rets = [0.02, 0.0] * 10
    b_rets = [0.0, 0.02] * 10
    prices = pd.DataFrame({"A": prices_from_returns(a_rets),
                           "B": prices_from_returns(b_rets)})
    price_r = prices.corr().at["A", "B"]
    return_r = correlation_matrix(returns_table(prices)).at["A", "B"]
    assert price_r > 0.98
    assert return_r == pytest.approx(-1)


def test_spearman_and_bad_method():
    rets = pd.DataFrame({"x": [1, 2, 3, 4], "y": [1, 2, 3, 100]}, dtype=float)
    # Ranks are identical (y always goes up when x does), so Spearman is exactly 1
    # even though the jump to 100 makes the straight-line (Pearson) fit imperfect.
    assert correlation_matrix(rets, "spearman").at["x", "y"] == pytest.approx(1)
    assert correlation_matrix(rets).at["x", "y"] < 1
    with pytest.raises(ValueError):
        correlation_matrix(rets, "kendall")


def test_correlation_refuses_flat_returns():
    with pytest.raises(ValueError, match="never change"):
        correlation_matrix(pd.DataFrame({"x": [1.0, 2.0, 3.0], "flat": [0.0, 0.0, 0.0]}))


@pytest.mark.parametrize("r, words", [
    (0.82, "strong positive"),
    (0.70, "strong positive"),         # boundary counts as the higher band
    (-0.5, "moderate negative"),
    (0.25, "weak positive"),
    (-0.1, "very weak / none"),
    (float("nan"), "undefined"),
])
def test_correlation_strength(r, words):
    assert correlation_strength(r) == words


def test_correlation_pairs():
    rets = pd.DataFrame({
        "A": [0.01, -0.02, 0.03, 0.01],
        "B": [0.02, -0.04, 0.06, 0.02],    # = 2 x A
        "C": [-0.01, 0.02, -0.03, -0.01],  # = -A
        "D": [0.01, 0.01, -0.01, -0.01],
    })
    pairs = correlation_pairs(correlation_matrix(rets))
    assert len(pairs) == 6                        # 4 stocks -> 4*3/2 pairs
    assert list(pairs.columns) == ["Stock A", "Stock B", "Correlation", "Strength"]
    assert pairs["Correlation"].is_monotonic_decreasing
    top, bottom = pairs.iloc[0], pairs.iloc[-1]
    assert (top["Stock A"], top["Stock B"]) == ("A", "B")
    assert top["Correlation"] == pytest.approx(1)
    assert bottom["Correlation"] == pytest.approx(-1)


def test_rolling_correlation_warmup_and_values():
    a = series([0.01, -0.02, 0.03, 0.01, -0.01])
    b = 2 * a
    roll = rolling_correlation(a, b, window=3)
    assert roll.iloc[:2].isna().all()
    assert list(roll.iloc[2:]) == pytest.approx([1, 1, 1])
    with pytest.raises(ValueError):
        rolling_correlation(a, b, window=2)


# --------------------------------------------------------------------------- #
# Beta
# --------------------------------------------------------------------------- #
def test_beta_by_hand():
    market = series([0.01, -0.02, 0.03, 0.01])
    assert beta(2 * market, market) == pytest.approx(2)     # moves twice as much
    assert beta(-market, market) == pytest.approx(-1)       # moves against it
    assert beta(market, market) == pytest.approx(1)


def test_beta_small_example():
    # market m = 0.01, 0.03, 0.02  -> mean 0.02, deviations -0.01, +0.01, 0
    # stock  s = 0.00, 0.02, 0.04  -> mean 0.02, deviations -0.02, 0, +0.02
    # cov = (0.0002 + 0 + 0) / 2 = 0.0001;  var(m) = (0.0001 + 0.0001 + 0) / 2 = 0.0001
    # beta = 0.0001 / 0.0001 = 1.0  (even though the two series look quite different)
    assert beta(series([0.0, 0.02, 0.04]), series([0.01, 0.03, 0.02])) == pytest.approx(1.0)


def test_beta_flat_market_is_nan():
    assert math.isnan(beta(series([0.01, 0.02, 0.03]), series([0.0, 0.0, 0.0])))


# --------------------------------------------------------------------------- #
# compare_performance
# --------------------------------------------------------------------------- #
def make_prices():
    market = [0.01, -0.02, 0.03, 0.01, -0.01] * 6          # 30 returns
    return pd.DataFrame({
        "Index": prices_from_returns(market),
        "Lever": prices_from_returns([2 * r for r in market]),
    }, index=pd.date_range("2024-01-01", periods=31, freq="B", name="Date"))


def test_compare_performance_matches_phase2_functions():
    from analysis.returns import simple_returns, total_return
    from analysis.risk import annualized_volatility, max_drawdown

    prices = make_prices()
    out = compare_performance(prices, "1d", benchmark="Index")
    assert list(out.index) == ["Index", "Lever"]
    for name in prices.columns:
        assert out.at[name, "Total return"] == pytest.approx(total_return(prices[name]))
        assert out.at[name, "Volatility"] == pytest.approx(
            annualized_volatility(simple_returns(prices[name]), 252))
        assert out.at[name, "Max drawdown"] == pytest.approx(max_drawdown(prices[name]).depth)
    # Lever's returns are exactly 2x the index's: twice the volatility, beta 2
    assert out.at["Lever", "Volatility"] == pytest.approx(2 * out.at["Index", "Volatility"])
    assert out.at["Lever", "Beta"] == pytest.approx(2)
    assert out.at["Index", "Beta"] == pytest.approx(1)
    assert out.at["Index", "vs benchmark"] == pytest.approx(0)
    assert out.at["Lever", "vs benchmark"] == pytest.approx(
        out.at["Lever", "Total return"] - out.at["Index", "Total return"])


def test_compare_performance_without_benchmark_and_formatting():
    out = compare_performance(make_prices(), "1d")
    assert "Beta" not in out.columns
    text = format_comparison(compare_performance(make_prices(), "1d", "Index"))
    assert text.at["Index", "vs benchmark"] == "+0.00 pts"
    assert text.at["Lever", "Beta"] == "2.00"
    assert text.at["Index", "Total return"].endswith("%")
    with pytest.raises(KeyError):
        compare_performance(make_prices(), "1d", benchmark="NIFTY")


# --------------------------------------------------------------------------- #
# Trend summary
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("score, label", [
    (1.0, "Strong uptrend"), (0.6, "Strong uptrend"), (0.59, "Uptrend"),
    (0.2, "Uptrend"), (0.0, "Sideways / mixed"), (-0.2, "Sideways / mixed"),
    (-0.21, "Downtrend"), (-0.6, "Downtrend"), (-0.61, "Strong downtrend"),
    (-1.0, "Strong downtrend"),
])
def test_label_for_score(score, label):
    assert label_for_score(score) == label


def test_label_for_score_out_of_range():
    with pytest.raises(ValueError):
        label_for_score(1.5)


def trend_table(close, sma50, sma200, macd, signal, rsi, sma50_then, n=25):
    """n bars of constant indicator values, with SMA 50 equal to `sma50_then` 20 bars ago."""
    t = table(**{
        "Close": [close] * n, "SMA 50": [sma50_then] * (n - 20) + [sma50] * 20,
        "SMA 200": [sma200] * n, "MACD": [macd] * n, "MACD Signal": [signal] * n,
        "RSI 14": [rsi] * n,
    })
    return t


def test_assess_trend_all_bullish():
    # close 110 > SMA 50 100 > SMA 200 90; SMA 50 up from 95 (+5.3%); MACD 2 > 1; RSI 60
    s = assess_trend(trend_table(110, 100, 90, 2, 1, 60, sma50_then=95), "TEST")
    votes = {sig.name: sig.vote for sig in s.signals}
    assert votes == {"Long-term trend": 1, "Medium-term trend": 1, "MA alignment": 1,
                     "SMA 50 direction": 1, "Momentum (MACD)": 1, "RSI 14": 1}
    assert s.score == pytest.approx(1)
    assert s.label == "Strong uptrend"
    reasons = {sig.name: sig.reason for sig in s.signals}
    assert reasons["Long-term trend"] == "close 22.2% above SMA 200"     # 110/90 - 1
    assert reasons["MA alignment"] == "SMA 50 11.1% above SMA 200"       # 100/90 - 1
    assert reasons["SMA 50 direction"] == "rising: +5.3% over 20 bars"   # 100/95 - 1


def test_assess_trend_mixed():
    # long-term +1 (95 > 90), medium-term -1 (95 < 100), alignment +1 (100 > 90),
    # slope 0 (100/99.5 - 1 = +0.5%, inside the 1% flat band), MACD -1 (1 < 2),
    # RSI 0 (75 is overbought, counted neutral)   ->  0 / 6 = 0
    s = assess_trend(trend_table(95, 100, 90, 1, 2, 75, sma50_then=99.5), "TEST")
    assert [sig.vote for sig in s.signals] == [1, -1, 1, 0, -1, 0]
    assert s.score == pytest.approx(0)
    assert s.label == "Sideways / mixed"
    assert any("overbought" in n for n in s.notes)


def test_assess_trend_all_bearish():
    # everything mirrored: score -1, but RSI 25 is oversold so it votes 0 -> -5/6
    s = assess_trend(trend_table(80, 90, 100, -2, -1, 25, sma50_then=95), "TEST")
    assert s.score == pytest.approx(-5 / 6)
    assert s.label == "Strong downtrend"
    assert any("oversold" in n for n in s.notes)


def test_assess_trend_skips_warmup_signals():
    # No SMA 200 yet: long-term and alignment are left out, not counted as 0.
    # Remaining: medium +1, slope +1, MACD -1, RSI +1 -> 2 / 4 = +0.5
    s = assess_trend(trend_table(110, 100, np.nan, 1, 2, 60, sma50_then=95), "TEST")
    assert len(s.used) == 4
    assert s.score == pytest.approx(0.5)
    assert s.label == "Uptrend"
    assert any("Left out" in n and "Long-term trend" in n for n in s.notes)


def test_assess_trend_not_enough_data():
    s = assess_trend(trend_table(110, np.nan, np.nan, np.nan, np.nan, 60,
                                 sma50_then=np.nan), "TEST")
    assert s.score is None
    assert s.label == "Not enough data"
    assert "not enough history" in s.narrative()


def test_assess_trend_notes_recent_golden_cross():
    t = trend_table(110, 100, 90, 2, 1, 60, sma50_then=95)
    t.iloc[:-5, t.columns.get_loc("SMA 50")] = 80    # below SMA 200 until 5 bars ago
    s = assess_trend(t, "TEST")
    assert any(n.startswith("Golden cross on") for n in s.notes)


def test_assess_trend_missing_columns():
    with pytest.raises(KeyError, match="add_indicators"):
        assess_trend(table(Close=[1.0, 2.0]))


def test_summary_frame_and_narrative():
    s = assess_trend(trend_table(110, 100, 90, 2, 1, 60, sma50_then=95), "TEST")
    frame = s.to_frame()
    assert frame.loc["Overall", "Vote"] == "+1.00"
    assert "6 of 6" in frame.loc["Overall", "Reason"]
    text = s.narrative()
    assert text.startswith("TEST on 2024-02-02")
    assert "not a forecast" in text


def make_history(closes) -> PriceHistory:
    idx = pd.date_range("2023-01-02", periods=len(closes), freq="B", name="Date")
    c = pd.Series(closes, index=idx, dtype=float)
    df = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99,
                       "Close": c, "Adj Close": c, "Volume": 1_000_000})
    return PriceHistory("TEST.NS", "2y", "1d", df, "fake", False, pd.Timestamp.now())


def test_trend_summary_end_to_end():
    # 260 bars growing 0.5% a day: every trend signal is bullish, but RSI is
    # 100 (no down days at all), which counts as overbought -> 5 / 6.
    up = trend_summary(make_history(100 * 1.005 ** np.arange(260)))
    assert up.score == pytest.approx(5 / 6)
    assert up.label == "Strong uptrend"

    # The mirror image is NOT simply -5/6. MACD is measured in rupees, and as
    # the price shrinks, so does the gap between the EMAs: MACD drifts back
    # towards 0 and sits just above its lagging signal line (+1). With RSI 0
    # (oversold -> 0) that gives (-1 -1 -1 -1 +1 +0) / 6 = -0.5.
    down = trend_summary(make_history(100 * 0.995 ** np.arange(260)))
    assert [s.vote for s in down.signals] == [-1, -1, -1, -1, 1, 0]
    assert down.score == pytest.approx(-0.5)
    assert down.label == "Downtrend"


# --------------------------------------------------------------------------- #
# Live check (needs internet; skip with -m "not network")
# --------------------------------------------------------------------------- #
@pytest.mark.network
def test_live_compare_with_nifty():
    from data.market_data import MarketDataService

    found, errors = MarketDataService().get_multiple(["RELIANCE", "TCS", "^NSEI"], "1y", "1d")
    assert not errors
    prices = align_prices(found)
    m = correlation_matrix(returns_table(prices))
    assert list(np.diag(m)) == pytest.approx([1, 1, 1])
    out = compare_performance(prices, "1d", benchmark="^NSEI")
    assert out.at["^NSEI", "Beta"] == pytest.approx(1)
    assert trend_summary(found["RELIANCE.NS"]).label != "Not enough data"
