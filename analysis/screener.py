"""
Stock screener: filter many stocks and say, for every stock and every filter,
whether it passes, fails, or can't be checked.

Why three answers and not two
-----------------------------
A screener that treats "no data" as "fails" quietly hides companies, and one
that treats it as "passes" lets them in unchecked. Here every filter gives each
stock one of:

    pass     the value is known and inside the range
    fail     the value is known and outside the range
    unknown  the value is missing (with the reason why)

and a stock's overall result is:

    Match    passes every filter
    Unknown  fails none, but at least one filter could not be checked
    Fail     fails at least one filter

So a company with no P/E on Yahoo is never removed without a trace: it shows
up as "Unknown", with the reason. The single exception is written down in the
data: a loss-making company has no P/E because P/E is meaningless with
negative earnings, so a P/E ceiling counts that as a fail, not unknown.

Where the numbers come from
---------------------------
- quote:      Yahoo's screener snapshot (price, change, market cap, P/E, P/B,
              dividend yield, trailing EPS and book value). All stocks.
- prices:     one year of finished daily bars per stock (technical filters).
              Only for the chosen universe (top N by market cap).
- financials: company statements (debt, margins, growth). Only for companies
              whose financials have been loaded; the rest are "unknown".

Screening results describe the data. They are not buy or sell advice.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.fundamentals import FundamentalReport
from analysis.indicators import bollinger_bands, macd, rsi, sma
from data.market_snapshot import COMPANY_KINDS, PricePanel, QuoteSnapshot
from utils.config import FUNDAMENTAL_RULES, MARKET_CAP_BAND_RANKS, SAVED_SCREENS_PATH

PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
MATCH, NEEDS_DATA, NO_MATCH = "Match", "Unknown", "Fail"
RESULT_ORDER = {MATCH: 0, NEEDS_DATA: 1, NO_MATCH: 2}

# A missing value whose reason starts with this fails a ceiling instead of
# being unknown (see the module docstring).
LOSS_MAKING = "Loss-making"


# --------------------------------------------------------------------------- #
# What can be screened
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ScreenMetric:
    """One screenable value.

    kind: "percent" (stored as a fraction), "ratio" (x), "number", "inr"
          (rupees), "flag" (True/False) or "choice" (text).
    source: "quote", "prices" or "financials" (see the module docstring).
    """

    key: str
    label: str
    group: str
    kind: str
    source: str
    help: str


_M = ScreenMetric
METRICS: dict[str, ScreenMetric] = {m.key: m for m in (
    # Size and sector
    _M("band", "Market-cap band", "Size and sector", "choice", "quote",
       "Large, mid or small cap by rank (SEBI's 100 / 250 cut-offs)."),
    _M("sector", "Sector", "Size and sector", "choice", "quote",
       "Yahoo's sector classification."),
    _M("market_cap", "Market cap", "Size and sector", "inr", "quote",
       "Share price x shares outstanding, from Yahoo."),
    # Valuation
    _M("pe", "P/E ratio", "Valuation", "ratio", "quote",
       "Price / trailing 12-month EPS. Loss-making companies have no P/E."),
    _M("pb", "P/B ratio", "Valuation", "ratio", "quote",
       "Price / book value per share."),
    _M("dividend_yield", "Dividend yield", "Valuation", "percent", "quote",
       "Dividends of the last 12 months / price."),
    # Profitability
    _M("roe_ttm", "ROE (EPS / book value)", "Profitability", "percent", "quote",
       "Trailing 12-month EPS divided by the latest book value per share. A quick "
       "estimate for every stock; the Stock analysis page uses average equity."),
    _M("roe", "ROE (statements)", "Profitability", "percent", "financials",
       "Net income / average shareholders' equity, latest fiscal year."),
    _M("net_margin", "Net profit margin", "Profitability", "percent", "financials",
       "Net income / revenue, latest fiscal year."),
    _M("operating_margin", "Operating margin", "Profitability", "percent", "financials",
       "Operating income / revenue, latest fiscal year."),
    # Financial health
    _M("debt_to_equity", "Debt-to-equity", "Financial health", "ratio", "financials",
       "Total debt / shareholders' equity. Not meaningful for banks."),
    _M("current_ratio", "Current ratio", "Financial health", "ratio", "financials",
       "Current assets / current liabilities. Banks don't report it."),
    _M("interest_coverage", "Interest coverage", "Financial health", "ratio", "financials",
       "Operating profit (EBIT) / interest expense."),
    # Growth
    _M("revenue_growth", "Revenue growth, year", "Growth", "percent", "financials",
       "Latest fiscal year's revenue vs the year before."),
    _M("profit_growth", "Profit growth, year", "Growth", "percent", "financials",
       "Latest fiscal year's net profit vs the year before."),
    # Technical
    _M("above_sma20", "Above 20-day SMA", "Technical", "flag", "prices",
       "Last close above its 20-day simple moving average."),
    _M("above_sma50", "Above 50-day SMA", "Technical", "flag", "prices",
       "Last close above its 50-day simple moving average."),
    _M("above_sma200", "Above 200-day SMA", "Technical", "flag", "prices",
       "Last close above its 200-day simple moving average (long-term trend)."),
    _M("rsi", "RSI (14)", "Technical", "number", "prices",
       "Wilder's 14-day RSI. Above 70 is often called overbought, below 30 oversold."),
    _M("macd_bullish", "MACD above signal", "Technical", "flag", "prices",
       "MACD line (12, 26) above its 9-day signal line."),
    _M("bollinger_b", "Bollinger %B", "Technical", "number", "prices",
       "Where the close sits in the 20-day, 2-sigma bands: 0 = lower band, "
       "1 = upper band."),
    _M("avg_volume_20d", "Average volume, 20 days", "Technical", "number", "prices",
       "Average shares traded per day over the last 20 sessions."),
    # Price change
    _M("change_1d", "Change, 1 day", "Price change", "percent", "quote",
       "Change since the previous close, from the quote."),
    _M("change_1m", "Change, 1 month", "Price change", "percent", "prices",
       "Change over the last 21 trading days (dividend-adjusted)."),
    _M("change_3m", "Change, 3 months", "Price change", "percent", "prices",
       "Change over the last 63 trading days (dividend-adjusted)."),
    _M("change_1y", "Change, 1 year", "Price change", "percent", "prices",
       "Change over the last year (dividend-adjusted)."),
    _M("from_52w_high", "Below 52-week high", "Price change", "percent", "quote",
       "How far the price is below its 52-week high (0% = at the high)."),
)}

METRIC_GROUPS: tuple[str, ...] = ("Size and sector", "Valuation", "Profitability",
                                  "Financial health", "Growth", "Technical", "Price change")

# Fundamentals report key -> screener key.
_FINANCIAL_KEYS = {"roe": "roe", "net_margin": "net_margin",
                   "operating_margin": "operating_margin", "debt_to_equity": "debt_to_equity",
                   "current_ratio": "current_ratio", "interest_coverage": "interest_coverage",
                   "revenue_growth": "revenue_growth", "net_income_growth": "profit_growth"}

NOT_LOADED = "company financials not loaded yet"


# --------------------------------------------------------------------------- #
# Filters
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Filter:
    """
    One condition on one metric. Numbers use `low` and/or `high` (inclusive,
    in the stored unit: 0.15 for 15%). Flags use `flag`. Choices use `choices`.
    """

    metric: str
    low: float | None = None
    high: float | None = None
    flag: bool | None = None
    choices: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.metric not in METRICS:
            raise ValueError(f"Unknown screener metric '{self.metric}'.")
        kind = METRICS[self.metric].kind
        if kind == "flag" and self.flag is None:
            raise ValueError(f"'{self.metric}' needs flag=True or flag=False.")
        if kind == "choice" and not self.choices:
            raise ValueError(f"'{self.metric}' needs at least one choice.")
        if kind not in ("flag", "choice"):
            if self.low is None and self.high is None:
                raise ValueError(f"'{self.metric}' needs a low or a high limit.")
            if self.low is not None and self.high is not None and self.low > self.high:
                raise ValueError(f"'{self.metric}': low is above high.")

    @property
    def spec(self) -> ScreenMetric:
        return METRICS[self.metric]

    def describe(self) -> str:
        """Plain words, e.g. 'P/E ratio 0x to 20x' or 'Above 200-day SMA: yes'."""
        spec = self.spec
        if spec.kind == "flag":
            return f"{spec.label}: {'yes' if self.flag else 'no'}"
        if spec.kind == "choice":
            return f"{spec.label}: {', '.join(self.choices or ())}"
        lo, hi = (format_value(v, spec.kind) for v in (self.low, self.high))
        if self.low is not None and self.high is not None:
            return f"{spec.label} {lo} to {hi}"
        return f"{spec.label} {'at least ' + lo if self.low is not None else 'at most ' + hi}"

    def to_dict(self) -> dict:
        out = {k: v for k, v in asdict(self).items() if v is not None}
        if self.choices is not None:
            out["choices"] = list(self.choices)
        return out

    @classmethod
    def from_dict(cls, raw: dict) -> Filter:
        choices = raw.get("choices")
        return cls(raw["metric"], raw.get("low"), raw.get("high"), raw.get("flag"),
                   tuple(choices) if choices else None)


def format_value(value, kind: str) -> str:
    """A metric value for display; '—' when missing."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "—"
    if kind == "percent":
        return f"{value * 100:,.1f}%"
    if kind == "ratio":
        return f"{value:,.2f}x"
    if kind == "inr":
        return f"₹{value / 1e7:,.0f} cr"
    if kind == "flag":
        return "yes" if value else "no"
    if kind == "number":
        return f"{value:,.2f}" if abs(value) < 1000 else f"{value:,.0f}"
    return str(value)


def evaluate_filter(flt: Filter, values: pd.Series, reasons: pd.Series | None = None
                    ) -> pd.Series:
    """pass / fail / unknown for every stock (same index as `values`)."""
    kind = flt.spec.kind
    missing = values.isna()
    if kind == "flag":
        ok = values.eq(flt.flag)
    elif kind == "choice":
        ok = values.isin(flt.choices or ())
    else:
        numbers = pd.to_numeric(values, errors="coerce")
        ok = pd.Series(True, index=values.index)
        if flt.low is not None:
            ok &= numbers.ge(flt.low)
        if flt.high is not None:
            ok &= numbers.le(flt.high)
    status = pd.Series(np.where(ok, PASS, FAIL), index=values.index, dtype=object)
    status[missing] = UNKNOWN
    if reasons is not None and flt.high is not None:
        # A ceiling on P/E: loss-makers have no P/E and are not cheap on earnings.
        loss = missing & reasons.reindex(values.index).fillna("").str.startswith(LOSS_MAKING)
        status[loss] = FAIL
    return status


# --------------------------------------------------------------------------- #
# Market-cap bands
# --------------------------------------------------------------------------- #
def market_cap_bands(snapshot: pd.DataFrame,
                     ranks: dict[str, tuple[int, int | None]] = MARKET_CAP_BAND_RANKS
                     ) -> pd.DataFrame:
    """
    Rank companies by market cap and give each a band.

    Only companies are ranked (no ETFs, REITs or test symbols), like AMFI's
    list. Returns columns `cap_rank` and `band`; both are missing for a
    company whose market cap Yahoo does not report.
    """
    out = pd.DataFrame(index=snapshot.index, columns=["cap_rank", "band"], dtype=object)
    companies = snapshot[snapshot["kind"].isin(COMPANY_KINDS)]["market_cap"].dropna()
    rank = companies.rank(ascending=False, method="first").astype(int)
    out.loc[rank.index, "cap_rank"] = rank
    for band, (first, last) in ranks.items():
        inside = rank.ge(first) & (rank.le(last) if last is not None else True)
        out.loc[rank.index[inside], "band"] = band
    out["cap_rank"] = pd.to_numeric(out["cap_rank"])
    return out


def universe(snapshot: pd.DataFrame, size: int) -> list[str]:
    """The `size` largest companies by market cap: the stocks the screen covers."""
    companies = snapshot[snapshot["kind"].isin(COMPANY_KINDS)]
    return companies["market_cap"].dropna().sort_values(ascending=False).index[:size].tolist()


# --------------------------------------------------------------------------- #
# Building the table to screen
# --------------------------------------------------------------------------- #
def quote_metrics(snapshot: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Metrics that come straight from the quote snapshot, with reasons for gaps."""
    t = snapshot
    values = pd.DataFrame(index=t.index)
    reasons = pd.DataFrame("", index=t.index, columns=[
        "pe", "pb", "dividend_yield", "roe_ttm", "market_cap", "sector", "change_1d",
        "from_52w_high"])
    values["market_cap"] = t["market_cap"]
    values["sector"] = t["sector"]
    values["change_1d"] = t["change_1d"]
    values["pe"] = t["pe"].where(t["pe"] > 0)
    values["pb"] = t["pb"].where(t["pb"] > 0)
    values["dividend_yield"] = t["dividend_yield"]
    book_ok = t["book_value"] > 0
    values["roe_ttm"] = (t["eps_ttm"] / t["book_value"]).where(book_ok)
    values["from_52w_high"] = (1 - t["price"] / t["high_52w"]).where(t["high_52w"] > 0)

    loss = t["eps_ttm"] <= 0
    reasons.loc[values["pe"].isna(), "pe"] = "Yahoo has no trailing P/E"
    reasons.loc[values["pe"].isna() & loss, "pe"] = (
        f"{LOSS_MAKING} (trailing EPS ≤ 0), so P/E is not meaningful")
    reasons.loc[values["pb"].isna(), "pb"] = "Yahoo has no price-to-book"
    reasons.loc[t["book_value"] <= 0, "pb"] = "Book value is zero or negative"
    reasons.loc[values["dividend_yield"].isna(), "dividend_yield"] = "Yahoo has no dividend data"
    reasons.loc[values["roe_ttm"].isna(), "roe_ttm"] = "EPS or book value missing"
    reasons.loc[t["book_value"] <= 0, "roe_ttm"] = "Book value is zero or negative"
    reasons.loc[values["market_cap"].isna(), "market_cap"] = "Yahoo has no market cap"
    reasons.loc[values["sector"].isna(), "sector"] = "Yahoo gives no sector"
    reasons.loc[values["from_52w_high"].isna(), "from_52w_high"] = "No 52-week high"
    return values, reasons


def technical_metrics(prices: pd.DataFrame) -> dict[str, float | bool]:
    """
    Technical values from one stock's finished daily bars.

    Indicators use Close (matches the charts); % changes use Adj Close
    (dividends count). A value needing more history than there is stays NaN.
    """
    close = prices["Close"].astype(float)
    adj = prices["Adj Close"].astype(float) if "Adj Close" in prices else close
    last = close.iloc[-1]
    out: dict[str, float | bool] = {}
    for window in (20, 50, 200):
        avg = sma(close, window).iloc[-1] if len(close) >= window else np.nan
        out[f"above_sma{window}"] = bool(last > avg) if pd.notna(avg) else np.nan
    out["rsi"] = float(rsi(close).iloc[-1]) if len(close) > 15 else np.nan
    if len(close) >= 35:
        m = macd(close).iloc[-1]
        out["macd_bullish"] = (bool(m["MACD"] > m["MACD Signal"])
                               if pd.notna(m["MACD Signal"]) else np.nan)
    else:
        out["macd_bullish"] = np.nan
    out["bollinger_b"] = (float(bollinger_bands(close)["BB %B"].iloc[-1])
                          if len(close) >= 20 else np.nan)
    out["avg_volume_20d"] = (float(prices["Volume"].tail(20).mean())
                             if len(prices) >= 20 else np.nan)
    for key, bars in (("change_1m", 21), ("change_3m", 63)):
        out[key] = float(adj.iloc[-1] / adj.iloc[-1 - bars] - 1) if len(adj) > bars else np.nan
    # One year: the bar closest to (and not after) the same date last year.
    year_ago = adj.index[-1] - pd.DateOffset(years=1)
    earlier = adj[adj.index <= year_ago + pd.Timedelta(days=4)]
    covers_year = not earlier.empty and earlier.index[-1] >= year_ago - pd.Timedelta(days=7)
    out["change_1y"] = float(adj.iloc[-1] / earlier.iloc[-1] - 1) if covers_year else np.nan
    return out


_PRICE_KEYS = [k for k, m in METRICS.items() if m.source == "prices"]


@dataclass
class ScreenData:
    """Everything a screen runs on, plus where it came from and when."""

    values: pd.DataFrame          # one row per stock in the universe
    reasons: pd.DataFrame         # same shape: why a value is missing ("" if present)
    quote_source: str
    quote_time: pd.Timestamp | None
    prices_as_of: pd.Timestamp | None
    retrieved_at: datetime
    synthetic: bool = False
    financials_loaded: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def sectors(self) -> list[str]:
        return sorted(self.values["sector"].dropna().unique().tolist())


def build_screen_data(snapshot: QuoteSnapshot, symbols: list[str],
                      panel: PricePanel | None = None,
                      reports: dict[str, FundamentalReport] | None = None) -> ScreenData:
    """
    One row per symbol with every screenable value and, for each gap, why.

    Technical values are only filled in for stocks whose last bar is the
    panel's common date. A stock whose prices stop earlier is marked unknown,
    so values from different dates are never compared side by side.
    """
    table = snapshot.table.loc[[s for s in symbols if s in snapshot.table.index]]
    values, reasons = quote_metrics(table)
    bands = market_cap_bands(snapshot.table).loc[table.index]
    values.insert(0, "name", table["name"])
    values["band"] = bands["band"]
    values["cap_rank"] = bands["cap_rank"]
    reasons["band"] = np.where(bands["band"].isna(), "Yahoo has no market cap", "")
    values["price"] = table["price"]

    # Prices
    for key in _PRICE_KEYS:
        values[key] = np.nan
        values[key] = values[key].astype(object if METRICS[key].kind == "flag" else float)
        reasons[key] = "price history not loaded"
    as_of = panel.as_of if panel is not None else None
    if panel is not None:
        for symbol in values.index:
            prices = panel.prices.get(symbol)
            if prices is None:
                reasons.loc[symbol, _PRICE_KEYS] = "Yahoo returned no price history"
                continue
            last = prices.index.max()
            if as_of is not None and last < as_of:
                reasons.loc[symbol, _PRICE_KEYS] = (
                    f"prices end {last:%d %b %Y}, before the others ({as_of:%d %b %Y})")
                continue
            for key, value in technical_metrics(prices).items():
                values.at[symbol, key] = value
                reasons.at[symbol, key] = "" if pd.notna(value) else (
                    f"needs more history than the {len(prices)} days available")

    # Financials
    reports = reports or {}
    for key in _FINANCIAL_KEYS.values():
        values[key] = np.nan
        reasons[key] = NOT_LOADED
    for symbol, report in reports.items():
        if symbol not in values.index:
            continue
        for src, key in _FINANCIAL_KEYS.items():
            try:
                metric = report.metric(src)
            except KeyError:
                continue
            values.at[symbol, key] = metric.value if metric.available else np.nan
            reasons.at[symbol, key] = "" if metric.available else metric.missing_reason

    notes = list(snapshot.notes)
    if panel is not None and panel.missing:
        notes.append(f"No price history from Yahoo for {len(panel.missing)} stock(s); "
                     "their technical filters are unknown.")
    return ScreenData(values, reasons, snapshot.source, snapshot.quote_time, as_of,
                      snapshot.retrieved_at, snapshot.synthetic,
                      sum(1 for s in reports if s in values.index), notes)


# --------------------------------------------------------------------------- #
# Running a screen
# --------------------------------------------------------------------------- #
@dataclass
class ScreenResult:
    """Per-filter statuses, the overall result, and the counts."""

    filters: list[Filter]
    statuses: pd.DataFrame        # columns: one per filter (its description)
    result: pd.Series             # Match / Unknown / Fail
    unknown_reasons: pd.Series    # for Unknown rows: which filters and why

    @property
    def counts(self) -> dict[str, int]:
        c = self.result.value_counts()
        return {r: int(c.get(r, 0)) for r in (MATCH, NEEDS_DATA, NO_MATCH)}


def run_screen(data: ScreenData, filters: Iterable[Filter]) -> ScreenResult:
    """Apply every filter (all must hold: AND)."""
    filters = list(filters)
    statuses = pd.DataFrame(index=data.values.index)
    for flt in filters:
        statuses[flt.describe()] = evaluate_filter(
            flt, data.values[flt.metric], data.reasons.get(flt.metric))
    if filters:
        failed = statuses.eq(FAIL).any(axis=1)
        unknown = statuses.eq(UNKNOWN).any(axis=1)
        result = pd.Series(np.where(failed, NO_MATCH, np.where(unknown, NEEDS_DATA, MATCH)),
                           index=statuses.index)
    else:
        result = pd.Series(MATCH, index=data.values.index)

    def why(symbol: str) -> str:
        parts = [f"{flt.spec.label}: {data.reasons.at[symbol, flt.metric] or 'missing'}"
                 for flt, col in zip(filters, statuses.columns, strict=True)
                 if statuses.at[symbol, col] == UNKNOWN]
        return "; ".join(parts)

    unknown_reasons = pd.Series(
        [why(s) if r == NEEDS_DATA else "" for s, r in result.items()],
        index=result.index, dtype=object)
    return ScreenResult(filters, statuses, result, unknown_reasons)


def result_table(data: ScreenData, result: ScreenResult,
                 extra_columns: Iterable[str] = ()) -> pd.DataFrame:
    """
    The rows to show: result, name, sector, band, price, market cap, every
    filtered metric and any extra columns. Matches first, then unknowns, then
    fails; largest companies first within each.
    """
    keys = ["band", "sector", "price", "market_cap"]
    for key in [*(f.metric for f in result.filters), *extra_columns]:
        if key not in keys:
            keys.append(key)
    table = data.values[["name", *keys]].copy()
    table.insert(0, "result", result.result)
    table["missing_data"] = result.unknown_reasons
    table["_order"] = table["result"].map(RESULT_ORDER)
    table = table.sort_values(["_order", "market_cap"], ascending=[True, False],
                              na_position="last").drop(columns="_order")
    table.index.name = "symbol"
    return table


def export_table(data: ScreenData, result: ScreenResult) -> pd.DataFrame:
    """The result as plain numbers for CSV: percentages in %, market cap in Rs crore."""
    table = result_table(data, result).reset_index()
    for key in list(table.columns):
        spec = METRICS.get(key)
        if spec is None:
            continue
        if spec.kind == "percent":
            table[key] = (table[key].astype(float) * 100).round(2)
            table = table.rename(columns={key: f"{spec.label} (%)"})
        elif spec.kind == "inr":
            table[key] = (table[key].astype(float) / 1e7).round(0)
            table = table.rename(columns={key: f"{spec.label} (Rs crore)"})
        else:
            table = table.rename(columns={key: spec.label})
    table["quote_time"] = data.quote_time
    table["prices_as_of"] = data.prices_as_of
    table["source"] = data.quote_source + (" (SYNTHETIC SAMPLE DATA)" if data.synthetic else "")
    return table


# --------------------------------------------------------------------------- #
# Presets: screening categories, not recommendations
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Preset:
    name: str
    description: str
    filters: tuple[Filter, ...]


R = FUNDAMENTAL_RULES
PRESETS: dict[str, Preset] = {p.name: p for p in (
    Preset("High ROE", f"Return on equity of at least {R['high_roe']:.0%} (EPS / book value).",
           (Filter("roe_ttm", low=R["high_roe"]),)),
    Preset("Low debt", f"Debt-to-equity of at most {R['low_debt_to_equity']:.1f}x. Needs "
                       "company financials; banks are excluded by design (deposits are "
                       "not debt in the usual sense).",
           (Filter("debt_to_equity", high=R["low_debt_to_equity"]),)),
    Preset("High revenue growth", f"Revenue up at least {R['high_growth']:.0%} in the latest "
                                  "fiscal year. Needs company financials.",
           (Filter("revenue_growth", low=R["high_growth"]),)),
    Preset("Dividend payers", "Paid a dividend in the last 12 months (yield above 0).",
           (Filter("dividend_yield", low=0.0001),)),
    Preset("Momentum", "Up at least 10% over 3 months and above both the 50-day and "
                       "200-day averages. Past moves need not continue.",
           (Filter("change_3m", low=0.10), Filter("above_sma50", flag=True),
            Filter("above_sma200", flag=True))),
    Preset("Above SMA200", "Price above its 200-day average: a long-term uptrend by the "
                           "usual definition.",
           (Filter("above_sma200", flag=True),)),
    Preset("Undervalued candidates", "P/E 15x or less, P/B 2x or less, ROE at least 10%. "
                                     "Cheap on these numbers, which can have good reasons; "
                                     "a starting list for research, not a buy list.",
           (Filter("pe", high=15), Filter("pb", high=2), Filter("roe_ttm", low=0.10))),
)}


# --------------------------------------------------------------------------- #
# Saved screens (a JSON file in user_data/, never committed)
# --------------------------------------------------------------------------- #
_NAME = re.compile(r"^[\w ,.&()+-]{1,60}$")


class ScreenStore:
    """Saved screens: name -> filters and universe size, in one JSON file."""

    def __init__(self, path: Path | None = None) -> None:
        # Looked up at call time so tests can point it at a temporary folder.
        self.path = Path(path) if path is not None else Path(SAVED_SCREENS_PATH)

    def _read(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def names(self) -> list[str]:
        return sorted(self._read())

    def load(self, name: str) -> tuple[list[Filter], int | None]:
        """(filters, universe size). Filters on metrics that no longer exist are skipped."""
        raw = self._read().get(name)
        if raw is None:
            raise KeyError(name)
        filters = []
        for item in raw.get("filters", []):
            try:
                filters.append(Filter.from_dict(item))
            except (KeyError, ValueError, TypeError):
                continue
        return filters, raw.get("universe")

    def save(self, name: str, filters: Iterable[Filter], universe_size: int | None = None
             ) -> None:
        name = name.strip()
        if not _NAME.match(name):
            raise ValueError("Use 1-60 letters, numbers, spaces or simple punctuation.")
        data = self._read()
        data[name] = {"filters": [f.to_dict() for f in filters], "universe": universe_size,
                      "saved_at": pd.Timestamp.now(tz="Asia/Kolkata").isoformat()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def delete(self, name: str) -> None:
        data = self._read()
        if data.pop(name, None) is not None:
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")
