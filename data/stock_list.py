"""
The list of every stock the app can analyse: all NSE stocks, plus BSE stocks
that are not also listed on NSE.

Where the list comes from
-------------------------
Yahoo Finance has a free stock screener (the same thing behind its "Screeners"
web page). yfinance can ask it for "every equity on exchange NSI (NSE)" and
"every equity on exchange BSE", 250 rows per request. Using Yahoo for the list
means every symbol in it is one Yahoo can also give prices for, so nothing in
the picker leads to a "ticker not found" error.

Broker APIs (Zerodha, Upstox, ...) also publish instrument lists, but their
symbols use the broker's own format and their prices need an account and an
access token. For an analysis app, Yahoo's list is enough.

How the app uses it
-------------------
1. A copy ships with the project in data/stock_list.csv, so the app works
   offline and starts instantly.
2. "Refresh list" on the Find stocks page downloads a fresh copy into
   .cache/stock_list.csv, which is used from then on.
3. `python -m scripts.update_stock_list` rewrites data/stock_list.csv itself
   (commit it so the deployed app gets new listings too).

The file starts with one comment line, "# as_of=YYYY-MM-DD", so the app can
say how old the list is.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from data.exceptions import DataProviderError
from utils.config import (
    MARKET_INDICES,
    SCREENER_PAGE_SIZE,
    STOCK_EXCHANGES,
    STOCK_LIST_CACHE_PATH,
    STOCK_LIST_PATH,
)
from utils.helpers import TICKER_PATTERN

logger = logging.getLogger(__name__)

COLUMNS: list[str] = ["symbol", "name", "exchange", "market_cap"]

# Same rule as utils.helpers.normalize_ticker, so every listed symbol is accepted.
_SYMBOL_PATTERN = TICKER_PATTERN

# A screener function: (exchange code, offset, page size) -> Yahoo's answer,
# a dict with "total" and "quotes". Tests pass a fake one.
Screener = Callable[[str, int, int], dict]


@dataclass
class StockList:
    """The table of stocks plus where it came from and how old it is."""

    table: pd.DataFrame          # columns: COLUMNS, one row per symbol
    source: str                  # "bundled", "refreshed" or "Yahoo Finance"
    as_of: date | None

    def __len__(self) -> int:
        return len(self.table)

    def names(self) -> dict[str, str]:
        """Symbol -> company name, for labels in pickers and charts."""
        return dict(zip(self.table["symbol"], self.table["name"], strict=True))

    def symbols(self) -> list[str]:
        return self.table["symbol"].tolist()


# --------------------------------------------------------------------------- #
# Building the list from Yahoo's screener answers
# --------------------------------------------------------------------------- #
def _company_key(name: str) -> str:
    """'The Tata Power Company Limited' and 'TATA POWER COMPANY LTD.' -> the same key."""
    name = name.lower().removeprefix("the ").replace("limited", "ltd")
    return re.sub(r"[^a-z0-9]", "", name)


def build_stock_list(quotes_by_exchange: dict[str, list[dict]]) -> pd.DataFrame:
    """
    Turn raw screener rows into the clean table the app uses.

    Rules:
    * a row needs a symbol in a valid format and a company name;
    * NSE's dummy "...NSETEST" symbols are dropped;
    * every NSE stock is kept;
    * a BSE stock is kept only if the company is not on NSE already (same
      symbol or same company name) and Yahoo reports a market value for it.
      BSE also lists thousands of mutual-fund units and dormant shells, which
      have no market value and are not useful here.
    """
    rows = []
    for code, quotes in quotes_by_exchange.items():
        exchange = STOCK_EXCHANGES.get(code, code)
        for q in quotes:
            symbol = str(q.get("symbol") or "").upper()
            name = (q.get("longName") or q.get("shortName") or "").strip()
            if not name or not _SYMBOL_PATTERN.match(symbol) or "TEST." in symbol:
                continue
            market_cap = q.get("marketCap")
            rows.append({"symbol": symbol, "name": " ".join(name.split()),
                         "exchange": exchange,
                         "market_cap": float(market_cap) if market_cap else None})
    table = pd.DataFrame(rows, columns=COLUMNS)

    nse = table[table["exchange"] == "NSE"]
    nse_bases = set(nse["symbol"].str.removesuffix(".NS"))
    nse_names = set(nse["name"].map(_company_key))
    bse = table[table["exchange"] == "BSE"]
    bse_only = bse[~bse["symbol"].str.removesuffix(".BO").isin(nse_bases)
                   & ~bse["name"].map(_company_key).isin(nse_names)
                   & bse["market_cap"].notna()]

    table = pd.concat([nse, bse_only, table[~table["exchange"].isin(["NSE", "BSE"])]])
    table = table.drop_duplicates("symbol").sort_values("symbol").reset_index(drop=True)
    table["market_cap"] = table["market_cap"].astype("float64")
    return table


def yahoo_screener(exchange: str, offset: int, size: int) -> dict:
    """One page of Yahoo's screener: every equity on one exchange."""
    import yfinance as yf

    query = yf.EquityQuery("eq", ["exchange", exchange])
    return yf.screen(query, offset=offset, size=size, sortField="ticker", sortAsc=True)


def fetch_stock_list(screener: Screener | None = None,
                     page_size: int = SCREENER_PAGE_SIZE) -> pd.DataFrame:
    """
    Download the full list from Yahoo, page by page.

    Raises:
        DataProviderError: if Yahoo can't be reached or returns nothing.
    """
    screener = screener or yahoo_screener
    raw: dict[str, list[dict]] = {}
    for code in STOCK_EXCHANGES:
        quotes: list[dict] = []
        offset = 0
        while True:
            try:
                page = screener(code, offset, page_size)
            except Exception as exc:  # noqa: BLE001 - any failure means "try later"
                raise DataProviderError(
                    f"Could not download the stock list from Yahoo: {exc}") from exc
            batch = page.get("quotes") or []
            quotes.extend(batch)
            offset += page_size
            if not batch or offset >= int(page.get("total") or 0):
                break
        logger.info("Stock list: %d rows from %s", len(quotes), code)
        raw[code] = quotes
    table = build_stock_list(raw)
    if table.empty:
        raise DataProviderError("Yahoo returned an empty stock list. Try again later.")
    return table


# --------------------------------------------------------------------------- #
# Saving and loading
# --------------------------------------------------------------------------- #
def save_stock_list(table: pd.DataFrame, path: Path, as_of: date | None = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    as_of = as_of or date.today()
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(f"# as_of={as_of.isoformat()}\n")
        table[COLUMNS].to_csv(f, index=False)


def read_stock_list(path: Path) -> tuple[pd.DataFrame, date | None]:
    """Read a saved list. Returns (table, date it was made)."""
    path = Path(path)
    with path.open(encoding="utf-8") as f:
        first = f.readline().strip()
        as_of = None
        if first.startswith("# as_of="):
            as_of = date.fromisoformat(first.removeprefix("# as_of="))
        else:
            f.seek(0)
        # keep_default_na=False: a company literally named "NA" stays a name.
        table = pd.read_csv(f, dtype={"symbol": str, "name": str, "exchange": str},
                            keep_default_na=False, na_values={"market_cap": [""]})
    return table[COLUMNS], as_of


def load_stock_list(bundled: Path | None = None,
                    refreshed: Path | None = None) -> StockList:
    """
    The newest list available on disk: a refreshed copy if there is one newer
    than the bundled file, otherwise the bundled file. Never uses the network.

    If neither file can be read, falls back to just the market indices, so the
    app still works (any symbol can still be typed in).
    """
    bundled = bundled or STOCK_LIST_PATH
    refreshed = refreshed or STOCK_LIST_CACHE_PATH
    candidates = []
    for path, source in ((refreshed, "refreshed"), (bundled, "bundled")):
        try:
            table, as_of = read_stock_list(path)
        except FileNotFoundError:
            continue
        except Exception as exc:  # noqa: BLE001 - a broken file is skipped, not fatal
            logger.warning("Ignoring unreadable stock list %s: %s", path, exc)
            continue
        candidates.append((as_of or date.min, source, table))
    if not candidates:
        logger.warning("No stock list found; offering indices only.")
        return StockList(with_indices(pd.DataFrame(columns=COLUMNS)), "indices only", None)
    as_of, source, table = max(candidates, key=lambda c: c[0])
    return StockList(with_indices(table), source, None if as_of == date.min else as_of)


def refresh_stock_list(path: Path | None = None,
                       screener: Screener | None = None) -> StockList:
    """Download a fresh list, save it to `path` (default: the .cache copy) and return it."""
    table = fetch_stock_list(screener)
    save_stock_list(table, path or STOCK_LIST_CACHE_PATH)
    return StockList(with_indices(table), "Yahoo Finance", date.today())


def with_indices(table: pd.DataFrame) -> pd.DataFrame:
    """Add the market indices (NIFTY 50, SENSEX, ...) at the top of the table."""
    indices = pd.DataFrame({"symbol": list(MARKET_INDICES), "name": list(MARKET_INDICES.values()),
                            "exchange": "Index", "market_cap": float("nan")})
    rest = table[~table["symbol"].isin(MARKET_INDICES)]
    if rest.empty:
        return indices.reset_index(drop=True)
    return pd.concat([indices, rest], ignore_index=True)


# --------------------------------------------------------------------------- #
# Searching
# --------------------------------------------------------------------------- #
def search_stocks(table: pd.DataFrame, query: str,
                  exchanges: list[str] | None = None,
                  limit: int | None = None) -> pd.DataFrame:
    """
    Find stocks by symbol or company name, best matches first.

    Every word of the query must appear in the symbol or the name, so
    "tata power" finds Tata Power but not every Tata company. Results are
    ranked: exact symbol, then symbol starting with the query, then a name
    word starting with it, then anything containing it. Ties go to the larger
    company (higher market value).
    """
    result = table
    if exchanges:
        result = result[result["exchange"].isin(exchanges)]
    words = query.upper().split()
    if not words:
        ranked = result.sort_values("market_cap", ascending=False, na_position="last",
                                    kind="stable")
        return ranked.head(limit) if limit else ranked

    base = result["symbol"].str.upper().str.replace(r"\.(NS|BO)$", "", regex=True) \
        .str.lstrip("^")
    name = result["name"].str.upper()
    haystack = base + " " + name
    mask = pd.Series(True, index=result.index)
    for word in words:
        mask &= haystack.str.contains(word, regex=False)
    result, base, name = result[mask], base[mask], name[mask]

    first = words[0]
    joined = "".join(words)
    rank = pd.Series(3, index=result.index)
    rank[name.str.contains(r"(?:^|\s)" + re.escape(first), regex=True)] = 2
    rank[base.str.startswith(joined)] = 1
    rank[base == joined] = 0
    # Indices are few and well known: "nifty" or "sensex" should list them first.
    rank[(result["exchange"] == "Index") & name.str.contains(first, regex=False)] = 0

    ordered = result.assign(_rank=rank, _cap=result["market_cap"].fillna(-1))
    ordered = ordered.sort_values(["_rank", "_cap"], ascending=[True, False], kind="stable")
    ordered = ordered.drop(columns=["_rank", "_cap"])
    return ordered.head(limit) if limit else ordered


def label(symbol: str, names: dict[str, str]) -> str:
    """'RELIANCE.NS' -> 'RELIANCE · Reliance Industries Limited' for pickers."""
    name = names.get(symbol)
    short = symbol.removesuffix(".NS")
    if not name:
        return short
    if symbol.startswith("^"):
        return name
    return f"{short} · {name}"
