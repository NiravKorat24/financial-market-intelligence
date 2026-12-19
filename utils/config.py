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
FUNDAMENTALS_CACHE_DIR: Path = PROJECT_ROOT / ".cache" / "fundamentals"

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

# Weekday trading holidays on NSE (the exchange is shut all day), with the
# official source. NSE publishes next year's list in mid-December; add it here
# when it is out. For a year that is missing, the app still knows weekends but
# says that it has no holiday list for that year.
NSE_HOLIDAYS: dict[str, str] = {
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Muharram",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali-Balipratipada",
    "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2026-12-25": "Christmas",
}
NSE_HOLIDAY_YEARS: tuple[int, ...] = (2026,)
NSE_HOLIDAYS_SOURCE: str = "NSE circular 212/2025 (12 Dec 2025), trading holidays 2026"

# Yahoo Finance shows NSE prices with this delay (it reports
# exchangeDataDelayedBy = 15, "Delayed Quote"). So a bar taken during market
# hours is DELAYED, never live.
QUOTE_DELAY_MINUTES: int = 15

# --------------------------------------------------------------------------- #
# Caching
# --------------------------------------------------------------------------- #
# How long a cached download stays "fresh" before we fetch again (seconds).
CACHE_TTL_SECONDS: dict[str, int] = {
    "1d": 6 * 60 * 60,        # daily bars: refresh every 6 hours
    "1wk": 24 * 60 * 60,      # weekly bars: refresh once a day
}

# Company fundamentals (statements, ratios) change a few times a year, when
# results are published. One day is plenty.
FUNDAMENTALS_CACHE_TTL_SECONDS: int = 24 * 60 * 60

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

# Annual risk-free rate for the Sharpe ratio, as a decimal (0.061 = 6.1%).
# The Indian 91-day Treasury Bill cut-off yield: 6.1342% at the RBI auction of
# 16 Dec 2026. T-bill yields move with RBI policy, so update this (and the
# as-of date below) every few months. It only affects Sharpe and Sortino.
RISK_FREE_RATE: float = 0.061
RISK_FREE_RATE_SOURCE: str = "91-day T-bill cut-off yield, RBI auction"
RISK_FREE_RATE_AS_OF: str = "2026-12-16"

# --------------------------------------------------------------------------- #
# Strategy lab (backtesting)
# --------------------------------------------------------------------------- #
# Money the simulated account starts with, in rupees.
BACKTEST_DEFAULT_CAPITAL: float = 100_000.0

# Statutory charges on an NSE equity *delivery* trade, as fractions of the
# trade value. These are set by the government, SEBI and NSE, not by your
# broker, so every broker charges them. They change from time to time (budgets
# revise STT, NSE revises its fee), so each rate carries where it came from
# and when it was last checked:
#   STT                0.1% on buy and on sell          (delivery)
#   NSE transaction    0.00307% on buy and sell         (since 1 Mar 2026)
#   SEBI turnover fee  Rs 10 per crore = 0.0001%
#   Stamp duty         0.015% on buy only               (delivery)
#   GST                18% on brokerage + transaction + SEBI fees
#   DP charge          about Rs 15.34 (incl. GST) per stock, on each day you sell
# These are TODAY's rates. Backtests use NSE_TRANSACTION_FEE_HISTORY below so a
# trade in 2024 pays the fee that was in force in 2024.
NSE_DELIVERY_CHARGES: dict[str, float] = {
    "stt_rate": 0.001,
    "exchange_rate": 0.0000307,
    "sebi_rate": 0.000001,
    "stamp_rate_buy": 0.00015,
    "gst_rate": 0.18,
    "dp_charge_per_sell": 15.34,
}
CHARGES_SOURCE: str = "zerodha.com/charges (equity delivery column)"
CHARGES_SOURCE_URL: str = "https://zerodha.com/charges"
CHARGES_LAST_VERIFIED: str = "2026-12-18"

# NSE cash-market transaction fee over time: (in force from, rate, source).
# Earlier rows only matter for backtests that trade before the later dates.
# A trade before the first date uses the first rate, and the backtest says so.
NSE_TRANSACTION_FEE_HISTORY: tuple[tuple[str, float, str], ...] = (
    ("2023-04-01", 0.0000325, "Zerodha bulletin, 3 Apr 2023 (was 0.00345%)"),
    ("2024-04-01", 0.0000322, "Zerodha bulletin, 15 Mar 2024"),
    ("2024-10-01", 0.0000297, "Zerodha bulletin, 28 Sep 2024 (SEBI true-to-label rule)"),
    ("2026-03-01", 0.0000307, "NSE circular NSE/FA/73061, 27 Feb 2026"),
)

# An order bigger than this share of the bar's traded volume would probably
# move the price in real life. The backtest still fills it, but warns.
BACKTEST_MAX_VOLUME_SHARE: float = 0.05

# --------------------------------------------------------------------------- #
# Strategy validation (Stage 6)
# --------------------------------------------------------------------------- #
# Share of the test period used as "in-sample"; the rest is out-of-sample.
# 70/30 is a common convention, not a rule.
VALIDATION_DEFAULT_SPLIT: float = 0.7
# Values tried per parameter in the sensitivity grid and walk-forward search.
# 8 x 8 = 64 backtests, a few seconds on 5 years of daily bars.
VALIDATION_GRID_POINTS: int = 8
# Fewest bars each in-sample / out-of-sample part may have.
VALIDATION_MIN_BARS: int = 40
# Default walk-forward windows, in years of bars (converted with PERIODS_PER_YEAR).
WALK_FORWARD_TRAIN_YEARS: float = 2.0
WALK_FORWARD_TEST_YEARS: float = 0.5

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

# Window (in bars) for rolling volatility: 21 trading days is about one month.
ROLLING_VOLATILITY_WINDOW: int = 21

# Below this many calendar days, an annualised return (CAGR) is mostly
# extrapolation noise, so the summary flags it.
MIN_DAYS_FOR_ANNUALISED: int = 180

# --------------------------------------------------------------------------- #
# Fundamental analysis (Stage 2)
# --------------------------------------------------------------------------- #
# Thresholds for the rule-based notes on the Fundamentals tab. They are common
# rules of thumb, not standards: change them here and every note follows.
FUNDAMENTAL_RULES: dict[str, float] = {
    "high_roe": 0.15,               # ROE at or above 15% counts as "relatively high"
    "high_debt_to_equity": 1.0,     # debt at least equal to equity
    "low_debt_to_equity": 0.3,
    "low_current_ratio": 1.0,       # current liabilities exceed current assets
    "low_interest_coverage": 2.0,   # EBIT covers interest less than twice
    "low_cash_conversion": 0.8,     # operating cash flow under 80% of net income
    "high_growth": 0.15,            # revenue and profit both up 15% or more
}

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
    "TMPV", "WIPRO", "^NSEI",
)
# Tata Motors demerged in October 2025: TATAMOTORS no longer trades. TMPV is
# Tata Motors Passenger Vehicles and TMCV is Tata Motors (commercial vehicles).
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
# Data source (Phase 6)
# --------------------------------------------------------------------------- #
# Environment variable that picks where the dashboard gets prices from:
#   unset or "yahoo"  -> live Yahoo Finance data (normal use)
#   "sample"          -> made-up but realistic prices, no internet needed
# The sample source is used by the offline dashboard tests and in CI, and is a
# fallback for demos if Yahoo blocks the server the app is deployed on.
DATA_SOURCE_ENV_VAR: str = "FMI_DATA_SOURCE"

# Calendar days covered by each period code, for the sample provider.
PERIOD_DAYS: dict[str, int] = {
    "1mo": 31, "3mo": 92, "6mo": 183, "1y": 365, "2y": 730, "5y": 1826, "10y": 3652,
}

# --------------------------------------------------------------------------- #
# Stock list: every NSE and BSE stock (stock finder)
# --------------------------------------------------------------------------- #
# A list of every listed stock ships with the project (data/stock_list.csv) so
# the pickers can offer all of them, with no account, key or internet needed.
# It comes from Yahoo Finance's free stock screener: the same source as the
# prices, so every symbol in it can be downloaded. Refresh it with
#   python -m scripts.update_stock_list
# or the "Refresh list" button on the Find stocks page.
STOCK_LIST_PATH: Path = PROJECT_ROOT / "data" / "stock_list.csv"
# A refreshed copy made from the dashboard goes here (not committed to git).
STOCK_LIST_CACHE_PATH: Path = PROJECT_ROOT / ".cache" / "stock_list.csv"

# Yahoo's exchange codes for the screener, and the name shown in the app.
STOCK_EXCHANGES: dict[str, str] = {"NSI": "NSE", "BSE": "BSE"}

# Yahoo returns at most 250 rows per screener request, so the list is fetched
# in pages of this size (NSE needs about 15 requests, BSE about 21).
SCREENER_PAGE_SIZE: int = 250

# Indices offered next to the stocks (Yahoo symbol -> display name).
MARKET_INDICES: dict[str, str] = {
    "^NSEI": "NIFTY 50",
    "^NSEBANK": "NIFTY Bank",
    "^CNXIT": "NIFTY IT",
    "^BSESN": "BSE SENSEX",
}

# Most rows a stock-finder search shows at once.
STOCK_SEARCH_LIMIT: int = 50

# --------------------------------------------------------------------------- #
# Market snapshot and stock screener (Stage 3)
# --------------------------------------------------------------------------- #
# Quotes for every NSE stock (price, change, market cap, P/E, P/B, ...) come
# from Yahoo's screener in about 30 small requests and are kept this long.
SNAPSHOT_CACHE_DIR: Path = PROJECT_ROOT / ".cache" / "snapshot"
SNAPSHOT_TTL_SECONDS: int = 30 * 60

# Yahoo's sector names. One screener query per sector tells us each stock's
# sector (the plain quote rows do not include it).
YAHOO_SECTORS: tuple[str, ...] = (
    "Basic Materials", "Communication Services", "Consumer Cyclical",
    "Consumer Defensive", "Energy", "Financial Services", "Healthcare",
    "Industrials", "Real Estate", "Technology", "Utilities",
)

# Technical filters need a year of daily prices per stock, downloaded in a
# batch. These are the universe sizes offered (largest NSE stocks by market
# value). 250 takes about 30 seconds the first time, then comes from cache.
SCREENER_UNIVERSES: tuple[int, ...] = (100, 250, 500)
SCREENER_DEFAULT_UNIVERSE: int = 250

# Market-cap bands. SEBI's rule (circular SEBI/HO/IMD/DF3/CIR/P/2017/114,
# used by AMFI's half-yearly list): large cap = companies ranked 1-100 by
# full market capitalisation, mid cap = 101-250, small cap = 251 and below.
# AMFI ranks on the six-month average market cap across exchanges; we rank on
# Yahoo's current market cap, so a stock near a boundary can land on the
# other side. The app says so wherever the bands are shown.
MARKET_CAP_BAND_RANKS: dict[str, tuple[int, int | None]] = {
    "Large cap": (1, 100),
    "Mid cap": (101, 250),
    "Small cap": (251, None),
}
MARKET_CAP_BAND_SOURCE: str = (
    "SEBI categorisation (circular dated 6 Oct 2017): large = top 100 by market "
    "cap, mid = 101-250, small = 251+. Ranked here on Yahoo's current market cap, "
    "not AMFI's six-month average, so stocks near a boundary may differ from "
    "AMFI's list."
)

# Your own files (saved screens; later the portfolio). Never committed to git.
USER_DATA_DIR: Path = PROJECT_ROOT / "user_data"
SAVED_SCREENS_PATH: Path = USER_DATA_DIR / "saved_screens.json"

# --------------------------------------------------------------------------- #
# Market overview (Stage 4)
# --------------------------------------------------------------------------- #
# Headline indices on the overview (Yahoo symbol -> name). All checked on
# Yahoo on 18 Dec 2026 with a full year of daily closes.
OVERVIEW_INDICES: dict[str, str] = {
    "^NSEI": "NIFTY 50",
    "^BSESN": "BSE SENSEX",
    "^NSEBANK": "NIFTY Bank",
    "^NSEMDCP50": "NIFTY Midcap 50",
    "^INDIAVIX": "India VIX",
}
# India VIX is a volatility index (expected NIFTY swings), not a price: a rise
# means the options market expects bigger moves, not that stocks went up.
VOLATILITY_INDICES: tuple[str, ...] = ("^INDIAVIX",)

# NSE sector indices with a full daily history on Yahoo (18 Dec 2026). Others
# (NIFTY Media, Healthcare, Oil and Gas, Private Bank, Consumer Durables)
# return a single bar on Yahoo, so they are left out rather than shown with
# made-up history.
SECTOR_INDICES: dict[str, str] = {
    "^CNXIT": "IT",
    "^NSEBANK": "Bank",
    "NIFTY_FIN_SERVICE.NS": "Financial Services",
    "^CNXPSUBANK": "PSU Bank",
    "^CNXPHARMA": "Pharma",
    "^CNXAUTO": "Auto",
    "^CNXFMCG": "FMCG",
    "^CNXENERGY": "Energy",
    "^CNXMETAL": "Metal",
    "^CNXREALTY": "Realty",
    "^CNXINFRA": "Infrastructure",
    "^CNXPSE": "PSE",
    "^CNXCONSUM": "Consumption",
    "^CNXMNC": "MNC",
}

# Movers and Yahoo-sector moves look at the largest companies only, so an
# illiquid stock's one-trade jump doesn't top the list.
MOVERS_UNIVERSE: int = 500
MOVERS_COUNT: int = 10
# Trend breadth (% above 50/200-day averages) uses the screener's price panel.
TREND_BREADTH_UNIVERSE: int = 250

# --------------------------------------------------------------------------- #
# Portfolio (Stage 5)
# --------------------------------------------------------------------------- #
# Your transactions, in one SQLite file next to the saved screens. user_data/
# is in .gitignore, so it is never committed. Sample mode uses its own file,
# so made-up trades never mix with real ones.
PORTFOLIO_DB_PATH: Path = USER_DATA_DIR / "portfolio.sqlite"
PORTFOLIO_SAMPLE_DB_PATH: Path = USER_DATA_DIR / "portfolio_sample.sqlite"
