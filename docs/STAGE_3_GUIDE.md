# Stage 3 guide: stock screener

The old "Find stocks" page could only search by name. It is now the **Stock
screener**, with two tabs:

| Tab | What it does |
| --- | --- |
| Screener | Filter the largest NSE companies (top 100, 250 or 500 by market cap) by size, sector, valuation, profitability, debt, growth, technical signals and price change |
| Search by name | The old search: every NSE and BSE-only stock and the indices |

Filters sit on the left; results, counts, sorting, CSV export and saved screens
on the right. Click a row to open the company in Stock analysis or Risk and
returns.

## Three answers, not two

Most screeners quietly drop a stock when a number is missing. That hides
companies without telling you, so here every filter gives every stock one of:

| Status | Meaning |
| --- | --- |
| pass | value known and inside the range |
| fail | value known and outside the range |
| unknown | value missing; the reason is shown |

and each stock gets an overall result:

| Result | Rule |
| --- | --- |
| ✓ Match | passes every filter (filters are combined with AND) |
| ? Unknown | fails none, but at least one could not be checked |
| ✗ Fail | fails at least one |

Unknown rows are shown by default with a "Missing data" column, e.g.
`Debt-to-equity: not meaningful for banks`. Use the Show pills to include
Fail rows too.

One exception is decided in the data, not guessed: a loss-making company has
no P/E (P/E is meaningless with negative earnings), so a **ceiling** on P/E
counts it as a fail, while a floor leaves it unknown.

```python
>>> evaluate_filter(Filter("pe", high=15), values, reasons).tolist()
['fail', 'unknown']   # loss-maker, no data
```

## Where the numbers come from

```
data/market_snapshot.py   Yahoo screener quotes for every NSE stock  -> QuoteSnapshot (30 min cache)
                          one year of daily bars for the universe     -> PricePanel (shared Parquet cache)
data/fundamental_data.py  company statements, only when loaded        -> FundamentalReport (1 day cache)
analysis/screener.py      all three -> ScreenData -> run_screen -> ScreenResult
pages/find_stocks.py      the page
```

| Source | Metrics | Covers |
| --- | --- | --- |
| Quote snapshot | market cap, band, sector, P/E, P/B, dividend yield, ROE (EPS / book value), 1-day change, distance from 52-week high | every NSE stock, about 30 requests, 25 seconds |
| Price panel | above SMA 20/50/200, RSI 14, MACD vs signal, Bollinger %B, average volume, 1-month / 3-month / 1-year change | the chosen universe; 250 stocks take about 17 to 30 seconds the first time, then come from cache |
| Company financials | ROE from statements, net and operating margin, debt-to-equity, current ratio, interest coverage, revenue and profit growth | only companies whose financials are loaded. The "Load financials" button fetches 25 at a time (about 3 seconds each, paced to avoid Yahoo's rate limit) |

Why not load every company's financials up front? Each needs about seven
requests to Yahoo. 250 companies would take over ten minutes and trigger
Yahoo's rate limit. So debt, margin and growth filters show "Unknown" until
you load them, and the page tells you how many are loaded.

### Quote unit traps (again)

Yahoo's screener sends `regularMarketChangePercent` and `dividendYield` in
percent (1.8 means 1.8%). `snapshot_row` divides both by 100. Tests check it.

### Not every "EQUITY" is a company

Yahoo labels everything on NSE as EQUITY, including 330 ETFs, 25 REITs and
InvITs, 22 NSE test symbols and block-deal windows. `instrument_kind` tells
them apart by the NSE series suffix (`-RR`, `-IV`, `-BL`, `-SM`) and the name,
and only companies (main board and SME) are ranked and screened.

### Missing market caps

Yahoo's screener sometimes leaves market cap empty for big companies (TCS, MCX,
TVS Motor and IOC on 18 Dec 2026, but not on every request). Two fixes:

1. A stock appears in two answers (its sector query and the catch-all query);
   `build_snapshot` keeps the first non-empty value of each column, so a gap
   in one answer is filled from the other.
2. For the most traded companies still without one, `fill_missing_market_caps`
   asks Yahoo for shares outstanding and uses price x shares, flagged
   `market_cap_calculated`.

## Market-cap bands

SEBI's categorisation (circular of 6 October 2017, used for AMFI's half-yearly
list): **large cap** = companies ranked 1 to 100 by full market cap, **mid cap**
= 101 to 250, **small cap** = 251 onwards.

We rank on Yahoo's *current* market cap, while AMFI ranks on the six-month
average across exchanges. A stock near a boundary can therefore land on the
other side of AMFI's list. The page says so under "How market-cap bands work".
The ranks live in `MARKET_CAP_BAND_RANKS` in `utils/config.py`.

## Dates are never mixed silently

- Every quote in the snapshot comes from one request batch; its time is shown.
- Technical values use finished daily bars. If a stock's prices stop before the
  others' (suspended, delisted, no data today), its technical values are
  **unknown** with the reason "prices end 10 Dec 2026, before the others",
  instead of comparing a stale RSI with today's.
- Financials are each company's latest fiscal year, which can differ between
  companies. The page says this under the table.

## ROE: two versions

| Metric | Formula | Covers |
| --- | --- | --- |
| ROE (EPS / book value) | trailing 12-month EPS / latest book value per share | every stock, from the quote |
| ROE (statements) | net income / average equity, latest fiscal year | companies with financials loaded |

The first is a quick estimate (it uses closing, not average, equity); the
second matches the Stock analysis page. Both are labelled.

## Presets

Screening categories, not recommendations. Each is a list of filters you can
then edit.

| Preset | Filters |
| --- | --- |
| High ROE | ROE (EPS / book) at least 15% |
| Low debt | Debt-to-equity at most 0.3x (needs financials; banks show Unknown) |
| High revenue growth | Revenue growth at least 15% (needs financials) |
| Dividend payers | Dividend yield above 0 |
| Momentum | 3-month change at least 10%, above SMA 50 and SMA 200 |
| Above SMA200 | Above the 200-day average |
| Undervalued candidates | P/E at most 15x, P/B at most 2x, ROE at least 10% |

Thresholds reuse `FUNDAMENTAL_RULES` from Stage 2 where one exists.

## Saved screens and export

- **Saved screens** go to `user_data/saved_screens.json`. The folder is in
  `.gitignore`, so it is never committed. On a shared online deployment
  everyone using the app shares this one file: there are no user accounts.
- **CSV** export has plain numbers: percentages in %, market cap in Rs crore,
  plus quote time, prices date and source. Sample data is marked
  "SYNTHETIC SAMPLE DATA" in every row.

## Live check, 18 Dec 2026

| Check | Result |
| --- | --- |
| Snapshot | 3,656 NSE rows in 25 s (2,712 stocks, 561 SME, 330 ETFs, 25 REIT/InvIT) |
| Price panel, top 250 | 17 s, 0 missing, prices to 18 Dec 2026 |
| Undervalued candidates | 27 match, 1 unknown (book value negative), 222 fail |
| Low debt after loading 25 financials | 11 match; banks unknown ("not meaningful for banks") |

## Tests

`tests/test_screener.py`, 46 tests: instrument kinds, unit fixes, merging
duplicate quotes, pagination, missing market caps, the snapshot and price
caches, filter validation and round trip, pass/fail/unknown, the loss-making
P/E rule, bands by rank (ETFs excluded), quote and technical metrics by hand,
stale prices marked unknown, financial metrics from reports, AND logic,
unknowns never dropped, ordering and export units, every preset, saved screens
(bad names, corrupt files, removed metrics), the page in sample mode, and one
live test.

```
ruff check .
pytest -m "not network"      # 405 passed
pytest -m network            # 16 passed
```

## Exercises

1. Run "Undervalued candidates". Open three matches: why might each be cheap?
2. Add "Sector: Financial Services" and "Debt-to-equity at most 1". Why are
   the banks Unknown rather than Fail?
3. Change `MARKET_CAP_BAND_RANKS` to put the large-cap cut at 50. How many
   stocks move band?
