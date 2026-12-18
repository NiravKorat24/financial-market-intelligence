"""
Many stocks at once: a quote snapshot and a panel of price histories.

The screener (Stage 3) and the market overview (Stage 4) look at hundreds of
stocks, so downloading them one by one would take minutes. This module uses
Yahoo's two batch tools:

1. **Quote snapshot** (`fetch_quote_snapshot`): Yahoo's stock screener returns
   250 stocks per request with price, day change, volume, 52-week range,
   market cap, P/E, P/B, dividend yield, EPS and book value. One query per
   Yahoo sector also tells us each stock's sector. About 30 small requests
   cover every NSE stock. Cached for SNAPSHOT_TTL_SECONDS.
2. **Price panel** (`fetch_price_panel`): `yfinance.download` fetches a year
   of daily bars for many symbols in one call (about 30 seconds for 250).
   Each history is cleaned exactly like a single download and saved in the
   same Parquet cache as MarketDataService, so the two share files.

Both say where they came from and when. The snapshot's prices are Yahoo's
quote prices (delayed about 15 minutes during market hours). The price panel
keeps finished bars only, like the rest of the app.

Sample mode (`SampleSnapshotProvider`) makes up a snapshot for the largest
stocks in the bundled list, clearly marked synthetic.
"""

import logging
import re
import time
import warnings
import zlib
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from data.cache import DiskCache
from data.data_cleaning import clean_price_data, split_incomplete_bar
from data.exceptions import DataProviderError
from data.sample_provider import SampleDataProvider
from utils.config import (
    CACHE_TTL_SECONDS,
    MARKET_TIMEZONE,
    SCREENER_PAGE_SIZE,
    SNAPSHOT_CACHE_DIR,
    SNAPSHOT_TTL_SECONDS,
    YAHOO_SECTORS,
)
from utils.market_hours import last_settled_close, now_ist

logger = logging.getLogger(__name__)

# A screener function: (sector or None, offset, page size) -> Yahoo's answer,
# a dict with "total" and "quotes". Tests pass a fake one.
SectorScreener = Callable[[str | None, int, int], dict]

# Snapshot columns, in order. Percentages are fractions (0.012 = 1.2%).
SNAPSHOT_COLUMNS: list[str] = [
    "name", "sector", "price", "change_1d", "volume", "avg_volume_3m",
    "high_52w", "low_52w", "market_cap", "market_cap_calculated", "pe", "pb",
    "dividend_yield", "eps_ttm", "book_value", "quote_time", "kind",
]

# What kind of instrument a row is. Yahoo labels everything on NSE "EQUITY",
# including ETFs, REITs and NSE's test symbols, so we tell them apart by the
# NSE series suffix and the name. Only "Stock" and "SME stock" are companies.
INSTRUMENT_KINDS: tuple[str, ...] = ("Stock", "SME stock", "ETF", "REIT / InvIT",
                                     "Block deal", "Test symbol")
COMPANY_KINDS: tuple[str, ...] = ("Stock", "SME stock")
_ETF_NAME = re.compile(r"\bETF\b|BEES\b|\bFUND\b", re.IGNORECASE)
_TRUST_NAME = re.compile(r"\bREITS?\b|\bINVITS?\b", re.IGNORECASE)


def instrument_kind(symbol: str, name: str | None) -> str:
    """Stock, SME stock, ETF, REIT / InvIT, Block deal or Test symbol."""
    code = symbol.removesuffix(".NS").removesuffix(".BO").upper()
    series = code.rsplit("-", 1)[1] if "-" in code else ""
    name = name or ""
    if "NSETEST" in code:
        return "Test symbol"
    if series == "BL":
        return "Block deal"
    if series in ("RR", "IV") or _TRUST_NAME.search(name):
        return "REIT / InvIT"
    if series == "E1" or code.endswith(("BEES", "ETF")) or _ETF_NAME.search(name):
        return "ETF"
    if series == "SM":
        return "SME stock"
    return "Stock"


@dataclass
class QuoteSnapshot:
    """One quote row per stock (index: Yahoo symbol) plus provenance."""

    table: pd.DataFrame
    source: str
    retrieved_at: datetime
    synthetic: bool = False
    from_cache: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def quote_time(self) -> pd.Timestamp | None:
        """The most common quote time: what 'as of' the snapshot is."""
        times = self.table["quote_time"].dropna()
        return times.mode().iloc[0] if not times.empty else None


# --------------------------------------------------------------------------- #
# Turning Yahoo's quote rows into a table
# --------------------------------------------------------------------------- #
def _float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return np.nan


def snapshot_row(quote: dict, sector: str | None) -> dict:
    """
    One Yahoo screener quote -> one snapshot row.

    Unit fixes, the same as for single companies:
    - regularMarketChangePercent is in percent (1.8 = 1.8%) -> fraction.
    - dividendYield is in percent (1.92 = 1.92%) -> fraction.
    Market cap: Yahoo leaves it empty for a few large companies (TCS in
    December 2026). Then it is price x sharesOutstanding, and flagged.
    """
    price = _float(quote.get("regularMarketPrice"))
    cap = _float(quote.get("marketCap"))
    calculated = False
    if np.isnan(cap):
        shares = _float(quote.get("sharesOutstanding"))
        if not np.isnan(shares) and not np.isnan(price):
            cap, calculated = price * shares, True
    stamp = quote.get("regularMarketTime")
    return {
        "symbol": quote.get("symbol"),
        "name": quote.get("longName") or quote.get("shortName") or quote.get("symbol"),
        "sector": sector,
        "price": price,
        "change_1d": _float(quote.get("regularMarketChangePercent")) / 100,
        "volume": _float(quote.get("regularMarketVolume")),
        "avg_volume_3m": _float(quote.get("averageDailyVolume3Month")),
        "high_52w": _float(quote.get("fiftyTwoWeekHigh")),
        "low_52w": _float(quote.get("fiftyTwoWeekLow")),
        "market_cap": cap,
        "market_cap_calculated": calculated,
        "pe": _float(quote.get("trailingPE")),
        "pb": _float(quote.get("priceToBook")),
        "dividend_yield": _float(quote.get("dividendYield")) / 100,
        "eps_ttm": _float(quote.get("epsTrailingTwelveMonths")),
        "book_value": _float(quote.get("bookValue")),
        "quote_time": (pd.Timestamp(int(stamp), unit="s", tz="UTC").tz_convert(MARKET_TIMEZONE)
                       if stamp else pd.NaT),
        "kind": instrument_kind(str(quote.get("symbol") or ""),
                                quote.get("longName") or quote.get("shortName")),
    }


def build_snapshot(rows: list[dict]) -> pd.DataFrame:
    """Rows -> table indexed by symbol, one row per stock."""
    if not rows:
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    table = pd.DataFrame(rows).dropna(subset=["symbol"])
    # A stock appears twice (its sector query and the catch-all query), and
    # Yahoo sometimes leaves a field empty in one answer but not the other.
    # Keep the first non-empty value per column, sector rows first.
    table = table.sort_values("sector", na_position="last", kind="stable")
    table = table.groupby("symbol", sort=True).first()
    table["market_cap_calculated"] = table["market_cap_calculated"].astype(bool)
    return table[SNAPSHOT_COLUMNS]


def yahoo_sector_screener(exchange: str = "NSI") -> SectorScreener:
    """Pages of Yahoo's screener for one exchange, optionally one sector."""
    import yfinance as yf

    def screen(sector: str | None, offset: int, size: int) -> dict:
        query = yf.EquityQuery("eq", ["exchange", exchange])
        if sector:
            query = yf.EquityQuery("and", [query, yf.EquityQuery("eq", ["sector", sector])])
        return yf.screen(query, offset=offset, size=size, sortField="ticker", sortAsc=True)

    return screen


def fetch_quote_rows(screener: SectorScreener, page_size: int = SCREENER_PAGE_SIZE
                     ) -> list[dict]:
    """Every quote: one paged query per sector, then one for all (catches unclassified)."""
    rows: list[dict] = []
    for sector in (*YAHOO_SECTORS, None):
        offset = 0
        while True:
            try:
                page = screener(sector, offset, page_size)
            except Exception as exc:  # noqa: BLE001 - any failure means "try later"
                raise DataProviderError(f"Yahoo's screener did not answer: {exc}") from exc
            batch = page.get("quotes") or []
            rows.extend(snapshot_row(q, sector) for q in batch)
            offset += page_size
            if not batch or offset >= int(page.get("total") or 0):
                break
    return rows


class SampleSnapshotProvider:
    """Made-up quotes for the largest stocks in the bundled list. Never real data."""

    name = "sample data"
    synthetic = True

    def __init__(self, symbols: list[str], names: dict[str, str] | None = None) -> None:
        self.symbols = symbols
        self.names = names or {}

    def rows(self) -> list[dict]:
        out = []
        for i, symbol in enumerate(self.symbols):
            rng = np.random.default_rng(zlib.crc32(symbol.encode()))
            price = float(rng.uniform(100, 3000))
            eps = price / float(rng.uniform(8, 60))
            out.append({
                "symbol": symbol, "name": self.names.get(symbol, symbol),
                "sector": YAHOO_SECTORS[i % len(YAHOO_SECTORS)] if i % 17 else None,
                "price": price, "change_1d": float(rng.normal(0, 0.015)),
                "volume": float(rng.integers(1e5, 2e7)),
                "avg_volume_3m": float(rng.integers(1e5, 2e7)),
                "high_52w": price * float(rng.uniform(1.0, 1.5)),
                "low_52w": price * float(rng.uniform(0.6, 1.0)),
                "market_cap": 2e13 / (i + 1), "market_cap_calculated": False,
                "pe": price / eps if i % 11 else np.nan,
                "pb": float(rng.uniform(0.8, 12)),
                "dividend_yield": float(rng.uniform(0, 0.04)) if i % 5 else np.nan,
                "eps_ttm": eps, "book_value": price / float(rng.uniform(0.8, 12)),
                "quote_time": now_ist().normalize() - pd.Timedelta(hours=8, minutes=30),
                "kind": "Stock",
            })
        return out


# --------------------------------------------------------------------------- #
# Filling in missing market caps
# --------------------------------------------------------------------------- #
# A shares lookup: symbol -> number of shares, or None. Tests pass a fake one.
SharesLookup = Callable[[str], float | None]


def yahoo_shares(symbol: str) -> float | None:
    """Shares outstanding from Yahoo's quote page (one small request)."""
    import yfinance as yf

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            shares = yf.Ticker(symbol).fast_info["shares"]
    except Exception:  # noqa: BLE001 - unknown stays unknown
        return None
    return float(shares) if shares else None


def fill_missing_market_caps(table: pd.DataFrame, lookup: SharesLookup,
                             limit: int = 80, workers: int = 8) -> list[str]:
    """
    Price x shares for actively traded companies whose market cap Yahoo's
    screener leaves empty (TCS, MCX, TVS Motor, IOC in December 2026).

    Without this, those companies would fall out of every market-cap band.
    Only the `limit` most traded companies are looked up (one request each);
    the rest stay unknown. Returns the symbols that were filled, which are
    flagged `market_cap_calculated`.
    """
    traded = table["price"] * table["avg_volume_3m"].fillna(table["volume"])
    gaps = table.index[table["market_cap"].isna() & table["kind"].isin(COMPANY_KINDS)
                       & traded.gt(0)]
    gaps = traded.loc[gaps].sort_values(ascending=False).index[:limit].tolist()
    if not gaps:
        return []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        shares = dict(zip(gaps, pool.map(lookup, gaps), strict=True))
    filled = []
    for symbol, count in shares.items():
        price = table.at[symbol, "price"]
        if count and count > 0 and pd.notna(price):
            table.at[symbol, "market_cap"] = price * count
            table.at[symbol, "market_cap_calculated"] = True
            filled.append(symbol)
    return filled


# --------------------------------------------------------------------------- #
# Snapshot with cache
# --------------------------------------------------------------------------- #
def fetch_quote_snapshot(screener: SectorScreener | None = None,
                         cache_dir: Path = SNAPSHOT_CACHE_DIR,
                         ttl_seconds: int = SNAPSHOT_TTL_SECONDS,
                         sample: SampleSnapshotProvider | None = None,
                         force_refresh: bool = False,
                         shares_lookup: SharesLookup | None = None) -> QuoteSnapshot:
    """
    The quote snapshot for every NSE stock, from cache when fresh.

    Raises DataProviderError if Yahoo can't be reached and nothing is cached.
    """
    if sample is not None:
        return QuoteSnapshot(build_snapshot(sample.rows()), sample.name,
                             now_ist().to_pydatetime(), synthetic=True,
                             notes=["Synthetic sample quotes: none of these numbers are real."])
    path = Path(cache_dir) / "nse_quotes.parquet"
    if path.exists() and not force_refresh and time.time() - path.stat().st_mtime < ttl_seconds:
        try:
            table = pd.read_parquet(path)
            if not set(SNAPSHOT_COLUMNS) <= set(table.columns):
                raise ValueError("cache from an older version")
            written = pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC")
            return QuoteSnapshot(table, "yfinance",
                                 written.tz_convert(MARKET_TIMEZONE).floor("us").to_pydatetime(),
                                 from_cache=True)
        except Exception as exc:  # noqa: BLE001 - a corrupt cache is not fatal
            logger.warning("Ignoring unreadable snapshot cache: %s", exc)
    table = build_snapshot(fetch_quote_rows(screener or yahoo_sector_screener()))
    if table.empty:
        raise DataProviderError("Yahoo's screener returned no stocks. Try again later.")
    fill_missing_market_caps(table, shares_lookup or yahoo_shares)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        table.to_parquet(path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not cache the snapshot: %s", exc)
    return QuoteSnapshot(table, "yfinance", now_ist().floor("us").to_pydatetime())


# --------------------------------------------------------------------------- #
# Price panel
# --------------------------------------------------------------------------- #
# A batch downloader: (symbols, period) -> {symbol: raw OHLCV DataFrame}.
BatchDownloader = Callable[[list[str], str], dict[str, pd.DataFrame]]


def yahoo_batch_download(symbols: list[str], period: str) -> dict[str, pd.DataFrame]:
    """Daily bars for many symbols in one yfinance.download call."""
    import yfinance as yf

    try:
        data = yf.download(symbols, period=period, interval="1d", auto_adjust=False,
                           actions=True, group_by="ticker", progress=False, threads=True)
    except Exception as exc:  # noqa: BLE001
        raise DataProviderError(f"Batch download failed: {exc}") from exc
    out = {}
    if data is None or data.empty:
        return out
    for symbol in symbols:
        if isinstance(data.columns, pd.MultiIndex):
            if symbol not in data.columns.get_level_values(0):
                continue
            frame = data[symbol]
        else:
            frame = data
        frame = frame.dropna(how="all")
        if not frame.empty:
            out[symbol] = frame
    return out


@dataclass
class PricePanel:
    """Clean daily histories for many symbols, plus what could not be loaded."""

    prices: dict[str, pd.DataFrame]
    missing: list[str]
    period: str
    retrieved_at: datetime
    synthetic: bool = False

    @property
    def last_dates(self) -> pd.Series:
        """Last bar date of every symbol."""
        return pd.Series({s: df.index.max() for s, df in self.prices.items()}, dtype=object)

    @property
    def as_of(self) -> pd.Timestamp | None:
        """The latest date most symbols share: the panel's common 'as of' date."""
        dates = self.last_dates
        return pd.Timestamp(dates.mode().iloc[0]) if len(dates) else None


def fetch_price_panel(symbols: list[str], period: str = "1y",
                      downloader: BatchDownloader | None = None,
                      cache: DiskCache | None = None, sample: bool = False,
                      chunk_size: int = 100,
                      progress: Callable[[float], None] | None = None) -> PricePanel:
    """
    Finished daily bars for every symbol, using the shared Parquet cache.

    Only symbols whose cache is missing or stale are downloaded, in chunks of
    `chunk_size`. A symbol Yahoo has no data for goes into `missing`; it is
    never filled in.
    """
    now = now_ist()
    if sample:
        provider = SampleDataProvider()
        prices = {}
        for s in symbols:
            clean, _ = clean_price_data(provider.fetch(s, period, "1d"))
            prices[s] = clean
        return PricePanel(prices, [], period, now.to_pydatetime(), synthetic=True)

    cache = cache or DiskCache()
    downloader = downloader or yahoo_batch_download
    ttl = CACHE_TTL_SECONDS["1d"]
    saved_after = last_settled_close(now).timestamp()
    prices: dict[str, pd.DataFrame] = {}
    todo = []
    for s in symbols:
        hit = cache.get(s, period, "1d", ttl, saved_after)
        if hit is None:
            todo.append(s)
        else:
            prices[s] = hit
    for start in range(0, len(todo), chunk_size):
        chunk = todo[start:start + chunk_size]
        for symbol, raw in downloader(chunk, period).items():
            try:
                clean, _ = clean_price_data(raw)
            except ValueError as exc:
                logger.warning("Skipping %s: %s", symbol, exc)
                continue
            if clean.empty:
                continue
            cache.set(symbol, period, "1d", clean)
            prices[symbol] = clean
        if progress:
            progress(min(1.0, (start + len(chunk)) / len(todo)))
    # Finished bars only, like everywhere else in the app.
    for s, df in list(prices.items()):
        finished, _ = split_incomplete_bar(df, "1d", now)
        if finished.empty:
            del prices[s]
        else:
            prices[s] = finished
    missing = [s for s in symbols if s not in prices]
    return PricePanel(prices, missing, period, now.floor("us").to_pydatetime())
