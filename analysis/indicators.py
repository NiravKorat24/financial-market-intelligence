"""
Technical indicators: moving averages, RSI, MACD, Bollinger Bands, ATR.

Phase 2 summarised a whole period in a few numbers. Indicators are different:
they produce a value for *every* bar, so you can draw them on a chart and see
how momentum, trend and volatility change over time.

Rules every function here follows:

* Input is a pandas Series (or a DataFrame for ATR) indexed by date, normally
  the "Close" column from the data layer.
* Output has exactly the same index and length as the input, so it lines up
  with the price chart bar for bar.
* The first few values are NaN ("warm-up"). An indicator that needs 14 bars
  of history cannot honestly have a value on bar 3, so we don't invent one.
* Missing prices inside the input are refused, not silently filled.

These are descriptions of past prices. None of them predicts the future.
"""

import numpy as np
import pandas as pd

from utils.config import (
    ATR_PERIOD,
    BOLLINGER_NUM_STD,
    BOLLINGER_WINDOW,
    MACD_FAST,
    MACD_SIGNAL,
    MACD_SLOW,
    RSI_PERIOD,
)


# --------------------------------------------------------------------------- #
# Input checks and the shared smoothing engine
# --------------------------------------------------------------------------- #
def _check_series(values: pd.Series, name: str = "prices") -> pd.Series:
    """Refuse anything that is not a gap-free numeric Series."""
    if not isinstance(values, pd.Series):
        raise TypeError(f"{name} must be a pandas Series.")
    if values.empty:
        raise ValueError(f"{name} is empty.")
    if values.isna().any():
        raise ValueError(
            f"{name} contains missing values. Clean the data first "
            "(the data layer already does this); indicators never fill gaps."
        )
    return values.astype(float)


def _check_window(window: int, name: str = "window") -> None:
    if not isinstance(window, (int, np.integer)) or window < 1:
        raise ValueError(f"{name} must be a positive whole number, got {window!r}.")


def _seeded_smoothing(values: pd.Series, period: int, alpha: float) -> pd.Series:
    """
    Exponential smoothing that starts from a simple average.

        seed   = mean of the first `period` valid values
        S_t    = alpha * x_t + (1 - alpha) * S_{t-1}      for every later bar

    Both the EMA (alpha = 2 / (period + 1)) and Wilder's smoothing used by RSI
    and ATR (alpha = 1 / period) are this same recipe with a different alpha.
    Seeding with an SMA (instead of starting from the very first price) is the
    textbook method and matches TradingView and most charting platforms.

    Leading NaNs are allowed (the MACD signal line smooths a series that
    starts with a warm-up), but there must be no gaps after the first value.
    """
    arr = values.to_numpy(dtype=float)
    out = np.full(len(arr), np.nan)

    valid = np.flatnonzero(~np.isnan(arr))
    if len(valid) == 0:
        return pd.Series(out, index=values.index)
    first = valid[0]
    if np.isnan(arr[first:]).any():
        raise ValueError("Series has gaps after its first value; cannot smooth it.")

    seed_at = first + period - 1
    if seed_at >= len(arr):                      # not enough data yet: all NaN
        return pd.Series(out, index=values.index)

    out[seed_at] = arr[first:seed_at + 1].mean()
    for i in range(seed_at + 1, len(arr)):
        out[i] = alpha * arr[i] + (1 - alpha) * out[i - 1]
    return pd.Series(out, index=values.index)


# --------------------------------------------------------------------------- #
# Moving averages
# --------------------------------------------------------------------------- #
def sma(prices: pd.Series, window: int) -> pd.Series:
    """
    Simple moving average: the plain average of the last `window` closes.

        SMA_t = (P_t + P_{t-1} + ... + P_{t-window+1}) / window

    Every bar in the window counts equally, so the SMA is smooth but slow to
    react. The first window-1 values are NaN.
    """
    prices = _check_series(prices)
    _check_window(window)
    return prices.rolling(window).mean().rename(f"SMA {window}")


def ema(prices: pd.Series, window: int) -> pd.Series:
    """
    Exponential moving average: recent prices count more than old ones.

        alpha  = 2 / (window + 1)          (window 20 -> alpha ~ 0.095)
        EMA_t  = alpha * P_t + (1 - alpha) * EMA_{t-1}

    Seeded with the SMA of the first `window` prices. Because each new price
    gets a weight of alpha, the EMA turns faster than an SMA of the same length.
    """
    prices = _check_series(prices)
    _check_window(window)
    return _seeded_smoothing(prices, window, 2 / (window + 1)).rename(f"EMA {window}")


# --------------------------------------------------------------------------- #
# Momentum: RSI and MACD
# --------------------------------------------------------------------------- #
def rsi(prices: pd.Series, period: int = RSI_PERIOD) -> pd.Series:
    """
    Relative Strength Index (Wilder), a 0-100 gauge of recent up vs down moves.

        change   = P_t - P_{t-1}
        gain     = change if positive else 0
        loss     = -change if negative else 0
        avg gain = Wilder-smoothed gains (alpha = 1/period, seeded with a mean)
        avg loss = same for losses
        RS       = avg gain / avg loss
        RSI      = 100 - 100 / (1 + RS)

    Readings: above 70 is traditionally "overbought" (it has risen fast),
    below 30 "oversold". In a strong trend RSI can stay above 70 for weeks,
    so it describes momentum; it is not a sell signal on its own.

    Needs period + 1 prices (period changes) for the first value. Only gains
    -> 100; only losses -> 0; a completely flat window -> NaN (undefined).
    """
    prices = _check_series(prices)
    _check_window(period, "period")
    change = prices.diff()                       # first value NaN: no previous bar
    gains = change.clip(lower=0)
    losses = -change.clip(upper=0)

    alpha = 1 / period
    avg_gain = _seeded_smoothing(gains, period, alpha)
    avg_loss = _seeded_smoothing(losses, period, alpha)

    with np.errstate(divide="ignore", invalid="ignore"):
        rs = avg_gain / avg_loss
        values = 100 - 100 / (1 + rs)
    # avg_loss == 0: rs is +inf (-> 100 above, correct) or 0/0 = NaN (flat: keep NaN).
    return values.rename(f"RSI {period}")


def macd(prices: pd.Series, fast: int = MACD_FAST, slow: int = MACD_SLOW,
         signal: int = MACD_SIGNAL) -> pd.DataFrame:
    """
    Moving Average Convergence Divergence.

        MACD line   = EMA(fast) - EMA(slow)          (default 12 and 26)
        Signal line = EMA(signal) of the MACD line   (default 9)
        Histogram   = MACD line - Signal line

    MACD above 0: the short-term average is above the long-term one (upward
    momentum). The histogram shows whether that gap is widening or shrinking.
    MACD crossing its signal line is the classic "momentum shift" marker.

    Warm-up: MACD needs `slow` bars; the signal line needs slow + signal - 1.
    Returns a DataFrame with columns MACD, MACD Signal, MACD Histogram.
    """
    prices = _check_series(prices)
    _check_window(fast, "fast")
    _check_window(slow, "slow")
    _check_window(signal, "signal")
    if fast >= slow:
        raise ValueError("fast must be shorter than slow.")

    line = ema(prices, fast) - ema(prices, slow)
    signal_line = _seeded_smoothing(line, signal, 2 / (signal + 1))
    return pd.DataFrame({
        "MACD": line,
        "MACD Signal": signal_line,
        "MACD Histogram": line - signal_line,
    })


# --------------------------------------------------------------------------- #
# Volatility: Bollinger Bands and ATR
# --------------------------------------------------------------------------- #
def bollinger_bands(prices: pd.Series, window: int = BOLLINGER_WINDOW,
                    num_std: float = BOLLINGER_NUM_STD) -> pd.DataFrame:
    """
    Bollinger Bands: a moving average with a volatility envelope around it.

        middle = SMA(window)
        sigma  = standard deviation of the last `window` closes (population, ddof=0,
                 as John Bollinger specifies)
        upper  = middle + num_std * sigma
        lower  = middle - num_std * sigma
        %B     = (P - lower) / (upper - lower)   0 = on lower band, 1 = on upper
        width  = (upper - lower) / middle        narrow = calm ("squeeze")

    Bands widen when prices swing and narrow when they are quiet. A close
    outside the bands is unusual relative to the last month, not a forecast.
    If all closes in a window are equal the bands collapse and %B is NaN.
    """
    prices = _check_series(prices)
    _check_window(window)
    if num_std <= 0:
        raise ValueError("num_std must be positive.")

    middle = prices.rolling(window).mean()
    sigma = prices.rolling(window).std(ddof=0)
    upper = middle + num_std * sigma
    lower = middle - num_std * sigma
    band = (upper - lower).replace(0, np.nan)
    return pd.DataFrame({
        "BB Middle": middle,
        "BB Upper": upper,
        "BB Lower": lower,
        "BB %B": (prices - lower) / band,
        "BB Width": (upper - lower) / middle,
    })


def true_range(ohlc: pd.DataFrame) -> pd.Series:
    """
    True range of each bar: the full distance the price covered, gaps included.

        TR_t = max(High_t - Low_t, |High_t - Close_{t-1}|, |Low_t - Close_{t-1}|)

    Plain High - Low misses overnight gaps (e.g. a stock closes at 100 and opens
    at 110 after results). The first bar has no previous close, so TR = High - Low.
    """
    if not isinstance(ohlc, pd.DataFrame):
        raise TypeError("ohlc must be a pandas DataFrame with High, Low, Close.")
    missing = {"High", "Low", "Close"} - set(ohlc.columns)
    if missing:
        raise ValueError(f"ohlc is missing columns: {sorted(missing)}")
    high = _check_series(ohlc["High"], "High")
    low = _check_series(ohlc["Low"], "Low")
    close = _check_series(ohlc["Close"], "Close")

    prev_close = close.shift(1)
    ranges = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1)
    return ranges.max(axis=1, skipna=True).rename("True Range")


def atr(ohlc: pd.DataFrame, period: int = ATR_PERIOD) -> pd.Series:
    """
    Average True Range (Wilder): the typical size of one bar's move, in rupees.

        ATR = Wilder-smoothed true range (alpha = 1/period, seeded with a mean)

    ATR 25 on a Rs 1,250 stock means a typical day spans about Rs 25 (2%).
    It measures how much the price moves, not which direction.
    """
    _check_window(period, "period")
    tr = true_range(ohlc)
    return _seeded_smoothing(tr, period, 1 / period).rename(f"ATR {period}")


# --------------------------------------------------------------------------- #
# Crossovers
# --------------------------------------------------------------------------- #
def crossovers(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """
    Dates where `fast` crosses `slow`: +1 = crossed above, -1 = crossed below.

    "Above" means strictly greater. A cross is only counted when both lines
    have a value on the bar and on the bar before it, so the NaN warm-up period
    never produces a fake cross. Returns only the crossing dates (often empty).

    Typical uses: SMA 50 crossing SMA 200 ("golden cross" +1 / "death cross" -1)
    and MACD crossing its signal line.
    """
    if not isinstance(fast, pd.Series) or not isinstance(slow, pd.Series):
        raise TypeError("fast and slow must be pandas Series.")
    if not fast.index.equals(slow.index):
        raise ValueError("fast and slow must share the same index.")

    both = fast.notna() & slow.notna()
    above = (fast > slow) & both
    usable = both & both.shift(1, fill_value=False)
    changed = usable & (above != above.shift(1, fill_value=False))
    return above[changed].map({True: 1, False: -1}).astype(int).rename("Cross")
