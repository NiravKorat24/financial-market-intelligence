"""Several stocks: growth of 100, performance table, correlation and trend readings."""

import pandas as pd
import streamlit as st

from analysis.comparison import (
    align_prices,
    compare_performance,
    dates_dropped,
    format_comparison,
    normalize_prices,
    relative_performance,
)
from analysis.correlation import (
    correlation_matrix,
    correlation_pairs,
    returns_table,
    rolling_correlation,
)
from data.exceptions import MarketDataError
from dashboard.data import load_indicators, load_many, picker_options
from dashboard.ui import (
    current_theme,
    display_name,
    freshness_line,
    load_or_stop,
    page_header,
    section,
    settings,
    show_chart,
    valid_ticker_or_stop,
)
from utils.config import (
    BENCHMARK_TICKER,
    DEFAULT_COMPARE_TICKERS,
    MAX_COMPARE_TICKERS,
    ROLLING_CORRELATION_WINDOW,
)
from visualization.charts import (
    correlation_heatmap,
    growth_chart,
    relative_performance_chart,
    rolling_correlation_chart,
)
from data.stock_list import label
from utils.helpers import normalize_ticker
from visualization.theme import assign_colors

period, interval, include_incomplete = settings()
theme = current_theme()

page_header("Compare stocks",
            "Put several stocks on the same dates and scale: who grew most, who was "
            "riskier, and which ones move together.", eyebrow="Comparison")
left, right = st.columns([3, 1])
with left:
    options, stock_names = picker_options()
    chosen = st.multiselect(
        f"Stocks (up to {MAX_COMPARE_TICKERS})",
        [t for t in options if t != BENCHMARK_TICKER],
        default=[normalize_ticker(t) for t in DEFAULT_COMPARE_TICKERS],
        max_selections=MAX_COMPARE_TICKERS, format_func=lambda s: label(s, stock_names),
        accept_new_options=True, key="compare_tickers",
        help="Type a company name or symbol to search every NSE stock "
             "(BSE-only stocks end in .BO).")
with right:
    with_benchmark = st.toggle("Compare with NIFTY 50", value=True)
    method = st.radio("Correlation", ["pearson", "spearman"], horizontal=True,
                      format_func=str.title,
                      help="Pearson measures a straight-line relationship; Spearman uses "
                           "ranks, so one or two extreme days matter less.")

symbols = list(dict.fromkeys(valid_ticker_or_stop(t) for t in chosen))
symbols = [s for s in symbols if s != BENCHMARK_TICKER]
if with_benchmark:
    symbols.append(BENCHMARK_TICKER)
if len(symbols) < 2:
    st.info("Choose at least two stocks (or one stock plus NIFTY 50) to compare.")
    st.stop()

found, errors = load_or_stop(lambda: load_many(tuple(symbols), period, interval,
                                               include_incomplete), "prices")
for ticker, message in errors.items():
    st.warning(f"Skipped {display_name(ticker)}: {message}")
if len(found) < 2:
    st.error("Need at least two stocks with data to compare.")
    st.stop()

try:
    aligned = align_prices(found)
except ValueError as exc:
    st.error(str(exc))
    st.stop()

names = {symbol: display_name(symbol) for symbol in aligned.columns}
prices = aligned.rename(columns=names)
benchmark = names.get(BENCHMARK_TICKER)
stocks = [n for n in prices.columns if n != benchmark]
colors, st.session_state["color_slots"] = assign_colors(
    stocks, theme, st.session_state.get("color_slots"))

# Freshness of the oldest download: every stock is cut to the same shared dates.
freshness_line(min(found.values(), key=lambda h: h.retrieved_at))
st.caption(f"{prices.index[0]:%d %b %Y} to {prices.index[-1]:%d %b %Y} · "
           f"{len(prices)} shared bars · Adj Close")
dropped = {names[k]: v for k, v in dates_dropped(found, aligned).items() if v}
if dropped:
    st.caption("Dates dropped so every stock covers the same days: "
               + ", ".join(f"{k} {v}" for k, v in dropped.items()))
if any(h.includes_incomplete_bar for h in found.values()):
    st.warning("The last bar is still forming, so the latest numbers will change "
               "until the market closes.")

# ---- Growth and relative performance ------------------------------------------
section("Growth", "Every stock starts at 100 on the first shared date.")
show_chart(growth_chart(normalize_prices(prices), colors, theme, benchmark, interval))
if benchmark and stocks:
    show_chart(relative_performance_chart(relative_performance(prices, benchmark),
                                          colors, benchmark, theme, interval))

# ---- Performance table -------------------------------------------------------
section("Performance over the same dates")
table = compare_performance(prices, interval, benchmark)
st.dataframe(format_comparison(table), width="stretch", height="content")
st.caption("vs benchmark is the gap in total return, in percentage points. "
           "Beta above 1 means the stock tended to move more than NIFTY 50.")

# ---- Correlation -------------------------------------------------------------
section("Do they move together?")
returns = returns_table(prices)
try:
    matrix = correlation_matrix(returns, method)
except ValueError as exc:
    st.error(str(exc))
    st.stop()
unit = "daily" if interval == "1d" else "weekly"
heat, pairs_col = st.columns([3, 2])
with heat:
    show_chart(correlation_heatmap(matrix, theme,
                                   title=f"Correlation of {unit} returns ({method.title()})"))
with pairs_col:
    pairs = correlation_pairs(matrix)
    st.dataframe(pairs.round(2), width="stretch", hide_index=True)

all_names = list(prices.columns)
a_col, b_col = st.columns(2)
first = a_col.selectbox("Rolling correlation of", all_names, index=0)
others = [n for n in all_names if n != first]
default_b = others.index(benchmark) if benchmark in others else 0
second = b_col.selectbox("with", others, index=default_b)
window = ROLLING_CORRELATION_WINDOW if interval == "1d" else 13
if len(returns) > window:
    rolling = rolling_correlation(returns[first], returns[second], window)
    show_chart(rolling_correlation_chart(rolling.dropna(), f"{first} vs {second} "
                                         f"({window} bars)", theme, interval))
else:
    st.info(f"Rolling correlation needs more than {window} bars. Choose a longer period.")

# ---- Trend readings ----------------------------------------------------------
section("Trend readings")
rows = []
for symbol in aligned.columns:
    try:
        trend = load_indicators(symbol, period, interval, include_incomplete).trend
    except MarketDataError as exc:
        rows.append((names[symbol], "n/a", None, str(exc)))
        continue
    rows.append((names[symbol], trend.label, trend.score,
                 f"{len(trend.used)} of {len(trend.signals)} signals"))
trend_table = pd.DataFrame(rows, columns=["Stock", "Reading", "Score", "Signals used"])
st.dataframe(trend_table, width="stretch", hide_index=True,
             column_config={"Score": st.column_config.NumberColumn(format="%+.2f")})
st.caption("Six indicator votes averaged into a score from -1 to +1 (see the Stock analysis "
           "page for the reasons behind each vote). Not a forecast.")
