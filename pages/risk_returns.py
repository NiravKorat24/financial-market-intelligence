"""One stock: return and risk statistics with drawdown and volatility charts."""

import streamlit as st

from analysis.performance import summarize
from analysis.returns import periods_per_year, simple_returns
from analysis.risk import drawdown_series, rolling_volatility
from dashboard.data import load_history
from dashboard.ui import (
    current_theme,
    data_notes,
    display_name,
    load_or_stop,
    page_header,
    section,
    settings,
    show_chart,
    ticker_picker,
)
from utils.config import (
    RETURNS_PRICE_COLUMN,
    RISK_FREE_RATE,
    RISK_FREE_RATE_AS_OF,
    RISK_FREE_RATE_SOURCE,
    ROLLING_VOLATILITY_WINDOW,
)
from visualization.charts import drawdown_chart, returns_histogram, rolling_volatility_chart

period, interval, include_incomplete = settings()
theme = current_theme()

page_header("Risk and returns",
            "How much a stock returned, how bumpy the ride was, and how deep its "
            "worst fall went.", eyebrow="Performance")
ticker = ticker_picker(key="risk_ticker")
history = load_or_stop(lambda: load_history(ticker, period, interval, include_incomplete),
                       display_name(ticker))
if len(history.data) < 3:
    st.warning("Not enough bars for risk statistics. Choose a longer period.")
    st.stop()

summary = summarize(history)
prices = history.data[RETURNS_PRICE_COLUMN]
returns = simple_returns(prices)

cols = st.columns(5)
cols[0].metric("Total return", f"{summary.total_return:+.2%}", border=True)
cols[1].metric("CAGR", f"{summary.annualized_return:+.2%}",
               "short history" if summary.short_history else None,
               delta_color="off", delta_arrow="off", border=True)
cols[2].metric("Volatility (annual)", f"{summary.annualized_volatility:.2%}", border=True)
cols[3].metric("Sharpe ratio", f"{summary.sharpe_ratio:.2f}",
               f"risk-free {summary.risk_free_rate:.1%}", delta_color="off",
               delta_arrow="off", border=True)
cols[4].metric("Max drawdown", f"{summary.max_drawdown.depth:.2%}", border=True)
data_notes(history)

section("How the ride felt", "Drawdowns show the fall from the latest peak; "
        "volatility and the return spread show how jumpy the prices were.")
show_chart(drawdown_chart(drawdown_series(prices)["Drawdown"], theme, interval))

left, right = st.columns(2)
window = ROLLING_VOLATILITY_WINDOW if interval == "1d" else 8
with left:
    if len(returns) > window:
        vol = rolling_volatility(returns, periods_per_year(interval), window)
        show_chart(rolling_volatility_chart(
            vol, theme, summary.annualized_volatility, interval,
            title=f"Rolling {window}-bar volatility (annualised)"))
    else:
        st.info("Too few bars for rolling volatility in this period.")
with right:
    show_chart(returns_histogram(returns, theme, interval))

section("All metrics")
st.dataframe(summary.to_frame(), width="stretch", height="content")
st.caption("Returns use Adj Close (adjusted for dividends and splits). "
           f"Sharpe ratio uses a risk-free rate of {RISK_FREE_RATE:.2%} a year: the "
           f"{RISK_FREE_RATE_SOURCE} of {RISK_FREE_RATE_AS_OF} (set in utils/config.py).")
