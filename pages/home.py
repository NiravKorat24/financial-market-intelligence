"""
Market overview (landing page): indices, sectors, breadth and movers.

Every number here describes the last session or the recent past; nothing is
a forecast. Index levels come from Yahoo's daily closes, breadth and movers
from the quote snapshot shared with the Stock screener (data/market_snapshot.py),
trend breadth from the screener's price panel.
"""

import pandas as pd
import streamlit as st

from analysis.market_overview import (
    WINDOW_LABELS,
    index_returns,
    market_breadth,
    ranked,
    sector_moves,
    top_movers,
    trend_breadth,
)
from analysis.screener import universe
from dashboard.data import data_source, load_history, load_many, load_price_panel, load_snapshot
from dashboard.ui import (
    DISCLAIMER,
    badge_html,
    card,
    current_theme,
    data_notes,
    load_or_stop,
    nav_card,
    page_header,
    section,
    settings,
    show_chart,
)
from data.exceptions import MarketDataError
from utils.config import (
    BENCHMARK_TICKER,
    MOVERS_COUNT,
    MOVERS_UNIVERSE,
    OVERVIEW_INDICES,
    QUOTE_DELAY_MINUTES,
    RETURNS_PRICE_COLUMN,
    SECTOR_INDICES,
    TREND_BREADTH_UNIVERSE,
    VOLATILITY_INDICES,
)
from visualization.charts import breadth_chart, price_area_chart, returns_bar_chart

page_header("Market overview",
            "How Indian markets moved: the main indices, sector indices, how many stocks "
            "rose or fell, and the day's biggest movers. Then dig into any stock with the "
            "pages in the sidebar.",
            eyebrow="NSE · market dashboard")

period, interval, include_incomplete = settings()
theme = current_theme()
synthetic = data_source() == "sample"

# --------------------------------------------------------------------------- #
# Indices
# --------------------------------------------------------------------------- #
all_indices = {**OVERVIEW_INDICES, **SECTOR_INDICES}
histories, failed = load_or_stop(
    lambda: load_many(tuple(all_indices), "2y", "1d", False), "index prices")
closes = {s: h.data["Close"] for s, h in histories.items()}
table = index_returns(closes, all_indices)

if synthetic:
    st.html(f'<div class="fmi-freshness">{badge_html("Synthetic sample data", "accent")}'
            "<small>made-up prices for testing; nothing on this page is real</small></div>")

if not table.empty:
    as_of = table.loc[~table["stale"], "date"].max()
    cards = st.columns(len(OVERVIEW_INDICES))
    for col, (symbol, name) in zip(cards, OVERVIEW_INDICES.items(), strict=True):
        if symbol not in table.index:
            col.metric(name, "—", "no data from Yahoo", delta_color="off", border=True)
            continue
        row = table.loc[symbol]
        change = row["1D"]
        volatility = symbol in VOLATILITY_INDICES
        col.metric(name, f"{row['close']:,.2f}",
                   f"{change:+.2%}" if pd.notna(change) else None,
                   # A VIX rise is not "good" or "bad": no green/red for it.
                   delta_color="off" if volatility else "normal", border=True,
                   help=("Expected NIFTY volatility over the next 30 days, from option "
                         "prices. Higher means bigger expected swings, not a direction."
                         if volatility else f"Close on {row['date']:%d %b %Y}") +
                        (f" Stale: last close {row['date']:%d %b %Y}." if row["stale"] else ""))
    source = "synthetic sample data" if synthetic else "Yahoo Finance"
    st.caption(f"Daily closes to {as_of:%d %b %Y}, from {source}. Change is against "
               "the previous close.")

# --------------------------------------------------------------------------- #
# Sector indices
# --------------------------------------------------------------------------- #
section("Sector indices", "NSE sector indices, over the window you pick. Each index is "
                          "weighted by free-float market cap, so the biggest companies "
                          "move it most.")
sectors = table[table.index.isin(SECTOR_INDICES)] if not table.empty else table
if sectors.empty:
    st.info("No sector index data from Yahoo right now.", icon=":material/cloud_off:")
else:
    window = st.segmented_control("Window", list(WINDOW_LABELS), default="1D",
                                  format_func=lambda k: WINDOW_LABELS[k],
                                  key="overview_window") or "1D"
    chart_col, table_col = st.columns([1, 1], gap="large")
    with chart_col:
        values = ranked(sectors, window)
        if values.empty:
            st.info(f"Not enough history for {WINDOW_LABELS[window].lower()} returns.")
        else:
            show_chart(returns_bar_chart(values, theme,
                                         f"Sector indices, {WINDOW_LABELS[window].lower()}"))
    with table_col:
        shown = sectors.set_index("name")[list(WINDOW_LABELS)] * 100
        shown.index.name = "Index"
        st.dataframe(shown.sort_values(window, ascending=False), width="stretch",
                     height=min(560, 36 * len(shown) + 40),
                     column_config={k: st.column_config.NumberColumn(
                         k, format="%+.1f%%", help=WINDOW_LABELS[k], width="small")
                         for k in WINDOW_LABELS})
        stale = sectors[sectors["stale"]]
        if not stale.empty:
            st.caption("Left out of the chart, last close is older than the others: "
                       + ", ".join(f"{r['name']} ({r['date']:%d %b})"
                                   for _, r in stale.iterrows()))
missing = [all_indices.get(s, s) for s in failed]
if missing:
    st.caption("No data from Yahoo for: " + ", ".join(missing) + ".")

# --------------------------------------------------------------------------- #
# Breadth and movers (quote snapshot)
# --------------------------------------------------------------------------- #
try:
    with st.spinner("Loading quotes for every NSE stock..."):
        snapshot = load_snapshot()
except MarketDataError as exc:
    snapshot = None
    st.warning(f"Breadth and movers are unavailable: {exc}", icon=":material/cloud_off:")

if snapshot is not None:
    breadth = market_breadth(snapshot.table)
    day = f"{breadth.date:%d %b %Y}" if breadth.date is not None else "the last session"
    section("Market breadth", f"How many NSE companies rose or fell on {day}. A rise in "
                              "the index with most stocks falling means a few large "
                              "companies carried it.")
    if breadth.total:
        show_chart(breadth_chart(breadth.advancing, breadth.declining, breadth.unchanged,
                                 theme))
        b1, b2, b3, b4 = st.columns(4)
        ratio = breadth.advance_decline_ratio
        b1.metric("Advance / decline ratio", f"{ratio:.2f}" if ratio is not None else "—",
                  help="Rising stocks divided by falling stocks. Above 1: more rose.",
                  border=True)
        b2.metric("At a 52-week high", f"{breadth.new_highs:,}", border=True,
                  help="Price at or above Yahoo's 52-week high.")
        b3.metric("At a 52-week low", f"{breadth.new_lows:,}", border=True,
                  help="Price at or below Yahoo's 52-week low.")
        trend = None
        try:
            symbols = tuple(universe(snapshot.table, TREND_BREADTH_UNIVERSE))
            with st.spinner(f"Loading a year of prices for {len(symbols)} stocks..."):
                panel = load_price_panel(symbols)
            trend = trend_breadth(panel.prices, panel.as_of)
        except MarketDataError:
            pass
        if trend is not None and pd.notna(trend["above_200"]):
            b4.metric("Above 200-day average",
                      f"{trend['above_200']:.0%}", border=True,
                      help=f"Share of the {trend['counted_200']} largest companies with a "
                           f"long enough history whose last close is above its 200-day "
                           f"average. Above 50-day average: {trend['above_50']:.0%}.")
        else:
            b4.metric("Above 200-day average", "—", border=True,
                      help=f"Needs a year of prices for the top {TREND_BREADTH_UNIVERSE}.")
        note = (f"Rising {breadth.advancing:,} · unchanged {breadth.unchanged:,} · falling "
                f"{breadth.declining:,}. ")
        note += (f"{breadth.total:,} companies (main board and SME; no ETFs or REITs). "
                if not synthetic else "Synthetic sample quotes. ")
        if breadth.left_out:
            note += (f" {breadth.left_out:,} more were left out because their last quote is "
                     "from an earlier day.")
        st.caption(note)

    section("Biggest movers", f"Among the {MOVERS_UNIVERSE} largest NSE companies, so "
                              "thinly traded stocks don't crowd the list.")
    movers = top_movers(snapshot.table, MOVERS_UNIVERSE, MOVERS_COUNT)
    move_cols = st.columns(3, gap="medium")
    titles = {"gainers": "Top gainers", "losers": "Top losers",
              "active": "Most traded (₹ value)"}
    for col, (key, title) in zip(move_cols, titles.items(), strict=True):
        with col, card(f"movers-{key}"):
            st.markdown(f"**{title}**")
            frame = movers[key]
            if frame.empty:
                st.caption("None today.")
                continue
            view = pd.DataFrame({
                "Company": frame["name"],
                "Price": frame["price"],
                "Change": frame["change_1d"] * 100,
                "Traded (₹ cr)": (frame["traded_value"] / 1e7).round(0),
            }, index=frame.index)
            view["Company"] = view["Company"].str.replace(
                r"\s+(Limited|Ltd\.?)$", "", regex=True)
            cfg = {"Company": st.column_config.TextColumn(width=150),
                   "Price": st.column_config.NumberColumn(format="%.2f", width="small"),
                   "Change": st.column_config.NumberColumn(format="%+.2f%%", width="small"),
                   "Traded (₹ cr)": st.column_config.NumberColumn(format="localized",
                                                                  width="small")}
            picked = st.dataframe(
                view[["Company", "Traded (₹ cr)", "Change"] if key == "active"
                     else ["Company", "Change"]],
                width="stretch", hide_index=True, column_config=cfg, on_select="rerun",
                selection_mode="single-row", key=f"movers_{key}")
            rows = picked.selection.rows if picked else []
            if rows:
                symbol = frame.index[rows[0]]
                if st.button(f"Open {symbol}", icon=":material/candlestick_chart:",
                             key=f"open_{key}", width="stretch"):
                    st.session_state["ticker"] = symbol
                    st.switch_page("pages/stock_analysis.py")

    odd = movers["suspect"]
    if not odd.empty:
        st.caption("Left out of the lists: "
                   + ", ".join(f"{r['name']} ({r['change_1d']:+.1%})" for _, r in odd.iterrows())
                   + ". A one-day move beyond 20% (NSE's widest price band) is usually a "
                     "split, bonus or demerger that Yahoo's day change doesn't adjust for. "
                     "Check the company's announcements before reading it as a real move.")

    yahoo_sectors = sector_moves(snapshot.table, MOVERS_UNIVERSE)
    if not yahoo_sectors.empty:
        with st.expander("Moves by Yahoo sector (largest companies)",
                         icon=":material/category:"):
            st.dataframe(
                yahoo_sectors.assign(rising=yahoo_sectors["rising"] * 100,
                                     median_change=yahoo_sectors["median_change"] * 100,
                                     weighted_change=yahoo_sectors["weighted_change"] * 100),
                width="stretch",
                column_config={
                    "stocks": st.column_config.NumberColumn("Stocks"),
                    "rising": st.column_config.NumberColumn("Rising", format="%.0f%%"),
                    "median_change": st.column_config.NumberColumn("Median change",
                                                                   format="%+.2f%%"),
                    "weighted_change": st.column_config.NumberColumn(
                        "Market-cap weighted", format="%+.2f%%",
                        help="Average change weighted by market cap, like an index.")})
            st.caption("Yahoo's sector labels, which differ from NSE's index groups. "
                       "Companies Yahoo gives no sector are left out.")

    if not synthetic:
        quote = (f"{snapshot.quote_time:%d %b %Y, %H:%M} IST"
                 if snapshot.quote_time is not None else "time unknown")
        st.html(f'<div class="fmi-freshness">'
                f'{badge_html(f"Delayed ~{QUOTE_DELAY_MINUTES} min", "neutral")}'
                f"<small>Quotes from Yahoo Finance as of {quote}</small></div>")

# --------------------------------------------------------------------------- #
# NIFTY 50 chart (sidebar period)
# --------------------------------------------------------------------------- #
period_label = st.session_state.get("period_label", "1 Year").lower()
section("NIFTY 50", f"The benchmark over the last {period_label} (change the period in "
                    "the sidebar).")
nifty = load_or_stop(lambda: load_history(BENCHMARK_TICKER, period, interval,
                                          include_incomplete), "NIFTY 50")
prices = nifty.data[RETURNS_PRICE_COLUMN]
show_chart(price_area_chart(prices, "NIFTY 50", theme, interval))
data_notes(nifty)

# --------------------------------------------------------------------------- #
# Explore
# --------------------------------------------------------------------------- #
section("Explore", "Each page answers one question. Your sidebar settings apply to all of them.")
a, b, c = st.columns(3)
with a:
    nav_card("pages/stock_analysis.py", "Stock analysis", ":material/candlestick_chart:",
             "Price chart with indicators, company fundamentals, financial statements and "
             "valuation for one stock.")
with b:
    nav_card("pages/find_stocks.py", "Stock screener", ":material/filter_alt:",
             "Filter the largest NSE companies by valuation, profitability, debt, growth "
             "and trend, or search every stock by name.")
with c:
    nav_card("pages/risk_returns.py", "Risk and returns", ":material/show_chart:",
             "Return, volatility, Sharpe ratio, drawdowns and the spread of daily returns.")
d, e, _ = st.columns(3)
with d:
    nav_card("pages/compare.py", "Compare stocks", ":material/compare_arrows:",
             "Growth of 100, performance table with beta, correlation heatmap "
             "and rolling correlation.")
with e:
    nav_card("pages/strategy_lab.py", "Strategy lab", ":material/science:",
             "Test a trading rule (moving averages, RSI, MACD, breakouts) on past "
             "prices with real NSE costs, against buy and hold.")

st.caption(DISCLAIMER + " Data: Yahoo Finance via yfinance (unofficial; NSE prices are "
           "end-of-day, or delayed about 15 minutes during market hours, never live).")
