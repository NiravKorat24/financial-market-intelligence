# Stage 1 guide: accuracy and freshness

This is the first stage of turning the dashboard into a research platform.
Before adding new features, it fixes the places where the app said something
that was not quite true. No formula was wrong. The problems were in labels,
timestamps and out-of-date numbers, which matter just as much: a correct
Sharpe ratio built on last year's interest rate is still a wrong number.

The full audit and the plan for the next eight stages are in the Stage 0
audit document shared in the project thread.

## 1. "Delayed", never "live"

Yahoo Finance tells you how old its NSE prices are. Ask for any NSE symbol's
`Ticker.info` and you get:

```python
>>> import yfinance as yf
>>> info = yf.Ticker("^NSEI").info
>>> info["exchangeDataDelayedBy"], info["quoteSourceName"]
(15, 'Delayed Quote')
```

So during market hours the "current" price is about 15 minutes old. The app
used to say "bars update live". Now:

- the sidebar says `NSE open · prices delayed ~15 min`;
- the switch is called *Include today's unfinished bar*, and its help text says
  the prices are delayed;
- `PriceHistory.data_kind` is `"delayed"` when that bar is included.

`QUOTE_DELAY_MINUTES = 15` in `utils/config.py` holds the number.

## 2. When was this data really downloaded?

`PriceHistory.retrieved_at` used to be `datetime.now()`, even when the prices
came from a cache file written five hours earlier. A freshness label built on
that would always say "just now".

Now `MarketDataService` asks the cache for the file's write time
(`DiskCache.saved_at()`) and uses it. A fresh download uses the service's
clock. Both are in India time.

## 3. One freshness line on every page

`data/freshness.py` turns a `PriceHistory` into one line, shown by
`dashboard.ui.freshness_line()` (and inside `data_notes()`):

```
[End-of-day]  last bar 18 Dec 2026 · fetched 18 Dec, 21:27 IST · Yahoo Finance (cached)
```

| Kind | Meaning |
| --- | --- |
| End-of-day | Every bar is a finished day or week. Historical data. |
| Delayed ~15 min | The last bar is today's unfinished bar. |
| Synthetic sample | Made-up prices (`FMI_DATA_SOURCE=sample`). |

The module has no Streamlit code, so it is tested on its own.

## 4. NSE holidays

The market clock only knew weekends. On Christmas (Friday 25 December 2026)
the sidebar would have said "NSE open". `utils/config.py` now has
`NSE_HOLIDAYS`, copied from NSE circular 212/2025, and `utils/market_hours.py`
uses it:

```python
>>> from utils.market_hours import holiday_name, last_market_close
>>> holiday_name(pd.Timestamp("2026-12-25", tz="Asia/Kolkata"))
'Christmas'
>>> last_market_close(pd.Timestamp("2026-12-28 09:00", tz="Asia/Kolkata"))
Timestamp('2026-12-24 15:30:00+0530', tz='Asia/Kolkata')
```

Weekly bars also change: the week of 30 March 2026 had Good Friday on 3 April,
so that week's bar is final after Thursday's close.

NSE publishes next year's list in mid-December. Until 2027's list is added to
`NSE_HOLIDAYS` and `NSE_HOLIDAY_YEARS`, the sidebar adds "no holiday list
loaded for 2027".

## 5. Charges with a source and a date

`NSE_DELIVERY_CHARGES` had the NSE transaction fee at 0.00297%. NSE changed it
to 0.00307% from 1 March 2026 (circular NSE/FA/73061). Every rate now has a
source and a last-checked date (`CHARGES_SOURCE`, `CHARGES_LAST_VERIFIED`).

Charges also change over time, and a backtest of 2024 should pay 2024's fee.
`NSE_TRANSACTION_FEE_HISTORY` lists the fee since April 2023, and the new
`CostSchedule` in `analysis/backtest.py` gives the `CostModel` in force on any
date:

```python
>>> from analysis.backtest import CostSchedule
>>> CostSchedule().on(pd.Timestamp("2024-06-03")).exchange_rate
3.22e-05
```

The Strategy lab uses it, and lists the periods under **Charges used**. A trade
before April 2023 uses the earliest rate on record and the backtest says so.

Worked example at today's rates, buying Rs 1,00,000 of shares:

| Charge | Rate | Rs |
| --- | --- | --- |
| STT | 0.1% | 100.00 |
| Stamp duty | 0.015% | 15.00 |
| NSE fee | 0.00307% | 3.07 |
| SEBI fee | 0.0001% | 0.10 |
| GST | 18% of 3.17 | 0.57 |
| **Total** | | **118.74** |

## 6. Two more honest backtest numbers

- **Final value after exit costs.** A trade still open on the last day is
  valued at the close, but selling it would cost money. The results table now
  shows both numbers (`BacktestResult.final_value_net`).
- **Liquidity warning.** The engine fills every order in full. If an order is
  bigger than 5% of that bar's volume (`BACKTEST_MAX_VOLUME_SHARE`), the notes
  say how many, because a real order that size would move the price. This
  matters for small caps, hardly at all for NIFTY 50 stocks.

The "How this test works" box also explains **survivorship bias**: the stock
list only contains companies listed today, so testing a rule on them ignores
every company that failed and was delisted.

## 7. Risk-free rate

`RISK_FREE_RATE` was 5.5%. The 91-day T-bill cut-off yield at the RBI auction
of 16 December 2026 was 6.1342%, so it is now 6.1%, with
`RISK_FREE_RATE_SOURCE` and `RISK_FREE_RATE_AS_OF`. Sharpe ratios across the
app are slightly lower than before. That is the fix working, not a bug.

## 8. Small clean-ups

- The ticker pattern lived in two files. `utils.helpers.TICKER_PATTERN` is now
  the only copy and `data/stock_list.py` imports it.
- `analysis.returns._check_prices` was private but used by `risk.py`. It is
  now public as `check_prices`; the old name still works.

## Tests

`tests/test_accuracy_stage1.py` has 24 new tests, one or more per fix above.
Three cost tests in `tests/test_backtest.py` were updated to the new NSE fee,
with a new test that keeps the old fee's worked example.

```
ruff check .
pytest -m "not network"          # 330 passed
pytest -m network                # 14 passed (needs internet)
```

## Exercises

1. Add NSE's 2027 holiday list when it is published. Which test tells you the
   year is now covered?
2. Change `BACKTEST_MAX_VOLUME_SHARE` to 0.01 and backtest a small-cap stock.
   How many orders are flagged?
3. Run the same strategy on RELIANCE for 5 years with *Full-service broker
   (0.3%)*. How much of the return did costs take?
