"""
Rule-based trend summary: several indicators combined into one plain reading.

Phase 3 showed that any single indicator can mislead (NIFTY had six golden or
death crosses in five years). Here each indicator casts one vote, and the
average of the votes gives a label such as "Uptrend" or "Sideways / mixed".

The six signals (each scores +1, 0 or -1):

    Signal                    +1 (bullish)             -1 (bearish)
    ------------------------  -----------------------  -----------------------
    Long-term: close/SMA 200  close above SMA 200      close below
    Medium-term: close/SMA 50 close above SMA 50       close below
    MA alignment              SMA 50 above SMA 200     SMA 50 below
    SMA 50 direction          up > 1% in 20 bars       down > 1% (else 0)
    Momentum: MACD            MACD above signal line   MACD below
    RSI 14                    50 to 70                 30 to 50
                              (70+ or 30- scores 0: stretched, see notes)

    score = sum of votes / number of signals with enough history  (-1 to +1)

A signal whose indicator is still warming up (e.g. SMA 200 with only 150 bars)
is left out instead of counted as 0, and the summary says so.

This is a transparent rule set, not a prediction or a recommendation. Every
vote and its reason are kept so you can see exactly how the label was reached.

    >>> from data.market_data import get_price_history
    >>> from analysis.trend import trend_summary
    >>> s = trend_summary(get_price_history("RELIANCE", "2y", "1d"))
    >>> print(s.to_frame()); print(s.narrative())
"""

from dataclasses import dataclass, field

import pandas as pd

from analysis.indicators import crossovers
from analysis.technical import add_indicators, bollinger_position
from data.market_data import PriceHistory
from utils.config import (
    CROSS_FAST_SMA,
    CROSS_SLOW_SMA,
    INDICATOR_PRICE_COLUMN,
    RSI_OVERBOUGHT,
    RSI_OVERSOLD,
    RSI_PERIOD,
    TREND_LABELS,
    TREND_MIN_SIGNALS,
    TREND_SLOPE_FLAT_BAND,
    TREND_SLOPE_LOOKBACK,
)

_RECENT_CROSS_BARS = 20   # a cross within this many bars gets a note


@dataclass
class Signal:
    name: str
    vote: int | None        # +1, 0, -1, or None when the indicator has no value yet
    reason: str


@dataclass
class TrendSummary:
    ticker: str
    date: pd.Timestamp
    close: float
    signals: list[Signal]
    score: float | None      # None when fewer than TREND_MIN_SIGNALS are available
    label: str
    notes: list[str] = field(default_factory=list)

    @property
    def used(self) -> list[Signal]:
        return [s for s in self.signals if s.vote is not None]

    def to_frame(self) -> pd.DataFrame:
        """Every signal with its vote and reason, plus the overall result."""
        def vote_text(v):
            return "n/a" if v is None else f"{v:+d}"

        rows = [(s.name, vote_text(s.vote), s.reason) for s in self.signals]
        score = "n/a" if self.score is None else f"{self.score:+.2f}"
        rows.append(("Overall", score, f"{self.label} ({len(self.used)} of "
                                       f"{len(self.signals)} signals used)"))
        return pd.DataFrame(rows, columns=["Signal", "Vote", "Reason"]).set_index("Signal")

    def narrative(self) -> str:
        """A short plain-English paragraph describing the reading."""
        if self.score is None:
            return (f"{self.ticker}: not enough history for a trend reading "
                    f"(only {len(self.used)} signals available). Use a longer period.")
        bulls = [s.name for s in self.used if s.vote > 0]
        bears = [s.name for s in self.used if s.vote < 0]
        parts = [f"{self.ticker} on {self.date.date()} (close {self.close:,.2f}): "
                 f"{self.label.lower()}, score {self.score:+.2f}."]
        if bulls:
            parts.append(f"Positive: {', '.join(bulls)}.")
        if bears:
            parts.append(f"Negative: {', '.join(bears)}.")
        parts.extend(self.notes)
        parts.append("This describes past prices only; it is not a forecast.")
        return " ".join(parts)


def label_for_score(score: float) -> str:
    """Map a score between -1 and +1 to a label using TREND_LABELS."""
    if not -1 <= score <= 1:
        raise ValueError("score must be between -1 and +1.")
    for threshold, label in TREND_LABELS:
        if score >= threshold:
            return label
    return TREND_LABELS[-1][1]


def _above_below(name: str, value, reference, ref_name: str,
                 subject: str = "close") -> Signal:
    if pd.isna(value) or pd.isna(reference):
        return Signal(name, None, f"{ref_name} not available yet (warm-up)")
    gap = value / reference - 1
    vote = 1 if gap > 0 else -1 if gap < 0 else 0
    side = "above" if gap > 0 else "below" if gap < 0 else "level with"
    return Signal(name, vote, f"{subject} {abs(gap):.1%} {side} {ref_name}")


def _macd_signal(macd_value, signal_value) -> Signal:
    # MACD can be negative, so a percentage gap means nothing: compare the lines.
    name = "Momentum (MACD)"
    if pd.isna(macd_value) or pd.isna(signal_value):
        return Signal(name, None, "not available yet (warm-up)")
    diff = macd_value - signal_value
    vote = 1 if diff > 0 else -1 if diff < 0 else 0
    side = "above" if diff > 0 else "below" if diff < 0 else "on"
    return Signal(name, vote, f"MACD {macd_value:.2f} {side} signal {signal_value:.2f}")


def _slope_signal(sma_now, sma_then) -> Signal:
    name = f"SMA {CROSS_FAST_SMA} direction"
    if pd.isna(sma_now) or pd.isna(sma_then):
        return Signal(name, None, f"needs {CROSS_FAST_SMA + TREND_SLOPE_LOOKBACK} bars")
    change = sma_now / sma_then - 1
    if change > TREND_SLOPE_FLAT_BAND:
        vote, word = 1, "rising"
    elif change < -TREND_SLOPE_FLAT_BAND:
        vote, word = -1, "falling"
    else:
        vote, word = 0, "flat"
    return Signal(name, vote, f"{word}: {change:+.1%} over {TREND_SLOPE_LOOKBACK} bars")


def _rsi_signal(value) -> Signal:
    name = f"RSI {RSI_PERIOD}"
    if pd.isna(value):
        return Signal(name, None, "not available yet (warm-up)")
    if value >= RSI_OVERBOUGHT:
        return Signal(name, 0, f"{value:.1f}: strong but overbought, counted as neutral")
    if value <= RSI_OVERSOLD:
        return Signal(name, 0, f"{value:.1f}: weak but oversold, counted as neutral")
    if value > 50:
        return Signal(name, 1, f"{value:.1f}: above 50, buyers in control")
    if value < 50:
        return Signal(name, -1, f"{value:.1f}: below 50, sellers in control")
    return Signal(name, 0, "exactly 50")


def assess_trend(table: pd.DataFrame, ticker: str = "") -> TrendSummary:
    """
    Score the latest bar of an indicator table (output of `add_indicators`).

    Needs columns: Close, SMA 50, SMA 200, MACD, MACD Signal, RSI 14.
    BB %B and ATR % are used for notes when present.
    """
    fast, slow = f"SMA {CROSS_FAST_SMA}", f"SMA {CROSS_SLOW_SMA}"
    needed = [INDICATOR_PRICE_COLUMN, fast, slow, "MACD", "MACD Signal", f"RSI {RSI_PERIOD}"]
    missing = [c for c in needed if c not in table.columns]
    if missing:
        raise KeyError(f"Indicator table is missing columns {missing}. Use add_indicators().")
    if table.empty:
        raise ValueError("Indicator table is empty.")

    last = table.iloc[-1]
    close = float(last[INDICATOR_PRICE_COLUMN])
    sma_then = (table[fast].iloc[-1 - TREND_SLOPE_LOOKBACK]
                if len(table) > TREND_SLOPE_LOOKBACK else float("nan"))

    signals = [
        _above_below("Long-term trend", close, last[slow], slow),
        _above_below("Medium-term trend", close, last[fast], fast),
        _above_below("MA alignment", last[fast], last[slow], slow, subject=fast),
        _slope_signal(last[fast], sma_then),
        _macd_signal(last["MACD"], last["MACD Signal"]),
        _rsi_signal(last[f"RSI {RSI_PERIOD}"]),
    ]

    used = [s for s in signals if s.vote is not None]
    if len(used) < TREND_MIN_SIGNALS:
        score, label = None, "Not enough data"
    else:
        score = sum(s.vote for s in used) / len(used)
        label = label_for_score(score)

    return TrendSummary(ticker, table.index[-1], close, signals, score, label,
                        _notes(table, signals))


def _notes(table: pd.DataFrame, signals: list[Signal]) -> list[str]:
    """Context worth knowing that does not vote: stretched RSI, bands, recent crosses."""
    notes = []
    last = table.iloc[-1]
    rsi_value = last[f"RSI {RSI_PERIOD}"]
    if not pd.isna(rsi_value) and rsi_value >= RSI_OVERBOUGHT:
        notes.append(f"RSI {rsi_value:.0f} is overbought: the move is stretched "
                     "and pullbacks are common from here.")
    elif not pd.isna(rsi_value) and rsi_value <= RSI_OVERSOLD:
        notes.append(f"RSI {rsi_value:.0f} is oversold: selling has been heavy "
                     "and bounces are common from here.")

    if "BB %B" in table.columns and not pd.isna(last["BB %B"]):
        position = bollinger_position(float(last["BB %B"]))
        if position in ("above upper band", "below lower band"):
            notes.append(f"Close is {position} of the Bollinger Bands (unusual move).")

    fast, slow = f"SMA {CROSS_FAST_SMA}", f"SMA {CROSS_SLOW_SMA}"
    recent = table.iloc[-_RECENT_CROSS_BARS:]
    for a, b, up, down in (
        (table[fast], table[slow], "Golden cross", "Death cross"),
        (table["MACD"], table["MACD Signal"], "MACD crossed above its signal",
         "MACD crossed below its signal"),
    ):
        cross = crossovers(a, b)
        cross = cross[cross.index.isin(recent.index)]
        if not cross.empty:
            date, direction = cross.index[-1], cross.iloc[-1]
            notes.append(f"{up if direction > 0 else down} on {date.date()}.")

    missing = [s.name for s in signals if s.vote is None]
    if missing:
        notes.append(f"Left out (not enough history): {', '.join(missing)}.")
    return notes


def trend_summary(history: PriceHistory) -> TrendSummary:
    """Compute indicators for a PriceHistory and score its latest bar."""
    return assess_trend(add_indicators(history.data), history.ticker)
