"""
All Phase 3 indicators for one stock, as a table and as a latest-bar snapshot.

    >>> from data.market_data import get_price_history
    >>> from analysis.technical import add_indicators, technical_snapshot
    >>> history = get_price_history("RELIANCE", "1y", "1d")
    >>> table = add_indicators(history.data)        # one row per bar, ready to chart
    >>> print(technical_snapshot(history).to_frame())

The snapshot only *describes* where each indicator stands (for example "RSI 72,
above 70: overbought zone"). Turning several readings into a plain-English
trend view is Phase 4's job.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from analysis.indicators import atr, bollinger_bands, crossovers, ema, macd, rsi, sma
from data.market_data import PriceHistory
from utils.config import (
    ATR_PERIOD,
    CROSS_FAST_SMA,
    CROSS_SLOW_SMA,
    EMA_WINDOW,
    INDICATOR_PRICE_COLUMN,
    RSI_OVERBOUGHT,
    RSI_OVERSOLD,
    RSI_PERIOD,
    SMA_WINDOWS,
)


def add_indicators(ohlc: pd.DataFrame) -> pd.DataFrame:
    """
    Return a copy of the price table with every indicator added as a column.

    Added columns: SMA 20/50/200, EMA 20, RSI 14, MACD, MACD Signal,
    MACD Histogram, BB Middle/Upper/Lower, BB %B, BB Width, ATR 14, ATR %.
    The input is not modified. Warm-up rows hold NaN.
    """
    prices = ohlc[INDICATOR_PRICE_COLUMN]
    out = ohlc.copy()
    for window in sorted(set(SMA_WINDOWS) | {CROSS_FAST_SMA, CROSS_SLOW_SMA}):
        out[f"SMA {window}"] = sma(prices, window)
    out[f"EMA {EMA_WINDOW}"] = ema(prices, EMA_WINDOW)
    out[f"RSI {RSI_PERIOD}"] = rsi(prices)
    out = out.join(macd(prices))
    out = out.join(bollinger_bands(prices))
    out[f"ATR {ATR_PERIOD}"] = atr(ohlc[["High", "Low", INDICATOR_PRICE_COLUMN]]
                                   .rename(columns={INDICATOR_PRICE_COLUMN: "Close"}))
    out["ATR %"] = out[f"ATR {ATR_PERIOD}"] / prices
    return out


def rsi_zone(value: float) -> str:
    """Label an RSI reading using the thresholds in config."""
    if np.isnan(value):
        return "not enough data"
    if value >= RSI_OVERBOUGHT:
        return f"overbought zone (>= {RSI_OVERBOUGHT:g})"
    if value <= RSI_OVERSOLD:
        return f"oversold zone (<= {RSI_OVERSOLD:g})"
    return "neutral"


def bollinger_position(percent_b: float) -> str:
    """Describe where the close sits inside (or outside) the Bollinger Bands."""
    if np.isnan(percent_b):
        return "not enough data"
    if percent_b > 1:
        return "above upper band"
    if percent_b < 0:
        return "below lower band"
    if percent_b >= 0.8:
        return "near upper band"
    if percent_b <= 0.2:
        return "near lower band"
    return "inside the bands"


def _last_cross(cross: pd.Series) -> tuple[pd.Timestamp, int] | None:
    if cross.empty:
        return None
    return cross.index[-1], int(cross.iloc[-1])


def _num(value) -> float | None:
    """NaN -> None, so 'no value yet' is explicit in the snapshot."""
    return None if pd.isna(value) else float(value)


@dataclass
class TechnicalSnapshot:
    ticker: str
    interval: str
    date: pd.Timestamp
    close: float
    bars: int
    sma: dict[int, float | None]                 # window -> latest SMA (None = warm-up)
    ema: float | None
    rsi: float | None
    macd: float | None
    macd_signal: float | None
    macd_histogram: float | None
    last_macd_cross: tuple[pd.Timestamp, int] | None
    bb_upper: float | None
    bb_lower: float | None
    bb_percent_b: float | None
    atr: float | None
    atr_pct: float | None
    last_ma_cross: tuple[pd.Timestamp, int] | None   # SMA 50 vs SMA 200
    warnings: list[str] = field(default_factory=list)

    def price_vs_sma(self, window: int) -> float | None:
        """How far the close is above (+) or below (-) an SMA, as a fraction."""
        value = self.sma.get(window)
        return None if value is None else self.close / value - 1

    def to_frame(self) -> pd.DataFrame:
        """Human-readable two-column table (Indicator, Reading)."""
        def money(x):
            return "n/a (not enough history)" if x is None else f"{x:,.2f}"

        rows = [("Last close", f"{self.close:,.2f} on {self.date.date()} ({self.bars} bars)")]
        for window, value in self.sma.items():
            if value is None:
                rows.append((f"SMA {window}", money(None)))
            else:
                gap = self.price_vs_sma(window)
                side = "above" if gap >= 0 else "below"
                rows.append((f"SMA {window}", f"{value:,.2f}  (close {abs(gap):.1%} {side})"))
        rows.append((f"EMA {EMA_WINDOW}", money(self.ema)))

        rsi_text = money(None) if self.rsi is None else (
            f"{self.rsi:.1f}  ({rsi_zone(self.rsi)})")
        rows.append((f"RSI {RSI_PERIOD}", rsi_text))

        if self.macd is None or self.macd_signal is None:
            rows.append(("MACD (12, 26, 9)", money(None)))
        else:
            state = "above" if self.macd > self.macd_signal else "below"
            rows.append(("MACD (12, 26, 9)",
                         f"{self.macd:.2f}, signal {self.macd_signal:.2f}, "
                         f"histogram {self.macd_histogram:+.2f}  (MACD {state} signal)"))
        rows.append(("  last MACD cross", _describe_cross(self.last_macd_cross,
                                                          "above signal", "below signal")))

        if self.bb_percent_b is None:
            rows.append(("Bollinger (20, 2)", money(None)))
        else:
            rows.append(("Bollinger (20, 2)",
                         f"{self.bb_lower:,.2f} to {self.bb_upper:,.2f}, %B "
                         f"{self.bb_percent_b:.2f}  ({bollinger_position(self.bb_percent_b)})"))

        rows.append((f"ATR {ATR_PERIOD}", money(None) if self.atr is None else
                     f"{self.atr:,.2f}  ({self.atr_pct:.2%} of price)"))
        rows.append((f"SMA {CROSS_FAST_SMA}/{CROSS_SLOW_SMA} cross",
                     _describe_cross(self.last_ma_cross, "golden cross", "death cross")))
        for note in self.warnings:
            rows.append(("Note", note))
        return pd.DataFrame(rows, columns=["Indicator", "Reading"]).set_index("Indicator")


def _describe_cross(cross: tuple[pd.Timestamp, int] | None, up: str, down: str) -> str:
    if cross is None:
        return "none in this period"
    date, direction = cross
    return f"{up if direction > 0 else down} on {date.date()}"


def technical_snapshot(history: PriceHistory) -> TechnicalSnapshot:
    """Compute every indicator and report where each stood on the latest bar."""
    table = add_indicators(history.data)
    last = table.iloc[-1]
    bars = len(table)

    warnings = []
    longest = max(max(SMA_WINDOWS), CROSS_SLOW_SMA)
    if bars < longest:
        warnings.append(f"Only {bars} bars: indicators needing {longest} bars are blank. "
                        "Choose a longer period (1y or more for daily data).")

    macd_cross = crossovers(table["MACD"], table["MACD Signal"])
    ma_cross = crossovers(table[f"SMA {CROSS_FAST_SMA}"], table[f"SMA {CROSS_SLOW_SMA}"])

    return TechnicalSnapshot(
        ticker=history.ticker,
        interval=history.interval,
        date=table.index[-1],
        close=float(last[INDICATOR_PRICE_COLUMN]),
        bars=bars,
        sma={w: _num(last[f"SMA {w}"]) for w in SMA_WINDOWS},
        ema=_num(last[f"EMA {EMA_WINDOW}"]),
        rsi=_num(last[f"RSI {RSI_PERIOD}"]),
        macd=_num(last["MACD"]),
        macd_signal=_num(last["MACD Signal"]),
        macd_histogram=_num(last["MACD Histogram"]),
        last_macd_cross=_last_cross(macd_cross),
        bb_upper=_num(last["BB Upper"]),
        bb_lower=_num(last["BB Lower"]),
        bb_percent_b=_num(last["BB %B"]),
        atr=_num(last[f"ATR {ATR_PERIOD}"]),
        atr_pct=_num(last["ATR %"]),
        last_ma_cross=_last_cross(ma_cross),
        warnings=warnings,
    )
