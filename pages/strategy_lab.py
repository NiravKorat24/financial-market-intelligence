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
from analysis.returns import periods_per_year
from analysis.strategies import BUY_AND_HOLD, STRATEGIES, Strategy, build_signals
from analysis.validation import (
    MONTHS,
    OPTIMISE_METRICS,
    RunSettings,
    monthly_returns,
    parameter_changes,
    sensitivity_grid,
    split_sample,
    walk_forward,
)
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
    VALIDATION_DEFAULT_SPLIT,
    VALIDATION_GRID_POINTS,
    WALK_FORWARD_TEST_YEARS,
    WALK_FORWARD_TRAIN_YEARS,
)
from visualization.charts import (
    drawdown_comparison_chart,
    equity_chart,
    monthly_returns_heatmap,
    sensitivity_heatmap,
    trades_chart,
)

NO_COSTS = "No costs (to see what costs do)"
SPLIT_METRICS = ["total_return", "cagr", "volatility", "sharpe", "sortino", "max_drawdown",
                 "calmar", "trades", "exposure"]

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

# --------------------------------------------------------------------------- #
# Validation (Stage 6)
# --------------------------------------------------------------------------- #
section("Is this result real?",
        "Checks that separate a rule with an edge from one that only fitted the past. "
        "None of them can prove a rule will work in future.")
run_settings = RunSettings(capital, costs, slippage_used, interval)
# Everything that changes a validation result. A stored result is only shown
# while all of these are unchanged.
signature = (ticker, period, interval, strategy.key, tuple(sorted(params.items())),
             capital, broker, slippage_used)
tab_month, tab_split, tab_grid, tab_walk, tab_limits = st.tabs(
    ["Monthly returns", "In-sample vs out-of-sample", "Parameter sensitivity",
     "Walk-forward", "Limitations"])


def stored(key: str, sig: tuple):
    """A result saved by an earlier button click, if its inputs still match."""
    saved = st.session_state.get(key)
    return saved[1] if saved and saved[0] == sig else None


def param_label(name: str) -> str:
    return next(p.label for p in strategy.params if p.name == name)


def is_percent(metric: str) -> bool:
    return metric == "total_return"


def fmt_metric(metric: str, value: float) -> str:
    if value != value:                      # NaN
        return "n/a"
    return f"{value:+.1%}" if is_percent(metric) else f"{value:.2f}"


with tab_month:
    months = monthly_returns(result.equity["Equity"])
    show_chart(monthly_returns_heatmap(months, theme, title=f"{strategy.name}: monthly returns"))
    flat = months[MONTHS].stack()
    if len(flat):
        st.caption(f"{(flat > 0).sum()} of {len(flat)} months rose. Best month "
                   f"{flat.max():+.1%}, worst {flat.min():+.1%}. Months in cash show about "
                   "0%. If most of the profit comes from one or two months, the result "
                   "rests on a few lucky trades.")
    with st.expander("Buy & hold, month by month"):
        show_chart(monthly_returns_heatmap(monthly_returns(hold.equity["Equity"]), theme,
                                           title="Buy & hold: monthly returns"))

with tab_split:
    st.markdown("The same settings on the **earlier** part of the period (in-sample) and on "
                "the **later** part (out-of-sample). If you tuned the sliders while looking "
                "at the results above, the later part is the fairer test, *provided you "
                "tuned on the earlier part only*.")
    share = st.slider("In-sample share of the period", 50, 85,
                      int(VALIDATION_DEFAULT_SPLIT * 100), 5, format="%d%%",
                      key="lab_split")
    try:
        split = split_sample(strategy, params, long.data, run_settings, start, share / 100)
    except ValueError as exc:
        st.warning(str(exc))
    else:
        st.caption(f"In-sample {split.in_first:%d %b %Y} to {split.in_last:%d %b %Y}; "
                   f"out-of-sample {split.out_first:%d %b %Y} to {split.out_last:%d %b %Y}. "
                   "Each part starts with fresh capital.")
        st.dataframe(comparison_table(split.columns(), SPLIT_METRICS), width="stretch")
        c = st.columns(2)
        c[0].metric("Edge over buy & hold, in-sample", f"{split.edge_in * 100:+.1f} pts",
                    border=True)
        c[1].metric("Edge over buy & hold, out-of-sample", f"{split.edge_out * 100:+.1f} pts",
                    border=True)
        if split.edge_in > 0 and split.edge_out <= 0:
            badge("Edge disappeared out of sample", "down")
            st.markdown("The rule beat buy & hold on the earlier data but not on the later "
                        "data. That is the classic sign of a rule fitted to the past.")
        elif split.edge_out > 0:
            badge("Edge held out of sample", "up")
            st.markdown("The rule also beat buy & hold on the later data. Encouraging, but "
                        "one split of one stock is a small sample: try other stocks and the "
                        "walk-forward check.")
        else:
            badge("No edge in either part", "neutral")
            st.markdown("The rule trailed buy & hold on both parts of the period.")

with tab_grid:
    st.markdown("Every combination of two settings on the whole period. A rule you can "
                "trust shows a **broad patch** of similar results; if only your exact "
                "setting works and its neighbours lose, the result is luck. Your setting "
                "has an outline.")
    names = [p.name for p in strategy.params]
    g = st.columns(3)
    gx = g[0].selectbox("Across", names, 0, format_func=param_label, key="lab_grid_x")
    gy = g[1].selectbox("Down", names, 1, format_func=param_label, key="lab_grid_y")
    gm = g[2].selectbox("Score", list(OPTIMISE_METRICS), format_func=OPTIMISE_METRICS.get,
                        key="lab_grid_metric")
    grid_sig = (*signature, gx, gy, gm)
    if gx == gy:
        st.warning("Pick two different settings.")
    else:
        if st.button("Run sensitivity grid", key="lab_grid_run", icon=":material/grid_on:",
                     help=f"Up to {(VALIDATION_GRID_POINTS + 1) ** 2} backtests; takes a "
                          "few seconds."):
            with st.spinner("Running backtests..."):
                st.session_state["lab_grid"] = (grid_sig, sensitivity_grid(
                    strategy, params, long.data, gx, gy, run_settings, start, gm))
        grid = stored("lab_grid", grid_sig)
        if grid is None:
            st.caption("Press the button to run the grid with the current settings.")
        else:
            label_m = OPTIMISE_METRICS[gm]
            show_chart(sensitivity_heatmap(grid.table, label_m, is_percent(gm), grid.current,
                                           theme, title=f"{label_m} by setting"))
            c = st.columns(3)
            c[0].metric("Settings that made money" if is_percent(gm) else
                        f"Settings with {label_m} above 0",
                        f"{grid.share_positive:.0%}", border=True)
            c[1].metric("Settings that beat buy & hold", f"{grid.share_beating_hold:.0%}",
                        f"buy & hold {fmt_metric(gm, grid.hold_value)}", delta_color="off",
                        delta_arrow="off", border=True)
            top = grid.best()
            if top:
                c[2].metric("Best cell", fmt_metric(gm, top[2]),
                            f"at {top[0]:g} across, {top[1]:g} down",
                            delta_color="off", delta_arrow="off", border=True)
            st.caption("Blank cells are combinations the rule does not allow. Picking the "
                       "best cell here and calling it 'the' setting is exactly the "
                       "overfitting the walk-forward tab guards against.")

with tab_walk:
    st.markdown("Pick the best settings on a **training** window, trade them on the "
                "**next** window, then roll forward and repeat. Only the test windows "
                "count, so the rule is always judged on data it was not tuned on. This is "
                "how you would really use a rule.")
    ppy = periods_per_year(interval)
    w = st.columns(4)
    train_years = w[0].slider("Training window (years)", 0.5, 3.0, WALK_FORWARD_TRAIN_YEARS,
                              0.5, key="lab_wf_train")
    test_months = w[1].slider("Test window (months)", 1, 12,
                              int(WALK_FORWARD_TEST_YEARS * 12), 1, key="lab_wf_test")
    names = [p.name for p in strategy.params]
    wx, wy = names[0], names[1]
    w[2].markdown(f"**Tuned:** {param_label(wx)} and {param_label(wy)}")
    wm = w[3].selectbox("Choose by", list(OPTIMISE_METRICS), format_func=OPTIMISE_METRICS.get,
                        key="lab_wf_metric")
    train_bars = round(train_years * ppy)
    test_bars = max(2, round(test_months / 12 * ppy))
    wf_sig = (*signature, train_bars, test_bars, wm)
    if st.button("Run walk-forward", key="lab_wf_run", icon=":material/fast_forward:"):
        with st.spinner("Searching each training window..."):
            try:
                st.session_state["lab_wf"] = (wf_sig, walk_forward(
                    strategy, params, long.data, wx, wy, run_settings, train_bars,
                    test_bars, start, wm))
            except ValueError as exc:
                st.session_state["lab_wf"] = (wf_sig, str(exc))
    wf = stored("lab_wf", wf_sig)
    if wf is None:
        st.caption("Press the button to run the walk-forward test with these windows.")
    elif isinstance(wf, str):
        st.warning(wf)
    else:
        wfm, wfh = backtest_metrics(wf.result), backtest_metrics(wf.hold)
        c = st.columns(3)
        c[0].metric("Walk-forward return", f"{wfm['total_return']:+.2%}",
                    f"{(wfm['total_return'] - wfh['total_return']) * 100:+.1f} pts vs hold",
                    border=True)
        c[1].metric("Buy & hold, same span", f"{wfh['total_return']:+.2%}", border=True)
        changes = parameter_changes(wf.windows, [param_label(wx), param_label(wy)])
        c[2].metric("Settings changed", f"{changes} of {max(len(wf.windows) - 1, 0)} times",
                    "often = unstable rule" if changes > len(wf.windows) / 2 else "fairly stable",
                    delta_color="off", delta_arrow="off", border=True)
        show_chart(equity_chart({"Walk-forward": wf.result.equity["Equity"],
                                 "Buy & hold": wf.hold.equity["Equity"]}, capital, theme,
                                interval))
        table = wf.windows.copy()
        for col in ("Train from", "Train to", "Test from", "Test to"):
            table[col] = table[col].dt.strftime("%d %b %Y")
        score_col = f"Train {OPTIMISE_METRICS[wm].lower()}"
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            score_col: st.column_config.NumberColumn(
                format="percent" if is_percent(wm) else "%.2f"),
            "Test return": st.column_config.NumberColumn(format="percent"),
            "Hold test return": st.column_config.NumberColumn(format="percent"),
        })
        st.caption("Each test window starts with what the last one ended with, after "
                   "selling any open position, so the extra trading costs make this a "
                   "slightly pessimistic test. Other settings stay at your slider values.")
        for note in wf.notes:
            st.caption(note)

with tab_limits:
    st.markdown(
        "What these checks **cannot** tell you:\n"
        "- **The future.** Every number here is history. Markets change, and a rule that "
        "worked for five years can stop working.\n"
        "- **Many tries are a trap.** Each extra setting, stock or strategy you test "
        "raises the chance that one looks good by luck. A good result after 50 tries "
        "means much less than the same result on the first try.\n"
        "- **Survivorship bias.** The stock list only has companies listed today. Firms "
        "that failed or were delisted are missing, which makes past results look better.\n"
        "- **One stock is one sample.** Test the same settings on several stocks and "
        "sectors before believing in them.\n"
        "- **Missing costs.** Taxes on gains are not included, nor dividends, circuit "
        "limits, gaps that skip past your price, or the price impact of large orders.\n"
        "- **Short history.** Two to five years may cover only one kind of market. "
        "Calmar and Sortino on a year or less are dominated by a few days.\n"
        "- **No orders are placed.** This lab is for learning how rules behave, not a "
        "trading system or investment advice.")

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
        "you have found what fitted the past, not what will work next. The checks under "
        "'Is this result real?' help you spot it. Read docs/STRATEGY_LAB_GUIDE.md and "
        "docs/STAGE_6_GUIDE.md for more.")
