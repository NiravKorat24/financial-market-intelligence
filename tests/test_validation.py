"""
Tests for Stage 6, strategy validation: Sortino and Calmar, monthly returns,
in-sample vs out-of-sample, the parameter grid, walk-forward, the charts and
the Strategy lab's "Is this result real?" section.

Small cases are checked by hand in the comments. All tests run offline.

    pytest tests/test_validation.py -v
"""

import math

import numpy as np
import pandas as pd
import pytest

from analysis.backtest import CostModel, backtest_metrics, comparison_table
from analysis.risk import calmar_ratio, downside_deviation, sortino_ratio
from analysis.strategies import BUY_AND_HOLD, STRATEGIES, Param, build_signals
from analysis.validation import (
    MONTHS,
    RunSettings,
    Sensitivity,
    monthly_returns,
    param_values,
    parameter_changes,
    run_window,
    sensitivity_grid,
    split_sample,
    walk_forward,
    walk_forward_windows,
)
from tests.test_backtest import fake_data, random_walk, run_lab  # noqa: F401
from visualization.charts import monthly_returns_heatmap, sensitivity_heatmap

FREE = RunSettings(100_000, CostModel.free(), 0.0, "1d")
SMA = STRATEGIES["sma_cross"]


# --------------------------------------------------------------------------- #
# Sortino and Calmar
# --------------------------------------------------------------------------- #
def test_downside_deviation_by_hand():
    # Shortfalls below 0: [0, -0.02, 0, -0.01]. Mean of squares over ALL four
    # periods = (0.0004 + 0.0001) / 4 = 0.000125; sqrt = 0.0111803.
    r = pd.Series([0.01, -0.02, 0.03, -0.01])
    assert downside_deviation(r, 1) == pytest.approx(math.sqrt(0.000125))
    # Annualising multiplies by sqrt(periods per year).
    assert downside_deviation(r, 252) == pytest.approx(math.sqrt(0.000125) * math.sqrt(252))


def test_sortino_by_hand():
    # Mean return 0.0025, downside deviation 0.0111803 (above): 0.0025 / 0.0111803.
    r = pd.Series([0.01, -0.02, 0.03, -0.01])
    assert sortino_ratio(r, 1, 0.0) == pytest.approx(0.0025 / math.sqrt(0.000125))


def test_sortino_uses_risk_free_rate_as_target():
    # rf 25.2% a year = 0.1% a day. Returns of exactly 0.1% every day are never
    # below the target: nothing to divide by -> NaN, not infinity.
    assert math.isnan(sortino_ratio(pd.Series([0.001] * 10), 252, 0.252))
    # Sitting in cash (0% a day) falls short of the T-bill every day: negative.
    assert sortino_ratio(pd.Series([0.0] * 10), 252, 0.06) < 0


def test_sortino_needs_two_returns():
    with pytest.raises(ValueError):
        sortino_ratio(pd.Series([0.01]), 252, 0.06)
    with pytest.raises(ValueError):
        downside_deviation(pd.Series([0.01]), 252)


def test_sortino_ignores_upside_volatility():
    # Same losses, bigger gains: downside deviation is unchanged, so Sortino
    # only sees the higher mean. Downside dev of both = sqrt(0.0001 / 2).
    calm = pd.Series([0.01, -0.01] * 20)
    jumpy_up = pd.Series([0.05, -0.01] * 20)
    assert downside_deviation(jumpy_up, 1) == pytest.approx(downside_deviation(calm, 1))
    assert sortino_ratio(jumpy_up, 1, 0) == pytest.approx(0.02 / math.sqrt(0.00005))


def test_calmar_by_hand():
    assert calmar_ratio(0.20, -0.10) == pytest.approx(2.0)
    assert calmar_ratio(-0.05, -0.25) == pytest.approx(-0.2)
    assert math.isnan(calmar_ratio(0.10, 0.0))           # never fell
    assert math.isnan(calmar_ratio(float("nan"), -0.1))


def test_backtest_metrics_include_sortino_and_calmar():
    ohlc = random_walk(300)
    result = run_window(ohlc, build_signals(BUY_AND_HOLD, ohlc)["Position"],
                        ohlc.index[0], ohlc.index[-1], FREE)
    m = backtest_metrics(result)
    assert m["calmar"] == pytest.approx(m["cagr"] / abs(m["max_drawdown"]))
    returns = result.equity["Equity"].pct_change().dropna()
    from utils.config import RISK_FREE_RATE
    assert m["sortino"] == pytest.approx(sortino_ratio(returns, 252, RISK_FREE_RATE))
    table = comparison_table({"A": m})
    assert {"Sortino ratio", "Calmar ratio"} <= set(table.index)


def test_comparison_table_can_pick_metrics():
    ohlc = random_walk(100)
    m = backtest_metrics(run_window(ohlc, pd.Series(1, ohlc.index), ohlc.index[0],
                                    ohlc.index[-1], FREE))
    table = comparison_table({"A": m}, ["trades", "total_return"])
    assert list(table.index) == ["Trades", "Total return"]


# --------------------------------------------------------------------------- #
# Monthly returns
# --------------------------------------------------------------------------- #
def month_equity():
    """Daily values: 100 on 2 Jan, 110 at end Jan, 99 end Feb, flat Mar, 108.9 end Apr."""
    idx = pd.bdate_range("2025-01-02", "2025-04-30")
    values = pd.Series(110.0, index=idx)
    values[idx > "2025-01-31"] = 99.0
    values[idx > "2025-03-31"] = 108.9
    values.iloc[0] = 100.0
    return values


def test_monthly_returns_by_hand():
    table = monthly_returns(month_equity())
    row = table.loc[2025]
    assert row["Jan"] == pytest.approx(0.10)      # 110 / 100 - 1 (from the first value)
    assert row["Feb"] == pytest.approx(-0.10)     # 99 / 110 - 1
    assert row["Mar"] == pytest.approx(0.0)
    assert row["Apr"] == pytest.approx(0.10)      # 108.9 / 99 - 1
    assert row[["May", "Dec"]].isna().all()       # no data -> NaN, never 0
    # Year compounds the months that exist: 1.1 * 0.9 * 1.0 * 1.1 - 1 = 0.089.
    assert row["Year"] == pytest.approx(0.089)
    assert list(table.columns) == [*MONTHS, "Year"]


def test_monthly_returns_span_years():
    idx = pd.bdate_range("2024-11-01", "2025-02-28")
    equity = pd.Series(np.linspace(100, 120, len(idx)), index=idx)
    table = monthly_returns(equity)
    assert list(table.index) == [2024, 2025]
    # The years chain back to the total: (1 + 2024) * (1 + 2025) = 120 / 100.
    assert (1 + table["Year"]).prod() == pytest.approx(1.2)


def test_monthly_returns_needs_two_values():
    with pytest.raises(ValueError):
        monthly_returns(pd.Series([100.0], index=pd.to_datetime(["2025-01-02"])))


# --------------------------------------------------------------------------- #
# The key assumption: signals never look ahead
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("key", list(STRATEGIES))
def test_signals_on_a_prefix_match_signals_on_the_full_history(key):
    # Validation cuts windows out of signals computed on the whole table. That
    # is only fair if a signal on day t is the same whether or not later days
    # exist, i.e. no strategy peeks ahead.
    strategy = STRATEGIES[key]
    ohlc = random_walk(400, seed=7)
    full = build_signals(strategy, ohlc)["Position"]
    prefix = build_signals(strategy, ohlc.iloc[:250])["Position"]
    pd.testing.assert_series_equal(prefix, full.iloc[:250], check_names=False)


# --------------------------------------------------------------------------- #
# In-sample vs out-of-sample
# --------------------------------------------------------------------------- #
def test_split_sample_dates_and_metrics():
    ohlc = random_walk(300, seed=3)
    split = split_sample(SMA, {"fast": 10, "slow": 30}, ohlc, FREE, fraction=0.7)
    # 300 * 0.7 = 210 bars in-sample: bars 0..209, then 210..299.
    assert split.in_first == ohlc.index[0]
    assert split.in_last == ohlc.index[209]
    assert split.out_first == ohlc.index[210]
    assert split.out_last == ohlc.index[-1]
    positions = build_signals(SMA, ohlc, {"fast": 10, "slow": 30})["Position"]
    direct = backtest_metrics(run_window(ohlc, positions, split.out_first, split.out_last, FREE))
    assert split.strategy_out == pytest.approx(direct, nan_ok=True)
    assert split.edge_out == pytest.approx(split.strategy_out["total_return"]
                                           - split.hold_out["total_return"])
    assert list(split.columns()) == ["In-sample: strategy", "In-sample: buy & hold",
                                     "Out-of-sample: strategy", "Out-of-sample: buy & hold"]


def test_each_part_starts_with_fresh_capital():
    ohlc = random_walk(300, seed=3)
    split = split_sample(BUY_AND_HOLD, {}, ohlc, FREE)
    # Buy & hold with no costs: each part's return is just the price move from
    # its second open (first fill) to its last close, whole shares aside.
    assert split.strategy_out == pytest.approx(split.hold_out, nan_ok=True)


def test_split_sample_honours_start():
    ohlc = random_walk(300, seed=3)
    split = split_sample(SMA, {}, ohlc, FREE, start=ohlc.index[100], fraction=0.5)
    assert split.in_first == ohlc.index[100]
    assert split.out_first == ohlc.index[200]


def test_split_sample_rejects_tiny_parts_and_bad_fraction():
    with pytest.raises(ValueError, match="at least"):
        split_sample(SMA, {}, random_walk(60), FREE)
    with pytest.raises(ValueError):
        split_sample(SMA, {}, random_walk(300), FREE, fraction=1.0)


# --------------------------------------------------------------------------- #
# Parameter grid
# --------------------------------------------------------------------------- #
def test_param_values_stay_on_the_slider():
    p = Param("fast", "Fast", 20, 5, 100, 1)
    values = param_values(p, 5)
    assert values[0] == 5 and values[-1] == 100
    assert len(values) <= 5
    assert all(isinstance(v, int) for v in values)
    q = Param("num_std", "Width", 2.0, 1.0, 3.5, 0.1)
    for v in param_values(q, 6):
        assert 1.0 <= v <= 3.5
        assert round((v - 1.0) / 0.1, 6) == round((v - 1.0) / 0.1)   # on the 0.1 grid
    with pytest.raises(ValueError):
        param_values(p, 1)


def test_sensitivity_grid_cells_match_direct_runs():
    ohlc = random_walk(300, seed=5)
    grid = sensitivity_grid(SMA, {"fast": 20, "slow": 50}, ohlc, "fast", "slow", FREE,
                            points=4)
    # The user's own setting is always on the grid.
    assert 20 in grid.table.columns and 50 in grid.table.index
    assert grid.current == (20, 50)
    # Fast >= slow is not allowed: blank.
    for slow in grid.table.index:
        for fast in grid.table.columns:
            if fast >= slow:
                assert math.isnan(grid.table.loc[slow, fast])
    pos = build_signals(SMA, ohlc, {"fast": 20, "slow": 50})["Position"]
    direct = backtest_metrics(run_window(ohlc, pos, ohlc.index[0], ohlc.index[-1], FREE))
    assert grid.table.loc[50, 20] == pytest.approx(direct["total_return"])
    hold = backtest_metrics(run_window(ohlc, build_signals(BUY_AND_HOLD, ohlc)["Position"],
                                       ohlc.index[0], ohlc.index[-1], FREE))
    assert grid.hold_value == pytest.approx(hold["total_return"])
    assert grid.table.index.name == "Slow SMA (bars)"


def test_sensitivity_grid_rejects_bad_input():
    ohlc = random_walk(200)
    with pytest.raises(ValueError):
        sensitivity_grid(SMA, {}, ohlc, "fast", "fast", FREE)
    with pytest.raises(ValueError):
        sensitivity_grid(SMA, {}, ohlc, "fast", "slow", FREE, metric="win_rate")
    with pytest.raises(ValueError):
        sensitivity_grid(SMA, {}, ohlc, "fast", "nope", FREE)


def test_sensitivity_summary_by_hand():
    # Four valid cells: -0.1, 0.05, 0.2, 0.3 and one blank. Buy & hold 0.1.
    table = pd.DataFrame([[-0.1, 0.05], [0.2, np.nan], [0.3, np.nan]],
                         index=[10, 20, 30], columns=[1, 2])
    s = Sensitivity(table, "a", "b", "total_return", 0.1, (1, 10))
    assert s.share_positive == pytest.approx(3 / 4)
    assert s.share_beating_hold == pytest.approx(2 / 4)
    assert s.best() == (1, 30, pytest.approx(0.3))
    empty = Sensitivity(table * np.nan, "a", "b", "total_return", 0.1, (1, 10))
    assert empty.best() is None and math.isnan(empty.share_positive)


# --------------------------------------------------------------------------- #
# Walk-forward
# --------------------------------------------------------------------------- #
def test_walk_forward_windows_by_hand():
    # 13 bars, train 5, test 3: test windows 5-7, 8-10, 11-12 (last one shorter).
    assert walk_forward_windows(13, 5, 3) == [(0, 4, 5, 7), (3, 7, 8, 10), (6, 10, 11, 12)]
    # A 1-bar leftover can't hold a trade, so it is not a window.
    assert walk_forward_windows(12, 5, 3) == [(0, 4, 5, 7), (3, 7, 8, 10)]
    assert walk_forward_windows(5, 5, 3) == []
    with pytest.raises(ValueError):
        walk_forward_windows(100, 1, 3)


def test_walk_forward_picks_the_train_winner_and_carries_capital():
    ohlc = random_walk(400, seed=11)
    wf = walk_forward(SMA, {}, ohlc, "fast", "slow", FREE, train_bars=150, test_bars=80,
                      points=3)
    assert len(wf.windows) == 4                          # tests start at 150, 230, 310, 390
    first = wf.windows.iloc[0]
    assert first["Train from"] == ohlc.index[0] and first["Train to"] == ohlc.index[149]
    assert first["Test from"] == ohlc.index[150]
    # The chosen pair really is the best total return on the training window.
    best = -np.inf
    for fast in param_values(SMA.params[0], 3):
        for slow in param_values(SMA.params[1], 3):
            if fast >= slow:
                continue
            pos = build_signals(SMA, ohlc, {"fast": fast, "slow": slow})["Position"]
            best = max(best, backtest_metrics(run_window(
                ohlc, pos, ohlc.index[0], ohlc.index[149], FREE))["total_return"])
    assert first["Train total return"] == pytest.approx(best)
    # Capital carries over: compounding the test returns gives the final value.
    growth = (1 + wf.windows["Test return"]).prod()
    assert wf.result.final_value_net == pytest.approx(FREE.capital * growth)
    # Buy & hold covers exactly the stitched span.
    assert wf.hold.equity.index[0] == wf.result.equity.index[0] == ohlc.index[150]
    assert wf.hold.equity.index[-1] == wf.result.equity.index[-1] == ohlc.index[-1]
    assert backtest_metrics(wf.result)["trades"] == len(wf.result.trades)


def test_walk_forward_rejects_too_little_data():
    with pytest.raises(ValueError, match="not enough"):
        walk_forward(SMA, {}, random_walk(100), "fast", "slow", FREE, 200, 50)
    with pytest.raises(ValueError):
        walk_forward(SMA, {}, random_walk(300), "fast", "slow", FREE, 100, 50, metric="x")


def test_parameter_changes():
    windows = pd.DataFrame({"a": [1, 1, 2, 2], "b": [5, 5, 5, 6]})
    assert parameter_changes(windows, ["a", "b"]) == 2
    assert parameter_changes(windows.iloc[:1], ["a", "b"]) == 0


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #
def test_monthly_heatmap_is_symmetric_and_blank_where_missing():
    table = monthly_returns(month_equity())
    fig = monthly_returns_heatmap(table)
    heat = fig.data[0]
    assert heat.zmin == -heat.zmax and heat.zmax == pytest.approx(0.10)
    assert heat.text[0][0] == "+10.0%" and heat.text[0][11] == ""
    assert "+8.9%" in fig.layout.annotations[0].text       # the Year total


def test_sensitivity_heatmap_outlines_current_setting():
    table = pd.DataFrame([[0.1, np.nan], [-0.2, 0.05]], index=[50, 100], columns=[10, 20])
    table.index.name, table.columns.name = "Slow", "Fast"
    fig = sensitivity_heatmap(table, "Total return", True, (20, 100))
    assert len(fig.layout.shapes) == 1
    assert fig.data[0].text[0][1] == ""
    assert fig.layout.xaxis.title.text == "Fast"
    plain = sensitivity_heatmap(table, "Sharpe ratio", False, (99, 99))
    assert not plain.layout.shapes                         # off-grid: no outline
    assert plain.data[0].text[1][0] == "-0.20"


# --------------------------------------------------------------------------- #
# Strategy lab page
# --------------------------------------------------------------------------- #
def assert_ok(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def test_lab_shows_validation_tabs(fake_data):  # noqa: F811
    at = run_lab()
    assert_ok(at)
    labels = [t.label for t in at.tabs]
    assert labels[:5] == ["Monthly returns", "In-sample vs out-of-sample",
                          "Parameter sensitivity", "Walk-forward", "Limitations"]
    assert any("out-of-sample" in m.label for m in at.metric)


def test_lab_runs_sensitivity_grid(fake_data):  # noqa: F811
    at = run_lab()
    at.button(key="lab_grid_run").click().run()
    assert_ok(at)
    assert any(m.label == "Settings that beat buy & hold" for m in at.metric)


def test_lab_runs_walk_forward(fake_data):  # noqa: F811
    at = run_lab(period_label="5 Years", lab_wf_train=0.5, lab_wf_test=6)
    at.button(key="lab_wf_run").click().run()
    assert_ok(at)
    assert any(m.label == "Walk-forward return" for m in at.metric)


def test_lab_walk_forward_explains_short_history(fake_data):  # noqa: F811
    at = run_lab(lab_wf_train=3.0)           # 1 year of bars, 3-year training window
    at.button(key="lab_wf_run").click().run()
    assert not at.exception
    assert any("not enough" in w.value for w in at.warning)
