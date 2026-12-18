"""
Tests for the Phase 2 analytics (returns, volatility, drawdown, Sharpe).

Every fixture below is a tiny hand-made price series chosen so the right
answer can be worked out on paper. They are test inputs only, never market data.

Run: pytest tests/test_analysis.py
"""

import math

import numpy as np
import pandas as pd
import pytest

from analysis.performance import summarize
from analysis.returns import (
    annualized_return,
    cumulative_returns,
    log_returns,
    periods_per_year,
    simple_returns,
    total_return,
)
from analysis.risk import (
    annualized_volatility,
    drawdown_series,
    max_drawdown,
    rolling_volatility,
    sharpe_ratio,
)
from data.market_data import PriceHistory


def series(values, start="2024-01-01", freq="D") -> pd.Series:
    idx = pd.date_range(start, periods=len(values), freq=freq, name="Date")
    return pd.Series(values, index=idx, dtype=float, name="Adj Close")


# --------------------------------------------------------------------------- #
# Returns
# --------------------------------------------------------------------------- #
def test_simple_returns_drops_first_bar():
    r = simple_returns(series([100, 110, 99]))
    assert len(r) == 2                       # no fake 0% first day
    assert r.iloc[0] == pytest.approx(0.10)
    assert r.iloc[1] == pytest.approx(-0.10)


def test_log_returns_match_definition():
    r = log_returns(series([100, 110]))
    assert r.iloc[0] == pytest.approx(math.log(1.1))


def test_returns_compound_not_add():
    # +10% then -10% leaves you 1% down, not flat.
    cum = cumulative_returns(simple_returns(series([100, 110, 99])))
    assert cum.iloc[-1] == pytest.approx(-0.01)


def test_cumulative_matches_total_return():
    p = series([100, 103, 101, 108, 112])
    assert cumulative_returns(simple_returns(p)).iloc[-1] == pytest.approx(total_return(p))


def test_annualized_return_doubling_in_two_years():
    p = pd.Series([100.0, 200.0],
                  index=pd.to_datetime(["2020-01-01", "2021-12-31"]))
    days = (p.index[-1] - p.index[0]).days
    expected = 2 ** (365.25 / days) - 1      # about 41.4% a year
    assert annualized_return(p) == pytest.approx(expected)
    assert annualized_return(p) == pytest.approx(0.414, abs=0.002)


def test_returns_ignore_missing_values():
    p = series([100, np.nan, 110])
    assert total_return(p) == pytest.approx(0.10)


@pytest.mark.parametrize("bad", [[100], [100, 0, 101], [100, -5]])
def test_returns_reject_bad_prices(bad):
    with pytest.raises(ValueError):
        simple_returns(series(bad))


def test_periods_per_year():
    assert periods_per_year("1d") == 252
    assert periods_per_year("1wk") == 52
    with pytest.raises(ValueError):
        periods_per_year("1h")


# --------------------------------------------------------------------------- #
# Volatility
# --------------------------------------------------------------------------- #
def test_volatility_of_alternating_returns():
    # Returns +1%, -1%, +1%, -1%: sample std = 0.01 * sqrt(4/3).
    r = pd.Series([0.01, -0.01, 0.01, -0.01])
    expected = 0.01 * math.sqrt(4 / 3) * math.sqrt(252)
    assert annualized_volatility(r, 252) == pytest.approx(expected)


def test_constant_returns_have_zero_volatility():
    assert annualized_volatility(pd.Series([0.002] * 10), 252) == pytest.approx(0.0)


def test_rolling_volatility_leaves_warmup_empty():
    r = simple_returns(series(np.linspace(100, 130, 40)))
    vol = rolling_volatility(r, 252, window=21)
    assert vol.iloc[:20].isna().all()
    assert vol.iloc[20:].notna().all()


# --------------------------------------------------------------------------- #
# Drawdown
# --------------------------------------------------------------------------- #
def test_drawdown_series_values():
    dd = drawdown_series(series([100, 120, 90, 120, 130]))
    assert list(dd["Peak"]) == [100, 120, 120, 120, 130]
    assert dd["Drawdown"].iloc[2] == pytest.approx(-0.25)
    assert dd["Drawdown"].iloc[-1] == 0


def test_max_drawdown_with_recovery():
    p = series([100, 120, 90, 110, 125, 115])
    mdd = max_drawdown(p)
    assert mdd.depth == pytest.approx(-0.25)
    assert mdd.peak_date == p.index[1]
    assert mdd.trough_date == p.index[2]
    assert mdd.recovery_date == p.index[4]   # first close >= 120
    assert mdd.decline_days == 1
    assert mdd.recovered


def test_max_drawdown_not_recovered():
    mdd = max_drawdown(series([100, 150, 120, 75, 90]))
    assert mdd.depth == pytest.approx(-0.5)
    assert mdd.recovery_date is None
    assert not mdd.recovered


def test_max_drawdown_only_rising():
    p = series([100, 101, 105])
    mdd = max_drawdown(p)
    assert mdd.depth == 0
    assert mdd.peak_date == mdd.trough_date == p.index[0]


def test_max_drawdown_picks_deepest_not_first():
    # First dip is -10%, second is -30%.
    p = series([100, 90, 100, 110, 77, 80])
    mdd = max_drawdown(p)
    assert mdd.depth == pytest.approx(-0.30)
    assert mdd.peak_date == p.index[3]


# --------------------------------------------------------------------------- #
# Sharpe
# --------------------------------------------------------------------------- #
def test_sharpe_matches_formula():
    r = pd.Series([0.01, -0.005, 0.007, 0.002, -0.001])
    rf = 0.0504                              # 0.0002 per day
    excess = r - rf / 252
    expected = excess.mean() / excess.std(ddof=1) * math.sqrt(252)
    assert sharpe_ratio(r, 252, rf) == pytest.approx(expected)


def test_sharpe_zero_risk_is_nan():
    assert math.isnan(sharpe_ratio(pd.Series([0.001] * 5), 252, 0.05))


def test_sharpe_negative_when_below_risk_free():
    r = pd.Series([0.0001, -0.0001] * 50)    # about 0% while T-bills pay 5%
    assert sharpe_ratio(r, 252, 0.05) < 0


# --------------------------------------------------------------------------- #
# Summary
# --------------------------------------------------------------------------- #
def make_history(values, interval="1d", freq="B") -> PriceHistory:
    p = series(values, freq=freq)
    df = pd.DataFrame({"Close": p, "Adj Close": p})
    return PriceHistory("TEST.NS", "1y", interval, df, "fake", False, pd.Timestamp.now())


def test_summarize_basic_fields():
    s = summarize(make_history([100, 110, 99, 120]), risk_free_rate=0.0)
    assert s.total_return == pytest.approx(0.20)
    assert s.best_period[1] == pytest.approx(120 / 99 - 1)
    assert s.worst_period[1] == pytest.approx(-0.10)
    assert s.positive_periods_pct == pytest.approx(2 / 3)
    assert s.max_drawdown.depth == pytest.approx(-0.10)
    assert s.short_history                   # 4 business days < 180 days
    assert "Max drawdown" in s.to_frame().index


def test_summarize_uses_adj_close_not_close():
    h = make_history([100, 100, 100])
    h.data["Close"] = [100, 50, 100]         # a fake "crash" only in raw Close
    s = summarize(h)
    assert s.max_drawdown.depth == 0


def test_summarize_weekly_uses_52():
    vals = list(np.linspace(100, 150, 60))
    s = summarize(make_history(vals, interval="1wk", freq="W-FRI"), risk_free_rate=0.0)
    r = simple_returns(series(vals, freq="W-FRI"))
    assert s.annualized_volatility == pytest.approx(r.std(ddof=1) * math.sqrt(52))
    assert not s.short_history
