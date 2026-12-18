"""
Streamlit pieces for the fundamentals tabs of the Stock analysis page.

The numbers come from analysis/fundamentals.py; this file only lays them out.
Every metric card shows its value, and on hover how it was calculated or why
it is N/A, so nothing on screen is unexplained.
"""

from html import escape

import pandas as pd
import streamlit as st

from analysis.fundamentals import (
    FundamentalReport,
    Metric,
    fiscal_label,
    format_inr,
    margin_trend,
    quarter_label,
    statement_trend,
)
from dashboard.ui import badge, badge_html, card, download_button, section, show_chart
from data.fundamental_data import CompanyFundamentals
from visualization.charts import financials_bar_chart, margin_chart
from visualization.theme import Theme

COLUMNS_PER_ROW = 4


def source_line(report: FundamentalReport) -> None:
    """Where the fundamentals came from and how current they are."""
    fetched = pd.Timestamp(report.retrieved_at)
    parts = [
        "Synthetic sample" if report.synthetic else "Yahoo Finance",
        f"fetched {fetched:%d %b %Y, %H:%M} IST" + (" (cached)" if report.from_cache else ""),
    ]
    if report.latest_annual is not None:
        parts.append(f"latest annual results {fiscal_label(report.latest_annual)}")
    if report.latest_quarter is not None:
        parts.append(f"latest quarter {quarter_label(report.latest_quarter)}")
    st.html(f'<div class="fmi-freshness">{badge_html("Fundamentals", "accent")}'
            f"<small>{escape(' · '.join(parts))}</small></div>")
    for note in report.notes:
        st.caption(note)


def metric_grid(metrics: list[Metric]) -> None:
    """Metric cards, four to a row. Hover the (?) for the formula or the N/A reason."""
    for start in range(0, len(metrics), COLUMNS_PER_ROW):
        row = metrics[start:start + COLUMNS_PER_ROW]
        cols = st.columns(COLUMNS_PER_ROW)
        for col, m in zip(cols, row, strict=False):
            explain = m.basis if m.available else f"Not available: {m.missing_reason}"
            text = f"{m.help}\n\n{explain}".strip() if m.help else explain
            col.metric(m.label, m.display(), help=text, border=True)


def unavailable_list(metrics: list[Metric]) -> None:
    """A short list of the N/A metrics and why, so missing never looks like zero."""
    missing = [m for m in metrics if not m.available]
    if missing:
        with st.expander(f"{len(missing)} metric(s) not available, and why"):
            st.markdown("\n".join(f"- **{m.label}**: {m.missing_reason}" for m in missing))


def observations(report: FundamentalReport) -> None:
    section("What the numbers say",
            "Rule-based readings. Each states its rule; none is a buy or sell signal.")
    if not report.observations:
        st.caption("None of the rules applied to this company's latest numbers.")
        return
    for obs in report.observations:
        with st.container():
            st.markdown(f"{obs.text}")
            st.caption(f"Rule: {obs.rule}")


def overview_tab(report: FundamentalReport) -> None:
    o = report.overview
    left, right = st.columns([2, 1])
    with left:
        st.subheader(str(o["name"]), anchor=False)
        tags = [o.get("exchange"), o.get("sector"), o.get("industry")]
        st.html(" ".join(badge_html(str(t), "neutral") for t in tags if t))
        if o.get("description"):
            st.write(o["description"])
        else:
            st.caption("No business description on Yahoo Finance.")
        if o.get("website"):
            st.markdown(f"Website: [{o['website']}]({o['website']})")
    with right, card("profile"):
        st.metric("Market capitalisation", format_inr(o.get("market_cap")),
                  help=o.get("market_cap_basis"))
        st.caption(f"Symbol {o['symbol']} · reporting currency {o.get('currency') or 'N/A'}")
        key = [report.metric(k) for k in ("pe", "pb", "roe", "debt_to_equity")]
        for m in key:
            st.caption(f"{m.label}: **{m.display()}**")
    observations(report)
    source_line(report)


def fundamentals_tab(report: FundamentalReport) -> None:
    for name in ("Profitability", "Financial health", "Growth"):
        section(name)
        metric_grid(report.sections()[name])
    unavailable_list(report.profitability + report.health + report.growth)
    observations(report)
    st.dataframe(report.table(), hide_index=True, width="stretch")
    download_button(report.table(), f"{report.symbol}_fundamentals.csv", "Download metrics")
    source_line(report)


def valuation_tab(report: FundamentalReport) -> None:
    section("Valuation ratios", "Today's price compared with the company's earnings, "
            "book value, sales and dividends.")
    metric_grid(report.valuation)
    unavailable_list(report.valuation)
    st.info("Historical valuation (how P/E or P/B moved over the years) is not shown: "
            "Yahoo provides only today's ratios, and rebuilding past ratios from a few "
            "annual statements and adjusted prices would mix dates and invent precision.",
            icon=":material/info:")
    st.caption("A low ratio is not automatically cheap, nor a high one expensive: compare "
               "with the company's own sector and growth, and remember these use today's "
               "delayed price.")
    source_line(report)


def _chart_or_note(table: pd.DataFrame, theme: Theme, title: str, in_crore: bool = True
                   ) -> None:
    table = table.dropna(how="all")
    if table.empty or table.notna().sum().sum() == 0:
        st.caption(f"{title}: not reported by Yahoo for this company.")
        return
    show_chart(financials_bar_chart(table, theme, title, in_crore=in_crore))


def statements_tab(f: CompanyFundamentals, report: FundamentalReport, theme: Theme) -> None:
    frequency = st.segmented_control("Periods", ["Annual", "Quarterly"], default="Annual",
                                     key="fin_frequency") or "Annual"
    freq = frequency.lower()
    st.caption("Indian fiscal years end on 31 March: FY2026 = April 2025 to March 2026. "
               "Amounts in Rs crore (1 crore = 1,00,00,000).")
    left, right = st.columns(2)
    with left:
        _chart_or_note(statement_trend(f, ["Revenue"], freq), theme, "Revenue")
        _chart_or_note(statement_trend(f, ["EPS"], freq), theme,
                       "Earnings per share (Rs)", in_crore=False)
        _chart_or_note(statement_trend(f, ["Operating cash flow"], freq), theme,
                       "Operating cash flow")
    with right:
        _chart_or_note(statement_trend(f, ["Net income"], freq), theme, "Net profit")
        _chart_or_note(statement_trend(f, ["Total debt", "Equity"], freq), theme,
                       "Debt vs equity")
        _chart_or_note(statement_trend(f, ["Free cash flow"], freq), theme, "Free cash flow")
    margins = margin_trend(f, freq)
    if margins.empty:
        st.caption("Profit margins: revenue is not reported for these periods.")
    else:
        show_chart(margin_chart(margins, theme))
    if report.is_financial:
        badge("Bank or financial company: revenue is 'Operating Revenue' as Yahoo reports it",
              "neutral")

    section("Statement tables", "As reported by Yahoo Finance, newest period first.")
    tabs = st.tabs(["Income statement", "Balance sheet", "Cash flow"])
    for tab, kind in zip(tabs, ("income", "balance", "cashflow"), strict=True):
        with tab:
            table = f.statement(f"{kind}_{freq}")
            if table.empty:
                st.caption("Not reported by Yahoo for this company.")
                continue
            label = fiscal_label if freq == "annual" else quarter_label
            shown = (table / 1e7).round(2)
            shown.columns = [label(c) for c in table.columns]
            # EPS and ratios are per share or plain numbers: don't divide them.
            for row in table.index:
                if "EPS" in row or "Rate" in row or "Per Share" in row:
                    shown.loc[row] = table.loc[row].round(4).to_numpy()
            st.dataframe(shown, width="stretch", height=380)
            st.caption("Rs crore, except EPS, per-share values and rates.")
            download_button(shown, f"{f.symbol}_{kind}_{freq}.csv")
    source_line(report)
