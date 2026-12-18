"""
Trading strategies for the strategy lab: rules that turn prices into a position.

A strategy here answers one question on every bar, using only what was known
at that bar's close:

    "Should I hold the stock tomorrow?"   1 = yes (long), 0 = no (in cash)

That answer is the *target position*. The backtest engine (analysis/backtest.py)
then trades at the NEXT bar's open to reach it. Deciding on today's close and
filling tomorrow is what stops the test from cheating with information it
could not have had (look-ahead bias).

All strategies are long-only. Indian retail investors cannot hold a short
position in cash-market shares overnight, so "sell" here means "go to cash".

Two kinds of rule:

- **Regime rules** (moving-average and MACD crossovers): the position is a
  plain yes/no condition on each bar, e.g. "SMA 20 above SMA 50".
- **Entry/exit rules** (RSI, Bollinger, breakout): one condition opens a trade,
  a *different* one closes it, and in between you keep whatever you had. The
  helper `_hold_between` implements "keep what you had" with a forward fill.

Every strategy returns a DataFrame with a "Position" column plus the
indicator lines it used, so the dashboard can draw them.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from analysis.indicators import bollinger_bands, ema, macd, rsi, sma


# --------------------------------------------------------------------------- #
# Strategy description (used by the dashboard to build its controls)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Param:
    """One tunable number of a strategy, with the limits its slider allows."""

    name: str              # keyword argument of the signal function
    label: str             # shown next to the slider
    default: float
    min: float
    max: float
    step: float = 1
    help: str = ""


@dataclass(frozen=True)
class Strategy:
    key: str
    name: str
    idea: str                                 # one-paragraph plain-English rule
    params: tuple[Param, ...]
    signal: Callable[..., pd.DataFrame]       # signal(ohlc, **params) -> DataFrame
    check: Callable[[dict], str | None] = lambda p: None   # invalid combo -> message

    def defaults(self) -> dict[str, float]:
        return {p.name: p.default for p in self.params}

    def warmup_bars(self, params: dict[str, float]) -> int:
        """Rough number of bars before the rule can give its first signal."""
        windows = [int(v) for k, v in params.items() if k in _WINDOW_PARAMS]
        return max(windows, default=0)


_WINDOW_PARAMS = {"fast", "slow", "period", "window", "entry", "exit", "signal_window"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _close(ohlc: pd.DataFrame) -> pd.Series:
    if "Close" not in ohlc.columns:
        raise ValueError("Price table needs a Close column.")
    return ohlc["Close"]


def _regime(condition: pd.Series) -> pd.Series:
    """True/False condition -> 1/0 position. NaN warm-up bars compare False -> 0."""
    return condition.fillna(False).astype(int).rename("Position")


def _hold_between(enter: pd.Series, leave: pd.Series) -> pd.Series:
    """
    Turn separate entry and exit conditions into a position.

        enter on a bar -> 1, leave on a bar -> 0, neither -> same as yesterday.

    Implemented as: mark 1 / 0 / NaN, then forward-fill the NaNs. Example:

        enter : F T F F F F
        leave : F F F T F F
        marks : . 1 . 0 . .
        result: 0 1 1 0 0 0

    If both fire on the same bar, leaving wins (the cautious choice).
    """
    marks = pd.Series(np.nan, index=enter.index)
    marks[enter.fillna(False).astype(bool)] = 1.0
    marks[leave.fillna(False).astype(bool)] = 0.0
    return marks.ffill().fillna(0).astype(int).rename("Position")


# --------------------------------------------------------------------------- #
# Signal functions
# --------------------------------------------------------------------------- #
def buy_and_hold_signal(ohlc: pd.DataFrame) -> pd.DataFrame:
    """Always want to own the stock. The yardstick every strategy must beat."""
    close = _close(ohlc)
    return pd.DataFrame({"Position": pd.Series(1, index=close.index)})


def sma_crossover_signal(ohlc: pd.DataFrame, fast: int = 20, slow: int = 50) -> pd.DataFrame:
    """Hold while the fast simple moving average is above the slow one."""
    close = _close(ohlc)
    fast_line, slow_line = sma(close, int(fast)), sma(close, int(slow))
    return pd.DataFrame({"Position": _regime(fast_line > slow_line),
                         fast_line.name: fast_line, slow_line.name: slow_line})


def ema_crossover_signal(ohlc: pd.DataFrame, fast: int = 12, slow: int = 26) -> pd.DataFrame:
    """Same idea with exponential averages, which turn sooner (more trades)."""
    close = _close(ohlc)
    fast_line, slow_line = ema(close, int(fast)), ema(close, int(slow))
    return pd.DataFrame({"Position": _regime(fast_line > slow_line),
                         fast_line.name: fast_line, slow_line.name: slow_line})


def macd_signal(ohlc: pd.DataFrame, fast: int = 12, slow: int = 26,
                signal_window: int = 9) -> pd.DataFrame:
    """Hold while the MACD line is above its signal line (momentum improving)."""
    table = macd(_close(ohlc), int(fast), int(slow), int(signal_window))
    return pd.DataFrame({"Position": _regime(table["MACD"] > table["MACD Signal"]),
                         "MACD": table["MACD"], "MACD Signal": table["MACD Signal"]})


def rsi_reversion_signal(ohlc: pd.DataFrame, period: int = 14, buy_below: float = 30,
                         sell_above: float = 70) -> pd.DataFrame:
    """Buy when RSI drops below `buy_below` (oversold); sell when it rises above `sell_above`."""
    values = rsi(_close(ohlc), int(period))
    return pd.DataFrame({"Position": _hold_between(values < buy_below, values > sell_above),
                         values.name: values})


def bollinger_reversion_signal(ohlc: pd.DataFrame, window: int = 20,
                               num_std: float = 2.0) -> pd.DataFrame:
    """Buy a close below the lower band; sell once the close is back at the middle band."""
    close = _close(ohlc)
    bands = bollinger_bands(close, int(window), float(num_std))
    position = _hold_between(close < bands["BB Lower"], close >= bands["BB Middle"])
    return pd.DataFrame({"Position": position, "BB Upper": bands["BB Upper"],
                         "BB Middle": bands["BB Middle"], "BB Lower": bands["BB Lower"]})


def breakout_signal(ohlc: pd.DataFrame, entry: int = 55, exit: int = 20) -> pd.DataFrame:
    """
    Channel breakout (the "turtle" idea): buy a close above the highest high of
    the previous `entry` bars; sell a close below the lowest low of the previous
    `exit` bars.

    `.shift(1)` makes the channel use only *earlier* bars. Without it today's
    high would be part of its own channel and the close could never break it.
    """
    close = _close(ohlc)
    high = ohlc["High"] if "High" in ohlc.columns else close
    low = ohlc["Low"] if "Low" in ohlc.columns else close
    upper = high.rolling(int(entry)).max().shift(1)
    lower = low.rolling(int(exit)).min().shift(1)
    return pd.DataFrame({"Position": _hold_between(close > upper, close < lower),
                         f"{int(entry)}-bar high": upper, f"{int(exit)}-bar low": lower})


# --------------------------------------------------------------------------- #
# Catalogue
# --------------------------------------------------------------------------- #
def _fast_below_slow(p: dict) -> str | None:
    return "The fast window must be shorter than the slow one." if p["fast"] >= p["slow"] else None


def _rsi_levels(p: dict) -> str | None:
    if p["buy_below"] >= p["sell_above"]:
        return "The buy level must be below the sell level."
    return None


BUY_AND_HOLD = Strategy(
    "buy_hold", "Buy and hold",
    "Buy on the first day and never sell. Every other strategy is compared with this.",
    (), buy_and_hold_signal)

STRATEGIES: dict[str, Strategy] = {s.key: s for s in (
    Strategy(
        "sma_cross", "Moving-average crossover (SMA)",
        "Own the stock while the short-term average price (fast SMA) is above the "
        "long-term one (slow SMA), and sit in cash otherwise. A trend-following rule: "
        "it rides long rises and steps aside in long falls, but gets whipsawed in "
        "sideways markets.",
        (Param("fast", "Fast SMA (bars)", 20, 5, 100, 1),
         Param("slow", "Slow SMA (bars)", 50, 10, 250, 5)),
        sma_crossover_signal, _fast_below_slow),
    Strategy(
        "ema_cross", "Moving-average crossover (EMA)",
        "Like the SMA crossover, but exponential averages weight recent prices more, "
        "so the rule reacts sooner. Earlier entries and exits, and usually more trades.",
        (Param("fast", "Fast EMA (bars)", 12, 3, 100, 1),
         Param("slow", "Slow EMA (bars)", 26, 5, 250, 1)),
        ema_crossover_signal, _fast_below_slow),
    Strategy(
        "macd", "MACD signal-line crossover",
        "Own the stock while the MACD line is above its signal line, i.e. while "
        "short-term momentum is improving. Reacts faster than a moving-average "
        "crossover and trades more often.",
        (Param("fast", "Fast EMA (bars)", 12, 3, 50, 1),
         Param("slow", "Slow EMA (bars)", 26, 10, 100, 1),
         Param("signal_window", "Signal line (bars)", 9, 3, 30, 1)),
        macd_signal, _fast_below_slow),
    Strategy(
        "rsi_reversion", "RSI mean reversion",
        "Buy when RSI falls below the buy level (the stock has dropped a lot, "
        "'oversold') and sell when RSI rises above the sell level. A bet that sharp "
        "falls bounce back. Works in range-bound markets, can buy too early in a "
        "real downtrend.",
        (Param("period", "RSI period (bars)", 14, 2, 50, 1),
         Param("buy_below", "Buy when RSI below", 30, 5, 50, 1),
         Param("sell_above", "Sell when RSI above", 70, 50, 95, 1)),
        rsi_reversion_signal, _rsi_levels),
    Strategy(
        "bollinger", "Bollinger Band bounce",
        "Buy when the close falls below the lower band (unusually low for the last "
        "few weeks) and sell once it climbs back to the middle band. Another "
        "mean-reversion bet.",
        (Param("window", "Band window (bars)", 20, 5, 100, 1),
         Param("num_std", "Band width (std devs)", 2.0, 1.0, 3.5, 0.1)),
        bollinger_reversion_signal),
    Strategy(
        "breakout", "Channel breakout",
        "Buy when the close breaks above the highest high of the last N bars and "
        "sell when it breaks below the lowest low of the last M bars. Classic trend "
        "following: few trades, small frequent losses, occasional big winners.",
        (Param("entry", "Entry channel (bars)", 55, 5, 250, 1),
         Param("exit", "Exit channel (bars)", 20, 3, 100, 1)),
        breakout_signal),
)}


def build_signals(strategy: Strategy, ohlc: pd.DataFrame,
                  params: dict[str, float] | None = None) -> pd.DataFrame:
    """Validate the parameters and run the strategy's signal function."""
    params = {**strategy.defaults(), **(params or {})}
    unknown = set(params) - {p.name for p in strategy.params}
    if unknown:
        raise ValueError(f"Unknown parameter(s) for {strategy.name}: {sorted(unknown)}")
    problem = strategy.check(params)
    if problem:
        raise ValueError(problem)
    return strategy.signal(ohlc, **params)
