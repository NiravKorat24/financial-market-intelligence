"""
Strategy validation: is a good backtest a real edge, or just luck and tuning?

One backtest on one period answers "what WOULD have happened". It does not
tell you whether the rule will keep working, because it is easy to find
settings that fit the past by accident. This module adds the standard checks
a quant researcher runs before trusting a rule:

1. **In-sample vs out-of-sample.** Split the history in two. Look at the rule
   on the first part (in-sample), then on the later part it never "saw"
   (out-of-sample). A real edge should survive the second part; a lucky fit
   usually falls apart.

2. **Parameter sensitivity.** Run the rule on a grid of settings. If only one
   exact setting works and its neighbours lose money, the result is a fluke.
   A robust rule shows a broad "plateau" of decent results.

3. **Walk-forward.** Repeat: pick the best settings on a training window, then
   test those settings on the NEXT window, and roll forward. Only the test
   windows count. This is the closest a backtest gets to how you would really
   use a rule: choose settings from the past, trade them in the future.

4. **Monthly returns.** A year-by-month table shows whether the profit came
   steadily or from one lucky month.

Everything here reuses analysis.backtest (same engine, same costs). No
Streamlit, so it can be tested and used from a notebook.

Signals are always computed on the FULL price table first, then each window
is cut out of it. That is safe because every strategy uses only past bars
(rolling windows, shift(1), forward fill), so a signal on a given day is the
same whatever comes after it. It also means indicators are warmed up at the
start of every window.
"""

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from analysis.backtest import (
    BacktestResult,
    CostModel,
    CostSchedule,
    backtest_metrics,
    run_backtest,
)
from analysis.strategies import BUY_AND_HOLD, Param, Strategy, build_signals
from utils.config import (
    VALIDATION_DEFAULT_SPLIT,
    VALIDATION_GRID_POINTS,
    VALIDATION_MIN_BARS,
)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Metrics a walk-forward or a sensitivity grid can rank settings by. Higher is
# better for all of them.
OPTIMISE_METRICS: dict[str, str] = {
    "total_return": "Total return",
    "sharpe": "Sharpe ratio",
    "sortino": "Sortino ratio",
    "calmar": "Calmar ratio",
}


@dataclass(frozen=True)
class RunSettings:
    """Account settings shared by every backtest in a validation run."""

    capital: float
    costs: CostModel | CostSchedule
    slippage_bps: float
    interval: str


# --------------------------------------------------------------------------- #
# Monthly returns
# --------------------------------------------------------------------------- #
def monthly_returns(equity: pd.Series) -> pd.DataFrame:
    """
    Year x month table of returns of an account-value curve.

        month return = value at month end / value at previous month end - 1

    The first month is measured from the first value. Months with no data are
    NaN (not 0: we never invent a flat month). The "Year" column compounds the
    months that exist: (1 + r_jan) * (1 + r_feb) * ... - 1.
    """
    equity = equity.dropna()
    if len(equity) < 2:
        raise ValueError("At least two values are needed for monthly returns.")
    month_end = equity.resample("ME").last().dropna()
    previous = month_end.shift(1)
    previous.iloc[0] = equity.iloc[0]
    returns = month_end / previous - 1

    table = pd.DataFrame({"Year": returns.index.year, "Month": returns.index.month,
                          "Return": returns.to_numpy()})
    grid = table.pivot(index="Year", columns="Month", values="Return")
    grid = grid.reindex(columns=range(1, 13))
    grid.columns = MONTHS
    grid["Year"] = (1 + grid[MONTHS]).prod(axis=1, min_count=1) - 1
    grid.index.name = None
    return grid


# --------------------------------------------------------------------------- #
# Running one window
# --------------------------------------------------------------------------- #
def run_window(ohlc: pd.DataFrame, positions: pd.Series, first: pd.Timestamp,
               last: pd.Timestamp, settings: RunSettings) -> BacktestResult:
    """Backtest `positions` only from `first` to `last` (both included)."""
    keep = ohlc.index <= last
    return run_backtest(ohlc.loc[keep], positions.loc[keep], settings.capital,
                        settings.costs, settings.slippage_bps, settings.interval, first)


def _bars_from(ohlc: pd.DataFrame, start: pd.Timestamp | None) -> pd.DatetimeIndex:
    return ohlc.index if start is None else ohlc.index[ohlc.index >= start]


# --------------------------------------------------------------------------- #
# 1. In-sample vs out-of-sample
# --------------------------------------------------------------------------- #
@dataclass
class SampleSplit:
    """A rule tested on an earlier (in-sample) and a later (out-of-sample) part."""

    in_first: pd.Timestamp
    in_last: pd.Timestamp
    out_first: pd.Timestamp
    out_last: pd.Timestamp
    strategy_in: dict[str, float]
    hold_in: dict[str, float]
    strategy_out: dict[str, float]
    hold_out: dict[str, float]

    def columns(self) -> dict[str, dict[str, float]]:
        """The four metric sets, labelled for comparison_table."""
        return {"In-sample: strategy": self.strategy_in,
                "In-sample: buy & hold": self.hold_in,
                "Out-of-sample: strategy": self.strategy_out,
                "Out-of-sample: buy & hold": self.hold_out}

    @property
    def edge_in(self) -> float:
        """Strategy minus buy-and-hold total return, in-sample."""
        return self.strategy_in["total_return"] - self.hold_in["total_return"]

    @property
    def edge_out(self) -> float:
        """Strategy minus buy-and-hold total return, out-of-sample."""
        return self.strategy_out["total_return"] - self.hold_out["total_return"]


def split_sample(strategy: Strategy, params: dict[str, float], ohlc: pd.DataFrame,
                 settings: RunSettings, start: pd.Timestamp | None = None,
                 fraction: float = VALIDATION_DEFAULT_SPLIT) -> SampleSplit:
    """
    Test the same settings on the first `fraction` of the bars and on the rest.

    Each part starts with fresh capital, so the two results are comparable.
    Buy & hold is run on the same two parts with the same costs.
    """
    if not 0 < fraction < 1:
        raise ValueError("fraction must be between 0 and 1.")
    bars = _bars_from(ohlc, start)
    cut = int(len(bars) * fraction)
    if cut < VALIDATION_MIN_BARS or len(bars) - cut < VALIDATION_MIN_BARS:
        raise ValueError(f"Each part needs at least {VALIDATION_MIN_BARS} bars; "
                         f"there are {len(bars)} in total. Choose a longer period.")
    in_first, in_last, out_first, out_last = bars[0], bars[cut - 1], bars[cut], bars[-1]

    positions = build_signals(strategy, ohlc, params)["Position"]
    hold = build_signals(BUY_AND_HOLD, ohlc)["Position"]

    def metrics(pos: pd.Series, first: pd.Timestamp, last: pd.Timestamp) -> dict[str, float]:
        return backtest_metrics(run_window(ohlc, pos, first, last, settings))

    return SampleSplit(in_first, in_last, out_first, out_last,
                       metrics(positions, in_first, in_last), metrics(hold, in_first, in_last),
                       metrics(positions, out_first, out_last),
                       metrics(hold, out_first, out_last))


# --------------------------------------------------------------------------- #
# 2. Parameter sensitivity
# --------------------------------------------------------------------------- #
def param_values(param: Param, points: int = VALIDATION_GRID_POINTS) -> list[float]:
    """
    Up to `points` evenly spaced values across a parameter's slider range,
    rounded to its step (so every value is one the slider could also pick).
    """
    if points < 2:
        raise ValueError("points must be at least 2.")
    raw = np.linspace(param.min, param.max, points)
    snapped = param.min + np.round((raw - param.min) / param.step) * param.step
    is_int = float(param.step).is_integer() and float(param.min).is_integer()
    values = sorted({int(round(v)) if is_int else round(float(v), 6) for v in snapped})
    return [v for v in values if param.min <= v <= param.max]


def _native(value):
    """numpy scalar -> plain Python number (prints as 20, not np.int64(20))."""
    return value.item() if hasattr(value, "item") else value


def _param(strategy: Strategy, name: str) -> Param:
    for p in strategy.params:
        if p.name == name:
            return p
    raise ValueError(f"{strategy.name} has no parameter '{name}'.")


def _grid_positions(strategy: Strategy, ohlc: pd.DataFrame, base: dict[str, float],
                    x: str, y: str, x_values: list[float],
                    y_values: list[float]) -> dict[tuple[float, float], pd.Series | None]:
    """Position series for every (x, y) pair; None where the combination is invalid."""
    out: dict[tuple[float, float], pd.Series | None] = {}
    for xv in x_values:
        for yv in y_values:
            params = {**base, x: xv, y: yv}
            if strategy.check(params):
                out[(xv, yv)] = None
            else:
                out[(xv, yv)] = build_signals(strategy, ohlc, params)["Position"]
    return out


@dataclass
class Sensitivity:
    """Results of one metric over a two-parameter grid."""

    table: pd.DataFrame          # index: y values, columns: x values, NaN = invalid combo
    x: str
    y: str
    metric: str
    hold_value: float            # buy & hold on the same window and metric
    current: tuple[float, float]  # the user's own (x, y)

    @property
    def valid(self) -> pd.Series:
        return self.table.stack().dropna()

    @property
    def share_positive(self) -> float:
        """Share of valid settings whose metric is above zero."""
        values = self.valid
        return float((values > 0).mean()) if len(values) else float("nan")

    @property
    def share_beating_hold(self) -> float:
        """Share of valid settings that beat buy & hold on this metric."""
        values = self.valid
        if not len(values) or np.isnan(self.hold_value):
            return float("nan")
        return float((values > self.hold_value).mean())

    def best(self) -> tuple[float, float, float] | None:
        """(x, y, value) of the best valid cell, or None if none is valid."""
        values = self.valid
        if not len(values):
            return None
        (yv, xv), value = values.idxmax(), values.max()
        return _native(xv), _native(yv), float(value)


def sensitivity_grid(strategy: Strategy, params: dict[str, float], ohlc: pd.DataFrame,
                     x: str, y: str, settings: RunSettings,
                     start: pd.Timestamp | None = None,
                     metric: str = "total_return",
                     points: int = VALIDATION_GRID_POINTS) -> Sensitivity:
    """
    Run the rule for every combination of two parameters, others held fixed.

    The user's current values of x and y are added to the grid so their own
    setting always appears in the table.
    """
    if x == y:
        raise ValueError("Pick two different parameters.")
    if metric not in OPTIMISE_METRICS:
        raise ValueError(f"metric must be one of {list(OPTIMISE_METRICS)}.")
    base = {**strategy.defaults(), **params}
    px, py = _param(strategy, x), _param(strategy, y)
    x_values = sorted(set(param_values(px, points)) | {base[x]})
    y_values = sorted(set(param_values(py, points)) | {base[y]})
    bars = _bars_from(ohlc, start)
    first, last = bars[0], bars[-1]

    table = pd.DataFrame(np.nan, index=y_values, columns=x_values, dtype=float)
    for (xv, yv), pos in _grid_positions(strategy, ohlc, base, x, y,
                                          x_values, y_values).items():
        if pos is not None:
            table.loc[yv, xv] = backtest_metrics(
                run_window(ohlc, pos, first, last, settings))[metric]
    table.index.name, table.columns.name = py.label, px.label

    hold = build_signals(BUY_AND_HOLD, ohlc)["Position"]
    hold_value = backtest_metrics(run_window(ohlc, hold, first, last, settings))[metric]
    return Sensitivity(table, x, y, metric, hold_value, (base[x], base[y]))


# --------------------------------------------------------------------------- #
# 3. Walk-forward
# --------------------------------------------------------------------------- #
@dataclass
class WalkForward:
    """Out-of-sample results of re-choosing settings on each training window."""

    windows: pd.DataFrame        # one row per train/test step
    result: BacktestResult       # the test windows stitched into one account
    hold: BacktestResult         # buy & hold over the same span
    metric: str
    notes: list[str] = field(default_factory=list)


def walk_forward_windows(n_bars: int, train_bars: int,
                         test_bars: int) -> list[tuple[int, int, int, int]]:
    """
    (train_first, train_last, test_first, test_last) bar positions, rolling
    forward by one test window each step. The last test window may be shorter,
    but never under 2 bars.
    """
    if train_bars < 2 or test_bars < 2:
        raise ValueError("Train and test windows need at least 2 bars each.")
    windows = []
    first = 0
    while first + train_bars + 2 <= n_bars:
        test_first = first + train_bars
        test_last = min(test_first + test_bars, n_bars) - 1
        windows.append((first, test_first - 1, test_first, test_last))
        first += test_bars
    return windows


def _stitch(results: list[BacktestResult], capital: float, interval: str) -> BacktestResult:
    """Join consecutive test-window accounts into one curve."""
    equity = pd.concat([r.equity for r in results])
    equity["Drawdown"] = equity["Equity"] / equity["Equity"].cummax() - 1
    trades = pd.concat([r.trades for r in results if len(r.trades)], ignore_index=True) \
        if any(len(r.trades) for r in results) else results[0].trades
    last = results[-1]
    return BacktestResult(equity, trades, capital, interval,
                          sum(r.total_costs for r in results),
                          [], last.exit_costs_if_sold, sum(r.large_orders for r in results))


def walk_forward(strategy: Strategy, params: dict[str, float], ohlc: pd.DataFrame,
                 x: str, y: str, settings: RunSettings, train_bars: int, test_bars: int,
                 start: pd.Timestamp | None = None, metric: str = "total_return",
                 points: int = VALIDATION_GRID_POINTS) -> WalkForward:
    """
    Choose the best (x, y) on each training window by `metric`, then trade
    those settings on the following test window. Other parameters stay fixed.

    The account carries over: each test window starts with what the previous
    one ended with, after selling any open position (settings may change
    between windows, so a position is not carried across). That extra
    sell-and-rebuy at each boundary costs a little, which makes this check
    slightly pessimistic rather than optimistic.
    """
    if metric not in OPTIMISE_METRICS:
        raise ValueError(f"metric must be one of {list(OPTIMISE_METRICS)}.")
    base = {**strategy.defaults(), **params}
    px, py = _param(strategy, x), _param(strategy, y)
    bars = _bars_from(ohlc, start)
    steps = walk_forward_windows(len(bars), train_bars, test_bars)
    if not steps:
        raise ValueError(f"{len(bars)} bars are not enough for a {train_bars}-bar training "
                         f"window plus a test window. Choose a longer period or shorter "
                         "windows.")
    x_values, y_values = param_values(px, points), param_values(py, points)
    grid = _grid_positions(strategy, ohlc, base, x, y, x_values, y_values)
    hold_positions = build_signals(BUY_AND_HOLD, ohlc)["Position"]

    rows, tests, notes = [], [], []
    capital = settings.capital
    for train_first, train_last, test_first, test_last in steps:
        tf, tl, sf, sl = bars[train_first], bars[train_last], bars[test_first], bars[test_last]
        scores = {key: backtest_metrics(run_window(ohlc, pos, tf, tl, settings))[metric]
                  for key, pos in grid.items() if pos is not None}
        scores = {k: v for k, v in scores.items() if not math.isnan(v)}
        if not scores:
            notes.append(f"No setting gave a usable {OPTIMISE_METRICS[metric]} on "
                         f"{tf:%d %b %Y} to {tl:%d %b %Y}; that step was skipped.")
            continue
        best = max(scores, key=scores.get)       # ties: the first in grid order
        window_settings = RunSettings(capital, settings.costs, settings.slippage_bps,
                                      settings.interval)
        test = run_window(ohlc, grid[best], sf, sl, window_settings)
        hold = run_window(ohlc, hold_positions, sf, sl, window_settings)
        tests.append(test)
        rows.append({"Train from": tf, "Train to": tl, "Test from": sf, "Test to": sl,
                     px.label: best[0], py.label: best[1],
                     f"Train {OPTIMISE_METRICS[metric].lower()}": scores[best],
                     "Test return": test.final_value_net / capital - 1,
                     "Hold test return": hold.final_value_net / capital - 1})
        capital = test.final_value_net
    if not tests:
        raise ValueError("No walk-forward step had a usable result.")

    stitched = _stitch(tests, settings.capital, settings.interval)
    first, last = stitched.equity.index[0], stitched.equity.index[-1]
    hold_all = run_window(ohlc, hold_positions, first, last, settings)
    return WalkForward(pd.DataFrame(rows), stitched, hold_all, metric, notes)


def parameter_changes(windows: pd.DataFrame, labels: list[str]) -> int:
    """How many times the chosen settings changed from one step to the next."""
    if len(windows) < 2:
        return 0
    chosen = windows[labels]
    return int((chosen != chosen.shift(1)).any(axis=1).iloc[1:].sum())
