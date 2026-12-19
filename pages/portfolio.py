"""
Portfolio: record your buys, sells and dividends; see holdings, profit and
returns. Calculations live in portfolio/ (FIFO engine, XIRR, time-weighted
return); this page only collects input and lays out results.

Stored in one local SQLite file (user_data/, git-ignored). There are no user
accounts: this is a single-user tool for your own computer.
"""


import pandas as pd
import streamlit as st

from analysis.backtest import CostSchedule
from dashboard.data import (
    data_source,
    history_period,
    load_history,
    load_price_panel,
    load_snapshot,
    portfolio_store,
)
from dashboard.ui import (
    DISCLAIMER,
    badge_html,
    current_theme,
    page_header,
    section,
    show_chart,
    ticker_picker,
)
from data.exceptions import MarketDataError
from portfolio.engine import closed_trades_table, holdings_table, replay, summary, value_history
from portfolio.metrics import (
    benchmark_flows,
    concentration,
    portfolio_flows,
    sector_allocation,
    time_weighted,
    xirr,
)
from portfolio.models import BUY, KINDS, SELL, SHARE_EVENTS
from portfolio.transactions import CSV_COLUMNS
from utils.config import BENCHMARK_TICKER, CHARGES_SOURCE
from utils.market_hours import now_ist
from visualization.charts import allocation_chart, portfolio_value_chart

theme = current_theme()
today = now_ist().date()
synthetic = data_source() == "sample"
store = portfolio_store()

page_header("Portfolio",
            "Record your buys, sells and dividends. The page works out what you hold, "
            "profit and loss by FIFO, your money-weighted return (XIRR) and how the same "
            "money would have done in NIFTY 50.",
            eyebrow="Your holdings")
st.caption("Saved only on this computer, in user_data/ (never uploaded or committed). "
           "There are no user accounts: anyone who can open this app can see and edit "
           "these transactions, so don't deploy it publicly with real data in it.")
if synthetic:
    st.html(f'<div class="fmi-freshness">{badge_html("Synthetic sample data", "accent")}'
            "<small>sample mode keeps its own transactions file, and prices are made up"
            "</small></div>")


def rupees(value: float) -> str:
    return "—" if value is None or pd.isna(value) else f"₹{value:,.0f}"


def signed_rupees(value: float) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{'+' if value >= 0 else '−'}₹{abs(value):,.0f}"


def percent(value: float | None) -> str:
    return "—" if value is None or pd.isna(value) else f"{value:+.1%}"


# --------------------------------------------------------------------------- #
# Adding transactions
# --------------------------------------------------------------------------- #
def add_form() -> None:
    with st.form("add_transaction", clear_on_submit=True, border=False):
        a, b = st.columns(2)
        kind = a.segmented_control("Type", list(KINDS), default=BUY, key="tx_kind")
        when = b.date_input("Date", value=today, max_value=today, key="tx_date",
                            format="DD/MM/YYYY")
        symbol = ticker_picker("Stock", key="tx_symbol")
        c, d, e = st.columns(3)
        quantity = c.number_input("Quantity (shares)", min_value=0.0, step=1.0,
                                  value=None, key="tx_qty", placeholder="e.g. 10",
                                  help="SPLIT: new shares per old share (2 for a split of "
                                       "one share into two). BONUS: bonus shares received.")
        price = d.number_input("Price per share (₹)", min_value=0.0, step=0.05, value=None,
                               key="tx_price", placeholder="e.g. 2450.50",
                               help="For a dividend: the dividend per share. Not needed "
                                    "for a split or bonus.")
        charges = e.number_input("Charges (₹)", min_value=0.0, step=1.0, value=None,
                                 key="tx_charges", placeholder="leave empty to estimate",
                                 help="Total for the order from your contract note. Leave "
                                      "empty to estimate NSE delivery charges with zero "
                                      f"brokerage ({CHARGES_SOURCE}). For a dividend: any "
                                      "tax deducted (TDS).")
        note = st.text_input("Note (optional)", key="tx_note", max_chars=200)
        if st.form_submit_button("Add transaction", icon=":material/add:", type="primary"):
            if kind in SHARE_EVENTS:
                price = price or 1.0
            if not quantity or not price:
                st.warning("Enter a quantity and a price.")
                return
            estimated = charges is None and kind in (BUY, SELL)
            if charges is None:
                charges = (CostSchedule().on(pd.Timestamp(when)).cost(
                    "buy" if kind == BUY else "sell", quantity * price)
                    if kind in (BUY, SELL) else 0.0)
            try:
                store.add({"date": when, "symbol": symbol, "kind": kind,
                           "quantity": quantity, "price": price,
                           "charges": round(charges, 2),
                           "note": (note + " " if note else "") +
                                   ("(charges estimated)" if estimated else "")}, today)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.success(f"Added: {kind.lower()} {quantity:g} {symbol} at ₹{price:,.2f}"
                           + (f", charges estimated at ₹{charges:,.2f}" if estimated else "")
                           + ".")


def import_box() -> None:
    template = pd.DataFrame([{"date": "2026-04-01", "symbol": "TCS.NS", "kind": "BUY",
                              "quantity": 10, "price": 3200.0, "charges": 38.5,
                              "note": "example row, delete me"}], columns=CSV_COLUMNS)
    st.download_button("CSV template", template.to_csv(index=False).encode("utf-8"),
                       file_name="portfolio_template.csv", mime="text/csv",
                       icon=":material/description:", key="tx_template")
    upload = st.file_uploader("Import transactions from CSV", type="csv", key="tx_upload",
                              help="Columns: date (YYYY-MM-DD), symbol, kind (BUY, SELL or "
                                   "DIVIDEND), quantity, price, and optionally charges and "
                                   "note. All rows are added, or none if any row is wrong.")
    if upload is not None and st.button("Import these rows", icon=":material/upload:",
                                        key="tx_import"):
        try:
            added = store.import_csv(pd.read_csv(upload), today)
        except (ValueError, pd.errors.ParserError) as exc:
            st.error(f"Nothing imported. {exc}")
        else:
            st.success(f"Imported {len(added)} transactions.")


def example_portfolio() -> None:
    """Sample mode only: a few made-up trades at the synthetic prices."""
    symbols = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ITC.NS"]
    panel = load_price_panel(tuple(symbols), "2y")
    rows = []
    for i, s in enumerate(symbols):
        close = panel.prices[s]["Close"]
        buy_day = close.index[-400 + 40 * i]
        rows.append({"date": buy_day.date(), "symbol": s, "kind": BUY,
                     "quantity": 10 + 5 * i, "price": round(float(close[buy_day]), 2)})
        if i % 2 == 0:
            sell_day = close.index[-120 + 10 * i]
            rows.append({"date": sell_day.date(), "symbol": s, "kind": SELL,
                         "quantity": 5, "price": round(float(close[sell_day]), 2)})
    for row in rows:
        row["charges"] = round(CostSchedule().on(pd.Timestamp(row["date"])).cost(
            row["kind"].lower(), row["quantity"] * row["price"]), 2)
    store.add_many(rows, today)


transactions = store.all()

if not transactions:
    st.info("No transactions yet. Add your first buy below, or import a CSV.",
            icon=":material/account_balance_wallet:")
    left, right = st.columns([3, 2], gap="large")
    with left:
        section("Add a transaction")
        add_form()
    with right:
        section("Or import")
        import_box()
        if synthetic and st.button("Load an example portfolio (synthetic)",
                                   icon=":material/science:", key="tx_example"):
            example_portfolio()
            st.rerun()
    st.caption(DISCLAIMER)
    st.stop()

# --------------------------------------------------------------------------- #
# Calculations
# --------------------------------------------------------------------------- #
state = replay(transactions)
traded = sorted({t.symbol for t in transactions})
first = pd.Timestamp(min(t.date for t in transactions))
period = history_period(first, pd.Timestamp(today))
try:
    with st.spinner("Loading prices..."):
        panel = load_price_panel(tuple(traded), period)
except MarketDataError as exc:
    st.error(f"Could not load prices: {exc}")
    st.stop()
closes = {s: df["Close"] for s, df in panel.prices.items()}
last_prices = {s: (float(c.iloc[-1]), c.index[-1]) for s, c in closes.items()}
holdings = holdings_table(state, last_prices)
totals = summary(state, holdings)
history = value_history(transactions, closes, today)
as_of = (holdings["price_date"].max() if len(holdings) and holdings["price_date"].notna().any()
         else pd.Timestamp(today))
xirr_value = xirr(portfolio_flows(transactions, totals["value"], as_of.date()))
try:
    nifty = load_history(BENCHMARK_TICKER, period, "1d").data["Close"]
    bench = benchmark_flows(transactions, nifty, as_of.date())
except MarketDataError:
    bench = None
bench_xirr = xirr(bench[0]) if bench else None
risk = time_weighted(history)
try:
    snapshot = load_snapshot()
    sectors = snapshot.table["sector"].to_dict()
except MarketDataError:
    sectors = {}

unpriced = [s for s in holdings.index if pd.isna(holdings.at[s, "price"])]
if unpriced:
    st.warning("No price from Yahoo for " + ", ".join(unpriced) + ": current value and "
               "returns that need it are shown as —.", icon=":material/cloud_off:")
stale = [s for s in holdings.index if pd.notna(holdings.at[s, "price_date"])
         and holdings.at[s, "price_date"] < as_of]
if stale:
    st.caption("Older last price (suspended or not traded): " + ", ".join(
        f"{s} ({holdings.at[s, 'price_date']:%d %b})" for s in stale))

overview_tab, holdings_tab, tx_tab, realised_tab = st.tabs([
    ":material/insights: Overview", ":material/inventory_2: Holdings",
    ":material/receipt_long: Transactions", ":material/paid: Realised P&L"])

# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
with overview_tab:
    st.caption(f"Valued at the last close, {as_of:%d %b %Y}. Profit before the charges a "
               "sale would cost and before tax.")
    m = st.columns(5)
    m[0].metric("Current value", rupees(totals["value"]), border=True,
                help="Shares held x last close.")
    m[1].metric("Invested", rupees(totals["invested"]), border=True,
                help="What the shares you still hold cost, buy charges included (FIFO).")
    m[2].metric("Unrealised P&L", signed_rupees(totals["unrealised"]),
                percent(totals["unrealised"] / totals["invested"]) if totals["invested"]
                else None, border=True, help="Current value minus invested in holdings.")
    m[3].metric("Realised P&L", signed_rupees(totals["realised"]), border=True,
                help="Profit on shares already sold, FIFO, charges included.")
    m[4].metric("Dividends", rupees(totals["dividends"]), border=True,
                help="Dividends received, after any TDS you entered.")
    r = st.columns(4)
    r[0].metric("XIRR (yearly)", percent(xirr_value), border=True,
                help="Money-weighted: the yearly rate your rupees earned, given when you "
                     "put money in and took it out. Needs at least one buy and a current "
                     "value or a sale.")
    r[1].metric("Same money in NIFTY 50", percent(bench_xirr), border=True,
                help="XIRR if each buy had bought NIFTY 50 instead, and each sale and "
                     "dividend had sold it, on the same dates.")
    r[2].metric("Time-weighted return", percent(risk["twr"]), border=True,
                help="How the holdings performed, ignoring when money came in or out. "
                     "Total since the first transaction, not a yearly rate.")
    conc = concentration(holdings["weight"])
    r[3].metric("Effective holdings",
                f"{conc['effective_number']:.1f}" if pd.notna(conc["effective_number"])
                else "—", border=True,
                help="1 / sum of squared weights. 5 equal holdings give 5; one large "
                     "holding with small others gives close to 1. Largest holding: "
                     + (f"{conc['largest']:.0%}." if pd.notna(conc["largest"]) else "—"))
    if xirr_value is not None and (as_of.date() - first.date()).days < 365:
        st.caption("Under a year of history: an XIRR annualises a short period, so a few "
                   "good weeks can look like a huge yearly rate. Read it with care.")

    if not history.empty:
        show_chart(portfolio_value_chart(history, theme))
        st.caption(f"Volatility {percent(risk['volatility']).lstrip('+')} a year, worst "
                   f"fall {percent(risk['max_drawdown'])} (time-weighted). Past "
                   "performance does not tell you future returns.")
    if len(holdings) and holdings["weight"].notna().any():
        a, b = st.columns(2, gap="large")
        with a:
            show_chart(allocation_chart(holdings["weight"], theme, "Allocation by stock"))
        with b:
            show_chart(allocation_chart(sector_allocation(holdings, sectors), theme,
                                        "Allocation by sector"))

# --------------------------------------------------------------------------- #
# Holdings
# --------------------------------------------------------------------------- #
with holdings_tab:
    if holdings.empty:
        st.info("You hold nothing right now: every position has been sold.")
    else:
        view = holdings.assign(unrealised_pct=holdings["unrealised_pct"] * 100,
                               weight=holdings["weight"] * 100)
        st.dataframe(view, width="stretch", column_config={
            "quantity": st.column_config.NumberColumn("Shares", format="%g"),
            "avg_cost": st.column_config.NumberColumn("Avg cost (₹)", format="%.2f",
                                                      help="Per share, buy charges included."),
            "invested": st.column_config.NumberColumn("Invested (₹)", format="localized"),
            "price": st.column_config.NumberColumn("Last close (₹)", format="%.2f"),
            "price_date": st.column_config.DateColumn("Close date", format="DD MMM YYYY"),
            "value": st.column_config.NumberColumn("Value (₹)", format="localized"),
            "unrealised": st.column_config.NumberColumn("Unrealised (₹)", format="localized"),
            "unrealised_pct": st.column_config.NumberColumn("Unrealised", format="%+.1f%%"),
            "weight": st.column_config.NumberColumn("Weight", format="%.1f%%"),
            "first_bought": st.column_config.DateColumn("First bought", format="DD MMM YYYY"),
        })
        st.download_button("Download holdings CSV", holdings.to_csv().encode("utf-8"),
                           file_name="holdings.csv", mime="text/csv",
                           icon=":material/download:", key="holdings_csv")
        if state.dividends:
            st.caption("Dividends received: " + ", ".join(
                f"{s} {rupees(v)}" for s, v in sorted(state.dividends.items())))

# --------------------------------------------------------------------------- #
# Transactions
# --------------------------------------------------------------------------- #
with tx_tab:
    left, right = st.columns([3, 2], gap="large")
    with left:
        section("All transactions")
        table = store.table()
        st.dataframe(table.set_index("id"), width="stretch", height=360, column_config={
            "date": st.column_config.DateColumn("Date", format="DD MMM YYYY"),
            "quantity": st.column_config.NumberColumn("Qty", format="%g"),
            "price": st.column_config.NumberColumn("Price (₹)", format="%.2f"),
            "charges": st.column_config.NumberColumn("Charges (₹)", format="%.2f")})
        d1, d2 = st.columns([2, 1], vertical_alignment="bottom")
        chosen = d1.selectbox("Delete a transaction", table["id"].tolist(), index=None,
                              key="tx_delete_id", placeholder="pick its id",
                              format_func=lambda i: (lambda r: f"#{i} · {r['date']} · "
                                                     f"{r['kind']} {r['quantity']:g} "
                                                     f"{r['symbol']}")(
                                  table.set_index("id").loc[i]))
        if d2.button("Delete", icon=":material/delete:", disabled=chosen is None,
                     key="tx_delete"):
            try:
                store.delete(int(chosen))
            except ValueError as exc:
                st.error(f"Not deleted: {exc}")
            else:
                st.rerun()
        st.download_button("Export all transactions (CSV)", store.export_csv().encode("utf-8"),
                           file_name="transactions.csv", mime="text/csv",
                           icon=":material/download:", key="tx_export")
    with right:
        section("Add a transaction")
        add_form()
        with st.expander("Import from CSV", icon=":material/upload_file:"):
            import_box()

# --------------------------------------------------------------------------- #
# Realised P&L
# --------------------------------------------------------------------------- #
with realised_tab:
    closed = closed_trades_table(state)
    if closed.empty:
        st.info("No shares sold yet.")
    else:
        st.caption("Each sale is matched to the oldest shares first (FIFO). A sale that "
                   "uses several buy lots shows one row per lot. Long term means held "
                   "more than 12 months (Income-tax Act, section 2(42A)). Tax is not "
                   "calculated: rates change with each budget.")
        terms = closed.groupby("term")["pnl"].sum()
        t1, t2, t3 = st.columns(3)
        t1.metric("Short-term realised", signed_rupees(terms.get("Short term", 0.0)),
                  border=True)
        t2.metric("Long-term realised", signed_rupees(terms.get("Long term", 0.0)),
                  border=True)
        lots = f"{len(closed)} lot{'' if len(closed) == 1 else 's'}"
        t3.metric("Sales matched", lots, border=True)
        st.dataframe(closed.assign(**{"return": closed["return"] * 100}), width="stretch",
                     hide_index=True, column_config={
                         "bought": st.column_config.DateColumn("Bought", format="DD MMM YYYY"),
                         "sold": st.column_config.DateColumn("Sold", format="DD MMM YYYY"),
                         "quantity": st.column_config.NumberColumn("Qty", format="%g"),
                         "cost": st.column_config.NumberColumn("Cost (₹)", format="localized"),
                         "proceeds": st.column_config.NumberColumn("Proceeds (₹)",
                                                                   format="localized"),
                         "pnl": st.column_config.NumberColumn("P&L (₹)", format="localized"),
                         "return": st.column_config.NumberColumn("Return", format="%+.1f%%"),
                         "days_held": st.column_config.NumberColumn("Days held"),
                         "term": st.column_config.TextColumn("Term")})
        st.download_button("Download realised P&L CSV",
                           closed.to_csv(index=False).encode("utf-8"),
                           file_name="realised_pnl.csv", mime="text/csv",
                           icon=":material/download:", key="realised_csv")

st.caption(DISCLAIMER + " Enter quantities and prices as on your contract notes. After a "
           "split or bonus issue, add a SPLIT or BONUS transaction: Yahoo's prices are "
           "adjusted for them, and the portfolio adjusts your share count to match.")
