# Financial Market Intelligence Platform

A Python analytics platform for historical Indian stock market (NSE) data:
returns, volatility, technical indicators, multi-stock comparison, correlation
and rule-based trend summaries, presented in a Streamlit dashboard.

> This is a historical analytics tool. It is **not** a trading bot and it does
> not predict future prices.

## Status

| Phase | Scope | Status |
|---|---|---|
| 1 | Foundation: environment, structure, data collection | ✅ Done |
| 2 | Returns, volatility, drawdown | ✅ Done |
| 3 | Technical indicators | ✅ Done |
| 4 | Comparison, correlation, trend analysis | ⏳ Next |
| 5 | Streamlit dashboard | — |
| 6 | Testing, docs, deployment | — |

## Quick start

Requires **Python 3.10 or newer** (developed on 3.13).

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # macOS / Linux
# .venv\Scripts\activate           # Windows (PowerShell or cmd)

# 2. Install dependencies
pip install --upgrade pip
pip install -r requirements.txt

# 3. Run the tests (offline tests only, then everything)
pytest -m "not network"
pytest

# 4. Fetch real data for a stock
python -m scripts.fetch_sample                    # RELIANCE.NS, 1 year, daily
python -m scripts.fetch_sample TCS 6mo 1wk        # any ticker / period / interval
```

## Project structure

```
financial-market-intelligence/
├── app.py                     # Streamlit entry point            (Phase 5)
├── pages/                     # Dashboard pages                  (Phase 5)
├── data/                      # Everything about getting prices
│   ├── market_data.py         #   Public API: get_price_history(), MarketDataService
│   ├── providers.py           #   Data sources (YFinanceProvider; add more later)
│   ├── data_cleaning.py       #   Cleaning + validation of OHLCV data
│   ├── cache.py               #   On-disk Parquet cache
│   └── exceptions.py          #   Data-layer error types
├── analysis/                  # Financial calculations
│   ├── returns.py             #   Simple/log/cumulative returns, CAGR      (Phase 2)
│   ├── risk.py                #   Volatility, drawdown, Sharpe ratio       (Phase 2)
│   ├── performance.py         #   summarize(): all metrics for one stock   (Phase 2)
│   ├── indicators.py          #   SMA, EMA, RSI, MACD, Bollinger, ATR      (Phase 3)
│   └── technical.py           #   add_indicators(), technical_snapshot()   (Phase 3)
├── visualization/             # Plotly chart builders            (Phase 5)
├── utils/
│   ├── config.py              # All settings in one place
│   └── helpers.py             # Ticker normalisation, small helpers
├── scripts/
│   ├── fetch_sample.py        # Manual check: download and describe a ticker
│   ├── analyze_stock.py       # Manual check: performance summary for a ticker
│   └── show_indicators.py     # Manual check: technical indicators for a ticker
├── tests/
│   ├── test_data_layer.py     # Unit tests (offline) + live tests (network)
│   ├── test_analysis.py       # Phase 2 analytics tests (offline)
│   └── test_indicators.py     # Phase 3 indicator tests
├── docs/PHASE_1_GUIDE.md      # What was built in Phase 1 and why
├── docs/PHASE_2_GUIDE.md      # Returns, volatility, drawdown explained
├── docs/PHASE_3_GUIDE.md      # Technical indicators explained
├── requirements.txt
├── pytest.ini / ruff.toml     # Test and lint settings
└── .gitignore
```

## Using the data layer

```python
from data.market_data import get_price_history

result = get_price_history("RELIANCE", period="1y", interval="1d")
df = result.data            # Open, High, Low, Close, Adj Close, Volume, Dividends, Stock Splits
print(result.start, result.end, result.from_cache, result.cleaning.notes)
```

Supported periods: `1mo 3mo 6mo 1y 2y 5y`. Intervals: `1d` (daily), `1wk` (weekly).
Plain NSE symbols get `.NS` added automatically; indices such as `^NSEI` are left as-is.

## Analysing a stock

```python
from data.market_data import get_price_history
from analysis.performance import summarize

print(summarize(get_price_history("RELIANCE", "1y", "1d")).to_frame())
```

Metrics: total return, CAGR, annualised volatility, Sharpe ratio (risk-free 5.5%,
set in `utils/config.py`), max drawdown with peak/trough/recovery dates, best and
worst day, share of positive days. All use `Adj Close`.

## Technical indicators

```python
from data.market_data import get_price_history
from analysis.technical import add_indicators, technical_snapshot

h = get_price_history("RELIANCE", "1y", "1d")
print(technical_snapshot(h).to_frame())   # where each indicator stands today
table = add_indicators(h.data)            # one row per bar, ready to chart
```

Indicators: SMA 20/50/200, EMA 20, RSI 14, MACD (12, 26, 9), Bollinger Bands
(20, 2), ATR 14, plus golden/death cross and MACD cross detection. They use
`Close`, which Yahoo already adjusts for splits and bonuses, so lines match the
candlestick chart. Settings live in `utils/config.py`.

## Data notes

- **Source:** Yahoo Finance via `yfinance`. It is free and unofficial, so it can
  rate-limit or change without notice. The provider layer is designed so a
  different source can be swapped in.
- **Corporate actions:** `Close` is the price actually traded. `Adj Close` is
  back-adjusted for dividends and splits. Return and volatility calculations use
  `Adj Close`; candlestick charts use raw OHLC.
- **Cleaning:** duplicate dates, rows without a close, impossible prices and
  zero-volume holiday placeholder bars are removed. Prices are never filled in
  or invented.
- **Cache:** downloads are stored in `.cache/` (git-ignored) for 6 hours (daily)
  or 24 hours (weekly).
