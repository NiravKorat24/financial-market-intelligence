"""Landing page: what the app does, market status and a NIFTY 50 snapshot."""

import streamlit as st

from analysis.returns import simple_returns
from dashboard.data import load_history
from dashboard.ui import DISCLAIMER, data_notes, load_or_stop, settings
from utils.config import BENCHMARK_TICKER, RETURNS_PRICE_COLUMN

st.title("Financial Market Intelligence")
st.write("Historical analysis of NSE stocks: price charts with technical indicators, "
         "risk and return statistics, and side-by-side comparisons against NIFTY 50.")

period, interval, include_incomplete = settings()
nifty = load_or_stop(lambda: load_history(BENCHMARK_TICKER, period, interval,
                                          include_incomplete), "NIFTY 50")
prices = nifty.data[RETURNS_PRICE_COLUMN]
last_change = simple_returns(prices).iloc[-1]
unit = "day" if interval == "1d" else "week"

st.subheader("NIFTY 50")
c1, c2, c3 = st.columns(3)
c1.metric(f"Close on {nifty.end:%d %b %Y}", f"{prices.iloc[-1]:,.2f}",
          f"{last_change:+.2%} on the {unit}", border=True)
c2.metric(f"Change over {st.session_state.get('period_label', '1 Year').lower()}",
          f"{prices.iloc[-1] / prices.iloc[0] - 1:+.2%}", border=True)
c3.metric("Range in this period", f"{prices.min():,.0f} to {prices.max():,.0f}", border=True)
data_notes(nifty)

st.subheader("Pages")
a, b, c, d = st.columns(4)
with a:
    st.page_link("pages/stock_analysis.py", label="Stock analysis",
                 icon=":material/candlestick_chart:")
    st.caption("Candlesticks, moving averages, Bollinger Bands, RSI, MACD and a "
               "rule-based trend reading for one stock.")
with b:
    st.page_link("pages/risk_returns.py", label="Risk and returns",
                 icon=":material/show_chart:")
    st.caption("Return, volatility, Sharpe ratio, drawdowns and the spread of "
               "daily returns.")
with c:
    st.page_link("pages/compare.py", label="Compare stocks",
                 icon=":material/compare_arrows:")
    st.caption("Growth of 100, performance table with beta, correlation heatmap "
               "and rolling correlation.")
with d:
    st.page_link("pages/strategy_lab.py", label="Strategy lab", icon=":material/science:")
    st.caption("Test a trading rule (moving averages, RSI, MACD, breakouts) on past "
               "prices with real NSE costs, against buy and hold.")

st.info("Use the sidebar to change the period, switch between daily and weekly bars, "
        "or include today's live bar during market hours.", icon=":material/tune:")
st.caption(DISCLAIMER + " Data: Yahoo Finance via yfinance (unofficial, may be delayed).")
