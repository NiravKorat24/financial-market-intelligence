"""
One stock, from two angles: its price chart (technical analysis) and its
business (fundamentals, financial statements, valuation).

The headline numbers sit above the tabs. Fundamentals are loaded once and
shared by four tabs; if Yahoo has none (an index, a new listing), those tabs
say so and the technical view still works.
"""

import pandas as pd
import streamlit as st

from analysis.fundamentals import analyze
from analysis.technical import technical_snapshot
from dashboard import fundamentals_ui as fui
from dashboard.data import load_fundamentals, load_history, load_indicators
from dashboard.ui import (
    badge_html,
    card,
    current_theme,
    data_notes,
    display_name,
    download_button,
    load_or_stop,
    page_header,
    score_tone,
    section,
    settings,
    show_chart,
    ticker_picker,
)
from data.exceptions import MarketDataError
from utils.config import SMA_WINDOWS
from visualization.charts import PANELS, price_area_chart, price_chart

period, interval, include_incomplete = settings()
theme = current_theme()

page_header("Stock analysis",
            "One company from two angles: its price chart and indicators, and its "
            "business: profits, debt, growth and valuation.", eyebrow="Company research")
left, _ = st.columns([1, 2])
with left:
    ticker = ticker_picker()

history = load_or_stop(lambda: load_history(ticker, period, interval, include_incomplete),
                       display_name(ticker))
view = load_or_stop(lambda: load_indicators(ticker, period, interval, include_incomplete),
                    "indicators")
table = view.table
name = display_name(history.ticker)

# ---- Headline numbers --------------------------------------------------------
close = table["Close"]
change = close.iloc[-1] / close.iloc[-2] - 1 if len(close) > 1 else 0.0
period_change = close.iloc[-1] / close.iloc[0] - 1
trend = view.trend
cols = st.columns(4)
cols[0].metric(f"Close, {table.index[-1]:%d %b}", f"₹{close.iloc[-1]:,.2f}",
               f"{change:+.2%}", border=True)
cols[1].metric(f"Change, {st.session_state.get('period_label', '1 Year').lower()}",
               f"{period_change:+.1%}",
               f"range ₹{table['Low'].min():,.0f} to ₹{table['High'].max():,.0f}",
               delta_color="off", delta_arrow="off", border=True)
rsi_value = table["RSI 14"].iloc[-1]
cols[2].metric("RSI 14", "n/a" if pd.isna(rsi_value) else f"{rsi_value:.1f}", border=True)
with cols[3], card("trend", height="stretch"):
    st.caption("TREND READING")
    st.html(badge_html(trend.label, score_tone(trend.score)))
    if trend.score is not None:
        st.caption(f"score {trend.score:+.2f} ({len(trend.used)} signals)")

# ---- Company fundamentals (loaded once, used by four tabs) --------------------
report = fundamentals = None
fundamentals_error = None
if history.ticker.startswith("^"):
    fundamentals_error = "Indices have no company financials. Pick a stock to see them."
else:
    try:
        with st.spinner("Loading company financials..."):
            fundamentals = load_fundamentals(history.ticker)
        report = analyze(fundamentals)
    except MarketDataError as exc:
        fundamentals_error = f"Company financials are not available: {exc}"


def no_fundamentals() -> None:
    st.info(fundamentals_error, icon=":material/info:")


overview_tab, technical_tab, fundamentals_tab, statements_tab, valuation_tab = st.tabs(
    ["Overview", "Technical analysis", "Fundamentals", "Financial statements", "Valuation"])

with overview_tab:
    show_chart(price_area_chart(table["Close"], name, theme, interval))
    if report:
        fui.overview_tab(report)
    else:
        no_fundamentals()
        data_notes(history)

with fundamentals_tab:
    if report:
        fui.fundamentals_tab(report)
    else:
        no_fundamentals()

with statements_tab:
    if report:
        fui.statements_tab(fundamentals, report, theme)
    else:
        no_fundamentals()

with valuation_tab:
    if report:
        fui.valuation_tab(report)
    else:
        no_fundamentals()

with technical_tab:
    # ---- Chart controls ---------------------------------------------------------
    c0, c1, c2 = st.columns([2, 1, 2])
    sma_choice = c0.pills("Moving averages", [f"SMA {w}" for w in SMA_WINDOWS],
                          selection_mode="multi", default=["SMA 20", "SMA 50"],
                          key="sma_choice")
    bollinger = c1.toggle("Bollinger Bands", value=False)
    panel_labels = {"volume": "Volume", "rsi": "RSI", "macd": "MACD"}
    panels = c2.pills("Panels", list(PANELS), format_func=panel_labels.get,
                      selection_mode="multi", default=list(PANELS), key="panels")

    # ---- Chart ------------------------------------------------------------------
    windows = tuple(int(s.split()[1]) for s in (sma_choice or []))
    fig = price_chart(table, name, interval, theme, sma_windows=windows, bollinger=bollinger,
                      panels=tuple(panels or ()),
                      incomplete_bar=history.incomplete_bar if history.includes_incomplete_bar
                      else None)
    show_chart(fig)
    data_notes(history)
    st.caption(f"Indicators use Close and were computed on {view.warmup_period} of history, "
               "so long averages already have values at the left edge of the chart.")

    # ---- Details ----------------------------------------------------------------
    section("Details", "Why the trend reading says what it does, every indicator's latest "
            "value, and the raw data.")
    trend_tab, snapshot_tab, data_tab = st.tabs(["Trend reading", "Indicator snapshot", "Data"])
    with trend_tab:
        st.write(trend.narrative())
        st.dataframe(trend.to_frame(), width="stretch", height="content")
        st.caption("Each signal votes +1, 0 or -1; the score is their average. "
                   "A description of past prices, not a forecast.")
    with snapshot_tab:
        # The snapshot is computed on the long history, so every indicator has a value.
        long = load_history(ticker, view.warmup_period, interval, include_incomplete)
        st.dataframe(technical_snapshot(long).to_frame(), width="stretch", height="content")
    with data_tab:
        st.dataframe(table.sort_index(ascending=False).round(2), width="stretch", height=360)
        download_button(table, f"{name}_{period}_{interval}_indicators.csv")
