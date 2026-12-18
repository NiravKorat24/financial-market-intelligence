"""
Fundamental analysis: valuation, profitability, financial health and growth.

Input: a CompanyFundamentals from data/fundamental_data.py (Yahoo's profile
fields plus the six statement tables). Output: a FundamentalReport, where every
number is a `Metric` that says

    - its value (or None),
    - how it was obtained ("reported by Yahoo" or the exact calculation and
      fiscal year), and
    - when it is None, *why* (missing line item, loss-making year, not
      meaningful for a bank, ...).

The page shows "N/A" plus that reason. Nothing is ever filled in or guessed.

Where both are possible, ratios are CALCULATED from the statements rather than
taken from Yahoo's summary fields, because then we know the exact period and
formula. Yahoo's summary fields are used for market-price ratios (P/E, P/B,
EV/EBITDA, P/S), which need today's price.

Two unit traps in Yahoo's summary fields (checked December 2026):

    dividendYield  1.92  means 1.92 %   (not 192 %)
    debtToEquity  44.3   means 0.443x   (it is a percentage)

`normalize_dividend_yield` and `normalize_debt_to_equity` turn them into plain
fractions / multiples. Using them raw would be off by 100 times.

Indian fiscal years end on 31 March, so a statement dated 2026-03-31 is FY2026
(April 2025 to March 2026).

The interpretation at the end (`observations`) is a short list of transparent
rules ("ROE above 15% while debt-to-equity is above 1"). It describes; it never
says buy or sell.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from data.fundamental_data import CompanyFundamentals
from utils.config import FUNDAMENTAL_RULES, RISK_FREE_RATE

# --------------------------------------------------------------------------- #
# Metric containers
# --------------------------------------------------------------------------- #
UNITS = ("x", "%", "Rs", "Rs/share")


@dataclass(frozen=True)
class Metric:
    """One number on the fundamentals page, with its provenance."""

    key: str
    label: str
    value: float | None
    unit: str                      # "x" (multiple), "%" (fraction shown as %), "Rs", "Rs/share"
    basis: str = ""                # how it was obtained, e.g. "Net income FY2026 / revenue FY2026"
    missing_reason: str | None = None
    help: str = ""

    @property
    def available(self) -> bool:
        return self.value is not None and not np.isnan(self.value)

    def display(self) -> str:
        """Formatted value, or 'N/A'."""
        if not self.available:
            return "N/A"
        v = self.value
        if self.unit == "%":
            return f"{v:.1%}"
        if self.unit == "x":
            return f"{v:,.2f}x"
        if self.unit == "Rs/share":
            return f"Rs {v:,.2f}"
        return format_inr(v)


def format_inr(value: float | None) -> str:
    """Rupees in crore (1 crore = 1,00,00,000), the unit Indian results use."""
    if value is None or np.isnan(value):
        return "N/A"
    crore = value / 1e7
    if abs(crore) >= 1e5:
        return f"Rs {crore / 1e5:,.2f} lakh cr"
    return f"Rs {crore:,.0f} cr"


def _missing(key, label, unit, reason, help_text="") -> Metric:
    return Metric(key, label, None, unit, missing_reason=reason, help=help_text)


@dataclass
class Observation:
    """One rule-based reading of the numbers. `rule` states the exact test."""

    text: str
    rule: str
    tone: str = "neutral"          # "up", "down" or "neutral" (badge colour only)


@dataclass
class FundamentalReport:
    symbol: str
    overview: dict[str, str | float | None]
    valuation: list[Metric]
    profitability: list[Metric]
    health: list[Metric]
    growth: list[Metric]
    observations: list[Observation]
    is_financial: bool
    source: str
    retrieved_at: object
    latest_annual: pd.Timestamp | None
    latest_quarter: pd.Timestamp | None
    synthetic: bool = False
    from_cache: bool = False
    notes: list[str] = field(default_factory=list)

    def sections(self) -> dict[str, list[Metric]]:
        return {"Valuation": self.valuation, "Profitability": self.profitability,
                "Financial health": self.health, "Growth": self.growth}

    def metric(self, key: str) -> Metric:
        for metrics in self.sections().values():
            for m in metrics:
                if m.key == key:
                    return m
        raise KeyError(key)

    def table(self) -> pd.DataFrame:
        """Every metric in one table (section, metric, value, basis or reason)."""
        rows = [(section, m.label, m.display(),
                 m.basis if m.available else f"N/A: {m.missing_reason}")
                for section, metrics in self.sections().items() for m in metrics]
        return pd.DataFrame(rows, columns=["Section", "Metric", "Value", "Basis"])


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def fiscal_label(date: pd.Timestamp) -> str:
    """'FY2026' for a March year-end (Indian fiscal year), else 'FY ending Dec 2025'."""
    date = pd.Timestamp(date)
    if date.month == 3:
        return f"FY{date.year}"
    return f"FY ending {date:%b %Y}"


def quarter_label(date: pd.Timestamp) -> str:
    """'Jul-Sep 2026' for a quarter ending 30 Sep 2026: unambiguous for any fiscal year."""
    end = pd.Timestamp(date)
    start = end - pd.DateOffset(months=2)
    return f"{start:%b}-{end:%b %Y}"


def line_item(statement: pd.DataFrame, *names: str) -> tuple[pd.Series | None, str | None]:
    """
    The first of `names` that the statement has, as a Series (newest first)
    with empty periods removed. Returns (None, None) if none are present.
    """
    for name in names:
        if name in statement.index:
            row = pd.to_numeric(statement.loc[name], errors="coerce").dropna()
            if not row.empty:
                return row.sort_index(ascending=False), name
    return None, None


def _value_at(series: pd.Series | None, date: pd.Timestamp) -> float | None:
    if series is None or date not in series.index:
        return None
    value = float(series[date])
    return None if np.isnan(value) else value


def _num(info: dict, key: str) -> float | None:
    value = info.get(key)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(value) else value


def growth_rate(current: float | None, previous: float | None) -> tuple[float | None, str | None]:
    """
    (current / previous - 1, None), or (None, reason).

    Growth from a negative or zero base has no meaning (a loss of 10 turning
    into a profit of 5 is not "-150% growth"), so it is refused.
    """
    if current is None or previous is None:
        return None, "the earlier or later period is missing"
    if previous <= 0:
        return None, "the earlier value is zero or negative, so a % change is not meaningful"
    return current / previous - 1, None


def is_financial_company(info: dict, income: pd.DataFrame) -> bool:
    """
    Banks, NBFCs and insurers: Yahoo files them under "Financial Services" and
    their income statement has no "Total Revenue" or "Operating Income".
    """
    if info.get("sector") == "Financial Services":
        return True
    return ("Net Interest Income" in income.index and "Total Revenue" not in income.index)


def normalize_dividend_yield(info: dict) -> tuple[float | None, str]:
    """
    Dividend yield as a fraction (0.0189 = 1.89%), and how it was obtained.

    Preferred: dividend per share over the last year / current price, both
    from Yahoo, so the unit is certain. Fallback: Yahoo's dividendYield field,
    which recent yfinance versions return in percent (1.92 = 1.92%).
    """
    rate, price = _num(info, "dividendRate"), _num(info, "currentPrice")
    if rate is not None and price:
        return rate / price, f"Dividend per share Rs {rate:,.2f} / price Rs {price:,.2f}"
    raw = _num(info, "dividendYield")
    if raw is not None:
        return raw / 100, "Yahoo dividendYield (reported in percent)"
    return None, ""


def normalize_debt_to_equity(raw: float | None) -> float | None:
    """Yahoo's debtToEquity is a percentage (44.3 means 0.443x)."""
    return None if raw is None else raw / 100


# --------------------------------------------------------------------------- #
# Sections
# --------------------------------------------------------------------------- #
def overview(f: CompanyFundamentals) -> dict[str, str | float | None]:
    info = f.info
    return {
        "name": info.get("longName") or info.get("shortName") or f.symbol,
        "symbol": f.symbol,
        "exchange": {"NSI": "NSE", "BSE": "BSE"}.get(info.get("exchange"),
                                                     info.get("fullExchangeName")),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "market_cap": market_cap(f)[0],
        "market_cap_basis": market_cap(f)[1],
        "price": _num(info, "currentPrice") or _num(info, "regularMarketPrice"),
        "currency": info.get("financialCurrency") or info.get("currency"),
        "website": info.get("website"),
        "description": info.get("longBusinessSummary"),
    }


def valuation_metrics(f: CompanyFundamentals) -> list[Metric]:
    info = f.info
    reported = "Reported by Yahoo Finance (trailing 12 months, at the quote price)"
    out = []

    pe = _num(info, "trailingPE")
    eps = _num(info, "trailingEps")
    if pe is not None and pe > 0:
        out.append(Metric("pe", "P/E ratio", pe, "x", reported,
                          help="Price / earnings per share over the last 12 months."))
    elif eps is not None and eps <= 0:
        out.append(_missing("pe", "P/E ratio", "x",
                            "the company made a loss over the last 12 months, so P/E is "
                            "not meaningful"))
    else:
        out.append(_missing("pe", "P/E ratio", "x", "Yahoo has no trailing P/E for this stock"))

    fpe = _num(info, "forwardPE")
    out.append(Metric("forward_pe", "Forward P/E", fpe, "x",
                      "Reported by Yahoo: price / analysts' estimated earnings for the next "
                      "year (an estimate, not a result)",
                      None if fpe is not None else "no analyst earnings estimate on Yahoo"))

    ps_fallback = trailing_price_to_sales(f)
    for key, label, field_name, text in (
        ("pb", "Price-to-book", "priceToBook", "Price / book value (equity) per share."),
        ("ev_ebitda", "EV/EBITDA", "enterpriseToEbitda",
         "Enterprise value (market cap + debt - cash) / EBITDA."),
        ("ps", "Price-to-sales", "priceToSalesTrailing12Months",
         "Market cap / revenue over the last 12 months."),
    ):
        value = _num(info, field_name)
        basis = reported
        if value is None and key == "ps" and ps_fallback is not None:
            value, basis = ps_fallback
        reason = None
        if value is None:
            reason = ("not meaningful for banks and lenders (no EBITDA or sales line)"
                      if key in ("ev_ebitda", "ps") and f.info.get("sector")
                      == "Financial Services" else f"Yahoo has no {label} for this stock")
        out.append(Metric(key, label, value, "x", basis if value is not None else "",
                          reason, text))

    dy, basis = normalize_dividend_yield(info)
    out.append(Metric("dividend_yield", "Dividend yield", dy, "%", basis,
                      None if dy is not None else "no dividend data on Yahoo (may pay none)",
                      "Dividends per share over the last year / share price."))

    price = _num(info, "currentPrice")
    if eps is not None and price:
        out.append(Metric("earnings_yield", "Earnings yield", eps / price, "%",
                          f"Trailing EPS Rs {eps:,.2f} / price Rs {price:,.2f}",
                          help="Earnings per share / price: P/E turned upside down. "
                               "Easy to compare with a bond or T-bill yield."))
    elif pe is not None and pe > 0:
        out.append(Metric("earnings_yield", "Earnings yield", 1 / pe, "%", "1 / trailing P/E"))
    else:
        out.append(_missing("earnings_yield", "Earnings yield", "%",
                            "needs trailing EPS and price, or a P/E"))
    return out


def market_cap(f: CompanyFundamentals) -> tuple[float | None, str]:
    """
    Market capitalisation and how it was obtained.

    Yahoo's marketCap field is missing for some large Indian companies (TCS in
    December 2026). Then it is price x shares outstanding, using the share
    count from the latest balance sheet.
    """
    reported = _num(f.info, "marketCap")
    if reported is not None:
        return reported, "Reported by Yahoo Finance"
    price = _num(f.info, "currentPrice") or _num(f.info, "regularMarketPrice")
    for name in ("balance_quarterly", "balance_annual"):
        shares, _ = line_item(f.statement(name), "Ordinary Shares Number", "Share Issued")
        if price and shares is not None:
            date = shares.index[0]
            return price * float(shares.iloc[0]), (
                f"Price Rs {price:,.2f} x {float(shares.iloc[0]):,.0f} shares "
                f"(balance sheet {date:%d %b %Y}, calculated)")
    return None, "Yahoo has no market cap or share count for this company"


def trailing_price_to_sales(f: CompanyFundamentals) -> tuple[float, str] | None:
    """
    Market cap / revenue of the last four reported quarters, or None.

    Only used when Yahoo has no P/S of its own, and only when the four latest
    quarters are consecutive and all have revenue, so the sum is a true
    trailing twelve months.
    """
    cap, _ = market_cap(f)
    revenue, _ = line_item(f.statement("income_quarterly"), "Total Revenue",
                           "Operating Revenue")
    if cap is None or revenue is None or len(revenue) < 4:
        return None
    last4 = revenue.iloc[:4]
    gaps = [(a - b).days for a, b in zip(last4.index[:-1], last4.index[1:], strict=True)]
    if any(not 80 <= g <= 100 for g in gaps) or last4.sum() <= 0:
        return None
    return cap / float(last4.sum()), (
        f"Market cap / revenue of the 4 quarters {quarter_label(last4.index[-1])} to "
        f"{quarter_label(last4.index[0])} (calculated)")


def _avg_equity(equity: pd.Series | None, date: pd.Timestamp
                ) -> tuple[float | None, str]:
    """Average of this year's and last year's equity, or year-end equity alone."""
    now = _value_at(equity, date)
    if now is None:
        return None, ""
    earlier = [d for d in equity.index if d < date]
    if earlier:
        prev = _value_at(equity, max(earlier))
        if prev is not None:
            return (now + prev) / 2, "average of opening and closing"
    return now, "year-end (no earlier year to average with)"


def profitability_metrics(f: CompanyFundamentals, financial: bool) -> list[Metric]:
    income = f.statement("income_annual")
    balance = f.statement("balance_annual")
    net, _ = line_item(income, "Net Income Common Stockholders", "Net Income")
    revenue, rev_name = line_item(income, "Total Revenue", "Operating Revenue")
    equity, _ = line_item(balance, "Stockholders Equity", "Common Stock Equity")
    assets, _ = line_item(balance, "Total Assets")
    out = []

    if net is None:
        reason = "no net income in the annual statements"
        for key, label in (("roe", "Return on equity"), ("roa", "Return on assets"),
                           ("net_margin", "Net profit margin")):
            out.append(_missing(key, label, "%", reason))
        latest = None
    else:
        latest = net.index[0]
        fy = fiscal_label(latest)
        ni = float(net.iloc[0])
        for key, label, series, what, text in (
            ("roe", "Return on equity", equity, "equity",
             "Net income / shareholders' equity: profit made on the owners' money."),
            ("roa", "Return on assets", assets, "total assets",
             "Net income / total assets: profit made on everything the company owns."),
        ):
            base, how = _avg_equity(series, latest)
            if base is None:
                out.append(_missing(key, label, "%", f"no {what} for {fy}", text))
            elif base <= 0:
                out.append(_missing(key, label, "%", f"{what} is zero or negative in {fy}",
                                    text))
            else:
                out.append(Metric(key, label, ni / base, "%",
                                  f"Net income {fy} / {what} ({how})", help=text))
        rev = _value_at(revenue, latest)
        if rev and rev > 0:
            out.append(Metric("net_margin", "Net profit margin", ni / rev, "%",
                              f"Net income {fy} / {rev_name} {fy}",
                              help="Share of every rupee of revenue left as profit."))
        else:
            out.append(_missing("net_margin", "Net profit margin", "%",
                                f"no revenue line for {fy}"))

    for key, label, item, text in (
        ("operating_margin", "Operating margin", "Operating Income",
         "Operating profit / revenue: profit from the business before interest and tax."),
        ("gross_margin", "Gross margin", "Gross Profit",
         "Gross profit / revenue: what is left after the direct cost of sales."),
    ):
        series, _ = line_item(income, item)
        if financial and series is None:
            out.append(_missing(key, label, "%",
                                "banks and lenders don't report this line; use net margin "
                                "and ROA instead", text))
            continue
        date = latest if latest is not None else (series.index[0] if series is not None
                                                  else None)
        num, rev = _value_at(series, date), _value_at(revenue, date)
        if num is None or not rev or rev <= 0:
            out.append(_missing(key, label, "%",
                                f"no {item.lower()} or revenue for the same year", text))
        else:
            out.append(Metric(key, label, num / rev, "%",
                              f"{item} {fiscal_label(date)} / {rev_name} {fiscal_label(date)}",
                              help=text))
    return out


def health_metrics(f: CompanyFundamentals, financial: bool) -> list[Metric]:
    income = f.statement("income_annual")
    balance = f.statement("balance_annual")
    debt, _ = line_item(balance, "Total Debt")
    equity, _ = line_item(balance, "Stockholders Equity", "Common Stock Equity")
    cash, _ = line_item(balance, "Cash And Cash Equivalents",
                        "Cash Cash Equivalents And Short Term Investments")
    cur_a, _ = line_item(balance, "Current Assets")
    cur_l, _ = line_item(balance, "Current Liabilities")
    ebit, _ = line_item(income, "EBIT", "Operating Income")
    interest, _ = line_item(income, "Interest Expense", "Interest Expense Non Operating")
    out = []
    latest = balance.columns.max() if not balance.empty else None
    fy = fiscal_label(latest) if latest is not None else ""

    d, e = _value_at(debt, latest), _value_at(equity, latest)
    de_help = "Total debt / shareholders' equity: how much of the business is borrowed."
    if financial:
        out.append(_missing("debt_to_equity", "Debt-to-equity", "x",
                            "not meaningful for banks: deposits and borrowings are their raw "
                            "material, not leverage in the usual sense", de_help))
    elif d is not None and e and e > 0:
        out.append(Metric("debt_to_equity", "Debt-to-equity", d / e, "x",
                          f"Total debt / equity, {fy} balance sheet", help=de_help))
    else:
        reported = normalize_debt_to_equity(_num(f.info, "debtToEquity"))
        if reported is not None:
            out.append(Metric("debt_to_equity", "Debt-to-equity", reported, "x",
                              "Yahoo debtToEquity (reported in percent, divided by 100)",
                              help=de_help))
        else:
            out.append(_missing("debt_to_equity", "Debt-to-equity", "x",
                                f"no total debt or positive equity for {fy}", de_help))

    ca, cl = _value_at(cur_a, latest), _value_at(cur_l, latest)
    cr_help = "Current assets / current liabilities: can it pay the next year's bills?"
    if ca is not None and cl and cl > 0:
        out.append(Metric("current_ratio", "Current ratio", ca / cl, "x",
                          f"Current assets / current liabilities, {fy}", help=cr_help))
    else:
        out.append(_missing("current_ratio", "Current ratio", "x",
                            "banks don't split assets into current and non-current"
                            if financial else f"no current assets or liabilities for {fy}",
                            cr_help))

    ic_help = "Operating profit (EBIT) / interest expense: how many times profit covers interest."
    income_latest = income.columns.max() if not income.empty else None
    eb, it = _value_at(ebit, income_latest), _value_at(interest, income_latest)
    if financial:
        out.append(_missing("interest_coverage", "Interest coverage", "x",
                            "not meaningful for banks: paying interest is their business",
                            ic_help))
    elif eb is not None and it is not None and abs(it) > 0:
        out.append(Metric("interest_coverage", "Interest coverage", eb / abs(it), "x",
                          f"EBIT / interest expense, {fiscal_label(income_latest)}",
                          help=ic_help))
    else:
        out.append(_missing("interest_coverage", "Interest coverage", "x",
                            "no interest expense reported (may have almost no debt)"
                            if eb is not None else "no EBIT or interest expense", ic_help))

    for key, label, series in (("cash", "Cash and equivalents", cash),
                               ("total_debt", "Total debt", debt)):
        value = _value_at(series, latest)
        out.append(Metric(key, label, value, "Rs", f"Balance sheet, {fy}" if value is not None
                          else "", None if value is not None else f"not reported for {fy}"))
    return out


def growth_metrics(f: CompanyFundamentals) -> list[Metric]:
    income = f.statement("income_annual")
    quarterly = f.statement("income_quarterly")
    out = []
    for key, label, names in (
        ("revenue_growth", "Revenue growth", ("Total Revenue", "Operating Revenue")),
        ("net_income_growth", "Profit growth",
         ("Net Income Common Stockholders", "Net Income")),
        ("eps_growth", "EPS growth", ("Diluted EPS", "Basic EPS")),
    ):
        series, name = line_item(income, *names)
        if series is None or len(series) < 2:
            out.append(_missing(key, f"{label}, year", "%",
                                "fewer than two fiscal years reported"))
        else:
            now, prev = series.index[0], series.index[1]
            value, reason = growth_rate(float(series.iloc[0]), float(series.iloc[1]))
            out.append(Metric(key, f"{label}, year", value, "%",
                              f"{name} {fiscal_label(now)} vs {fiscal_label(prev)}"
                              if value is not None else "", reason))

    for key, label, names in (
        ("revenue_growth_q", "Revenue growth, quarter",
         ("Total Revenue", "Operating Revenue")),
        ("net_income_growth_q", "Profit growth, quarter",
         ("Net Income Common Stockholders", "Net Income")),
    ):
        series, name = line_item(quarterly, *names)
        if series is None:
            out.append(_missing(key, label, "%", "no quarterly results on Yahoo"))
            continue
        now = series.index[0]
        # Same quarter one year earlier, allowing a few days for month ends.
        target = now - pd.DateOffset(years=1)
        earlier = [d for d in series.index if abs((target - d).days) <= 5]
        if not earlier:
            reported = [d for d in quarterly.columns if abs((target - d).days) <= 5]
            why = (f"Yahoo's {quarter_label(reported[0])} results have no {name.lower()} value"
                   if reported else
                   f"Yahoo has no results for {quarter_label(target)} to compare with")
            out.append(_missing(key, label, "%", why))
            continue
        value, reason = growth_rate(float(series[now]), float(series[earlier[0]]))
        out.append(Metric(key, label, value, "%",
                          f"{name} {quarter_label(now)} vs {quarter_label(earlier[0])}"
                          if value is not None else "", reason))
    return out


# --------------------------------------------------------------------------- #
# Trends (for the charts)
# --------------------------------------------------------------------------- #
TREND_ITEMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "Revenue": ("income", ("Total Revenue", "Operating Revenue")),
    "Net income": ("income", ("Net Income Common Stockholders", "Net Income")),
    "Operating income": ("income", ("Operating Income",)),
    "EPS": ("income", ("Diluted EPS", "Basic EPS")),
    "Total debt": ("balance", ("Total Debt",)),
    "Equity": ("balance", ("Stockholders Equity", "Common Stock Equity")),
    "Operating cash flow": ("cashflow", ("Operating Cash Flow",)),
    "Free cash flow": ("cashflow", ("Free Cash Flow",)),
}


def statement_trend(f: CompanyFundamentals, items: list[str], frequency: str = "annual"
                    ) -> pd.DataFrame:
    """
    Selected line items over time, oldest period first, one column per item.

    Periods are labelled FY2026 (annual) or Jul-Sep 2026 (quarterly). A
    missing value stays NaN: the chart leaves a gap instead of drawing zero.
    """
    if frequency not in ("annual", "quarterly"):
        raise ValueError("frequency must be 'annual' or 'quarterly'.")
    columns = {}
    for item in items:
        kind, names = TREND_ITEMS[item]
        series, _ = line_item(f.statement(f"{kind}_{frequency}"), *names)
        if series is not None:
            columns[item] = series
    if not columns:
        return pd.DataFrame(columns=items)
    table = pd.DataFrame(columns).sort_index()
    label = fiscal_label if frequency == "annual" else quarter_label
    table.index = [label(d) for d in table.index]
    table.index.name = "Period"
    return table


def margin_trend(f: CompanyFundamentals, frequency: str = "annual") -> pd.DataFrame:
    """Net and operating margin per period (fractions), oldest first."""
    table = statement_trend(f, ["Revenue", "Net income", "Operating income"], frequency)
    if "Revenue" not in table:
        return pd.DataFrame()
    revenue = table["Revenue"].where(table["Revenue"] > 0)
    out = pd.DataFrame(index=table.index)
    if "Operating income" in table:
        out["Operating margin"] = table["Operating income"] / revenue
    if "Net income" in table:
        out["Net margin"] = table["Net income"] / revenue
    return out.dropna(how="all")


# --------------------------------------------------------------------------- #
# Rule-based interpretation
# --------------------------------------------------------------------------- #
def _v(metrics: dict[str, Metric], key: str) -> float | None:
    m = metrics.get(key)
    return m.value if m is not None and m.available else None


def observations(metrics: dict[str, Metric], f: CompanyFundamentals,
                 financial: bool) -> list[Observation]:
    """
    Plain-English readings of the numbers, each from a stated rule.

    These point at things worth a closer look. They are not a rating, and a
    stock with many "down" notes is not a sell (nor the reverse).
    """
    r = FUNDAMENTAL_RULES
    out: list[Observation] = []
    roe, de = _v(metrics, "roe"), _v(metrics, "debt_to_equity")
    if roe is not None and de is not None:
        if roe >= r["high_roe"] and de >= r["high_debt_to_equity"]:
            out.append(Observation(
                f"ROE is relatively high ({roe:.1%}), but debt-to-equity is also elevated "
                f"({de:.2f}x). Part of that return may come from borrowed money, so this "
                "combination deserves closer examination.",
                f"ROE >= {r['high_roe']:.0%} and debt-to-equity >= "
                f"{r['high_debt_to_equity']:.1f}x"))
        elif roe >= r["high_roe"] and de <= r["low_debt_to_equity"]:
            out.append(Observation(
                f"ROE is relatively high ({roe:.1%}) with little debt ({de:.2f}x), so the "
                "return is not coming from leverage.",
                f"ROE >= {r['high_roe']:.0%} and debt-to-equity <= "
                f"{r['low_debt_to_equity']:.1f}x", "up"))
    if roe is not None and 0 < roe < RISK_FREE_RATE:
        out.append(Observation(
            f"ROE ({roe:.1%}) is below the risk-free 91-day T-bill yield "
            f"({RISK_FREE_RATE:.1%}) used in this app.",
            "0 < ROE < RISK_FREE_RATE", "down"))

    net, _ = line_item(f.statement("income_annual"), "Net Income Common Stockholders",
                       "Net Income")
    if net is not None and net.iloc[0] < 0:
        out.append(Observation(f"The company made a net loss in {fiscal_label(net.index[0])}.",
                               "latest annual net income < 0", "down"))

    cr = _v(metrics, "current_ratio")
    if cr is not None and not financial and cr < r["low_current_ratio"]:
        out.append(Observation(
            f"Current ratio is {cr:.2f}x: short-term liabilities are larger than "
            "current assets.", f"current ratio < {r['low_current_ratio']:.1f}x", "down"))

    ic = _v(metrics, "interest_coverage")
    if ic is not None and ic < r["low_interest_coverage"]:
        out.append(Observation(
            f"Operating profit covers interest only {ic:.1f} times.",
            f"interest coverage < {r['low_interest_coverage']:.1f}x", "down"))

    cash = f.statement("cashflow_annual")
    fcf, _ = line_item(cash, "Free Cash Flow")
    ocf, _ = line_item(cash, "Operating Cash Flow")
    if not financial and net is not None and net.iloc[0] > 0:
        year = net.index[0]
        f_now, o_now = _value_at(fcf, year), _value_at(ocf, year)
        if f_now is not None and f_now < 0:
            out.append(Observation(
                f"Free cash flow was negative in {fiscal_label(year)} although the company "
                "reported a profit: spending on assets used more cash than the business "
                "brought in.", "net income > 0 and free cash flow < 0", "down"))
        if o_now is not None and o_now < r["low_cash_conversion"] * float(net.iloc[0]):
            out.append(Observation(
                f"Operating cash flow in {fiscal_label(year)} was less than "
                f"{r['low_cash_conversion']:.0%} of net income: reported profit did not "
                "fully arrive as cash.",
                f"operating cash flow < {r['low_cash_conversion']:.0%} of net income"))

    rev_g, ni_g = _v(metrics, "revenue_growth"), _v(metrics, "net_income_growth")
    if rev_g is not None and ni_g is not None and rev_g > 0 > ni_g:
        out.append(Observation(
            f"Revenue grew {rev_g:.1%} but net income fell {abs(ni_g):.1%}: margins "
            "narrowed.", "revenue growth > 0 and net income growth < 0", "down"))
    elif rev_g is not None and rev_g < 0:
        out.append(Observation(f"Revenue shrank {abs(rev_g):.1%} in the latest fiscal year.",
                               "revenue growth < 0", "down"))
    elif rev_g is not None and ni_g is not None and rev_g >= r["high_growth"] \
            and ni_g >= r["high_growth"]:
        out.append(Observation(
            f"Revenue ({rev_g:.1%}) and net income ({ni_g:.1%}) both grew by more than "
            f"{r['high_growth']:.0%} in the latest fiscal year.",
            f"revenue and net income growth >= {r['high_growth']:.0%}", "up"))

    if financial:
        out.append(Observation(
            "This is a bank or financial company. Debt-to-equity, current ratio, interest "
            "coverage and EV/EBITDA don't apply; lenders are better judged on net interest "
            "margin, asset quality (NPAs) and capital adequacy, which Yahoo does not provide.",
            "sector is Financial Services"))
    return out


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def analyze(f: CompanyFundamentals) -> FundamentalReport:
    """Every fundamentals section for one company."""
    income = f.statement("income_annual")
    financial = is_financial_company(f.info, income)
    valuation = valuation_metrics(f)
    profitability = profitability_metrics(f, financial)
    health = health_metrics(f, financial)
    growth = growth_metrics(f)
    by_key = {m.key: m for m in valuation + profitability + health + growth}
    quarterly = f.statement("income_quarterly")
    notes = list(f.notes)
    if f.synthetic:
        notes.append("Synthetic sample company: none of these numbers are real.")
    if income.empty:
        notes.append("Yahoo returned no annual income statement for this company.")
    return FundamentalReport(
        symbol=f.symbol, overview=overview(f), valuation=valuation,
        profitability=profitability, health=health, growth=growth,
        observations=observations(by_key, f, financial), is_financial=financial,
        source=f.source, retrieved_at=f.retrieved_at,
        latest_annual=income.columns.max() if not income.empty else None,
        latest_quarter=quarterly.columns.max() if not quarterly.empty else None,
        synthetic=f.synthetic, from_cache=f.from_cache, notes=notes)
