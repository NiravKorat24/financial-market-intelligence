"""One stock: candlestick chart with indicators, a snapshot and the trend reading."""

import pandas as pd
import streamlit as st

from analysis.technical import technical_snapshot
from dashboard.data import load_history, load_indicators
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
from utils.config import SMA_WINDOWS
from visualization.charts import PANELS, price_chart

period, interval, include_incomplete = settings()
theme = current_theme()

page_header("Stock analysis",
            "Price action, moving averages and momentum indicators for one stock, "
            "with a rule-based reading of the trend.", eyebrow="Technical view")
left, right = st.columns([1, 2])
with left:
    ticker = ticker_picker()
with right:
    sma_choice = st.pills("Moving averages", [f"SMA {w}" for w in SMA_WINDOWS],
                          selection_mode="multi", default=["SMA 20", "SMA 50"],
                          key="sma_choice")
    c1, c2 = st.columns(2)
    bollinger = c1.toggle("Bollinger Bands", value=False)
    panel_labels = {"volume": "Volume", "rsi": "RSI", "macd": "MACD"}
    panels = c2.pills("Panels", list(PANELS), format_func=panel_labels.get,
                      selection_mode="multi", default=list(PANELS), key="panels")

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
