# Phase 5 Guide: The Streamlit Dashboard

Phases 1 to 4 built the engine: clean data, returns and risk, indicators,
comparisons and trend readings, all usable from Python. Phase 5 puts a face on
it: a web dashboard you start with one command and use in the browser.

It also fixes the open item from Phase 3: **runs during market hours used to
include today's half-finished bar** as if it were a complete trading day.

Read this alongside `utils/market_hours.py`, `visualization/charts.py`,
`dashboard/` and `pages/`.

---

## 1. What was added

| File | Job |
|---|---|
| `app.py` | Entry point: page setup, shared sidebar, list of pages |
| `pages/home.py` | NIFTY 50 snapshot, links to the other pages |
| `pages/stock_analysis.py` | Candlesticks + SMA/Bollinger + volume, RSI, MACD panels; trend reading; indicator snapshot; data table with CSV download |
| `pages/risk_returns.py` | Return, CAGR, volatility, Sharpe, max drawdown; drawdown, rolling volatility and return-distribution charts |
| `pages/compare.py` | Growth of 100, ahead/behind NIFTY, performance table with beta, correlation heatmap + pairs, rolling correlation, trend readings |
| `visualization/charts.py` | Plotly chart builders (pure functions: pandas in, figure out) |
| `visualization/theme.py` | Light and dark colour palettes, stable colour per stock |
| `dashboard/data.py` | Cached data loaders for Streamlit |
| `dashboard/ui.py` | Sidebar, ticker picker, error handling, shared display helpers |
| `utils/market_hours.py` | NSE hours: is the market open, is a bar finished |
| `data/data_cleaning.py` | New `split_incomplete_bar()` |
| `data/market_data.py`, `data/cache.py` | Unfinished-bar handling and smarter cache expiry |
| `.streamlit/config.toml` | Turns off Streamlit's usage statistics |
| `tests/test_market_hours.py` | 28 tests: market hours, live bars, cache expiry |
| `tests/test_charts.py` | 17 tests: chart structure and colours |
| `tests/test_dashboard.py` | 9 tests: runs every page of the real app (8 need internet) |

The layers stay separate, the same rule as before:

```
pages/*.py            what the user sees: layout, widgets, text
   │  calls
dashboard/            Streamlit-specific glue: caching, sidebar, errors
   │  calls
visualization/        charts (Plotly only, no Streamlit)
analysis/             numbers (pandas only, no charts)
data/                 prices (Yahoo, cleaning, cache)
```

Because `visualization/` doesn't import Streamlit, you can build any chart in a
notebook or a script and save it: `fig.write_html("chart.html")`.

---

## 2. Running the dashboard

Virtual environment active, from the project root:

```bash
pip install -r requirements.txt      # streamlit and plotly were already listed
streamlit run app.py
```

Streamlit prints a local address (normally http://localhost:8501) and opens
your browser. Stop it with **Ctrl+C** in the terminal. The commands are the
same on Windows (PowerShell or cmd) and macOS once the virtual environment is
active.

**Sidebar settings apply to every page:** period (1 month to 5 years), daily or
weekly bars, and "Include today's live bar" (section 3). They're remembered when
you switch pages.

The first load of a stock takes a few seconds (download). After that it comes
from memory (15 minutes) or the disk cache.

---

## 3. The half-finished trading day (fixed)

### 3.1 The problem
At 11:10 IST on Friday 18 Dec 2026, Yahoo's daily data for RELIANCE ended like this:

| Date | Close | Volume |
|---|---|---|
| 16 Dec | 1,240.00 | 11,259,477 |
| 17 Dec | 1,244.00 | 18,112,153 |
| **18 Dec** | **1,258.40** | **4,378,391** |

The 18 Dec row is not a trading day yet, it's the first two hours of one. Its
"close" is just the latest trade, and its volume is about a quarter of a normal
day. Treating it as a finished day gives:

- a daily return that will change every minute,
- a volume bar that looks like a collapse in interest,
- an RSI, MACD and trend label that shift each time you refresh.

Weekly data has the same problem for the whole week: on Friday morning the bar
dated Monday 14 Dec held only 4½ days.

### 3.2 The rule (`utils/market_hours.py`)
NSE trades Monday to Friday, 09:15 to 15:30 IST. The official closing price is
a weighted average of the last 30 minutes, published a few minutes after
15:30, so we wait a little longer before trusting a bar:

```
daily bar dated D   is final after   D 15:30 IST + 30 min (BAR_SETTLE_MINUTES)
weekly bar dated W  is final after   Friday of W's week, 15:30 IST + 30 min
```

Only the **last** row can be unfinished: every earlier row belongs to a period
that has already ended. `split_incomplete_bar(df, interval, now)` checks that
one row and splits it off.

There is no holiday calendar. That's fine in practice: on a holiday Yahoo has
no bar for that day, so nothing wrong is kept. The only side effect is that a
week ending on a Friday holiday counts as finished a few hours late.

### 3.3 What the data layer does now
```python
h = get_price_history("RELIANCE", "1y", "1d")                       # finished bars only
h = get_price_history("RELIANCE", "1y", "1d", include_incomplete=True)  # keep the live bar
h.incomplete_bar            # Timestamp('2026-12-18') or None
h.includes_incomplete_bar   # True only if it was kept
h.cleaning.notes            # explains what happened in words
```

The default is **finished bars only**, so every Phase 2 to 4 number (returns,
Sharpe, indicators, trend) is stable during the day. The dashboard's "Include
today's live bar" switch turns it on; the chart then labels the last candle
"Live, not final" and the page shows a warning.

### 3.4 The cache had the same bug
The disk cache kept daily data for 6 hours. Data saved at 14:00 (with an
unfinished bar) could still be served at 19:00, after the real close. Two
fixes:

1. **Saved before the last close? Stale.** `DiskCache.get()` takes a
   `saved_after` time; the service passes the last *settled* close
   (`last_settled_close`). A file written at 14:00 becomes stale at 16:00 the
   same day, whatever the 6-hour rule says.
2. **Live bars refresh faster.** With `include_incomplete=True` during market
   hours, cached data older than 15 minutes is downloaded again.

The cache stores every bar, finished or not; the split happens after reading.
One file serves both settings.

### 3.5 Testing something that depends on the clock
You can't wait for 15:30 in a test. Instead every function takes `now` as an
argument, and `MarketDataService` takes a `clock` function:

```python
svc = MarketDataService(provider, cache, clock=lambda: pd.Timestamp("2026-12-18 11:10", tz="Asia/Kolkata"))
```

`tests/test_market_hours.py` pretends it's Friday 11:10, 15:45, 16:00,
Saturday, and so on, and checks each answer. This trick (passing time in
instead of reading it inside) is called **dependency injection** and is the
standard way to test time-dependent code.

---

## 4. How Streamlit works (the one idea you need)

Streamlit **re-runs your whole script, top to bottom, every time you touch a
widget**. There are no callbacks to wire up: change the period and the page
script runs again with the new value.

Three consequences shape the code:

1. **Slow things must be cached.** Without caching, every click would
   re-download from Yahoo. `@st.cache_data(ttl=900)` in `dashboard/data.py`
   remembers each `(ticker, period, interval, live)` result for 15 minutes.
   `@st.cache_resource` keeps one shared `MarketDataService`.
2. **State lives in `st.session_state`.** Widgets with a `key=` store their
   value there, which is how the sidebar settings reach every page
   (`dashboard.ui.settings()`), and how the comparison page remembers which
   colour each stock has.
3. **`st.stop()` ends the run early.** `load_or_stop()` catches data errors
   (bad ticker, Yahoo down), shows a red message, and stops the page instead of
   crashing it.

`app.py` uses `st.navigation` to list the pages explicitly and draws the shared
sidebar once; each file in `pages/` is a plain script.

---

## 5. Chart design decisions

### 5.1 Separate panels, never two y-axes on one
Price (₹1,200), volume (20 million), RSI (0 to 100) and MACD (−40 to +40)
can't share a scale. Putting two of them on one chart with a left and right
axis (a "dual axis") is a classic mistake: where the two scales line up is
arbitrary, so the chart suggests relationships that aren't there. Instead the
stock page stacks **panels that share the date axis**: zoom one and all follow.
`test_price_chart_never_uses_a_second_y_axis_on_one_panel` enforces this.

### 5.2 No weekend gaps
A date axis normally leaves an empty space for every Saturday, Sunday and
holiday. `rangebreaks` hides weekends, and `trading_day_gaps()` lists missing
weekdays (exchange holidays) so they're hidden too. Candles sit side by side
like on a trading platform.

### 5.3 Indicators need history before the chart starts
An SMA 200 on a 1-year chart would be blank for the first 200 bars, most of
the chart. `load_indicators()` downloads a longer period
(`INDICATOR_WARMUP_PERIOD`: 2 years for a 1-year daily view, 5 years for
weekly), computes indicators on that, then shows only the period you chose
(`visible_rows`). The lines start at the left edge with real values.
Nothing is invented: the extra rows are real earlier prices.

### 5.4 Colour has a job
- **Up vs down:** teal and red. Colour is never the only clue: **rising candles
  are hollow, falling candles filled**, so the chart works in greyscale and for
  people with red-green colour blindness (about 1 in 12 men).
- **Which stock is which:** a fixed order of six colours that were checked with
  a colour-blindness simulator. NIFTY 50 is always neutral grey, so the
  stocks stand out against it.
- **A stock keeps its colour.** If you remove TCS from [RELIANCE, TCS, INFY],
  INFY doesn't get repainted with TCS's colour (`assign_colors`, tested in
  `test_assign_colors_keeps_each_stock_colour_when_another_is_removed`).
- **Correlation heatmap:** blue for negative, red for positive, **grey at 0**,
  on a fixed −1 to +1 scale. Grey always means "no relationship", whatever
  stocks you pick.
- **Light and dark mode** each have their own tuned colours (a blue that works
  on white is too dark on black). The charts follow Streamlit, which follows
  your computer's setting.

### 5.5 Quiet charts
Thin lines, hairline grid, transparent background, labels at the end of a line
instead of numbers on every point. Exact values are in the hover tooltip, and
every chart has a table next to it (or in the Data tab) for anyone who'd rather
read numbers.

---

## 6. What the dashboard showed (18 Dec 2026, about 11:20 IST, 1 year, daily)

Today's live bar left out (default), so data runs to 17 Dec.

**Stock analysis, RELIANCE:** close ₹1,244.00 (+0.32% on 17 Dec), −19.5% over
the year, range ₹1,152 to ₹1,612, RSI 32.6, trend reading **Strong downtrend**
(score −0.67, 6 of 6 signals). Only the SMA 50 direction voted positive: the
November rally lifted it, but price has dropped back below both averages and
MACD crossed below its signal on 1 Dec.

**Risk and returns, RELIANCE:** total return −19.08%, volatility 24.93%,
Sharpe −0.97, max drawdown −26.94% (2 Jan to 28 Oct 2026, not yet recovered).
Rolling volatility spiked to about 47% around the 2 Nov jump (+11.6% in one day,
the best day of the year, visible as the outlier on the right of the
histogram).

**Compare (RELIANCE, TCS, HDFCBANK, INFY + NIFTY 50):** the same numbers as
the Phase 4 guide, now on charts. The growth chart makes the story obvious at
a glance: NIFTY (grey) finished near 100 while all four stocks ended between
70 and 91. The heatmap shows the two red-ish clusters: TCS–INFY (0.79) and
HDFCBANK–NIFTY (0.78).

These numbers differ very slightly from the Phase 4 guide (e.g. RELIANCE
−19.08% vs −18.11%) for exactly the reason this phase fixed: Phase 4's run
included the live 18 Dec bar.

---

## 7. Run the tests

```bash
pytest -m "not network"                # 182 offline tests, a few seconds
pytest                                 # all 194; the live ones need internet
pytest tests/test_dashboard.py -v      # runs every dashboard page for real
ruff check .
```

`tests/test_dashboard.py` uses Streamlit's `AppTest`, which runs the app's
scripts without a browser and records every element, error and exception. It's
the quickest way to catch "the page crashes when you pick weekly bars".

---

## 8. Check your understanding

1. It's Wednesday 14:00 IST. With weekly bars and the live bar left out, what
   is the date of the last bar you get? Work it out, then check with
   `is_bar_complete` in a Python shell.
2. In `last_settled_close`, why do we subtract the settle time *before* calling
   `last_market_close` and add it back afterwards? Try 15:45 on a Friday both
   ways.
3. Open the dashboard during market hours and turn "Include today's live bar"
   on and off on the Stock analysis page. Which numbers change? Which don't,
   and why?
4. Add a fourth panel: **ATR 14** under MACD. You need a `_add_atr` function in
   `visualization/charts.py`, a new entry in `PANELS` and `_PANEL_TITLES`, and a
   label in `pages/stock_analysis.py`. Add a test like
   `test_price_chart_has_one_panel_per_section`.
5. On the Compare page, choose 5 years of weekly bars for TCS and INFY. Is the
   rolling correlation (13 weeks) ever below 0.5? When?
6. `dashboard/data.py` caches for 15 minutes. Explain what you'd see if you set
   `DASHBOARD_CACHE_TTL_SECONDS` to 6 hours and left the live bar on all day.
7. Why does `price_chart` draw the Bollinger Bands *before* the candlesticks?
   Move the band code below the candles and look at the result.
