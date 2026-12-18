"""
Stock screener and stock search.

Screener tab: filter the largest NSE companies by size, valuation,
profitability, financial health, growth, technical signals and price change.
Every stock gets pass / fail / unknown for every filter (analysis/screener.py),
so a stock with missing data is shown as "Unknown", never dropped silently.

Search tab: find any NSE or BSE stock or index by name or symbol.
"""

import pandas as pd
import streamlit as st

from analysis.screener import (
    FAIL,
    MATCH,
    METRIC_GROUPS,
    METRICS,
    NEEDS_DATA,
    NO_MATCH,
    NOT_LOADED,
    PRESETS,
    Filter,
    ScreenStore,
    build_screen_data,
    export_table,
    result_table,
    run_screen,
    universe,
)
from dashboard.data import (
    cached_reports,
    data_source,
    fetch_financials,
    load_price_panel,
    load_snapshot,
    load_stocks,
    refresh_snapshot,
    refresh_stocks,
)
from dashboard.ui import DISCLAIMER, badge_html, card, page_header, section
from data.exceptions import MarketDataError
from data.stock_list import search_stocks
from utils.config import (
    MARKET_CAP_BAND_RANKS,
    MARKET_CAP_BAND_SOURCE,
    QUOTE_DELAY_MINUTES,
    SCREENER_DEFAULT_UNIVERSE,
    SCREENER_UNIVERSES,
    STOCK_SEARCH_LIMIT,
)

FILTERS_KEY = "screen_filters"        # list of Filter dicts in session_state
FINANCIALS_BATCH = 25                 # companies per "Load financials" click

page_header("Stock screener",
            "Filter the largest NSE companies by size, valuation, profitability, debt, "
            "growth and price trends, or search every listed stock by name. A stock "
            "with missing data is shown as Unknown, never hidden.",
            eyebrow="Screen and search")

screen_tab, search_tab = st.tabs([":material/filter_alt: Screener",
                                  ":material/search: Search by name"])


# --------------------------------------------------------------------------- #
# Screener helpers
# --------------------------------------------------------------------------- #
def active_filters() -> list[Filter]:
    return [Filter.from_dict(raw) for raw in st.session_state.get(FILTERS_KEY, [])]


def set_filters(filters: list[Filter]) -> None:
    st.session_state[FILTERS_KEY] = [f.to_dict() for f in filters]


def add_filter(new: Filter) -> None:
    """Add a filter; a second filter on the same metric replaces the first."""
    set_filters([f for f in active_filters() if f.metric != new.metric] + [new])


def filter_editor(sectors: list[str]) -> None:
    """Pick a metric, set its range, add it."""
    labels = {f"{m.group} · {m.label}": key for group in METRIC_GROUPS
              for key, m in METRICS.items() if m.group == group}
    choice = st.selectbox("Metric", list(labels), key="add_metric")
    spec = METRICS[labels[choice]]
    st.caption(spec.help)
    new = None
    if spec.kind == "flag":
        answer = st.segmented_control("Condition", ["Yes", "No"], default="Yes",
                                      key=f"add_flag_{spec.key}")
        if answer:
            new = Filter(spec.key, flag=answer == "Yes")
    elif spec.kind == "choice":
        options = list(MARKET_CAP_BAND_RANKS) if spec.key == "band" else sectors
        picked = st.multiselect("Any of", options, key=f"add_choice_{spec.key}")
        if picked:
            new = Filter(spec.key, choices=tuple(picked))
    else:
        unit = {"percent": "%", "inr": "₹ crore", "ratio": "x"}.get(spec.kind, "")
        scale = {"percent": 100, "inr": 1e-7}.get(spec.kind, 1)
        a, b = st.columns(2)
        low = a.number_input(f"At least {unit}".strip(), value=None, key=f"add_low_{spec.key}",
                             placeholder="no minimum")
        high = b.number_input(f"At most {unit}".strip(), value=None,
                              key=f"add_high_{spec.key}", placeholder="no maximum")
        if low is not None or high is not None:
            try:
                new = Filter(spec.key, low=None if low is None else low / scale,
                             high=None if high is None else high / scale)
            except ValueError as exc:
                st.warning(str(exc))
    if st.button("Add filter", icon=":material/add:", disabled=new is None,
                 width="stretch", key="add_filter"):
        add_filter(new)
        st.rerun()


def filter_list() -> None:
    filters = active_filters()
    if not filters:
        st.caption("No filters yet: every stock in the universe matches. Pick a preset "
                   "or add a filter.")
        return
    for i, flt in enumerate(filters):
        text, remove = st.columns([5, 1], vertical_alignment="center")
        source = {"financials": " · needs financials", "prices": ""}.get(flt.spec.source, "")
        text.markdown(f"**{flt.describe()}**{source}")
        if remove.button("", icon=":material/close:", key=f"remove_filter_{i}",
                         help="Remove this filter"):
            set_filters([f for j, f in enumerate(filters) if j != i])
            st.rerun()
    if st.button("Clear all filters", icon=":material/clear_all:", key="clear_filters"):
        set_filters([])
        st.rerun()


def display_table(table: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Percentages in %, market cap in Rs crore, flags as yes / no; and column config."""
    out = table.copy()
    out.index.name = "Symbol"
    config: dict = {
        "result": st.column_config.TextColumn(
            "Result", help="Match: passes every filter. Unknown: fails none, but some "
                           "data is missing. Fail: fails at least one filter."),
        "name": st.column_config.TextColumn("Company"),
        "missing_data": st.column_config.TextColumn(
            "Missing data", help="For Unknown rows: which filters could not be checked, "
                                 "and why.", width="large"),
    }
    out["result"] = out["result"].map({MATCH: "✓ Match", NEEDS_DATA: "? Unknown",
                                       NO_MATCH: "✗ Fail"})
    for key in out.columns:
        spec = METRICS.get(key)
        if spec is None:
            continue
        if spec.kind == "percent":
            out[key] = out[key].astype(float) * 100
            config[key] = st.column_config.NumberColumn(spec.label, format="%.1f%%",
                                                        help=spec.help)
        elif spec.kind == "inr":
            out[key] = (out[key].astype(float) / 1e7).round(0)
            config[key] = st.column_config.NumberColumn(f"{spec.label} (₹ cr)",
                                                        format="localized", help=spec.help)
        elif spec.kind == "ratio":
            config[key] = st.column_config.NumberColumn(spec.label, format="%.2fx",
                                                        help=spec.help)
        elif spec.kind == "flag":
            out[key] = out[key].map({True: "yes", False: "no"})
            config[key] = st.column_config.TextColumn(spec.label, help=spec.help)
        elif spec.kind == "number":
            config[key] = st.column_config.NumberColumn(spec.label, format="%.2f",
                                                        help=spec.help)
        else:
            config[key] = st.column_config.TextColumn(spec.label, help=spec.help)
    if "price" in out:
        config["price"] = st.column_config.NumberColumn("Price (₹)", format="%.2f")
    return out, config


def saved_screens(size: int) -> None:
    store = ScreenStore()
    with st.popover("Saved", icon=":material/bookmark:", width="stretch",
                    help="Save these filters, or load a saved screen"):
        name = st.text_input("Save these filters as", key="save_screen_name",
                             placeholder="e.g. Cheap and profitable")
        if st.button("Save", icon=":material/save:", key="save_screen",
                     disabled=not (name and active_filters())):
            try:
                store.save(name, active_filters(), size)
            except (ValueError, OSError) as exc:
                st.warning(f"Not saved: {exc}")
            else:
                st.success(f"Saved '{name.strip()}'.")
        names = store.names()
        if names:
            st.divider()
            for i, saved in enumerate(names):
                a, b = st.columns([4, 1], vertical_alignment="center")
                if a.button(saved, key=f"load_screen_{i}", width="stretch"):
                    filters, saved_size = store.load(saved)
                    set_filters(filters)
                    if saved_size in SCREENER_UNIVERSES:
                        st.session_state["screen_universe"] = saved_size
                    st.rerun()
                if b.button("", icon=":material/delete:", key=f"delete_screen_{i}",
                            help=f"Delete '{saved}'"):
                    store.delete(saved)
                    st.rerun()
        st.caption("Saved on this computer in user_data/saved_screens.json "
                   "(not uploaded anywhere, not committed to git). On a shared online "
                   "deployment everyone using the app shares this file.")


# --------------------------------------------------------------------------- #
# Screener tab
# --------------------------------------------------------------------------- #
with screen_tab:
    try:
        with st.spinner("Loading quotes for every NSE stock..."):
            snapshot = load_snapshot()
    except MarketDataError as exc:
        st.error(f"Could not load the market snapshot: {exc}")
        snapshot = None

    if snapshot is not None:
        top, refresh_col = st.columns([4, 1], vertical_alignment="bottom")
        size = top.segmented_control(
            "Universe: the largest NSE companies by market cap",
            SCREENER_UNIVERSES, default=SCREENER_DEFAULT_UNIVERSE, key="screen_universe",
            format_func=lambda n: f"Top {n}",
            help="Technical filters need a year of prices for every stock, so the screen "
                 "covers the largest companies. The first load of 250 takes about 30 "
                 "seconds; after that prices come from the disk cache.") \
            or SCREENER_DEFAULT_UNIVERSE
        if data_source() != "sample" and refresh_col.button(
                "Refresh quotes", icon=":material/refresh:", width="stretch",
                key="refresh_snapshot"):
            try:
                with st.spinner("Asking Yahoo for fresh quotes..."):
                    refresh_snapshot()
            except MarketDataError as exc:
                st.error(str(exc))
            st.rerun()

        symbols = tuple(universe(snapshot.table, size))
        try:
            with st.spinner(f"Loading a year of prices for {len(symbols)} stocks..."):
                panel = load_price_panel(symbols)
        except MarketDataError as exc:
            st.warning(f"Prices could not be loaded, so technical filters are unknown: {exc}")
            panel = None
        version = st.session_state.get("financials_version", 0)
        reports = cached_reports(symbols, version)
        data = build_screen_data(snapshot, list(symbols), panel, reports)

        # Where the numbers come from, and when.
        if data.synthetic:
            kind = badge_html("Synthetic sample data", "accent")
            when = "made-up numbers for testing; nothing here is real"
        else:
            kind = badge_html(f"Delayed ~{QUOTE_DELAY_MINUTES} min", "neutral")
            quote = (f"{data.quote_time:%d %b %Y, %H:%M} IST"
                     if data.quote_time is not None else "time unknown")
            when = f"Quotes from Yahoo Finance as of {quote}"
        prices = (f"prices to {data.prices_as_of:%d %b %Y}" if data.prices_as_of is not None
                  else "no prices")
        st.html(f'<div class="fmi-freshness">{kind}<small>{when} · {prices} · company '
                f"financials loaded for {data.financials_loaded} of {len(data.values)}"
                "</small></div>")

        left, right = st.columns([1, 2.4], gap="large")

        # ---------------- Filters (left) ----------------
        with left:
            section("Filters", "Every filter must hold (AND).")
            preset_names = ["None", *PRESETS]
            preset = st.selectbox("Start from a preset", preset_names, key="screen_preset",
                                  help="Screening categories, not recommendations.")
            if preset != "None":
                st.caption(PRESETS[preset].description)
                if st.button("Use this preset", icon=":material/playlist_add:",
                             key="apply_preset", width="stretch"):
                    set_filters(list(PRESETS[preset].filters))
                    st.rerun()
            with card("active-filters"):
                filter_list()
            with st.expander("Add a filter", expanded=not active_filters(),
                             icon=":material/add_circle:"):
                filter_editor(data.sectors)

            with st.expander("How market-cap bands work", icon=":material/info:"):
                st.write(MARKET_CAP_BAND_SOURCE)

        # ---------------- Results (right) ----------------
        filters = active_filters()
        result = run_screen(data, filters)
        counts = result.counts
        with right:
            section("Results")
            st.html(
                '<div class="fmi-freshness">'
                f"{badge_html(f'{counts[MATCH]} match', 'accent')}"
                f"{badge_html(f'{counts[NEEDS_DATA]} unknown', 'neutral')}"
                f"{badge_html(f'{counts[NO_MATCH]} fail', 'neutral')}"
                f"<small>of the top {len(data.values)} NSE companies</small></div>")

            needs_financials = [f for f in filters if f.spec.source == "financials"]
            if needs_financials:
                missing = [s for s in data.values.index
                           if data.reasons.at[s, needs_financials[0].metric] == NOT_LOADED]
                if missing:
                    verb = "needs" if len(needs_financials) == 1 else "need"
                    st.info(f"{', '.join(f.spec.label for f in needs_financials)} {verb} each "
                            f"company's financial statements. They are loaded for "
                            f"{data.financials_loaded} of {len(data.values)} companies; the "
                            f"other {len(missing)} show as Unknown until loaded.",
                            icon=":material/account_balance:")
                    batch = missing[:FINANCIALS_BATCH]
                    if st.button(f"Load financials for the next {len(batch)} "
                                 "(largest first, about 3 seconds each)",
                                 icon=":material/download:", key="load_financials"):
                        progress = st.progress(0.0)
                        loaded, errors = fetch_financials(
                            batch, lambda x, s: progress.progress(x, text=f"Loading {s}..."))
                        progress.empty()
                        st.session_state["financials_version"] = version + 1
                        if errors:
                            st.warning(f"{len(errors)} could not be loaded: "
                                       + "; ".join(f"{s}: {e}" for s, e in
                                                   list(errors.items())[:3]))
                        st.rerun()

            show, sort_col, export_col, saved_col = st.columns([2, 1.4, 1, 1],
                                                               vertical_alignment="bottom")
            shown = show.pills("Show", [MATCH, NEEDS_DATA, NO_MATCH], selection_mode="multi",
                               default=[MATCH, NEEDS_DATA], key="screen_show")
            sortable = {"Market cap": "market_cap",
                        **{f.spec.label: f.metric for f in filters
                           if f.spec.kind not in ("flag", "choice")}}
            sort_by = sort_col.selectbox("Sort by", list(sortable), key="screen_sort")
            table = result_table(data, result)
            table = table[table["result"].isin(shown or [])]
            if sort_by != "Market cap":
                key = sortable[sort_by]
                table = table.sort_values(key, ascending=key in ("pe", "pb"),
                                          na_position="last", kind="stable")
            export = export_table(data, result)
            export_col.download_button(
                "CSV", export.to_csv(index=False).encode("utf-8"),
                file_name="screen_results.csv", mime="text/csv", icon=":material/download:",
                width="stretch", key="screen_csv")
            with saved_col:
                saved_screens(size)

            if table.empty:
                st.info("No stocks to show. Change the filters or show more result types.",
                        icon=":material/filter_alt_off:")
            else:
                shown_table, config = display_table(table)
                event = st.dataframe(shown_table, width="stretch", height=520,
                                     on_select="rerun", selection_mode="single-row",
                                     key="screen_table", column_config=config,
                                     column_order=["result", "name", *[
                                         c for c in shown_table.columns
                                         if c not in ("result", "name", "missing_data")],
                                         "missing_data"])
                st.caption("Click a row to open the company. Click a column header to "
                           "sort by it. Unknown rows say which data is missing.")
                rows = event.selection.rows if event else []
                if rows:
                    symbol = table.index[rows[0]]
                    row = data.values.loc[symbol]
                    with card("screen-pick"):
                        st.markdown(f"**{row['name']}** ({symbol}) · "
                                    f"{row['band'] if pd.notna(row['band']) else 'band unknown'}"
                                    f" · {row['sector'] if pd.notna(row['sector']) else ''}")
                        failed = [c for c in result.statuses.columns
                                  if result.statuses.at[symbol, c] == FAIL]
                        if failed:
                            st.caption("Fails: " + "; ".join(failed))
                        a, b = st.columns(2)
                        if a.button("Open in Stock analysis", icon=":material/candlestick_chart:",
                                    width="stretch", type="primary", key="screen_open"):
                            st.session_state["ticker"] = symbol
                            st.switch_page("pages/stock_analysis.py")
                        if b.button("Open in Risk and returns", icon=":material/show_chart:",
                                    width="stretch", key="screen_open_risk"):
                            st.session_state["risk_ticker"] = symbol
                            st.switch_page("pages/risk_returns.py")

            for note in data.notes:
                st.caption(note)
            prices_end = (f"{data.prices_as_of:%d %b %Y}" if data.prices_as_of is not None
                          else "the latest common date")
            st.caption(
                "P/E, P/B, dividend yield and market cap: Yahoo's quote. ROE (EPS / book "
                "value) is a quick estimate for every stock. Technical values use finished "
                f"daily bars up to {prices_end}; a stock whose prices stop earlier is Unknown "
                "rather than compared on a different date. Financials are each company's "
                "latest fiscal year, which "
                "can differ between companies.")


# --------------------------------------------------------------------------- #
# Search tab
# --------------------------------------------------------------------------- #
with search_tab:
    stocks = load_stocks()
    counts_by_exchange = stocks.table["exchange"].value_counts()
    as_of = f"updated {stocks.as_of:%d %b %Y}" if stocks.as_of else "date unknown"
    st.caption(f"{counts_by_exchange.get('NSE', 0):,} NSE stocks, "
               f"{counts_by_exchange.get('BSE', 0):,} stocks listed only on BSE, and "
               f"{counts_by_exchange.get('Index', 0)} indices. List from Yahoo Finance, "
               f"{as_of}.")

    q_col, ex_col = st.columns([3, 2])
    with q_col:
        query = st.text_input("Search by company name or symbol", key="finder_query",
                              placeholder="e.g. tata power, HDFC, nifty",
                              help="Every word must match. Exact symbols come first, then "
                                   "the largest companies.")
    with ex_col:
        exchanges = st.pills("Exchange", ["NSE", "BSE", "Index"], selection_mode="multi",
                             default=["NSE", "BSE", "Index"], key="finder_exchanges")

    matches = search_stocks(stocks.table, query, exchanges or None)
    found = matches.head(STOCK_SEARCH_LIMIT)

    if found.empty:
        st.info("No stock matches that search. Try fewer letters or another spelling. "
                "You can also type any Yahoo symbol straight into the Stock analysis page.",
                icon=":material/search_off:")
    else:
        what = "largest companies" if not query.strip() else "best matches"
        note = (f"Showing the {len(found)} {what} of {len(matches):,}."
                if len(matches) > len(found) else f"{len(matches):,} found.")
        st.caption(note + " Click a row to open it.")
        crore = (found["market_cap"].astype("float64") / 1e7).round(0)
        search_table = found.assign(market_cap=crore).rename(columns={
            "symbol": "Symbol", "name": "Company", "exchange": "Exchange",
            "market_cap": "Market value (₹ crore)"})
        picked = st.dataframe(
            search_table, hide_index=True, width="stretch", on_select="rerun",
            selection_mode="single-row", key="finder_table",
            column_config={"Market value (₹ crore)": st.column_config.NumberColumn(
                format="localized",
                help="Share price x shares, from Yahoo. None when Yahoo does not "
                     "report it, e.g. for ETFs.")})

        rows = picked.selection.rows if picked else []
        if rows:
            chosen = found.iloc[rows[0]]
            st.subheader(f"{chosen['name']} ({chosen['symbol']})")
            a, b = st.columns(2)
            if a.button("Open in Stock analysis", icon=":material/candlestick_chart:",
                        width="stretch", type="primary", key="finder_open"):
                st.session_state["ticker"] = chosen["symbol"]
                st.switch_page("pages/stock_analysis.py")
            if b.button("Open in Risk and returns", icon=":material/show_chart:",
                        width="stretch", key="finder_open_risk"):
                st.session_state["risk_ticker"] = chosen["symbol"]
                st.switch_page("pages/risk_returns.py")

    with st.expander("Is the list out of date?"):
        st.write("New listings (IPOs), renamed companies and delistings appear after the "
                 "list is refreshed. Refreshing asks Yahoo for every NSE and BSE stock, "
                 "about 36 small requests, and takes around 20 seconds.")
        if st.button("Refresh list from Yahoo", icon=":material/refresh:",
                     key="refresh_stock_list"):
            try:
                with st.spinner("Downloading the stock list..."):
                    fresh = refresh_stocks()
            except MarketDataError as exc:
                st.error(str(exc))
            else:
                st.success(f"Updated: {len(fresh):,} stocks and indices.")
        st.caption("To update the copy that ships with the app, run "
                   "`python -m scripts.update_stock_list` and commit data/stock_list.csv.")

st.caption(DISCLAIMER + " Screening results and listings describe data; they are not "
           "recommendations to buy or sell.")
