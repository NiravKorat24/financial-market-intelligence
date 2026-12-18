# Stock List Guide: Every NSE and BSE Stock

Until now the pickers offered 17 popular stocks, and anything else had to be
typed as an exact symbol. Now every page can reach **every NSE stock (3,611)
plus every stock listed only on BSE (2,197)**, searchable by company name.

Read this alongside `data/stock_list.py`, `pages/find_stocks.py` and
`tests/test_stock_list.py`.

---

## 1. What was added or changed

| File | Job |
|---|---|
| `data/stock_list.py` | Download, clean, save, load and search the list of stocks |
| `data/stock_list.csv` | The list itself, shipped with the app (about 300 KB) |
| `scripts/update_stock_list.py` | Re-download the list: `python -m scripts.update_stock_list` |
| `pages/find_stocks.py` | New **Find stocks** page: search, filter by exchange, open a stock |
| `dashboard/data.py` | `load_stocks()`, `refresh_stocks()`, `picker_options()` |
| `dashboard/ui.py` | `ticker_picker()` now offers the whole list, with company names |
| `pages/compare.py` | The comparison picker offers the whole list too |
| `utils/config.py` | Stock-list settings; `TATAMOTORS` replaced by `TMPV` (see section 6) |
| `tests/test_stock_list.py` | 24 tests with a fake Yahoo, plus checks on the shipped CSV |
| `tests/test_dashboard_offline.py` | 5 more tests: the pickers and the Find stocks page |

---

## 2. Did we need a broker API?

The request was "add a broker API so the user has access to all stocks". Before
writing code it is worth asking what a broker API would actually add.

**Prices:** Yahoo Finance already has daily and weekly prices for practically
every NSE and BSE stock. A sample of 14 random symbols from the new list (7 BSE,
7 NSE, small and large) all downloaded fine. So "access" to prices was never
the problem.

**What was missing** was a way to *find* stocks: the app only knew 17 names.

The Indian broker APIs compared (December 2026):

| Broker | Cost | Free market data? | Login |
|---|---|---|---|
| Zerodha Kite Connect | ₹500/month for data (Personal plan is free but has no data) | No | Token expires every day |
| Upstox | Free | Yes | Read-only "Analytics Token" valid 1 year |
| Angel One SmartAPI | Free | Yes | Daily login with TOTP |
| Fyers | Free | Yes | Daily OAuth login |
| Dhan | Data API ₹499/month | No | Long-lived token |

Sources: [broker API charges compared](https://cernoquant.com/blog/broker-api-charges-comparison),
[Upstox Analytics Token](https://upstox.com/developer/api-documentation/analytics-token/).

Every one of them needs an account with that broker, and most need a fresh
login every day, which a deployed web app can't do by itself. Their prices
are also **not adjusted for dividends**, which would make the return and
volatility numbers from Phase 2 less accurate than Yahoo's `Adj Close`.

**Decision:** no broker for now. The stock list comes from Yahoo's own free
screener, so every symbol in it is one Yahoo can give prices for. If live
tick-by-tick prices are wanted later, Upstox is the best fit (free, and its
1-year read-only token means no daily login). It would be a new
`MarketDataProvider` subclass in `data/providers.py`, with the token kept in
`.streamlit/secrets.toml` (already in `.gitignore`), never in the code.

---

## 3. Where the list comes from

Yahoo's website has a stock screener ("show me every equity on exchange X").
yfinance can call it:

```python
import yfinance as yf
query = yf.EquityQuery("eq", ["exchange", "NSI"])      # NSI = Yahoo's code for NSE
page = yf.screen(query, offset=0, size=250, sortField="ticker", sortAsc=True)
page["total"]    # 3654
page["quotes"]   # 250 dicts: symbol, longName, marketCap, ...
```

It returns at most 250 rows per request, so `fetch_stock_list()` asks again
with `offset=250`, `500`, ... until it has `total` rows. That is **pagination**,
the same idea as "page 2 of search results".

NSE needs 15 requests and BSE 21.

### Cleaning rules (`build_stock_list`)

The raw answer has some junk, so:

1. A row needs a company name and a valid symbol (the same rule as
   `normalize_ticker`, so every listed symbol can be used).
2. NSE's dummy test symbols (`011NSETEST.NS` ...) are dropped.
3. Every NSE stock is kept.
4. A BSE stock is kept **only if it is not already on NSE**. Most big companies
   are listed on both exchanges, and showing Reliance twice helps nobody. "The
   same company" means the same symbol (`RELIANCE.BO` vs `RELIANCE.NS`) or the
   same name after tidying ("The Tata Power Company Limited" and
   "TATA POWER COMPANY LTD." both become `tatapowercompanyltd`).
5. BSE-only rows also need a market value. BSE lists thousands of mutual-fund
   units and dormant shells, which Yahoo gives no market value for.

Result: 3,654 + 5,046 raw rows become 3,611 NSE + 2,197 BSE-only stocks.

The four indices (NIFTY 50, NIFTY Bank, NIFTY IT, SENSEX) are added from
`MARKET_INDICES` in `utils/config.py`.

---

## 4. Shipped file, refresh, and fallback

Downloading 36 pages every time someone opens the app would be slow and rude
to Yahoo. So:

- `data/stock_list.csv` is **committed to the repo**. The app reads it from
  disk: instant, and it works offline and in the CI tests.
- The first line is `# as_of=2026-12-18`, so the app can show how old it is.
- **Refresh list from Yahoo** (on Find stocks, under "Is the list out of
  date?") downloads a fresh copy into `.cache/stock_list.csv`. The app uses
  whichever of the two files is newer.
- `python -m scripts.update_stock_list` rewrites the shipped file. Run it every
  month or two and commit it so the deployed app gets new IPOs.
- If both files are missing or broken, the app still works with just the
  indices, and any symbol can still be typed in.

Nothing in this feature changes how prices are downloaded, cached or cleaned.

---

## 5. Search (`search_stocks`)

Typing "tata power" should show Tata Power first, not every Tata company:

1. **Every word must match** somewhere in the symbol or name.
2. Matches are **ranked**: exact symbol (0), symbol starts with the query (1),
   a word in the name starts with it (2), anything else (3). Indices whose name
   contains the query also rank 0, so "nifty" lists NIFTY 50 first.
3. **Ties go to the bigger company** (higher market value).

The stock pickers use Streamlit's own type-to-search on labels like
`TATAPOWER · The Tata Power Company Limited`. Popular stocks come first, then
indices, then everything else from largest to smallest.

Try it in Python:

```python
from data.stock_list import load_stock_list, search_stocks
stocks = load_stock_list()
search_stocks(stocks.table, "hdfc", limit=5)
search_stocks(stocks.table, "", exchanges=["BSE"], limit=10)   # biggest BSE-only
```

---

## 6. A bug this found: Tata Motors

The popular list had `TATAMOTORS`. Tata Motors demerged in October 2025 and
that symbol no longer trades, so choosing it gave "No price data". Searching the
new list for "tata motors" shows the two companies that replaced it:
`TMPV` (Tata Motors Passenger Vehicles) and `TMCV` (Tata Motors, commercial
vehicles). The popular list now has `TMPV`. A test checks that every popular
symbol is in the shipped list, so this kind of problem is caught next time.

---

## 7. Tests

```bash
pytest tests/test_stock_list.py -v          # 24 tests, no internet
pytest -m "not network"                     # everything offline (250 tests)
```

`fetch_stock_list()` takes a `screener` function as an argument. The tests
pass a fake one that answers from a small hand-written list, so they can check
pagination, the cleaning rules, a network failure and an empty answer without
calling Yahoo. This is the same "inject the dependency" idea as the `clock`
argument in Phase 5.

---

## 8. Exercises

1. Add NIFTY Midcap 100 (`^CRSMID`) to `MARKET_INDICES`. Check the symbol works
   with `python -m scripts.fetch_sample ^CRSMID` first.
2. Add a "Sort by" choice on Find stocks: market value or A to Z.
3. On Find stocks, show how many stocks each exchange filter matches, e.g.
   "NSE (18)".
4. Harder: the screener answer also has `regularMarketPrice` and
   `fiftyTwoWeekChangePercent`. Save them in the list and add a "52-week
   change" column. Why does it make sense to refresh the list more often if
   you do this?
