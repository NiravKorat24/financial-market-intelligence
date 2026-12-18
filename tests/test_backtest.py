"""
Tests for the strategy lab: strategies, the backtest engine, costs, metrics,
charts and the Streamlit page.

Most tests use tiny price tables you can check with a calculator: the expected
numbers are worked out in the comments. All of them run offline.

    pytest tests/test_backtest.py -v
"""

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from analysis.backtest import (
    CostModel,
    backtest_metrics,
    comparison_table,
    run_backtest,
    trades_for_display,
)
from analysis.strategies import (
    BUY_AND_HOLD,
    STRATEGIES,
    _hold_between,
    breakout_signal,
    build_signals,
    rsi_reversion_signal,
    sma_crossover_signal,
)
from visualization.charts import drawdown_comparison_chart, equity_chart, trades_chart

FREE = CostModel.free()


def table(opens, closes=None, start="2025-01-01"):
    """OHLC table on business days. High/Low wrap Open and Close."""
    closes = opens if closes is None else closes
    idx = pd.bdate_range(start, periods=len(opens))
    df = pd.DataFrame({"Open": opens, "Close": closes}, index=idx, dtype=float)
    df["High"] = df[["Open", "Close"]].max(axis=1)
    df["Low"] = df[["Open", "Close"]].min(axis=1)
    return df


def random_walk(n=400, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.015, n)))
    opens = np.r_[close[0], close[:-1]] * (1 + rng.normal(0, 0.002, n))
    df = table(opens, close)
    df["High"] = df[["Open", "Close"]].max(axis=1) * 1.005
    df["Low"] = df[["Open", "Close"]].min(axis=1) * 0.995
    return df


# --------------------------------------------------------------------------- #
# Costs
# --------------------------------------------------------------------------- #
def test_buy_cost_matches_worked_example():
    # Today's rates (NSE fee 0.00307% since 1 Mar 2026):
    # STT 100 + stamp 15 + NSE 3.07 + SEBI 0.10 + GST 18% of 3.17 (0.5706) = 118.7406
    assert CostModel().cost("buy", 100_000) == pytest.approx(118.7406)


def test_buy_cost_at_the_previous_nse_fee():
    # Oct 2024 to Feb 2026 the NSE fee was 0.00297%:
    # STT 100 + stamp 15 + NSE 2.97 + SEBI 0.10 + GST 18% of 3.07 (0.5526) = 118.6226
    assert CostModel(exchange_rate=0.0000297).cost("buy", 100_000) == pytest.approx(118.6226)


def test_sell_cost_has_dp_charge_and_no_stamp_duty():
    # STT 100 + NSE 3.07 + SEBI 0.10 + GST 0.5706 + DP 15.34 = 119.0806
    parts = CostModel().breakdown("sell", 100_000)
    assert parts["Stamp duty"] == 0
    assert parts["DP charge"] == 15.34
    assert parts["Total"] == pytest.approx(119.0806)


def test_brokerage_cap_and_gst_on_brokerage():
    # 0.03% of 1,00,000 = 30, capped at 20. GST = 18% of (20 + 3.07 + 0.10) = 4.1706
    parts = CostModel(brokerage_rate=0.0003, brokerage_cap=20).breakdown("buy", 100_000)
    assert parts["Brokerage"] == 20
    assert parts["GST"] == pytest.approx(4.1706)


def test_free_costs_and_bad_inputs():
    assert FREE.cost("buy", 50_000) == 0
    assert CostModel().cost("sell", 0) == 0
    with pytest.raises(ValueError):
        CostModel().cost("hold", 100)
    with pytest.raises(ValueError):
        CostModel().cost("buy", -1)


# --------------------------------------------------------------------------- #
# Strategies
# --------------------------------------------------------------------------- #
def test_hold_between_example_from_docstring():
    idx = pd.RangeIndex(6)
    enter = pd.Series([False, True, False, False, False, False], index=idx)
    leave = pd.Series([False, False, False, True, False, False], index=idx)
    assert list(_hold_between(enter, leave)) == [0, 1, 1, 0, 0, 0]


def test_hold_between_exit_wins_a_tie():
    idx = pd.RangeIndex(3)
    both = pd.Series([False, True, False], index=idx)
    assert list(_hold_between(both, both)) == [0, 0, 0]


def test_sma_crossover_by_hand():
    # closes 1 2 3 4 3 2 1
    # SMA2:   .  1.5 2.5 3.5 3.5 2.5 1.5
    # SMA3:   .  .   2   3   3.33 3  2
    # fast>slow: F F T T T F F
    df = table([1, 2, 3, 4, 3, 2, 1])
    out = sma_crossover_signal(df, fast=2, slow=3)
    assert list(out["Position"]) == [0, 0, 1, 1, 1, 0, 0]
    assert {"SMA 2", "SMA 3"} <= set(out.columns)


def test_breakout_channel_uses_only_earlier_bars():
    # entry=2: buy when close > max(high of the 2 bars before). Exit=2 below prior lows.
    df = table([10, 10, 11, 12, 12, 8])
    out = breakout_signal(df, entry=2, exit=2)
    # bar2: 11 > max(10,10) -> enter; bar5: 8 < min(12,12) -> leave
    assert list(out["Position"]) == [0, 0, 1, 1, 1, 0]


def test_rsi_reversion_enters_low_and_exits_high():
    falls = list(np.linspace(100, 70, 15))
    rises = list(np.linspace(71, 120, 20))
    out = rsi_reversion_signal(table(falls + rises), period=5, buy_below=30, sell_above=70)
    pos = out["Position"]
    assert pos.iloc[:5].eq(0).all()            # RSI warming up
    assert pos.iloc[14] == 1                   # bought during the fall
    assert pos.iloc[-1] == 0                   # sold after the rise


@pytest.mark.parametrize("key", list(STRATEGIES))
def test_every_strategy_gives_zero_one_positions(key):
    df = random_walk()
    out = build_signals(STRATEGIES[key], df)
    assert out.index.equals(df.index)
    assert set(out["Position"].unique()) <= {0, 1}
    assert out["Position"].sum() > 0           # it trades at some point


def test_build_signals_rejects_bad_parameters():
    with pytest.raises(ValueError, match="shorter"):
        build_signals(STRATEGIES["sma_cross"], random_walk(), {"fast": 50, "slow": 20})
    with pytest.raises(ValueError, match="below"):
        build_signals(STRATEGIES["rsi_reversion"], random_walk(),
                      {"buy_below": 60, "sell_above": 55})
    with pytest.raises(ValueError, match="Unknown"):
        build_signals(STRATEGIES["sma_cross"], random_walk(), {"speed": 3})


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
def test_round_trip_by_hand():
    # Decide at close, fill at next open.
    # bar0: decide 1           -> nothing to do yet,      equity 1000
    # bar1: buy 100 @ open 10  -> cash 0, close 11,       equity 1100
    # bar2: hold, close 12                                equity 1200
    # bar3: decided 0 at bar2 close -> sell 100 @ open 11 equity 1100
    df = table([10, 10, 12, 11], [10, 11, 12, 11])
    pos = pd.Series([1, 1, 0, 0], index=df.index)
    result = run_backtest(df, pos, capital=1000, costs=FREE, slippage_bps=0)
    assert list(result.equity["Equity"]) == [1000, 1100, 1200, 1100]
    assert list(result.equity["Position"]) == [0, 1, 1, 0]
    trade = result.trades.iloc[0]
    assert (trade["Shares"], trade["Entry price"], trade["Exit price"]) == (100, 10, 11)
    assert trade["P&L"] == pytest.approx(100)
    assert trade["Return"] == pytest.approx(0.10)
    assert trade["Bars held"] == 2
    assert trade["Status"] == "Closed"


def test_signal_on_last_bar_is_never_traded():
    df = table([10, 10, 10])
    pos = pd.Series([0, 0, 1], index=df.index)
    result = run_backtest(df, pos, capital=1000, costs=FREE, slippage_bps=0)
    assert result.trades.empty
    assert result.final_value == 1000


def test_future_prices_do_not_change_the_past():
    # A look-ahead bug would let tomorrow's price change today's equity.
    df = random_walk(100)
    pos = build_signals(STRATEGIES["sma_cross"], df, {"fast": 5, "slow": 20})["Position"]
    base = run_backtest(df, pos)
    changed = df.copy()
    changed.iloc[-10:] *= 3
    pos2 = build_signals(STRATEGIES["sma_cross"], changed, {"fast": 5, "slow": 20})["Position"]
    other = run_backtest(changed, pos2)
    pd.testing.assert_series_equal(base.equity["Equity"].iloc[:-10],
                                   other.equity["Equity"].iloc[:-10])


def test_costs_reduce_shares_to_what_cash_can_pay():
    # 10,000 / 100 = 100 shares, but 100 shares cost 10,000 + 11.86 > 10,000 -> 99.
    df = table([100, 100, 100])
    pos = pd.Series([1, 1, 1], index=df.index)
    result = run_backtest(df, pos, capital=10_000, costs=CostModel(), slippage_bps=0)
    assert result.trades.iloc[0]["Shares"] == 99
    assert result.equity["Cash"].iloc[-1] == pytest.approx(10_000 - 9_900 - CostModel().cost(
        "buy", 9_900))


def test_slippage_moves_fills_against_you():
    # 100 bp = 1%: buy at 101, sell at 99.
    df = table([100, 100, 100, 100])
    pos = pd.Series([1, 0, 0, 0], index=df.index)
    trade = run_backtest(df, pos, capital=10_100, costs=FREE, slippage_bps=100).trades.iloc[0]
    assert trade["Entry price"] == pytest.approx(101)
    assert trade["Exit price"] == pytest.approx(99)
    assert trade["P&L"] == pytest.approx(100 * (99 - 101))


def test_open_trade_is_marked_at_last_close():
    df = table([10, 10, 15], [10, 10, 20])
    pos = pd.Series([1, 1, 1], index=df.index)
    result = run_backtest(df, pos, capital=100, costs=FREE, slippage_bps=0)
    trade = result.trades.iloc[0]
    assert trade["Status"] == "Open"
    assert trade["Exit price"] == 20
    assert result.final_value == 200
    assert any("still open" in n for n in result.notes)


def test_start_trims_warmup_bars():
    df = table([10] * 5 + [20] * 5)
    pos = pd.Series(1, index=df.index)
    result = run_backtest(df, pos, capital=1000, costs=FREE, slippage_bps=0,
                          start=df.index[5])
    assert len(result.equity) == 5
    assert result.trades.iloc[0]["Entry price"] == 20


def test_not_enough_cash_for_one_share_is_reported():
    df = table([500, 500, 500])
    result = run_backtest(df, pd.Series(1, index=df.index), capital=100, costs=FREE)
    assert result.trades.empty
    assert any("skipped" in n for n in result.notes)


def test_engine_rejects_bad_input():
    df = table([10, 11, 12])
    pos = pd.Series(1, index=df.index)
    with pytest.raises(ValueError):
        run_backtest(df, pos, capital=0)
    with pytest.raises(ValueError):
        run_backtest(df, pos.iloc[:2])
    with pytest.raises(ValueError):
        run_backtest(df.drop(columns="Open"), pos)
    with pytest.raises(ValueError):
        run_backtest(df, pos, interval="1h")
    with pytest.raises(ValueError):
        run_backtest(df.iloc[:1], pos.iloc[:1])


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def test_metrics_by_hand():
    # Trade 1: buy 10 sell 12 (+20 on 10 shares). Trade 2: buy 12 sell 9 (-30).
    # opens:  10 10 12 12 12  9  9      decisions: 1 1 0 1 1 0 0
    df = table([10, 10, 12, 12, 12, 9, 9])
    pos = pd.Series([1, 1, 0, 1, 1, 0, 0], index=df.index)
    result = run_backtest(df, pos, capital=100, costs=FREE, slippage_bps=0)
    # trade 1: 10 shares @10 -> @12 = +20; cash 120 -> 10 shares @12 -> @9 = -30
    assert list(result.trades["P&L"].round(6)) == [20, -30]
    m = backtest_metrics(result)
    assert m["trades"] == 2
    assert m["win_rate"] == 0.5
    assert m["profit_factor"] == pytest.approx(20 / 30)
    assert m["avg_win"] == pytest.approx(0.20)
    assert m["avg_loss"] == pytest.approx(-0.25)
    assert m["total_return"] == pytest.approx(-0.10)
    assert m["exposure"] == pytest.approx(4 / 7)       # held on bars 1, 2, 4, 5


def test_buy_and_hold_return_without_costs():
    df = random_walk(300)
    signals = build_signals(BUY_AND_HOLD, df)
    result = run_backtest(df, signals["Position"], capital=1_000_000, costs=FREE,
                          slippage_bps=0)
    m = backtest_metrics(result)
    shares = result.trades.iloc[0]["Shares"]
    expected = (1_000_000 + shares * (df["Close"].iloc[-1] - df["Open"].iloc[1])) / 1_000_000 - 1
    assert m["total_return"] == pytest.approx(expected)
    assert m["exposure"] == pytest.approx(299 / 300)


def test_tables_for_display():
    df = random_walk(200)
    pos = build_signals(STRATEGIES["ema_cross"], df)["Position"]
    result = run_backtest(df, pos)
    m = backtest_metrics(result)
    table_ = comparison_table({"Strategy": m, "Buy & hold": m})
    assert list(table_.columns) == ["Strategy", "Buy & hold"]
    assert "Win rate" in table_.index
    log = trades_for_display(result.trades)
    assert "Return %" in log.columns
    assert len(log) == m["trades"]


def test_metrics_with_no_trades():
    df = table([10, 11, 12, 13])
    result = run_backtest(df, pd.Series(0, index=df.index))
    m = backtest_metrics(result)
    assert m["trades"] == 0 and m["total_return"] == 0
    assert comparison_table({"S": m}).loc["Win rate", "S"] == "n/a"


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #
def test_charts_build():
    df = random_walk(200)
    for key in ("sma_cross", "macd"):
        signals = build_signals(STRATEGIES[key], df)
        result = run_backtest(df, signals["Position"])
        fig = trades_chart(df, result.trades, signals.drop(columns="Position"), "TEST")
        names = {t.name for t in fig.data}
        assert {"Buy", "TEST"} <= names
        two_panels = "yaxis2" in fig.layout and fig.layout.yaxis2.domain is not None
        assert two_panels == (key == "macd")
    curves = {"Strategy": result.equity["Equity"], "Buy & hold": result.equity["Equity"]}
    assert len(equity_chart(curves, 100_000).data) == 2
    dds = {"Strategy": result.equity["Drawdown"]}
    assert len(drawdown_comparison_chart(dds).data) == 1


# --------------------------------------------------------------------------- #
# Streamlit page (offline: the data loader is replaced with fake prices)
# --------------------------------------------------------------------------- #
@pytest.fixture
def fake_data(monkeypatch):
    from data.market_data import PriceHistory
    import dashboard.data

    def fake_load_history(ticker, period, interval, include_incomplete=False):
        n = 500 if period in ("2y", "5y") else 250
        df = random_walk(n, seed=len(ticker))
        df.index = pd.bdate_range(end="2026-12-17", periods=n)
        df["Adj Close"] = df["Close"]
        df["Volume"] = 1_000_000
        return PriceHistory(ticker, period, interval, df, "fake", False, datetime(2026, 12, 18))

    monkeypatch.setattr(dashboard.data, "load_history", fake_load_history)


def run_lab(**state):
    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app), default_timeout=60)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    at.switch_page("pages/strategy_lab.py")
    at.run()
    return at


@pytest.mark.parametrize("strategy", [s.name for s in STRATEGIES.values()])
def test_strategy_lab_page_runs(fake_data, strategy):
    at = run_lab(lab_strategy=strategy)
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    assert at.title[0].value == "Strategy lab"
    assert any("Strategy return" in m.label for m in at.metric)


def test_strategy_lab_page_flags_bad_parameters(fake_data):
    at = run_lab(lab_sma_cross_fast=60, lab_sma_cross_slow=50)
    assert at.error and "shorter" in at.error[0].value


def test_strategy_lab_page_without_costs(fake_data):
    at = run_lab(lab_broker="No costs (to see what costs do)", interval_label="Weekly")
    assert not at.exception, [e.value for e in at.exception]
    costs = next(m for m in at.metric if m.label == "Costs paid")
    assert costs.value == "₹0"
