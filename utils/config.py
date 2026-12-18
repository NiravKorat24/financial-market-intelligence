"""
Central configuration for the Financial Market Intelligence Platform.

Every "magic value" (periods, intervals, cache settings, retry limits) lives
here so that the rest of the code never hard-codes them. To change behaviour,
change it in one place.
"""

from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
CACHE_DIR: Path = PROJECT_ROOT / ".cache" / "market_data"

# --------------------------------------------------------------------------- #
# Market settings
# --------------------------------------------------------------------------- #
# Yahoo Finance suffix for National Stock Exchange of India listings.
DEFAULT_EXCHANGE_SUFFIX: str = ".NS"
MARKET_TIMEZONE: str = "Asia/Kolkata"

# NSE regular trading session, Monday to Friday, India time (IST).
MARKET_OPEN_TIME: str = "09:15"
MARKET_CLOSE_TIME: str = "15:30"

# NSE's official closing price is a weighted average of the last 30 minutes,
# published a few minutes after 15:30, and Yahoo can take a while to pick it
# up. A bar only counts as final this many minutes after the close.
BAR_SETTLE_MINUTES: int = 30

# User-facing label -> yfinance "period" code.
PERIODS: dict[str, str] = {
    "1 Month": "1mo",
    "3 Months": "3mo",
    "6 Months": "6mo",
    "1 Year": "1y",
    "2 Years": "2y",
    "5 Years": "5y",
}

# User-facing label -> yfinance "interval" code.
INTERVALS: dict[str, str] = {
    "Daily": "1d",
    "Weekly": "1wk",
}

DEFAULT_PERIOD: str = "1y"
DEFAULT_INTERVAL: str = "1d"

# Columns every cleaned price DataFrame is guaranteed to have, in this order.
PRICE_COLUMNS: list[str] = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]

# Corporate-action columns kept for transparency (dividends, splits).
ACTION_COLUMNS: list[str] = ["Dividends", "Stock Splits"]

# --------------------------------------------------------------------------- #
# Caching
# --------------------------------------------------------------------------- #
# How long a cached download stays "fresh" before we fetch again (seconds).
CACHE_TTL_SECONDS: dict[str, int] = {
    "1d": 6 * 60 * 60,        # daily bars: refresh every 6 hours
    "1wk": 24 * 60 * 60,      # weekly bars: refresh once a day
}

# When you choose to see today's live (still forming) bar during market hours,
# a cached copy older than this is downloaded again (15 minutes).
LIVE_CACHE_TTL_SECONDS: int = 15 * 60

# --------------------------------------------------------------------------- #
# Network resilience
# --------------------------------------------------------------------------- #
MAX_RETRIES: int = 3            # attempts per request before giving up
RETRY_BACKOFF_SECONDS: float = 2.0  # wait 2s, 4s, 8s ... between attempts

# --------------------------------------------------------------------------- #
# Analytics (Phase 2)
# --------------------------------------------------------------------------- #
# Price column used for every return / volatility / drawdown calculation.
# Adj Close is back-adjusted for dividends and splits, so a split or dividend
# does not show up as a fake crash.
RETURNS_PRICE_COLUMN: str = "Adj Close"

# Trading bars in one year, used to annualise daily or weekly numbers.
# NSE trades roughly 248-252 days a year; 252 is the market convention.
PERIODS_PER_YEAR: dict[str, int] = {
    "1d": 252,
    "1wk": 52,
}

# Annual risk-free rate for the Sharpe ratio, as a decimal (0.055 = 5.5%).
# Approximates the Indian 91-day Treasury Bill yield (about 5.3-5.5% in late
# 2026, RBI auctions). Update it occasionally; it only affects the Sharpe ratio.
RISK_FREE_RATE: float = 0.055

# Window (in bars) for rolling volatility: 21 trading days is about one month.
ROLLING_VOLATILITY_WINDOW: int = 21

# Below this many calendar days, an annualised return (CAGR) is mostly
# extrapolation noise, so the summary flags it.
MIN_DAYS_FOR_ANNUALISED: int = 180

# --------------------------------------------------------------------------- #
# Technical indicators (Phase 3)
# --------------------------------------------------------------------------- #
# Price column for indicators. Yahoo's "Close" is already adjusted for splits
# and bonus issues (it is NOT adjusted for dividends). That matches what chart
# platforms such as TradingView show by default, so indicator lines will sit
# on top of the raw candlesticks in Phase 5 without a gap.
INDICATOR_PRICE_COLUMN: str = "Close"

# Simple moving averages shown in the snapshot: short, medium and long term.
SMA_WINDOWS: tuple[int, ...] = (20, 50, 200)
EMA_WINDOW: int = 20

# Relative Strength Index (J. Welles Wilder, 1978).
RSI_PERIOD: int = 14
RSI_OVERBOUGHT: float = 70.0
RSI_OVERSOLD: float = 30.0

# MACD (Gerald Appel): fast EMA, slow EMA, signal-line EMA.
MACD_FAST: int = 12
MACD_SLOW: int = 26
MACD_SIGNAL: int = 9

# Bollinger Bands (John Bollinger): SMA window and band width in std devs.
BOLLINGER_WINDOW: int = 20
BOLLINGER_NUM_STD: float = 2.0

# Average True Range (Wilder): average size of a bar's full range.
ATR_PERIOD: int = 14

# Moving averages used for golden cross / death cross detection.
CROSS_FAST_SMA: int = 50
CROSS_SLOW_SMA: int = 200

# --------------------------------------------------------------------------- #
# Comparison, correlation and trend summaries (Phase 4)
# --------------------------------------------------------------------------- #
# Benchmark for beta and "did this stock beat the market?". ^NSEI = NIFTY 50.
BENCHMARK_TICKER: str = "^NSEI"

# Starting value when several price lines are rebased onto one chart.
NORMALIZE_BASE: float = 100.0

# Comparing stocks needs enough shared dates to mean anything.
MIN_COMMON_BARS: int = 20

# Rolling correlation window: 63 trading days is about one quarter.
ROLLING_CORRELATION_WINDOW: int = 63

# Words for the size of a correlation coefficient (absolute value, lower bound).
# Checked from the top down: |r| >= 0.7 is "strong", >= 0.4 "moderate", and so on.
CORRELATION_STRENGTH: tuple[tuple[float, str], ...] = (
    (0.7, "strong"),
    (0.4, "moderate"),
    (0.2, "weak"),
    (0.0, "very weak / none"),
)

# Trend summary: how many bars back to measure the slope of the SMA 50, and
# how much it must have moved (as a fraction) to count as rising or falling.
TREND_SLOPE_LOOKBACK: int = 20
TREND_SLOPE_FLAT_BAND: float = 0.01

# Trend score is the average of the available signals, from -1 to +1.
# Labels are checked from the top down; the first threshold met wins.
TREND_LABELS: tuple[tuple[float, str], ...] = (
    (0.6, "Strong uptrend"),
    (0.2, "Uptrend"),
    (-0.2, "Sideways / mixed"),
    (-0.6, "Downtrend"),
    (-1.0, "Strong downtrend"),
)
# A trend label needs at least this many signals with enough history behind them.
TREND_MIN_SIGNALS: int = 3

# --------------------------------------------------------------------------- #
# Dashboard (Phase 5)
# --------------------------------------------------------------------------- #
# Stocks offered in the dashboard's pickers. You can still type any NSE symbol.
POPULAR_TICKERS: tuple[str, ...] = (
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "BHARTIARTL",
    "ITC", "LT", "HINDUNILVR", "AXISBANK", "KOTAKBANK", "MARUTI", "SUNPHARMA",
    "TATAMOTORS", "WIPRO", "^NSEI",
)
DEFAULT_COMPARE_TICKERS: tuple[str, ...] = ("RELIANCE", "TCS", "HDFCBANK", "INFY")

# The comparison page draws one colour per stock; 6 + the benchmark keeps every
# line distinguishable (see visualization/theme.py).
MAX_COMPARE_TICKERS: int = 6

# Indicators need history before the first bar you look at (SMA 200 needs 200
# bars). The dashboard downloads this longer period, computes indicators on it,
# then shows only the period you chose, so the lines start at the left edge.
INDICATOR_WARMUP_PERIOD: dict[str, dict[str, str]] = {
    "1d": {"1mo": "1y", "3mo": "2y", "6mo": "2y", "1y": "2y", "2y": "5y", "5y": "5y"},
    "1wk": {"1mo": "5y", "3mo": "5y", "6mo": "5y", "1y": "5y", "2y": "5y", "5y": "5y"},
}

# How long Streamlit keeps a downloaded result in memory (seconds). The disk
# cache in data/cache.py sits underneath this.
DASHBOARD_CACHE_TTL_SECONDS: int = 15 * 60

# --------------------------------------------------------------------------- #
# Strategy lab (backtesting)
# --------------------------------------------------------------------------- #
# Money the simulated account starts with, in rupees.
BACKTEST_DEFAULT_CAPITAL: float = 100_000.0

# Statutory charges on an NSE equity *delivery* trade, as fractions of the
# trade value. These are set by the government, SEBI and NSE, not by your
# broker, so every broker charges them. They change from time to time (budgets
# revise STT, NSE revises its fee), so check your broker's charges page:
#   STT                0.1% on buy and on sell          (delivery)
#   NSE transaction    0.00297% on buy and sell
#   SEBI turnover fee  Rs 10 per crore = 0.0001%
#   Stamp duty         0.015% on buy only               (delivery)
#   GST                18% on brokerage + transaction + SEBI fees
#   DP charge          about Rs 15.34 (incl. GST) per stock, on each day you sell
NSE_DELIVERY_CHARGES: dict[str, float] = {
    "stt_rate": 0.001,
    "exchange_rate": 0.0000297,
    "sebi_rate": 0.000001,
    "stamp_rate_buy": 0.00015,
    "gst_rate": 0.18,
    "dp_charge_per_sell": 15.34,
}

# Brokerage presets for the strategy lab: (rate of trade value, cap per order in Rs).
# Discount brokers charge nothing for delivery; full-service brokers often
# charge a percentage with no cap.
BROKERAGE_PRESETS: dict[str, tuple[float, float | None]] = {
    "Discount broker (Rs 0 delivery)": (0.0, None),
    "Full-service broker (0.3%)": (0.003, None),
}

# Default slippage: how much worse than the open price an order fills, in
# basis points (1 bp = 0.01%). Liquid NIFTY 50 stocks: a few bp.
BACKTEST_DEFAULT_SLIPPAGE_BPS: float = 5.0
