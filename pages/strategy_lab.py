"""
Strategy lab: test a trading rule on past prices with a simulated account.

Pick a stock and a strategy, tune its parameters, and see what would have
happened with real NSE trading costs, compared with simply buying and holding.
Nothing here places orders: it is a simulation on historical data only.
"""

import streamlit as st

from analysis.backtest import (
    BacktestResult,
    CostModel,
    CostSchedule,
    backtest_metrics,
    comparison_table,
    run_backtest,
    trades_for_display,
)
from analysis.strategies import BUY_AND_HOLD, STRATEGIES, Strategy, build_signals
from dashboard.data import load_history
from dashboard.ui import (
    badge,
    card,
    current_theme,
    data_notes,
    display_name,
    download_button,
    load_or_stop,
    page_header,
    section,
    settings,
    show_chart,
    ticker_picker,
)
from utils.config import (
    BACKTEST_DEFAULT_CAPITAL,
    BACKTEST_DEFAULT_SLIPPAGE_BPS,
    BACKTEST_MAX_VOLUME_SHARE,
    BROKERAGE_PRESETS,
    CHARGES_LAST_VERIFIED,
    CHARGES_SOURCE,
    CHARGES_SOURCE_URL,
    INDICATOR_WARMUP_PERIOD,
    NSE_DELIVERY_CHARGES,
)
from visualization.charts import drawdown_comparison_chart, equity_chart, trades_chart

NO_COSTS = "No costs (to see what costs do)"

period, interval, _ = settings()      # a forming bar is never traded on, so live bar is ignored
theme = current_theme()

page_header("Strategy lab",
            "Test a trading rule on past prices with a simulated ₹ account. "
            "No real orders are placed. Past results do not predict future ones.",
            eyebrow="Backtesting")


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
def parameter_inputs(strategy: Strategy) -> dict[str, float]:
    """One slider per parameter. Keys include the strategy so each keeps its own values."""
    values = {}
    cols = st.columns(len(strategy.params))
    for col, p in zip(cols, strategy.params, strict=True):
        is_int = float(p.step).is_integer() and float(p.default).is_integer()
        cast = int if is_int else float
        values[p.name] = col.slider(p.label, cast(p.min), cast(p.max), cast(p.default),
                                    cast(p.step), key=f"lab_{strategy.key}_{p.name}",
                                    help=p.help or None)
    return values


with card("setup"):
    top = st.columns([1, 2])
    with top[0]:
        ticker = ticker_picker(key="lab_ticker")
    with top[1]:
        names = {s.name: s for s in STRATEGIES.values()}
        strategy = names[st.selectbox("Strategy", list(names), key="lab_strategy")]
    st.info(strategy.idea, icon=":material/lightbulb:")
    params = parameter_inputs(strategy)

with st.expander("Account and costs", expanded=False, icon=":material/account_balance:"):
    acc = st.columns(3)
    capital = acc[0].number_input("Starting capital (₹)", min_value=1_000.0,
                                  max_value=1_00_00_000.0, value=BACKTEST_DEFAULT_CAPITAL,
                                  step=10_000.0, key="lab_capital", format="%.0f")
    broker = acc[1].selectbox("Brokerage", [*BROKERAGE_PRESETS, NO_COSTS], key="lab_broker",
                              help="STT, stamp duty, exchange and SEBI fees, GST and the DP "
                                   "charge are added for every broker. Each trade pays the "
                                   "NSE fee in force on its date. Rates and their sources "
                                   "are listed under 'Charges used' below the results.")
    slippage = acc[2].slider("Slippage (basis points)", 0.0, 50.0,
                             BACKTEST_DEFAULT_SLIPPAGE_BPS, 1.0, key="lab_slippage",
                             help="How much worse than the open price each order fills. "
                                  "1 bp = 0.01%.")

if broker == NO_COSTS:
    costs, slippage_used = CostModel.free(), 0.0
else:
    rate, cap = BROKERAGE_PRESETS[broker]
    # The NSE fee in force on each trade's date, not just today's rate.
    costs, slippage_used = CostSchedule(brokerage_rate=rate, brokerage_cap=cap), slippage

problem = strategy.check(params)
if problem:
    st.error(problem)
    st.stop()


# --------------------------------------------------------------------------- #
# Data and backtest
# --------------------------------------------------------------------------- #
label = display_name(ticker)
view = load_or_stop(lambda: load_history(ticker, period, interval, False), label)
warmup_period = INDICATOR_WARMUP_PERIOD[interval][period]
long = load_or_stop(lambda: load_history(ticker, warmup_period, interval, False),
                    f"{label} warm-up history")
if len(view.data) < 3:
    st.warning("Not enough bars to test a strategy. Choose a longer period.")
    st.stop()

# Indicators are computed on the longer history, so they are ready on day one
# of the test; the test itself only trades inside the chosen period.
signals = build_signals(strategy, long.data, params)
start = view.start


def backtest(positions, cost_model, slip) -> BacktestResult:
    return run_backtest(long.data, positions, capital, cost_model, slip, interval, start)


result = backtest(signals["Position"], costs, slippage_used)
hold_signals = build_signals(BUY_AND_HOLD, long.data)
hold = backtest(hold_signals["Position"], costs, slippage_used)
m, h = backtest_metrics(result), backtest_metrics(hold)


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #
section(f"{strategy.name} on {label}",
        "The simulated account against simply buying on day one and holding.")
cols = st.columns(5)
cols[0].metric("Strategy return", f"{m['total_return']:+.2%}",
               f"{(m['total_return'] - h['total_return']) * 100:+.1f} pts vs hold",
               border=True)
cols[1].metric("Buy & hold return", f"{h['total_return']:+.2%}", border=True)
cols[2].metric("Max drawdown", f"{m['max_drawdown']:.1%}",
               f"buy & hold {h['max_drawdown']:.1%}", delta_color="off", delta_arrow="off",
               border=True)
win = "n/a" if m["trades"] == 0 else f"{m['win_rate']:.0%} won"
cols[3].metric("Trades", f"{m['trades']}", win, delta_color="off", delta_arrow="off",
               border=True)
cols[4].metric("Costs paid", f"₹{m['total_costs']:,.0f}",
               f"{m['total_costs'] / capital:.2%} of capital", delta_color="off",
               delta_arrow="off", border=True)

if m["trades"] == 0:
    st.info("The rule never bought in this period, so the account stayed in cash. "
            "Try other parameters or a longer period.")
else:
    beat = m["total_return"] > h["total_return"]
    safer = m["max_drawdown"] > h["max_drawdown"]
    verdict = ("beat" if beat else "trailed") + " buy-and-hold"
    risk = "with a smaller worst fall" if safer else "with a deeper worst fall"
    badge(verdict[0].upper() + verdict[1:], "up" if beat else "down")
    st.markdown(f"Over this period the strategy **{verdict}** {risk}, and was invested "
                f"{m['exposure']:.0%} of the time. One stock and one period prove little: "
                "check other stocks and periods before trusting a rule.")
for note in result.notes:
    st.caption(note)
data_notes(view)

needed = strategy.warmup_bars(params)
warm_bars = int((long.data.index < start).sum())
if needed > warm_bars:
    st.caption(f"Only {warm_bars} bars of history before the test start, but the rule needs "
               f"about {needed}: it can't trade until it has warmed up.")

section("How the account grew", "Account value, each buy and sell on the price chart, "
        "and how far each approach fell from its peak.")
show_chart(equity_chart({"Strategy": result.equity["Equity"],
                         "Buy & hold": hold.equity["Equity"]}, capital, theme, interval))

visible = long.data.loc[long.data.index >= start]
indicators = signals.drop(columns="Position").loc[visible.index]
show_chart(trades_chart(visible, result.trades, indicators, label, theme, interval))
show_chart(drawdown_comparison_chart({"Strategy": result.equity["Drawdown"],
                                      "Buy & hold": hold.equity["Drawdown"]}, theme, interval))

section("Strategy vs buy & hold")
left, right = st.columns([3, 2])
with left:
    table = comparison_table({"Strategy": m, "Buy & hold": h})
    st.dataframe(table, width="stretch", height=35 * (len(table) + 1) + 3)
with right:
    if broker != NO_COSTS and m["trades"]:
        free = backtest_metrics(backtest(signals["Position"], CostModel.free(), 0.0))
        gap = (free["total_return"] - m["total_return"]) * 100
        st.metric("Return with no costs or slippage", f"{free['total_return']:+.2%}",
                  f"costs took {gap:.1f} pts", delta_color="off", delta_arrow="off",
                  border=True)
    with card("reading"):
        st.markdown(
            "**Reading the table**\n"
            "- *Win rate* alone means little: a rule can win 30% of trades and still "
            "profit if winners are much bigger than losers.\n"
            "- *Profit factor* = money won / money lost. Above 1 is profitable.\n"
            "- *Time in market* is how long your money was at risk. Less time invested "
            "can explain a smaller drawdown.")

section("Trade log", "Every simulated buy and sell, with the costs it paid.")
if len(result.trades):
    log = trades_for_display(result.trades)
    st.dataframe(log, width="stretch", hide_index=True)
    download_button(log, f"{label}_{strategy.key}_trades.csv", "Download trades")
else:
    st.caption("No trades.")

with st.expander("Charges used", icon=":material/receipt_long:"):
    st.markdown(
        f"Statutory charges (equity delivery), last checked {CHARGES_LAST_VERIFIED} "
        f"against [{CHARGES_SOURCE}]({CHARGES_SOURCE_URL}): STT "
        f"{NSE_DELIVERY_CHARGES['stt_rate']:.1%} on buy and sell, stamp duty "
        f"{NSE_DELIVERY_CHARGES['stamp_rate_buy']:.3%} on buys, SEBI fee Rs 10 per crore, "
        f"GST {NSE_DELIVERY_CHARGES['gst_rate']:.0%} on fees, DP charge "
        f"Rs {NSE_DELIVERY_CHARGES['dp_charge_per_sell']:.2f} per sell. The NSE "
        "transaction fee changed over time; each trade pays the one in force on its date:")
    st.dataframe(CostSchedule().table(), hide_index=True, width="stretch",
                 column_config={"NSE fee (%)": st.column_config.NumberColumn(format="%.5f")})

with st.expander("How this test works", icon=":material/school:"):
    st.markdown(
        "- The rule decides at each bar's **close**; the order fills at the **next "
        "bar's open**. Acting on a close you could only see afterwards would be "
        "look-ahead bias and would flatter the result.\n"
        "- Long only: the account either holds the stock with all its cash or sits in cash.\n"
        "- Whole shares only, and profits are reinvested.\n"
        "- Costs are NSE delivery charges: STT 0.1% each side, stamp duty 0.015% on "
        "buys, exchange and SEBI fees, 18% GST on fees, and a DP charge on each sell, "
        "plus the brokerage and slippage you chose.\n"
        "- Buy & hold buys at the same first open and pays the same costs, so the "
        "comparison is fair.\n"
        "- Not included: dividends, taxes on gains, circuit limits.\n"
        "- **Liquidity:** every order fills in full at the open. Orders bigger than "
        f"{BACKTEST_MAX_VOLUME_SHARE:.0%} of the bar's volume are counted in the notes.\n"
        "- **Survivorship:** the stock list only has companies listed today. Testing "
        "only today's survivors makes past results look better than they were.\n"
        "- A trade still open at the end is valued at the last close; *Final value after "
        "exit costs* also takes off what selling it would cost.\n"
        "- **Overfitting:** if you try many parameter values and keep the best one, "
        "you have found what fitted the past, not what will work next. Read "
        "docs/STRATEGY_LAB_GUIDE.md for more.")
