# Phase 3 Guide: Technical Indicators

Phase 2 boiled a whole period down to a handful of numbers. Phase 3 does
something different: it calculates a value for **every bar**, so you can draw
it under or on top of the price chart and watch momentum, trend and volatility
change over time. Read this alongside `analysis/indicators.py` and
`analysis/technical.py`; every formula is also in the docstrings.

---

## 1. What was added

| File | Job |
|---|---|
| `analysis/indicators.py` | The indicators themselves: `sma`, `ema`, `rsi`, `macd`, `bollinger_bands`, `true_range`, `atr`, `crossovers` |
| `analysis/technical.py` | `add_indicators(df)`: every indicator as extra columns. `technical_snapshot(history)`: where each one stands today |
| `scripts/show_indicators.py` | Manual check: print the snapshot for any ticker |
| `tests/test_indicators.py` | 42 tests (41 offline, 1 live) with answers you can check on paper |
| `utils/config.py` | New settings: `INDICATOR_PRICE_COLUMN`, indicator periods, RSI thresholds, cross windows |

Same design rule as before: indicator functions take a plain pandas `Series`
and know nothing about Yahoo or Streamlit.

Three rules every indicator follows:

1. **Same index in, same index out.** The output lines up bar for bar with the
   price, ready for a chart in Phase 5.
2. **Warm-up values are NaN.** A 20-day average can't exist on day 3, so it's
   left empty instead of guessed.
3. **Gaps are refused.** If prices have missing values, you get an error, not a
   quietly filled-in number. (The data layer already removes such rows.)

---

## 2. Which price? `Close`, not `Adj Close`

Phase 2 used `Adj Close` because a dividend drop shouldn't look like a loss.
Indicators use **`Close`** (`INDICATOR_PRICE_COLUMN`). Why the switch?

- Yahoo's `Close` is **already adjusted for splits and bonus issues**. We checked:
  RELIANCE had a 1:1 bonus on 28 Oct 2024, and `Close` the day before is ₹1,328,
  not ~₹2,660. So a split never shows up as a fake crash in an indicator.
- `Close` is **not** adjusted for dividends, which is exactly what charting
  platforms like TradingView show by default. Indicator lines will sit on top
  of the real candlesticks in Phase 5 with no gap.

There's a test, `test_snapshot_uses_close_not_adj_close`, that fails if anyone
switches it.

---

## 3. The indicators, one at a time

### 3.1 Simple moving average (SMA)
```
SMA_20 = average of the last 20 closes
```
Smooths out the daily noise. Price above its SMA 200 is the classic sign of a
long-term uptrend; below it, a downtrend. Every day in the window counts
equally, so it reacts slowly.

### 3.2 Exponential moving average (EMA)
```
alpha  = 2 / (window + 1)                 (EMA 20: alpha ≈ 0.095)
EMA_t  = alpha × price_t + (1 − alpha) × EMA_{t−1}
```
Today's price gets weight `alpha`, yesterday's EMA carries the rest. Recent
prices matter more, so the EMA turns faster than an SMA of the same length
(see `test_ema_reacts_faster_than_sma`).

**Seeding:** the very first EMA value is the SMA of the first `window` prices,
then the formula takes over. This is the textbook method (and TradingView's).
After a few dozen bars the starting point stops mattering: our RSI, MACD and
ATR for RELIANCE match a plain `pandas.ewm` version to 6 significant digits.

### 3.3 Relative Strength Index (RSI 14)
```
change   = today − yesterday
avg gain = smoothed average of the up moves   (Wilder smoothing, alpha = 1/14)
avg loss = smoothed average of the down moves
RS       = avg gain / avg loss
RSI      = 100 − 100 / (1 + RS)
```
A 0 to 100 gauge of how one-sided recent moves were. Above 70 is called
"overbought" (it has risen fast), below 30 "oversold". In a strong trend RSI
can stay above 70 for weeks, so treat it as a momentum reading, not a sell
button.

Edge cases, all tested: only gains → 100, only losses → 0, a perfectly flat
price → empty (0 ÷ 0 is undefined; we don't pretend it's 50).

*Wilder smoothing* is just an EMA with `alpha = 1/period` instead of
`2/(period+1)`. Both use the same engine, `_seeded_smoothing`.

### 3.4 MACD (12, 26, 9)
```
MACD line   = EMA 12 − EMA 26
Signal line = EMA 9 of the MACD line
Histogram   = MACD − Signal
```
MACD above zero means the short-term average is above the long-term one
(upward momentum). The histogram shows whether that gap is growing or
shrinking. MACD crossing its signal line is the classic "momentum is shifting"
marker.

A neat check you can do on paper (`test_macd_on_straight_line_is_exact`): on
a price rising exactly ₹1 a day, an EMA of window *n* lags the price by
exactly (n − 1)/2. So MACD = 25/2 − 11/2 = **7**, every single day.

### 3.5 Bollinger Bands (20, 2)
```
middle = SMA 20
sigma  = standard deviation of the last 20 closes (population, ddof = 0)
upper  = middle + 2 × sigma
lower  = middle − 2 × sigma
%B     = (price − lower) / (upper − lower)    0 = on lower band, 1 = on upper
width  = (upper − lower) / middle             small = quiet market ("squeeze")
```
The bands stretch when the price swings and pinch when it's calm. A close
outside the bands is unusual compared with the last month, nothing more.

Why `ddof=0` here when Phase 2 used `ddof=1`? John Bollinger defines the bands
with the population standard deviation, and charting platforms follow him. In
Phase 2 we were *estimating* a stock's volatility from a sample, which is what
`ddof=1` is for.

### 3.6 Average True Range (ATR 14)
```
true range = max(High − Low, |High − yesterday's Close|, |Low − yesterday's Close|)
ATR        = Wilder-smoothed true range
```
The typical size of one day's move, in rupees. `High − Low` alone misses
overnight gaps: if a stock closes at ₹100 and opens at ₹110 after results,
that ₹10 jump is real movement. `test_true_range_includes_gaps` works one out.
`ATR %` divides by the price, so stocks at ₹200 and ₹4,000 can be compared.

### 3.7 Crossovers
`crossovers(fast, slow)` lists the dates where one line crosses another: +1
crossed above, −1 crossed below. Two famous ones:

- **Golden cross:** SMA 50 crosses above SMA 200.
- **Death cross:** SMA 50 crosses below SMA 200.

Crosses during the warm-up period are ignored, so a line "appearing" above
another isn't counted as a cross.

---

## 4. Real results (run on 18 Dec 2026, around 11:00 IST)

```
python -m scripts.show_indicators                      # RELIANCE, 1y
python -m scripts.show_indicators ^NSEI 5y 1d          # NIFTY 50, 5 years
python -m scripts.show_indicators TCS 2y 1d
python -m scripts.show_indicators HDFCBANK 2y 1d
```

| | RELIANCE | NIFTY 50 | TCS | HDFCBANK |
|---|---|---|---|---|
| Close | ₹1,260.40 | 25,716.80 | ₹2,500.60 | ₹875.05 |
| vs SMA 200 | 4.0% below | 7.1% above | 6.3% above | 13.1% above |
| RSI 14 | 38.4 | 57.0 | 46.2 | 65.5 |
| MACD vs signal | below (crossed 1 Dec) | below (crossed 2 Dec) | below (crossed 16 Dec) | below (crossed 7 Dec) |
| Bollinger %B | 0.16 (near lower band) | 0.39 | 0.27 | 0.71 |
| ATR % of price | 2.17% | 1.19% | 2.95% | 1.96% |
| Last SMA 50/200 cross | none in 1y | golden, 8 Dec 2026 | golden, 4 Dec 2026 | golden, 14 Dec 2026 |

Things worth noticing:

- **The index moves less per day than single stocks** (ATR 1.2% vs 2–3%).
  Same diversification story as Phase 2's volatility numbers.
- **RELIANCE** is below all three moving averages and near its lower band.
  That fits Phase 2's picture: −18% over the year and a drawdown not yet
  recovered. Different tools, same story, which is a good sign.
- **NIFTY had six golden/death crosses in five years** (Apr 2023, Jun 2023,
  Jan 2025, Jun 2025, Mar 2026, Dec 2026). Moving averages lag, and in a
  sideways market they cross back and forth ("whipsaw"). That's why no single
  indicator should be read on its own, and why Phase 4 combines them.
- **Today's bar is live.** The run was during market hours, so the
  18 Dec bar was still moving. Indicators on the last bar will change until
  15:30 IST. Run after the close for settled numbers.

---

## 5. Run it yourself

Virtual environment active, from the project root:

```bash
pytest                                   # 93 tests: 27 Phase 1 + 24 Phase 2 + 42 Phase 3
pytest tests/test_indicators.py -v       # just Phase 3, with names
pytest -m "not network"                  # offline only
ruff check .                             # style check
python -m scripts.show_indicators
```
Windows and macOS commands are identical once the virtual environment is active
(see the Phase 1 guide for activating it).

Use it from Python:
```python
from data.market_data import get_price_history
from analysis.indicators import rsi, crossovers
from analysis.technical import add_indicators, technical_snapshot

h = get_price_history("INFY", "2y", "1d")
print(technical_snapshot(h).to_frame())

table = add_indicators(h.data)           # OHLCV + 15 indicator columns, one row per day
print(table[["Close", "SMA 50", "SMA 200", "RSI 14"]].tail())

r = rsi(h.data["Close"], period=7)       # any indicator, any setting
```

---

## 6. Check your understanding

1. Work out `test_rsi_by_hand` on paper for one more bar: add a price of 12
   after 13. What's the new RSI?
2. Run `python -m scripts.show_indicators RELIANCE 6mo`. Why is SMA 200 blank,
   and what does the note tell you to do?
3. In `utils/config.py`, change `INDICATOR_PRICE_COLUMN` to `"Adj Close"` and
   run the tests. Which test fails, and why does it matter for a chart? Change
   it back.
4. In `test_snapshot_finds_golden_cross`, RSI after 150 straight up-days is
   99.9996, not 100. Why does Wilder smoothing never quite forget the old losses?
5. Pick a stock you know had big news this year. Find the day in
   `add_indicators(...)` output: what did ATR and Bollinger width do around it?
