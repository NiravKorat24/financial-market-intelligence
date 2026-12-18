# Phase 4 Guide: Comparing Stocks, Correlation and Trend Summaries

Phases 2 and 3 looked at one stock at a time. Phase 4 puts stocks side by side
and asks three questions:

1. **Which did better, and at what risk?** (comparison)
2. **Do they move together?** (correlation and beta)
3. **In one sentence, what is each one's trend right now?** (trend summary)

Read this alongside `analysis/comparison.py`, `analysis/correlation.py` and
`analysis/trend.py`; every formula is also in the docstrings.

---

## 1. What was added

| File | Job |
|---|---|
| `analysis/comparison.py` | `align_prices`, `dates_dropped`, `normalize_prices`, `relative_performance`, `compare_performance`, `format_comparison` |
| `analysis/correlation.py` | `returns_table`, `correlation_matrix`, `correlation_strength`, `correlation_pairs`, `rolling_correlation`, `beta` |
| `analysis/trend.py` | `trend_summary(history)` and `assess_trend(table)`: six indicator votes turned into a label and a paragraph |
| `scripts/compare_stocks.py` | Manual check: compare any list of tickers against NIFTY 50 |
| `tests/test_comparison.py` | 47 tests (46 offline, 1 live), answers you can check on paper |
| `utils/config.py` | New settings: `BENCHMARK_TICKER`, `NORMALIZE_BASE`, `MIN_COMMON_BARS`, `ROLLING_CORRELATION_WINDOW`, `CORRELATION_STRENGTH`, `TREND_*` |

Same design rule as before: these functions take plain pandas objects (or a
`PriceHistory`) and know nothing about Yahoo or Streamlit, so Phase 5 can call
them directly.

---

## 2. Comparing fairly

### 2.1 Same dates: `align_prices`
Comparing RELIANCE over a year with TCS over six months would be meaningless.
`align_prices` builds one table with a column per stock and keeps **only the
dates every stock traded on** (an *inner join*). Missing days are dropped,
never filled in, the same rule as Phase 1. `dates_dropped` tells you how many
of each stock's dates were lost, and if fewer than `MIN_COMMON_BARS` (20) dates
remain you get an error instead of a misleading comparison.

NSE stocks share one trading calendar, so normally nothing is dropped. It
matters when you compare a recently listed stock, or later a stock against a
foreign index with different holidays.

### 2.2 Same starting point: `normalize_prices`
```
normalised_t = 100 * P_t / P_first
```
RELIANCE trades near ₹1,260 and NIFTY near 25,700, so their raw prices can't
share a chart. Rebased to 100, a reading of 120 means "+20% since the start"
for every line. This is what Phase 5's comparison chart will draw.

### 2.3 Same yardstick: `compare_performance`
Runs the Phase 2 metrics (total return, CAGR, volatility, Sharpe, max
drawdown) on the aligned `Adj Close` prices, so every row covers exactly the
same dates. With a benchmark it adds:

- **Beta** (section 3.4).
- **vs benchmark**: stock total return minus benchmark total return. A
  difference of two percentages is in **percentage points** ("pts"), not
  percent. −21% vs +51% is 72 points behind, not "72% behind".

`relative_performance` gives the same idea as a line over time:
`(stock growth / benchmark growth) − 1`. If the stock grew 1.32× and the index
1.20×, the stock is 1.32 / 1.20 − 1 = **+10%** ahead.

---

## 3. Correlation and beta

### 3.1 Pearson correlation
```
r = cov(x, y) / (std(x) * std(y))          between -1 and +1
```
| r | Meaning (`CORRELATION_STRENGTH`) |
|---|---|
| ±0.7 to ±1 | strong |
| ±0.4 to ±0.7 | moderate |
| ±0.2 to ±0.4 | weak |
| below ±0.2 | very weak / none |

These cut-offs are a common rule of thumb, not a law; they live in config.
`correlation_matrix` returns the full table (diagonal always 1, symmetric) and
`correlation_pairs` lists each distinct pair once, most correlated first.
`method="spearman"` uses ranks instead of values, so one extreme day can't
dominate.

### 3.2 Correlate returns, never prices
This is the most important idea in the phase. Two unrelated stocks that both
drifted upward over a year have a **price** correlation near +1, just because
both lines slope up. The real question is "on days one went up, did the other
go up too?", and only **returns** answer it.

`test_price_correlation_is_misleading` builds two stocks that gain 2% on
alternate days. Their returns correlation is exactly **−1**, yet their price
correlation is about **+0.99**. Real data says the same (section 5): price
correlations of 0.65 to 0.95 for pairs whose return correlations are 0.13 to
0.79.

### 3.3 Rolling correlation
Correlation changes over time. `rolling_correlation(a, b, window=63)` measures
it over a moving quarter. Stocks that normally move independently often fall
together in a sell-off, which is exactly when diversification is needed most.

### 3.4 Beta
```
beta = cov(stock, market) / var(market)
```
Beta 1.27 means "on average, when NIFTY moved 1%, this stock moved 1.27%".
Beta connects to correlation and volatility like this:
```
beta = r * (stock volatility / market volatility)
```
So a stock can be **very volatile but have a low beta** if it doesn't move in
step with the market. TCS (section 5) is twice as volatile as NIFTY, but with
r = 0.36 its beta is only 0.36 × 31.85 / 14.89 ≈ 0.78. Its swings are mostly
its own (IT-sector news), not the market's.

---

## 4. The trend summary

Phase 3 showed that one indicator alone misleads (NIFTY whipsawed through six
golden/death crosses in five years). `trend_summary` lets six indicators vote:

| Signal | +1 | −1 | 0 |
|---|---|---|---|
| Long-term trend | close above SMA 200 | below | equal |
| Medium-term trend | close above SMA 50 | below | equal |
| MA alignment | SMA 50 above SMA 200 | below | equal |
| SMA 50 direction | up more than 1% in 20 bars | down more than 1% | in between |
| Momentum (MACD) | MACD above signal | below | equal |
| RSI 14 | 50 to 70 | 30 to 50 | 70+ or 30− (stretched) |

```
score = sum of votes / number of signals that have enough history     (-1 to +1)
```
| Score | Label |
|---|---|
| ≥ 0.6 | Strong uptrend |
| ≥ 0.2 | Uptrend |
| ≥ −0.2 | Sideways / mixed |
| ≥ −0.6 | Downtrend |
| below | Strong downtrend |

Design decisions worth knowing:

- **Warm-up signals are left out, not counted as 0.** With 150 bars there's no
  SMA 200, so two signals are skipped and the score is the average of the other
  four. A 0 would wrongly pull the score towards "sideways". The summary lists
  what was left out, and with fewer than 3 signals it says "Not enough data".
- **Overbought/oversold RSI votes 0, with a note.** RSI 80 means strong buying,
  but also a stretched move. Calling it purely bullish would be one-sided, so
  it's neutral and the note explains why.
- **MACD is compared with its signal line, not as a percentage.** MACD is in
  rupees and can be negative, so "10% above" means nothing.
- **Every vote keeps its reason.** `to_frame()` shows them all, so you can
  always see how a label was reached. There is no hidden logic.
- **Trend is about now, performance is about the period.** TCS lost 20% over
  the year but scores "Uptrend" today, because it has recovered above its moving
  averages recently. Both are true; they answer different questions.

---

## 5. Real results (run on 18 Dec 2026, around 11:00 IST)

```
python -m scripts.compare_stocks
```
Period 18 Dec 2025 to 18 Dec 2026, 246 shared daily bars, no dates dropped.

| | Total return | Volatility | Sharpe | Max drawdown | Beta | vs NIFTY |
|---|---|---|---|---|---|---|
| RELIANCE | −18.11% | 24.91% | −0.92 | −26.94% | 0.96 | −17.85 pts |
| TCS | −20.27% | 31.85% | −0.75 | −38.46% | 0.78 | −20.00 pts |
| HDFCBANK | −9.28% | 24.30% | −0.52 | −30.97% | 1.27 | −9.02 pts |
| INFY | −29.02% | 33.17% | −1.06 | −40.43% | 0.76 | −28.76 pts |
| NIFTY 50 | −0.26% | 14.89% | −0.31 | −15.56% | 1.00 | — |

Correlation of daily returns:

| | RELIANCE | TCS | HDFCBANK | INFY | NIFTY |
|---|---|---|---|---|---|
| RELIANCE | 1.00 | 0.15 | 0.36 | 0.13 | 0.58 |
| TCS | 0.15 | 1.00 | 0.20 | **0.79** | 0.36 |
| HDFCBANK | 0.36 | 0.20 | 1.00 | 0.24 | **0.78** |
| INFY | 0.13 | **0.79** | 0.24 | 1.00 | 0.34 |

Trend summaries (2 years of daily data so SMA 200 exists):

| | Score | Label | Notes |
|---|---|---|---|
| RELIANCE | −0.67 | Strong downtrend | only the SMA 50 is still rising |
| TCS | +0.33 | Uptrend | golden cross 4 Dec, MACD turned down 16 Dec |
| HDFCBANK | +0.67 | Strong uptrend | golden cross 14 Dec |
| INFY | −0.67 | Strong downtrend | MACD turned down 15 Dec |
| NIFTY 50 | +0.67 | Strong uptrend | golden cross 8 Dec |

Things worth noticing:

- **TCS and INFY move together (0.79).** Same sector, same clients, same
  currency exposure. Holding both adds little diversification. RELIANCE and
  INFY (0.13) barely move together at all.
- **HDFCBANK tracks the index most closely** (0.78, beta 1.27). Banks are a
  big weight in NIFTY 50, so this is expected.
- **Price correlations look very different.** Correlating raw prices instead
  gives 0.65 to 0.95 for every pair, because they all fell over the year.
  That's the trap from section 3.2.
- **Correlation moves.** TCS–INFY ranged from 0.62 (Feb 2026) to 0.88
  (May 2026) on a rolling quarter. RELIANCE–NIFTY ranged from 0.48 to 0.84.
- **All four stocks lost more than NIFTY.** An index of 50 stocks diluted the
  damage: its volatility (14.9%) is about half of any single stock's.
- **The trend labels agree with Phase 3.** RELIANCE is below all its moving
  averages (Phase 3 said the same in words); HDFCBANK, TCS and NIFTY all had
  golden crosses in December.
- **Today's bar is live.** The run was during market hours, so 18 Dec numbers
  will shift until 15:30 IST.

---

## 6. Run it yourself

Virtual environment active, from the project root:

```bash
pytest                                     # 140 tests: 27 + 24 + 42 + 47
pytest tests/test_comparison.py -v         # just Phase 4
pytest -m "not network"                    # offline only
ruff check .                               # style check
python -m scripts.compare_stocks                               # default 4 stocks vs NIFTY
python -m scripts.compare_stocks TCS INFY WIPRO --period 5y --interval 1wk
```
Windows and macOS commands are identical once the virtual environment is
active (see the Phase 1 guide).

Use it from Python:
```python
from data.market_data import MarketDataService
from analysis.comparison import align_prices, compare_performance, normalize_prices
from analysis.correlation import correlation_matrix, returns_table, rolling_correlation
from analysis.trend import trend_summary

found, errors = MarketDataService().get_multiple(["SBIN", "ICICIBANK", "^NSEI"], "2y", "1d")
prices = align_prices(found)
print(compare_performance(prices, "1d", benchmark="^NSEI"))
print(normalize_prices(prices).tail())

rets = returns_table(prices)
print(correlation_matrix(rets).round(2))
print(rolling_correlation(rets["SBIN.NS"], rets["ICICIBANK.NS"]).dropna().tail())

s = trend_summary(found["SBIN.NS"])
print(s.to_frame())
print(s.narrative())
```

---

## 7. Check your understanding

1. In `test_beta_small_example` the stock and market returns look nothing
   alike, yet beta is exactly 1.0. Work out their **correlation** by hand.
   Why can beta be 1 when r is not?
2. Use the table in section 5 to check `beta = r × σ_stock / σ_market` for
   HDFCBANK. How close do you get to 1.27?
3. Run `python -m scripts.compare_stocks TCS INFY WIPRO HCLTECH`. Which pair is
   least correlated? Would you call these four "diversified"?
4. In `test_trend_summary_end_to_end`, a steady 0.5%-a-day **fall** scores
   −0.5, not −0.83, because MACD votes +1. Explain why MACD sits above its
   signal in a smooth exponential decline. (Hint: what happens to the gap
   between two EMAs when prices shrink?)
5. Change `TREND_SLOPE_FLAT_BAND` in `utils/config.py` to 0.10 and rerun
   `test_assess_trend_all_bullish`. Which vote changes and why? Change it back.
6. Pick two stocks you think are unrelated (say, a bank and a pharma company).
   Plot nothing yet: just print their rolling correlation over 5 years and
   find when it was highest. What was happening in the market then?
