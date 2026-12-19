# Stage 5 guide: portfolio

A new **Portfolio** page records your own buys, sells, dividends, splits and
bonus issues, and works out:

- what you hold;
- profit and loss, matched first in, first out (FIFO);
- your money-weighted return (XIRR);
- what the same money would have earned in NIFTY 50.

| Tab | What it shows |
| --- | --- |
| Overview | Current value, invested, unrealised and realised P&L, dividends, XIRR, the same money in NIFTY 50, time-weighted return, effective number of holdings, a value-vs-invested chart, allocation by stock and by sector |
| Holdings | Shares, average cost, invested, last close and its date, value, unrealised P&L, weight; CSV download |
| Transactions | Every transaction; add one, delete one, import from CSV or export to CSV |
| Realised P&L | Each sale matched to its buy lots, with short-term or long-term label; CSV download |

## Where things live

```
portfolio/models.py        Transaction, Lot, ClosedTrade; validate()
portfolio/transactions.py  TransactionStore: SQLite file, add / delete / import / export
portfolio/engine.py        replay() (FIFO), holdings_table, summary, value_history
portfolio/metrics.py       xirr, benchmark_flows, time_weighted, concentration, sector_allocation
pages/portfolio.py         the page
```

Only transactions are stored. Lots, holdings and returns are recalculated
from them every time, so there is one source of truth and nothing can drift
out of sync.

## Storage and privacy

Transactions are saved in `user_data/portfolio.sqlite`. SQLite is a single
file that ships with Python, so there is nothing to install or run. The
`user_data/` folder is in `.gitignore`, so the file is never committed.

The app has **no user accounts**. Anyone who can open it can see and edit
the portfolio. It is a single-user tool for your own computer, not a secure
multi-user service, and the page says so. Sample mode
(`FMI_DATA_SOURCE=sample`) uses its own file, `portfolio_sample.sqlite`, so
made-up trades never mix with real ones.

## Checks before saving

- **Values:** whole shares for buys, sells and bonuses; positive price;
  charges of zero or more; no future dates; no indices.
- **No overselling:** a sale for more shares than you held *on that date* is
  refused. This is checked again when you delete a transaction, so deleting
  a buy can't leave a sale with no shares behind it.
- **CSV import:** all rows are added or none. An error names the row.

Leave **charges** empty and the page estimates NSE delivery charges with zero
brokerage, using the Stage 1 `CostSchedule` and the rates in force on that
date. The note then says "(charges estimated)". For exact numbers, type the
total from your contract note.

## FIFO, by hand

```
5 Jan  BUY  10 @ 100, charges 10   -> lot 1: 10 shares, cost 1,010 (101.00 a share)
5 Feb  BUY  10 @ 120               -> lot 2: 10 shares, cost 1,200 (120.00 a share)
5 Mar  SELL 15 @ 130, charges 15   -> proceeds (1,950 - 15) / 15 = 129.00 a share
          10 from lot 1: 1,290 - 1,010 = +280
           5 from lot 2:   645 -   600 =  +45      realised +325
Left: 5 shares from lot 2, average cost 120.00
```

These are the numbers `tests/test_portfolio.py` checks. Charges are added to
the buy cost and taken off the sale proceeds, as on a broker's tax P&L.

**Long term** means sold more than 12 calendar months after buying, the rule
for listed shares in section 2(42A) of the Income-tax Act. Tax itself is not
calculated, because rates change with each budget.

## Splits and bonus issues

Yahoo's prices are adjusted for splits and bonuses over the whole history.
After a 1-into-2 split, the old ₹200 closes show as ₹100. If you recorded 10
shares at ₹200 and nothing else, the page would value 10 shares at ₹100.
So there are two more transaction types:

| Type | Quantity means | Effect |
| --- | --- | --- |
| SPLIT | new shares per old share (2 for 1-into-2; 0.5 for a 2-into-1 consolidation) | every open lot: shares x ratio, cost per share / ratio; buy dates kept |
| BONUS | bonus shares received | a new lot at zero cost, dated the allotment day (how Indian tax rules treat bonus shares) |

For the value chart, share counts before an event are scaled by the later
events' factors, so they are in today's units like Yahoo's closes.

## Three returns, three questions

| Number | Question it answers | How |
| --- | --- | --- |
| **XIRR** | What yearly rate did my actual rupees earn? | The rate r where the sum of each cash flow / (1 + r)^(days / 365) is 0. Buys are negative, sales and dividends positive, and today's value is a final positive. Same as Excel's XIRR and mutual fund statements. |
| **Same money in NIFTY 50** | Would an index fund have done better? | Each buy's rupees buy index units at that day's close, each sale's rupees sell units, and the XIRR of the result is shown. |
| **Time-weighted return** | How did the holdings themselves perform, ignoring when I added money? | Daily returns chained together. Each day: (value at close + money taken out) / (previous value + money put in) - 1. |

XIRR is solved by bisection between -99.99% and +10,000% a year, which
always converges when an answer exists. The test checks Excel's documented
example (37.34%). With under a year of history the page warns that XIRR
annualises a short period.

The time-weighted daily formula is exact for trades made during the day. A
buy above the closing price shows as a small loss that day, and a sale above
it as a gain. Days on which a held stock has no close for more than 5
trading days are dropped rather than guessed.

**Effective number of holdings** = 1 / sum of squared weights. Five equal
holdings give 5. One 90% holding plus nine small ones gives about 1.2,
because the portfolio behaves like one stock.

## Live check, 19 Dec 2026

I recorded three real buys at Yahoo's closes on those dates, plus one sale,
and every number matched a hand calculation:

| Transaction | Detail |
| --- | --- |
| TCS buy | 10 shares on 2 Jun 2025 at ₹3,449.80 |
| HDFC Bank buy | 20 shares on 1 Sep 2025 at ₹950.60 |
| Reliance buy | 15 shares on 2 Feb 2026 at ₹1,390.40 |
| TCS sale | 4 shares on 3 Aug 2026 at ₹2,473.70 |

Results:

- **Value:** 6 x 2,540 + 20 x 876.45 + 15 x 1,246 = ₹51,459.
- **Realised on TCS:** 9,874.80 - 4 x 3,453.94 = -₹3,941. It is long term,
  because it was held more than 12 months.
- **Returns:** XIRR -14.6%, against +2.6% for the same money in NIFTY 50.

## Tests

`tests/test_portfolio.py` has 19 tests. They cover:

- validation messages;
- storage round trip;
- overselling, including selling before buying;
- deletes that would break a later sale;
- CSV import being all or nothing, and the error naming the row;
- FIFO, holdings and the summary by hand;
- a missing price staying missing;
- splits and bonuses;
- the 12-month boundary;
- time-weighted return by hand;
- split-adjusted value history;
- the 5-day price gap rule;
- XIRR against Excel's example and cases with no answer;
- benchmark flows by hand;
- concentration and sector allocation;
- the page on sample data, including adding a transaction through the form.

```
ruff check .
pytest -m "not network"      # 433 passed
```

## Exercises

1. Add a buy, then a sale a few weeks later at a higher price. Check the
   realised P&L by hand.
2. Compare your XIRR with the NIFTY 50 figure. If they differ a lot, look
   at when you bought.
3. Why can the time-weighted return be negative while XIRR is positive?
   (Hint: add a large buy just before a rise.)
