"""Landing page: what the app does, market status and a NIFTY 50 snapshot."""

import streamlit as st

from analysis.returns import simple_returns
from dashboard.data import load_history
from dashboard.ui import (
    DISCLAIMER,
    badge,
    current_theme,
    data_notes,
    load_or_stop,
    nav_card,
    page_header,
    section,
    settings,
    show_chart,
)
from utils.config import BENCHMARK_TICKER, RETURNS_PRICE_COLUMN
from visualization.charts import price_area_chart

 claude/project-thread-3vvr1l
page_header("Financial Market Intelligence",
            "Historical analysis of NSE stocks: price charts with technical indicators, "
            "risk and return statistics, and side-by-side comparisons against NIFTY 50.",
            eyebrow="NSE · market dashboard")
=======
st.title("Financial Market Intelligence")
st.write("Historical analysis of every NSE stock (and BSE-only stocks): price charts "
         "with technical indicators, risk and return statistics, and side-by-side comparisons "
         "against NIFTY 50.")
 claude/project-thread-2kmqnz

period, interval, include_incomplete = settings()
theme = current_theme()
nifty = load_or_stop(lambda: load_history(BENCHMARK_TICKER, period, interval,
                                          include_incomplete), "NIFTY 50")
prices = nifty.data[RETURNS_PRICE_COLUMN]
last_change = simple_returns(prices).iloc[-1]
period_change = prices.iloc[-1] / prices.iloc[0] - 1
unit = "day" if interval == "1d" else "week"
period_label = st.session_state.get("period_label", "1 Year").lower()

section("NIFTY 50 snapshot", f"The benchmark index over the last {period_label}.")
c1, c2, c3 = st.columns(3)
c1.metric(f"Close on {nifty.end:%d %b %Y}", f"{prices.iloc[-1]:,.2f}",
          f"{last_change:+.2%} on the {unit}", border=True)
c2.metric(f"Change over {period_label}", f"{period_change:+.2%}", border=True)
c3.metric("Range in this period", f"{prices.min():,.0f} to {prices.max():,.0f}", border=True)

badge(f"{'Up' if period_change >= 0 else 'Down'} {abs(period_change):.1%} over {period_label}",
      "up" if period_change >= 0 else "down")
show_chart(price_area_chart(prices, "NIFTY 50", theme, interval))
data_notes(nifty)

 claude/project-thread-2kmqnz
section("Explore", "Each page answers one question. Your sidebar settings apply to all of them.")
a, b, c = st.columns(3)
=======
st.subheader("Pages")
a, b, c, d = st.columns(4)
 main
with a:
    nav_card("pages/stock_analysis.py", "Stock analysis", ":material/candlestick_chart:",
             "Candlesticks, moving averages, Bollinger Bands, RSI, MACD and a "
             "rule-based trend reading for one stock.")
with b:
    nav_card("pages/risk_returns.py", "Risk and returns", ":material/show_chart:",
             "Return, volatility, Sharpe ratio, drawdowns and the spread of daily returns.")
with c:
 claude/project-thread-2kmqnz
    nav_card("pages/compare.py", "Compare stocks", ":material/compare_arrows:",
             "Growth of 100, performance table with beta, correlation heatmap "
             "and rolling correlation.")

 claude/project-thread-3vvr1l
=======
st.page_link("pages/find_stocks.py", label="Find stocks", icon=":material/search:")
st.caption("Search all NSE and BSE-only stocks by company name or symbol and open one "
           "in the analysis pages.")
=======
    st.page_link("pages/compare.py", label="Compare stocks",
                 icon=":material/compare_arrows:")
    st.caption("Growth of 100, performance table with beta, correlation heatmap "
               "and rolling correlation.")
with d:
    st.page_link("pages/strategy_lab.py", label="Strategy lab", icon=":material/science:")
    st.caption("Test a trading rule (moving averages, RSI, MACD, breakouts) on past "
               "prices with real NSE costs, against buy and hold.")
 main

st.info("Use the sidebar to change the period, switch between daily and weekly bars, "
        "or include today's live bar during market hours.", icon=":material/tune:")
 claude/project-thread-2kmqnz
st.caption(DISCLAIMER + " Data: Yahoo Finance via yfinance (unofficial, may be delayed).")
