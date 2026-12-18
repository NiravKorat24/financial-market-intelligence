"""
Company fundamentals: profile, reported ratios and financial statements.

Same shape as the price data layer (data/market_data.py):

    provider (where the numbers come from)  ->  service (cache)  ->  analysis

- `FundamentalsProvider` is the interface. `YFinanceFundamentalsProvider` reads
  Yahoo Finance through yfinance; `SampleFundamentalsProvider` makes up a
  clearly labelled synthetic company for offline tests and demos.
- `FundamentalDataService` adds a disk cache (`.cache/fundamentals/`, 24 hours)
  because statements only change a few times a year.

This module only *collects* the numbers. It does not compute ratios or fix
units: analysis/fundamentals.py does that, so every calculation is in one
place and testable.

What Yahoo gives for Indian companies (checked December 2026):

- Annual statements: about 4 to 5 fiscal years (India's fiscal year ends in
  March, so "2026-03-31" is FY2026). Quarterly: about 5 to 7 quarters.
- Banks and other lenders report differently: no "Total Revenue", "Operating
  Income", "Current Assets" or EV/EBITDA, and often no quarterly cash flow.
- `Ticker.info` has no per-field date. The best "as of" we can show is when we
  downloaded it, plus the latest statement date.
"""

import json
import logging
import time
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from data.exceptions import DataProviderError, DataUnavailableError, InvalidTickerError
from utils.config import (
    FUNDAMENTALS_CACHE_DIR,
    FUNDAMENTALS_CACHE_TTL_SECONDS,
    MARKET_TIMEZONE,
)
from utils.helpers import normalize_ticker

logger = logging.getLogger(__name__)

# The six statement tables, by name. Rows are line items ("Total Revenue"),
# columns are period-end dates, newest first (the way yfinance returns them).
STATEMENTS: tuple[str, ...] = (
    "income_annual", "income_quarterly",
    "balance_annual", "balance_quarterly",
    "cashflow_annual", "cashflow_quarterly",
)

# Ticker.info fields we keep. Anything else Yahoo sends is ignored, so a new
# field can never leak into the app unnoticed.
INFO_FIELDS: tuple[str, ...] = (
    "longName", "shortName", "symbol", "exchange", "fullExchangeName", "currency",
    "financialCurrency", "sector", "industry", "website", "longBusinessSummary",
    "marketCap", "enterpriseValue", "currentPrice", "regularMarketPrice",
    "regularMarketTime", "sharesOutstanding",
    "trailingPE", "forwardPE", "priceToBook", "enterpriseToEbitda",
    "priceToSalesTrailing12Months", "dividendYield", "dividendRate",
    "trailingAnnualDividendYield", "trailingEps", "forwardEps", "bookValue",
    "returnOnEquity", "returnOnAssets", "operatingMargins", "profitMargins",
    "grossMargins", "debtToEquity", "currentRatio", "totalCash", "totalDebt",
    "revenueGrowth", "earningsGrowth", "ebitda", "totalRevenue",
)


@dataclass
class CompanyFundamentals:
    """Everything known about one company's fundamentals, plus its provenance."""

    symbol: str
    info: dict                                   # selected Ticker.info fields
    statements: dict[str, pd.DataFrame]          # keys: STATEMENTS
    source: str                                  # e.g. "yfinance"
    retrieved_at: datetime                       # when it was downloaded (IST)
    from_cache: bool = False
    synthetic: bool = False                      # True for the sample provider
    notes: list[str] = field(default_factory=list)

    def statement(self, name: str) -> pd.DataFrame:
        """One statement table (empty DataFrame if the provider had none)."""
        if name not in STATEMENTS:
            raise ValueError(f"Unknown statement '{name}'. Use one of {STATEMENTS}.")
        return self.statements.get(name, pd.DataFrame())

    @property
    def latest_period(self) -> pd.Timestamp | None:
        """Most recent period end across all statements, or None."""
        dates = [d for df in self.statements.values() for d in df.columns]
        return max(dates) if dates else None


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
class FundamentalsProvider(ABC):
    """Interface every fundamentals source implements."""

    name: str = "abstract"
    synthetic: bool = False

    @abstractmethod
    def fetch(self, symbol: str) -> tuple[dict, dict[str, pd.DataFrame]]:
        """
        Return (info dict, statements dict) for a Yahoo-style symbol.

        Raises InvalidTickerError for unknown symbols and DataProviderError for
        network or service failures.
        """


def _clean_statement(df: pd.DataFrame | None) -> pd.DataFrame:
    """Numeric values, Timestamp columns newest first, all-empty rows and columns dropped."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.apply(pd.to_numeric, errors="coerce")
    out.columns = pd.to_datetime(out.columns).tz_localize(None).normalize()
    out = out.loc[:, ~out.columns.duplicated()]
    out = out.dropna(how="all").dropna(axis=1, how="all")
    return out.sort_index(axis=1, ascending=False)


class YFinanceFundamentalsProvider(FundamentalsProvider):
    """Profile, ratios and statements from Yahoo Finance."""

    name = "yfinance"

    def __init__(self, max_retries: int = 2, backoff_seconds: float = 2.0) -> None:
        import yfinance as yf     # imported here so tests can run without it

        self._yf = yf
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds

    def fetch(self, symbol: str) -> tuple[dict, dict[str, pd.DataFrame]]:
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                ticker = self._yf.Ticker(symbol)
                raw_info = ticker.info or {}
                statements = {
                    "income_annual": ticker.income_stmt,
                    "income_quarterly": ticker.quarterly_income_stmt,
                    "balance_annual": ticker.balance_sheet,
                    "balance_quarterly": ticker.quarterly_balance_sheet,
                    "cashflow_annual": ticker.cashflow,
                    "cashflow_quarterly": ticker.quarterly_cashflow,
                }
            except Exception as exc:  # noqa: BLE001 - classified below
                if "404" in str(exc) or "not found" in str(exc).lower():
                    raise InvalidTickerError(f"'{symbol}' was not found on Yahoo Finance.") \
                        from exc
                last_error = exc
                logger.warning("Fundamentals attempt %d/%d for %s failed: %s",
                               attempt, self.max_retries, symbol, exc)
                if attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * attempt)
                continue
            info = {k: raw_info[k] for k in INFO_FIELDS if raw_info.get(k) is not None}
            cleaned = {k: _clean_statement(v) for k, v in statements.items()}
            if not info.get("longName") and not info.get("shortName") \
                    and all(df.empty for df in cleaned.values()):
                raise InvalidTickerError(f"Yahoo Finance has no company data for '{symbol}'.")
            return info, cleaned
        raise DataProviderError(
            f"Could not download fundamentals for '{symbol}': {last_error}") from last_error


class SampleFundamentalsProvider(FundamentalsProvider):
    """
    A made-up company for offline tests and demos. Never real data.

    Seeded from the symbol, so the same symbol always gives the same numbers.
    The figures are internally consistent (net income below revenue, equity
    plus liabilities equal to assets) so every ratio can be computed.
    """

    name = "sample data"
    synthetic = True

    def fetch(self, symbol: str) -> tuple[dict, dict[str, pd.DataFrame]]:
        if "INVALID" in symbol.upper():
            raise InvalidTickerError(f"'{symbol}' is not a sample company.")
        rng = np.random.default_rng(zlib.crc32(symbol.encode()))
        years = pd.to_datetime([f"{y}-03-31" for y in (2026, 2025, 2024, 2023)])
        quarters = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31",
                                   "2025-12-31", "2025-09-30"])
        base = float(rng.uniform(2e10, 5e11))                 # revenue, Rs
        growth = float(rng.uniform(0.04, 0.18))
        margin = float(rng.uniform(0.06, 0.22))
        shares = float(rng.uniform(5e8, 5e9))

        def annual(scale):
            return np.array([scale / (1 + growth) ** i for i in range(len(years))])

        revenue = annual(base)
        net = revenue * margin
        op_income = revenue * (margin + 0.05)
        income = pd.DataFrame({
            "Total Revenue": revenue, "Gross Profit": revenue * (margin + 0.25),
            "Operating Income": op_income, "EBIT": op_income,
            "Interest Expense": revenue * 0.01, "Net Income": net,
            "Diluted EPS": net / shares, "Basic EPS": net / shares,
        }, index=years).T
        equity = annual(base * 0.9)
        debt = equity * float(rng.uniform(0.05, 1.2))
        balance = pd.DataFrame({
            "Total Assets": equity + debt + revenue * 0.3, "Stockholders Equity": equity,
            "Total Debt": debt, "Current Assets": revenue * 0.45,
            "Current Liabilities": revenue * 0.3, "Cash And Cash Equivalents": revenue * 0.08,
        }, index=years).T
        cashflow = pd.DataFrame({
            "Operating Cash Flow": net * 1.2, "Capital Expenditure": -revenue * 0.06,
            "Free Cash Flow": net * 1.2 - revenue * 0.06,
        }, index=years).T
        q_rev = np.array([base / 4 / (1 + growth / 4) ** i for i in range(len(quarters))])
        q_income = pd.DataFrame({"Total Revenue": q_rev, "Net Income": q_rev * margin,
                                 "Operating Income": q_rev * (margin + 0.05),
                                 "Diluted EPS": q_rev * margin / shares},
                                index=quarters).T
        price = float(net[0] / shares * rng.uniform(12, 40))
        info = {
            "longName": f"{symbol.split('.')[0]} Sample Industries (synthetic)",
            "symbol": symbol, "exchange": "NSI", "currency": "INR",
            "financialCurrency": "INR", "sector": "Industrials",
            "industry": "Sample Manufacturing",
            "longBusinessSummary": "A made-up company generated for offline tests. "
                                   "None of these numbers are real.",
            "currentPrice": price, "marketCap": price * shares, "sharesOutstanding": shares,
            "trailingPE": price / (net[0] / shares), "priceToBook": price * shares / equity[0],
            "dividendRate": round(price * 0.012, 2), "dividendYield": 1.2,
        }
        return info, {"income_annual": income, "income_quarterly": q_income,
                      "balance_annual": balance, "balance_quarterly": pd.DataFrame(),
                      "cashflow_annual": cashflow, "cashflow_quarterly": pd.DataFrame()}


# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #
class FundamentalsCache:
    """
    One folder per symbol: info.json plus one Parquet file per statement.

    Parquet needs text column names, so statements are stored transposed
    (dates as rows) and turned back on reading.
    """

    def __init__(self, cache_dir: Path = FUNDAMENTALS_CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)

    def _folder(self, symbol: str) -> Path:
        return self.cache_dir / symbol.replace("^", "IDX_").replace("&", "AND")

    def get(self, symbol: str, ttl_seconds: int
            ) -> tuple[dict, dict[str, pd.DataFrame], float] | None:
        """(info, statements, written unix time), or None if missing or expired."""
        folder = self._folder(symbol)
        info_path = folder / "info.json"
        if not info_path.exists():
            return None
        written = info_path.stat().st_mtime
        if time.time() - written > ttl_seconds:
            return None
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
            statements = {}
            for name in STATEMENTS:
                path = folder / f"{name}.parquet"
                statements[name] = (pd.read_parquet(path).T if path.exists()
                                    else pd.DataFrame())
        except Exception as exc:  # noqa: BLE001 - a corrupt cache is not fatal
            logger.warning("Ignoring unreadable fundamentals cache for %s: %s", symbol, exc)
            return None
        return info, statements, written

    def set(self, symbol: str, info: dict, statements: dict[str, pd.DataFrame]) -> None:
        folder = self._folder(symbol)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for name, df in statements.items():
                path = folder / f"{name}.parquet"
                if df.empty:
                    path.unlink(missing_ok=True)
                else:
                    df.T.to_parquet(path)
            # info.json last: its time is the cache's "written at".
            (folder / "info.json").write_text(json.dumps(info, default=str), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not write fundamentals cache for %s: %s", symbol, exc)


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #
class FundamentalDataService:
    """Validates the symbol, uses the cache, and delegates to a provider."""

    def __init__(self, provider: FundamentalsProvider | None = None,
                 cache: FundamentalsCache | None = None, use_cache: bool = True,
                 ttl_seconds: int = FUNDAMENTALS_CACHE_TTL_SECONDS) -> None:
        self.provider = provider or YFinanceFundamentalsProvider()
        self.cache = cache or FundamentalsCache()
        # Synthetic data is never written to disk, so it can't pass for real data.
        self.use_cache = use_cache and not self.provider.synthetic
        self.ttl_seconds = ttl_seconds

    def get_cached(self, symbol: str) -> CompanyFundamentals | None:
        """Fundamentals from the disk cache only (no network), or None."""
        if not self.use_cache:
            return None
        hit = self.cache.get(symbol, self.ttl_seconds)
        if hit is None:
            return None
        info, statements, written = hit
        return CompanyFundamentals(
            symbol, info, statements, self.provider.name,
            pd.Timestamp(written, unit="s", tz="UTC").tz_convert(MARKET_TIMEZONE)
            .floor("us").to_pydatetime(), from_cache=True)

    def get(self, symbol: str, force_refresh: bool = False) -> CompanyFundamentals:
        """Fundamentals for one company. Raises a MarketDataError subclass on failure."""
        try:
            symbol = normalize_ticker(symbol)
        except ValueError as exc:
            raise InvalidTickerError(str(exc)) from exc
        if symbol.startswith("^"):
            raise DataUnavailableError(f"'{symbol}' is an index; indices have no financial "
                                       "statements.")

        if not force_refresh:
            cached = self.get_cached(symbol)
            if cached is not None:
                return cached

        info, statements = self.provider.fetch(symbol)
        if self.use_cache:
            self.cache.set(symbol, info, statements)
        return CompanyFundamentals(symbol, info, statements, self.provider.name,
                                   pd.Timestamp.now(tz=MARKET_TIMEZONE).floor("us")
                                   .to_pydatetime(),
                                   synthetic=self.provider.synthetic)
