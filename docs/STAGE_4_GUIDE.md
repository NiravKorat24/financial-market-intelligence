# Stage 4 guide: market overview

The landing page used to show only NIFTY 50. It is now the **Market
overview**: how the whole market moved, before you dig into one stock.

| Section | What it shows | Source |
| --- | --- | --- |
| Index cards | NIFTY 50, BSE SENSEX, NIFTY Bank, NIFTY Midcap 50, India VIX: last close and change on the day | Yahoo daily closes |
| Sector indices | 14 NSE sector indices over 1 day, 1 week, 1 month, 3 months, year to date or 1 year; bar chart and table | Yahoo daily closes |
| Market breadth | Companies rising, flat and falling; advance/decline ratio; stocks at a 52-week high or low; share of the top 250 above their 200-day average | Quote snapshot (Stage 3) and price panel |
| Biggest movers | Top gainers, top losers and most traded (rupee value) among the 500 largest companies; click one to open it | Quote snapshot |
| Moves by Yahoo sector | Stocks counted, share rising, median and market-cap-weighted change per Yahoo sector | Quote snapshot |
| NIFTY 50 | The old chart, using the sidebar period | Yahoo |

Code: `analysis/market_overview.py` (calculations, no Streamlit),
`pages/home.py` (layout), two charts in `visualization/charts.py`
(`returns_bar_chart`, `breadth_chart`), index lists in `utils/config.py`.

## Returns over a window

`window_returns(close)` from daily closes:

| Window | Formula |
| --- | --- |
| 1D, 1W, 1M, 3M | last close / close 1, 5, 21, 63 trading days earlier - 1 |
| YTD | last close / last close of the previous calendar year - 1 |
| 1Y | last close / last close on or before the same date a year earlier - 1 |

If the history is too short for a window, the answer is NaN. It is never
quietly replaced by a shorter window.

## Which indices, and why not more

Every symbol was checked on Yahoo on 18 Dec 2026. Only indices with a full
year of daily closes are used. NIFTY Midcap 100, Smallcap 100, Media,
Healthcare, Oil and Gas, Private Bank and Consumer Durables return a **single
bar** on Yahoo, so they are left out rather than shown with no history. NIFTY
500 returns nothing.

Some NSE index symbols contain an underscore (`NIFTY_FIN_SERVICE.NS`), so
`TICKER_PATTERN` now allows `_`.

India VIX is not a price. It is the volatility the options market expects
for NIFTY over the next 30 days. Its card has no green or red colour,
because a rise is not "good" or "bad".

## Dates are not mixed

- **Indices:** an index whose last close is older than the others' is
  marked stale. It stays in the table but is left out of the bar chart, and
  its date is shown.
- **Breadth and movers:** only companies quoted on the snapshot's main day
  count. A stock that didn't trade today still carries yesterday's change in
  its quote. On 18 Dec 2026, 129 such companies were left out and the page
  says how many.

## Breadth

The index can rise while most stocks fall, if a few heavyweights carry it.
Breadth shows that:

- **Advance / decline ratio** = rising / falling. Above 1, more stocks rose.
- **At a 52-week high (low):** today's price is at or beyond Yahoo's 52-week
  high (low).
- **Above 200-day average:** the share of the 250 largest companies whose
  last close is above their 200-day simple average. It is a common measure of
  how broad a long-term uptrend is. It uses the screener's price panel, which
  is cached, so it costs nothing extra after the first load.

Only companies count (main board and SME). ETFs, REITs and test symbols are
left out, using `instrument_kind` from Stage 3.

## A data trap: moves that are really corporate actions

On 18 Dec 2026 the top loser was a company at **-49.7%**. A 1:1 bonus or a
2:1 split halves the share price, and Yahoo's day change compares it with
the previous unadjusted close. A one-day move beyond 20%, NSE's widest daily
price band, is therefore treated as suspect:

- it is left out of the gainers and losers lists, and of the sector averages;
- the page names it and explains why, so you can check the company's
  announcements.

## Live check, 18 Dec 2026 close

| Item | Value |
| --- | --- |
| NIFTY 50 | 25,728.55, +0.27% |
| India VIX | 13.39, -5.4% |
| Best and worst sector, 1 day | PSU Bank +3.1%, Realty -1.8% |
| Breadth | 1,448 rising, 1,621 falling, 56 flat (ratio 0.89) |
| Top 250 above 200-day average | 60% |

So the index rose while slightly more stocks fell: large companies did
better than small ones that day.

## Tests

`tests/test_market_overview.py`, 9 tests:

- window returns by hand, including YTD and 1Y on a known series
- short histories give NaN
- stale indices are left out of the ranking
- every sector symbol is valid
- breadth counts with a stale quote, an ETF and a 52-week high and low
- trend breadth with short and stale histories
- movers exclude ETFs, stale quotes and a -49.6% corporate action
- cap-weighted sector change worked out by hand
- chart colours and labels
- the page on sample data

The old Home test now checks the NIFTY 50 card.

```
ruff check .
pytest -m "not network"
```

## Exercises

1. On a day when NIFTY rises, compare the advance/decline ratio. Was the
   rise broad or narrow?
2. Switch the sector window to 1 year. Which sectors led, and do they still
   lead over 1 month?
3. Change `MOVERS_UNIVERSE` to 100. How do the movers change, and why?
