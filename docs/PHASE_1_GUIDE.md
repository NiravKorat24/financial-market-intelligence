# Phase 1 Guide: Foundation and Data Collection

This guide explains what was built in Phase 1, why each decision was made, and
how to rebuild it yourself on your own machine. Read it alongside the code.

---

## 1. Architecture: what changed from the original plan and why

The original structure is kept. Four additions, each with a reason:

| Addition | Why |
|---|---|
| `data/providers.py` | Separates *where* data comes from (Yahoo) from *what we do* with it. Adding a paid API later means writing one new class, nothing else changes. |
| `data/cache.py` | Caching is its own job; keeping it out of `market_data.py` keeps each file small and testable. |
| `data/exceptions.py` | Lets the dashboard show "ticker not found" vs "Yahoo is down" as different messages. |
| `scripts/` and `docs/` | A place for manual tools (like the RELIANCE check) and for documentation, separate from the app. |

One naming caution: the `data/` folder holds **code**, not data files. Downloaded
prices go in `.cache/`, which is git-ignored so you never commit market data.

Every folder has an empty `__init__.py`. That file turns a folder into a Python
*package*, which is what allows `from data.market_data import ...` to work.

---

## 2. How a request flows through the data layer

```
get_price_history("reliance", "1y", "1d")
        │
        ▼
 1. Validate      normalize_ticker() → "RELIANCE.NS"; check period/interval are supported
        │
        ▼
 2. Cache?        DiskCache.get() → fresh Parquet file exists? return it (no network)
        │ no
        ▼
 3. Download      YFinanceProvider.fetch() → retries with backoff on network errors
        │
        ▼
 4. Clean         clean_price_data() → sorted, de-duplicated, validated DataFrame
        │
        ▼
 5. Save + return DiskCache.set(), then a PriceHistory object (data + metadata)
```

### Key design decisions, in plain language

- **`auto_adjust=False`.** Newer yfinance versions return adjusted prices by
  default and hide the raw ones. We ask for both, because charts need the real
  traded prices and return calculations need adjusted ones.
- **Error classification.** By default yfinance hides errors and returns an
  empty table. We turn that off so we can tell a bad symbol (no point retrying)
  apart from a network failure (worth retrying 3 times, waiting 2s then 4s).
- **Never invent prices.** If a row is broken, it's dropped, not filled.
  Filling a missing price with yesterday's creates a fake "0% return" day.
- **Timezone-naive dates.** Yahoo returns timestamps like
  `2026-12-11 00:00:00+05:30`. We keep the date and drop the timezone so that
  different stocks line up exactly when we compare or correlate them later.
- **Parquet cache.** Unlike CSV, Parquet keeps column types and dates exactly.

### A real data-quality issue we found

The live RELIANCE.NS download contained one bar on **2026-01-15** with volume 0
and Open = High = Low = Close. That's what Yahoo emits for a day the exchange
was closed, most likely a market holiday. Left in, it would add a fake 0%
return day and slightly understate volatility in Phase 2. The cleaner now
removes bars that are both flat and zero-volume, and reports the date it removed.
Bars with zero volume but real price movement are kept.

---

## 3. The data you get back

| Column | Meaning |
|---|---|
| `Open`, `High`, `Low`, `Close` | Prices actually traded that day (₹). Used for candlestick charts. |
| `Adj Close` | Close adjusted backwards for dividends and splits. Used for returns. |
| `Volume` | Number of shares traded. |
| `Dividends` | Dividend per share paid on that date (0 most days). |
| `Stock Splits` | Split ratio on that date (0 most days). |

Example: RELIANCE paid a ₹6 dividend on 2026-06-05. Before that date, `Adj
Close` is slightly lower than `Close` (e.g. 1545.00 vs 1537.89 on 2025-12-11)
because the earlier prices are scaled down so the dividend doesn't look like
a price drop. After it, the two columns are equal.

---

## 4. Reproduce it on your machine

Requires Python 3.10+. Check with `python --version` (or `python3 --version`).

### Windows (PowerShell)
```powershell
cd path\to\financial-market-intelligence
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
pytest
python -m scripts.fetch_sample
```
If PowerShell refuses to run the activate script, run this once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### macOS / Linux
```bash
cd path/to/financial-market-intelligence
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pytest
python -m scripts.fetch_sample
```

You should see `27 passed` and then the RELIANCE.NS table. The second time you
run `fetch_sample`, the "Source" line will say `cache` instead of `live download`.

### Why `python -m scripts.fetch_sample` and not `python scripts/fetch_sample.py`?
`-m` runs the file as a module from the project root, so Python can find the
`data` and `utils` packages. Running the file path directly would fail with
`ModuleNotFoundError: No module named 'data'`.

---

## 5. Try these to check your understanding

1. `python -m scripts.fetch_sample INFY 3mo 1d` — another stock.
2. `python -m scripts.fetch_sample ^NSEI 1y 1d` — the NIFTY 50 index.
3. `python -m scripts.fetch_sample FAKEXYZ` — see the `InvalidTickerError`.
4. `python -m scripts.fetch_sample RELIANCE 7y` — see the `InvalidParameterError`.
5. Open `tests/test_data_layer.py`, pick one test, break the code it checks on
   purpose, run `pytest`, and watch it fail. Then undo your change.
