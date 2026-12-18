"""Search every NSE stock (plus BSE-only stocks and indices) and open one."""

import streamlit as st

from dashboard.data import load_stocks, refresh_stocks
from dashboard.ui import DISCLAIMER, page_header
from data.exceptions import MarketDataError
from data.stock_list import search_stocks
from utils.config import STOCK_SEARCH_LIMIT

stocks = load_stocks()
counts = stocks.table["exchange"].value_counts()

as_of = f"updated {stocks.as_of:%d %b %Y}" if stocks.as_of else "date unknown"
page_header("Find stocks",
            f"{counts.get('NSE', 0):,} NSE stocks, {counts.get('BSE', 0):,} stocks listed "
            f"only on BSE, and {counts.get('Index', 0)} indices. Search by company name "
            f"or symbol. List from Yahoo Finance, {as_of}.",
            eyebrow="Stock search")

left, right = st.columns([3, 2])
with left:
    query = st.text_input("Search by company name or symbol", key="finder_query",
                          placeholder="e.g. tata power, HDFC, nifty",
                          help="Every word must match. Exact symbols come first, then "
                               "the largest companies.")
with right:
    exchanges = st.pills("Exchange", ["NSE", "BSE", "Index"], selection_mode="multi",
                         default=["NSE", "BSE", "Index"], key="finder_exchanges")

matches = search_stocks(stocks.table, query, exchanges or None)
shown = matches.head(STOCK_SEARCH_LIMIT)

if shown.empty:
    st.info("No stock matches that search. Try fewer letters or another spelling. "
            "You can also type any Yahoo symbol straight into the Stock analysis page.",
            icon=":material/search_off:")
else:
    what = "largest companies" if not query.strip() else "best matches"
    note = (f"Showing the {len(shown)} {what} of {len(matches):,}."
            if len(matches) > len(shown) else f"{len(matches):,} found.")
    st.caption(note + " Click a row to open it.")
    crore = (shown["market_cap"].astype("float64") / 1e7).round(0)
    table = shown.assign(market_cap=crore).rename(columns={
        "symbol": "Symbol", "name": "Company", "exchange": "Exchange",
        "market_cap": "Market value (₹ crore)"})
    event = st.dataframe(
        table, hide_index=True, width="stretch", on_select="rerun",
        selection_mode="single-row", key="finder_table",
        column_config={"Market value (₹ crore)": st.column_config.NumberColumn(
            format="localized",
            help="Share price x shares, from Yahoo. None when Yahoo does not "
                 "report it, e.g. for ETFs.")})

    rows = event.selection.rows if event else []
    if rows:
        chosen = shown.iloc[rows[0]]
        st.subheader(f"{chosen['name']} ({chosen['symbol']})")
        a, b = st.columns(2)
        if a.button("Open in Stock analysis", icon=":material/candlestick_chart:",
                    width="stretch", type="primary"):
            st.session_state["ticker"] = chosen["symbol"]
            st.switch_page("pages/stock_analysis.py")
        if b.button("Open in Risk and returns", icon=":material/show_chart:",
                    width="stretch"):
            st.session_state["risk_ticker"] = chosen["symbol"]
            st.switch_page("pages/risk_returns.py")

with st.expander("Is the list out of date?"):
    st.write("New listings (IPOs), renamed companies and delistings appear after the list "
             "is refreshed. Refreshing asks Yahoo for every NSE and BSE stock, about 36 "
             "small requests, and takes around 20 seconds.")
    if st.button("Refresh list from Yahoo", icon=":material/refresh:"):
        try:
            with st.spinner("Downloading the stock list..."):
                fresh = refresh_stocks()
        except MarketDataError as exc:
            st.error(str(exc))
        else:
            st.success(f"Updated: {len(fresh):,} stocks and indices.")
    st.caption("To update the copy that ships with the app, run "
               "`python -m scripts.update_stock_list` and commit data/stock_list.csv.")

st.caption(DISCLAIMER + " Listing in this table is not a recommendation.")
