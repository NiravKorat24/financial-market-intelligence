# Phase 2 Guide: Returns, Volatility and Drawdown

Phase 1 gave us clean prices. Phase 2 turns prices into the numbers an analyst
actually reads: how much did it return, how bumpy was it, and how bad did it
get. Read this alongside `analysis/returns.py`, `analysis/risk.py` and
`analysis/performance.py`. Every formula below is also written in the code's
docstrings.

---

## 1. What was added

| File | Job |
|---|---|
| `analysis/returns.py` | Simple and log returns, cumulative return, total return, CAGR |
| `analysis/risk.py` | Volatility (whole period and rolling), drawdown, Sharpe ratio |
| `analysis/performance.py` | `summarize(history)`: every metric for one stock in one call |
| `scripts/analyze_stock.py` | Manual check: print the summary for any ticker |
| `tests/test_analysis.py` | 24 offline tests with answers you can check on paper |
| `utils/config.py` | New settings: `PERIODS_PER_YEAR`, `RISK_FREE_RATE`, `ROLLING_VOLATILITY_WINDOW`, `MIN_DAYS_FOR_ANNUALISED` |

Design rule kept from Phase 1: the analysis functions take a plain pandas
`Series` of prices or returns. They know nothing about Yahoo, caching or
Streamlit, so they are easy to test and reuse in Phases 3 to 5.

---

## 2. The ideas, one at a time

### 2.1 Which price? `Adj Close`
A ₹6 dividend makes the price drop about ₹6 the next morning. That's not a
loss to the shareholder, who received the ₹6. `Adj Close` scales older prices
down so that drop disappears. All Phase 2 maths uses `Adj Close`
(`RETURNS_PRICE_COLUMN` in config). There's a test,
`test_summarize_uses_adj_close_not_close`, that fails if anyone switches it.

### 2.2 Simple vs log returns
```
simple   r = P_today / P_yesterday - 1
log      l = ln(P_today / P_yesterday)
```
For a normal day they're almost equal. Simple returns are what you'd tell a
person ("up 2%"); log returns add up neatly over time, which some statistics
need. We report simple returns.

The first day has no "yesterday", so it is **dropped**, not set to 0%. A fake
0% day would make the stock look calmer than it is.

### 2.3 Returns compound
+10% then −10% does **not** get you back to where you started:
`100 → 110 → 99`, a 1% loss. That's why cumulative return multiplies
`(1 + r)` together instead of adding the `r`s.

### 2.4 Annualised return (CAGR)
```
CAGR = (P_end / P_start) ^ (365.25 / calendar_days) − 1
```
"If it had grown at a steady rate, what rate per year?" We use calendar days,
not number of bars, so daily and weekly data give the same answer.

Careful with short periods: a +5% month annualises to about +80% a year,
which means nothing. The summary flags anything under 180 days as
"short history, unreliable".

### 2.5 Volatility
Volatility is the standard deviation of returns, a measure of how far a
typical day strays from the average day.
```
annual volatility = std(daily returns) × √252
```
**Why √252?** NSE has about 252 trading days a year. If days are independent,
*variances* add up, so one year has 252× the variance of one day. Standard
deviation is the square root of variance, hence √252. Weekly data uses √52.

Rough feel for Indian stocks: NIFTY 50 index ~12–16%, a large stable stock
~20–25%, a small cap often 35%+.

**Rolling volatility** repeats the calculation over a moving 21-day window
(about a month), so you can see calm and stormy periods. The first 20 values
are left empty because there isn't enough history yet.

### 2.6 Drawdown
```
running peak = highest price so far
drawdown     = price / running peak − 1
```
Drawdown answers "if I'd bought at the worst possible time, how much would I
be down?". **Max drawdown** is the deepest such fall. We also record the
peak date, the trough date, and the first date the price got back to the old
peak (or "not yet recovered").

Remember the maths of losses: after a −50% drawdown you need +100% to break
even.

### 2.7 Sharpe ratio
```
excess return = daily return − (risk-free rate / 252)
Sharpe        = mean(excess) / std(excess) × √252
```
Return per unit of risk, measured against what you'd get from a risk-free
Government of India T-bill. We use 5.5% (`RISK_FREE_RATE`), close to recent
91-day T-bill auction yields. Rough guide: below 0 means a T-bill did better,
~0.5 is ordinary, above 1 is good.

None of these numbers predict the future. They describe the past.

---

## 3. Real results (run on 18 Dec 2026)

```
python -m scripts.analyze_stock                  # RELIANCE, 1y, daily
python -m scripts.analyze_stock ^NSEI 5y 1d      # NIFTY 50, 5 years
python -m scripts.analyze_stock TCS 2y 1wk       # TCS, weekly
```

| | RELIANCE 1y | NIFTY 50 5y | TCS 2y (weekly) |
|---|---|---|---|
| Total return | −18.12% | +54.88% | −35.30% |
| CAGR | −18.13% | +9.16% | −19.63% |
| Annual volatility | 24.91% | 13.82% | 26.26% |
| Sharpe (rf 5.5%) | −0.92 | 0.32 | −0.91 |
| Max drawdown | −26.94% (2 Jan → 28 Oct 2026, not recovered) | −16.47% (Jan → Jun 2022, recovered Nov 2022) | −48.20% (not recovered) |
| Best day/week | +11.60% on 2 Nov 2026 | +3.82% on 12 May 2025 | +14.94% |
| Worst day/week | −4.60% on 27 Mar 2026 | −5.93% on 4 Jun 2024 | −8.52% |

Things worth noticing:

- **The index is calmer than single stocks** (13.8% vs ~25%). That's
  diversification, and it's exactly what Phase 4's correlation work will explain.
- **NIFTY's worst day, 4 June 2024**, is the 2024 general election result day.
  Real events show up in the data, which is a good sign the pipeline is correct.
- **RELIANCE's +11.6% day on 2 Nov 2026** looked suspicious, so we checked the
  raw data: volume that day was 88 million shares, about 6× normal. A real
  move, not a data error. Always check outliers before trusting or removing them.

---

## 4. Run it yourself

Same setup as Phase 1 (virtual environment active, from the project root):

```bash
pytest                                   # 51 tests: 27 Phase 1 + 24 Phase 2
pytest tests/test_analysis.py -v         # just Phase 2, with names
ruff check .                             # style check
python -m scripts.analyze_stock
```
Windows and macOS commands are identical once the virtual environment is active
(see the Phase 1 guide for activating it).

Use it from Python:
```python
from data.market_data import get_price_history
from analysis.performance import summarize
from analysis.returns import simple_returns
from analysis.risk import drawdown_series

h = get_price_history("INFY", "2y", "1d")
print(summarize(h).to_frame())

prices = h.data["Adj Close"]
dd = drawdown_series(prices)       # Price, Peak, Drawdown columns, ready to chart in Phase 5
```

---

## 5. Check your understanding

1. Work out `test_max_drawdown_with_recovery` on paper before reading the
   assertions. Which date is the recovery date, and why?
2. Run `python -m scripts.analyze_stock RELIANCE 1mo`. Why does CAGR get the
   "unreliable" warning?
3. Change `RISK_FREE_RATE` to `0.0` in `utils/config.py` and rerun. Which
   number changes, and which don't? Change it back.
4. Compare `HDFCBANK` and `ADANIENT` over 2 years. Which has higher volatility
   and deeper drawdown? Does higher risk mean higher return here?
5. In `simple_returns`, remove `.dropna()` and run the tests. Which tests fail,
   and what would have gone wrong in real results?
