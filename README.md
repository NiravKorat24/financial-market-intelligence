# Financial Market Intelligence Platform

A Python analytics platform for historical Indian stock market (NSE) data:
returns, volatility, technical indicators, multi-stock comparison, correlation
and rule-based trend summaries, presented in a Streamlit dashboard.

> This is a historical analytics tool. It is **not** a trading bot and it does
> not predict future prices.



## Quick start

Requires **Python 3.11 or newer** (CI tests 3.12 and 3.13).

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # macOS / Linux
# .venv\Scripts\activate           # Windows (PowerShell or cmd)

# 2. Install dependencies (app + test and lint tools)
pip install --upgrade pip
pip install -r requirements-dev.txt

# 3. Run the tests (offline tests only, then everything, then with coverage)
pytest -m "not network"
pytest
pytest -m "not network" --cov

# 4. Start the dashboard (opens http://localhost:8501; Ctrl+C to stop)
streamlit run app.py

# 5. Or fetch real data for a stock from the command line
python -m scripts.fetch_sample                    # RELIANCE.NS, 1 year, daily
python -m scripts.fetch_sample TCS 6mo 1wk        # any ticker / period / interval
```

## Project structure

```
financial-market-intelligence/
├── app.py                     # Streamlit entry point: sidebar + page list   (Phase 5)
├── pages/                     # Dashboard pages                              (Phase 5)
│   ├── home.py                #   Market overview: indices, sectors, breadth, movers
│   ├── stock_analysis.py      #   Candlesticks, indicators, trend reading
│   ├── risk_returns.py        #   Drawdown, volatility, return distribution
│   ├── compare.py             #   Growth of 100, correlation, beta
│   ├── portfolio.py           #   Your transactions, holdings, FIFO P&L, XIRR (Stage 5)
│   ├── find_stocks.py         #   Stock screener + search every NSE/BSE stock
│   └── strategy_lab.py        #   Backtest a trading rule vs buy and hold (Strategy lab)
├── dashboard/                 # Streamlit glue: cached loaders, sidebar, errors (Phase 5)
│   ├── data.py                #   Cached data loaders
│   ├── ui.py                  #   Shared sidebar + design components (page_header, badge, card)
│   └── style.py               #   Design-system CSS: cards, hover, page transitions
├── data/                      # Everything about getting prices
│   ├── market_data.py         #   Public API: get_price_history(), MarketDataService
│   ├── providers.py           #   Data sources (YFinanceProvider; add more later)
│   ├── sample_provider.py     #   Made-up prices for offline tests/demos     (Phase 6)
│   ├── stock_list.py          #   Every NSE + BSE-only stock: load, refresh, search
│   ├── market_snapshot.py     #   Quotes for every NSE stock + batch price panel (Stage 3)
│   ├── stock_list.csv         #   The list itself (5,808 stocks, from Yahoo)
│   ├── data_cleaning.py       #   Cleaning + validation of OHLCV data
│   ├── cache.py               #   On-disk Parquet cache
│   └── exceptions.py          #   Data-layer error types
├── analysis/                  # Financial calculations
│   ├── returns.py             #   Simple/log/cumulative returns, CAGR      (Phase 2)
│   ├── risk.py                #   Volatility, drawdown, Sharpe, Sortino, Calmar
│   ├── performance.py         #   summarize(): all metrics for one stock   (Phase 2)
│   ├── indicators.py          #   SMA, EMA, RSI, MACD, Bollinger, ATR      (Phase 3)
│   ├── technical.py           #   add_indicators(), technical_snapshot()   (Phase 3)
│   ├── comparison.py          #   Align, normalise, compare stocks         (Phase 4)
│   ├── correlation.py         #   Correlation matrix, rolling corr, beta   (Phase 4)
│   ├── trend.py               #   trend_summary(): rule-based trend label  (Phase 4)
│   ├── screener.py            #   Filters: pass / fail / unknown, presets  (Stage 3)
│   ├── market_overview.py     #   Index returns, breadth, movers           (Stage 4)
│   ├── strategies.py          #   Trading rules -> 1/0 positions           (Strategy lab)
│   ├── backtest.py            #   Backtest engine, NSE costs, metrics      (Strategy lab)
│   └── validation.py          #   Out-of-sample, sensitivity, walk-forward (Stage 6)
├── portfolio/                 # Portfolio tracking                           (Stage 5)
│   ├── models.py              #   Transaction, Lot, ClosedTrade, validation
│   ├── transactions.py        #   SQLite store in user_data/ (git-ignored)
│   ├── engine.py              #   FIFO replay, holdings, value over time
│   └── metrics.py             #   XIRR, NIFTY comparison, time-weighted return
├── visualization/             # Plotly charts, no Streamlit inside           (Phase 5)
│   ├── charts.py              #   price_chart, drawdown, growth, heatmap ...
│   └── theme.py               #   Light/dark palettes, stable colour per stock
├── utils/
│   ├── config.py              # All settings in one place
│   ├── market_hours.py        # NSE hours, is a bar finished yet       (Phase 5)
│   └── helpers.py             # Ticker normalisation, small helpers
├── scripts/
│   ├── fetch_sample.py        # Manual check: download and describe a ticker
│   ├── analyze_stock.py       # Manual check: performance summary for a ticker
│   ├── show_indicators.py     # Manual check: technical indicators for a ticker
│   ├── compare_stocks.py      # Manual check: compare tickers vs NIFTY 50
│   └── update_stock_list.py   # Re-download data/stock_list.csv from Yahoo
├── tests/
│   ├── test_data_layer.py     # Unit tests (offline) + live tests (network)
│   ├── test_analysis.py       # Phase 2 analytics tests (offline)
│   ├── test_indicators.py     # Phase 3 indicator tests
│   ├── test_comparison.py     # Phase 4 comparison/correlation/trend tests
│   ├── test_market_hours.py   # Phase 5 live-bar handling and cache expiry
│   ├── test_charts.py         # Phase 5 chart structure and colours
│   ├── test_dashboard.py      # Phase 5 runs every dashboard page (AppTest, live data)
│   ├── test_dashboard_offline.py # Phase 6 every page on sample data (runs in CI)
│   ├── test_design.py         # Theme colours in sync, CSS rules, badges
│   ├── test_sample_provider.py   # Phase 6 sample-data provider
│   ├── test_providers_and_cache.py # Phase 6 Yahoo retries/errors, disk cache
│   ├── test_stock_list.py     # Stock list: build, save/load, search
│   ├── test_screener.py       # Stage 3 snapshot, filters, bands, saved screens
│   ├── test_market_overview.py # Stage 4 index returns, breadth, movers
│   ├── test_portfolio.py      # Stage 5 FIFO, XIRR, splits, storage, page
│   └── test_validation.py     # Stage 6 Sortino/Calmar, splits, grid, walk-forward
├── docs/PHASE_1_GUIDE.md      # What was built in Phase 1 and why
├── docs/PHASE_2_GUIDE.md      # Returns, volatility, drawdown explained
├── docs/PHASE_3_GUIDE.md      # Technical indicators explained
├── docs/PHASE_4_GUIDE.md      # Comparison, correlation, trend summaries explained
├── docs/PHASE_5_GUIDE.md      # Dashboard, charts and live-bar handling explained
├── docs/PHASE_6_GUIDE.md      # Testing, CI, coverage and deployment explained
├── docs/DESIGN_GUIDE.md       # Colours, components and transitions explained
├── docs/STOCK_LIST_GUIDE.md   # Every stock: where the list comes from, broker APIs compared
├── assets/                    # Logo (light, dark, icon)
├── .github/workflows/tests.yml # CI: lint + offline tests on every push/PR (Phase 6)
├── .streamlit/config.toml     # Streamlit settings + light/dark theme colours
├── requirements.txt           # Packages the app needs to run (used by the deploy)
├── requirements-dev.txt       # + pytest, pytest-cov, ruff for development
├── .coveragerc                # Which folders test coverage measures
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

## Comparing stocks

```python
from data.market_data import MarketDataService
from analysis.comparison import align_prices, compare_performance, format_comparison
from analysis.correlation import correlation_matrix, returns_table
from analysis.trend import trend_summary

found, errors = MarketDataService().get_multiple(["RELIANCE", "TCS", "^NSEI"], "1y", "1d")
prices = align_prices(found)                    # shared dates only, Adj Close
print(format_comparison(compare_performance(prices, "1d", benchmark="^NSEI")))
print(correlation_matrix(returns_table(prices)).round(2))   # returns, never prices
print(trend_summary(found["TCS.NS"]).narrative())
```

Comparison covers the same dates for every stock, adds beta and the gap to
NIFTY 50 in percentage points. The trend summary is a transparent vote of six
indicator signals (score −1 to +1, label from "Strong downtrend" to "Strong
uptrend"); every vote keeps its reason. Or run `python -m scripts.compare_stocks`.

## Dashboard

```bash
streamlit run app.py
```

Pages: **Market overview** (index cards, sector indices, market breadth, biggest movers, NIFTY 50 chart; see [docs/STAGE_4_GUIDE.md](docs/STAGE_4_GUIDE.md)), **Stock analysis** (candlesticks with
SMA / Bollinger overlays and volume, RSI, MACD panels, trend reading, data
download), **Risk and returns** (metrics, drawdown, rolling volatility, return
distribution) and **Compare stocks** (growth of 100, ahead/behind NIFTY,
performance table with beta, correlation heatmap, rolling correlation),
**Stock screener** (filter the largest NSE companies by valuation,
profitability, debt, growth and trend; search all 3,611 NSE stocks and 2,197
BSE-only stocks by name or symbol) and **Strategy lab** (backtest a trading rule against buy and hold).
Every stock picker offers the full list too: type part of a company name, e.g.
"tata pow". See [docs/STOCK_LIST_GUIDE.md](docs/STOCK_LIST_GUIDE.md). The
sidebar sets period, daily/weekly bars and whether to show today's live bar.

The app has its own design system: indigo accent, teal/red only for up/down,
navy dark mode, cards with hover lift and gentle page transitions. It follows
your computer's light or dark mode, and you can switch in ⋮ → Settings. New
pages get the look by using the components in `dashboard/ui.py`; see
[docs/DESIGN_GUIDE.md](docs/DESIGN_GUIDE.md).

Every chart is a plain function in `visualization/charts.py`, usable outside
Streamlit:

```python
from analysis.technical import add_indicators
from data.market_data import get_price_history
from visualization.charts import price_chart

fig = price_chart(add_indicators(get_price_history("TCS", "2y").data), "TCS")
fig.write_html("tcs.html")
```

## Testing and CI

- `pytest -m "not network"` runs 250 offline tests in about 10 seconds;
  `pytest` adds 12 tests that download live data from Yahoo.
- The dashboard is tested page by page with Streamlit's `AppTest`. Offline,
  `FMI_DATA_SOURCE=sample` swaps Yahoo for made-up but repeatable prices
  (`data/sample_provider.py`), so these tests never depend on the network.
- GitHub Actions (`.github/workflows/tests.yml`) runs ruff and the offline tests
  on Python 3.12 and 3.13 for every push to `main` and every pull request, and
  fails if coverage drops below 90% (it is 96% now).

## Deployment

The dashboard deploys to **Streamlit Community Cloud** (free) straight from this
repository: create an app, pick this repo, branch `main`, main file `app.py`,
and Python 3.12 or 3.13 under Advanced settings. Step-by-step instructions,
including what to do if Yahoo blocks the cloud server, are in
[docs/PHASE_6_GUIDE.md](docs/PHASE_6_GUIDE.md#7-deploy-to-streamlit-community-cloud).

To try the app without internet: `FMI_DATA_SOURCE=sample streamlit run app.py`
(PowerShell: `$env:FMI_DATA_SOURCE="sample"; streamlit run app.py`). A sidebar
notice says when sample data is on.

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
- **Unfinished bars:** during NSE hours (09:15 to 15:30 IST) Yahoo includes
  today's bar while it is still forming, and this week's bar until Friday's
  close. It is left out by default so every bar is final; pass
  `include_incomplete=True` (or use the dashboard switch) to see it, flagged as
  **delayed**: Yahoo's NSE quotes are about 15 minutes old, so nothing in this
  app is live. A bar counts as final 30 minutes after the close.
- **Freshness:** every page shows what kind of data it is (end-of-day, delayed
  or synthetic sample), the last bar's date, when it was really downloaded
  (the cache file's time, not the time you opened the page) and the source.
- **Holidays:** the market clock knows NSE's official 2026 trading holidays
  (`NSE_HOLIDAYS` in `utils/config.py`, from NSE circular 212/2025). Add each
  new year's list when NSE publishes it in December; until then the sidebar
  says that no holiday list is loaded for that year.
- **Cache:** downloads are stored in `.cache/` (git-ignored) for 6 hours (daily)
  or 24 hours (weekly), and always refreshed after a market close. An
  unfinished bar is refreshed every 15 minutes.
- **Risk-free rate:** 6.1% a year, the 91-day T-bill cut-off yield at the RBI
  auction of 16 Dec 2026 (`RISK_FREE_RATE` and its as-of date in
  `utils/config.py`). It is used by the Sharpe ratio. See
  [docs/STAGE_1_GUIDE.md](docs/STAGE_1_GUIDE.md) for every accuracy fix.

## Fundamental analysis

The Stock analysis page has Overview, Technical analysis, Fundamentals,
Financial statements and Valuation tabs. Company profiles, ratios and up to 5
years of statements come from Yahoo Finance (`data/fundamental_data.py`,
cached for a day in `.cache/fundamentals/`); `analysis/fundamentals.py`
computes ROE, margins, debt-to-equity, current ratio, interest coverage and
growth from the statements, and says why any value is N/A. Banks are handled
separately. See [docs/STAGE_2_GUIDE.md](docs/STAGE_2_GUIDE.md).

```python
from data.fundamental_data import FundamentalDataService
from analysis.fundamentals import analyze

report = analyze(FundamentalDataService().get("TCS"))
print(report.table())
```

## Stock screener

The Stock screener page filters the top 100, 250 or 500 NSE companies by
market-cap band, sector, P/E, P/B, dividend yield, ROE, margins, debt, growth,
moving averages, RSI, MACD, Bollinger position and price change. Every stock
gets pass, fail or **unknown** for every filter, so missing data never hides a
company. Presets, saved screens (in git-ignored `user_data/`) and CSV export
included. See [docs/STAGE_3_GUIDE.md](docs/STAGE_3_GUIDE.md).

```python
from analysis.screener import PRESETS, build_screen_data, run_screen, universe
from data.market_snapshot import fetch_price_panel, fetch_quote_snapshot

snap = fetch_quote_snapshot()
symbols = universe(snap.table, 250)
data = build_screen_data(snap, symbols, fetch_price_panel(symbols))
print(run_screen(data, PRESETS["Momentum"].filters).counts)
```

## Portfolio

Record buys, sells, dividends, splits and bonus issues on the Portfolio page.
It shows holdings, FIFO realised and unrealised P&L (short or long term),
XIRR, the same money in NIFTY 50, time-weighted return and allocation by
stock and sector. Transactions are kept in `user_data/portfolio.sqlite`
(git-ignored). There are no user accounts, so it is a single-user local
tool. See [docs/STAGE_5_GUIDE.md](docs/STAGE_5_GUIDE.md).

## Strategy lab (backtesting)

The **Strategy lab** page tests a trading rule on past prices with a simulated
rupee account: SMA or EMA crossover, MACD, RSI mean reversion, Bollinger bounce
or channel breakout. It decides at each close, fills at the next open, pays
real NSE delivery charges (STT, stamp duty, exchange/SEBI fees, GST, DP charge)
plus slippage, and compares the result with buy and hold. No real orders are
placed. The same engine works without Streamlit:

```python
from analysis.backtest import backtest_metrics, run_backtest
from analysis.strategies import STRATEGIES, build_signals
from data.market_data import get_price_history

prices = get_price_history("TCS", "5y").data
signals = build_signals(STRATEGIES["sma_cross"], prices, {"fast": 20, "slow": 50})
result = run_backtest(prices, signals["Position"], capital=100_000)
print(backtest_metrics(result))
print(result.trades)
```

Read [docs/STRATEGY_LAB_GUIDE.md](docs/STRATEGY_LAB_GUIDE.md) before trusting
any result: it explains look-ahead bias, costs and overfitting.

### Is the result real? (Stage 6)

Below the results, five tabs test whether a rule has an edge or only fitted
the past: **monthly returns** (year x month heatmap), **in-sample vs
out-of-sample** (same settings on an earlier and a later part), **parameter
sensitivity** (a grid of settings: a broad patch is robust, a lone bright cell
is luck), **walk-forward** (choose settings on a training window, trade them on
the next, roll on) and **limitations**. Sortino and Calmar ratios are added to
every metrics table. See [docs/STAGE_6_GUIDE.md](docs/STAGE_6_GUIDE.md).

```python
from analysis.backtest import CostSchedule, backtest_metrics
from analysis.strategies import STRATEGIES
from analysis.validation import RunSettings, split_sample, walk_forward

settings = RunSettings(100_000, CostSchedule(), slippage_bps=5, interval="1d")
sma = STRATEGIES["sma_cross"]
split = split_sample(sma, {"fast": 20, "slow": 50}, prices, settings)
print(split.edge_in, split.edge_out)        # vs buy & hold, in points of return
wf = walk_forward(sma, {}, prices, "fast", "slow", settings, train_bars=504, test_bars=126)
print(wf.windows)
print(backtest_metrics(wf.result)["total_return"], backtest_metrics(wf.hold)["total_return"])
```
