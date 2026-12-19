"""
Stage 5: portfolio. Every number is worked out by hand in the comments, then
the page runs on sample data with a temporary database.
"""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import utils.config as config
from portfolio.engine import (
    closed_trades_table,
    holdings_table,
    replay,
    share_factors,
    summary,
    value_history,
)
from portfolio.metrics import (
    benchmark_flows,
    concentration,
    portfolio_flows,
    sector_allocation,
    time_weighted,
    xirr,
    xnpv,
)
from portfolio.models import ClosedTrade, Transaction, validate
from portfolio.transactions import TransactionStore, check_holdings

APP = str(Path(__file__).resolve().parent.parent / "app.py")
TODAY = date(2026, 12, 18)


def T(d, symbol, kind, qty, price, charges=0.0, i=None):
    return Transaction(date.fromisoformat(d), symbol, kind, qty, price, charges, "", i)


def flat_closes(start="2026-01-01", end="2026-03-31", **levels):
    """One price per symbol; levels like A=(100, {'2026-01-05': 110}) change it from a date."""
    idx = pd.bdate_range(start, end)
    out = {}
    for symbol, (base, changes) in levels.items():
        s = pd.Series(float(base), index=idx)
        for when, value in changes.items():
            s[s.index >= when] = float(value)
        out[f"{symbol}.NS"] = s
    return out


# --------------------------------------------------------------------------- #
# Validation and storage
# --------------------------------------------------------------------------- #
def test_validate_cleans_and_rejects():
    t = validate({"date": "2026-03-02", "symbol": "tcs", "kind": "buy", "quantity": "10",
                  "price": "3200.5", "charges": ""}, TODAY)
    assert (t.symbol, t.kind, t.quantity, t.price, t.charges) == ("TCS.NS", "BUY", 10, 3200.5, 0)
    bad = [({"kind": "HOLD"}, "Type must be"),
           ({"symbol": "^NSEI"}, "index"),
           ({"date": "2027-01-01"}, "future"),
           ({"date": "yesterday"}, "not a date"),
           ({"quantity": 0}, "more than 0"),
           ({"quantity": 1.5}, "whole number"),
           ({"price": -1}, "Price"),
           ({"charges": -5}, "negative"),
           ({"kind": "SPLIT", "quantity": 1}, "ratio of 1")]
    base = {"date": "2026-03-02", "symbol": "TCS", "kind": "BUY", "quantity": 1, "price": 1}
    for change, message in bad:
        with pytest.raises(ValueError, match=message):
            validate({**base, **change}, TODAY)


def test_share_events_move_no_money():
    split = validate({"date": "2026-03-02", "symbol": "TCS", "kind": "SPLIT",
                      "quantity": 2, "price": None}, TODAY)
    assert split.price == 1.0 and split.cash_flow == 0 and split.value == 0


def test_store_round_trip_and_oversell(tmp_path):
    store = TransactionStore(tmp_path / "p.sqlite")
    assert store.all() == [] and store.table().empty
    store.add({"date": "2026-01-05", "symbol": "A", "kind": "BUY", "quantity": 10,
               "price": 100, "charges": 12}, TODAY)
    with pytest.raises(ValueError, match="hold only 10"):
        store.add({"date": "2026-02-05", "symbol": "A", "kind": "SELL", "quantity": 11,
                   "price": 120}, TODAY)
    # Selling before the shares were bought is also overselling.
    with pytest.raises(ValueError, match="hold only 0"):
        store.add({"date": "2026-01-02", "symbol": "A", "kind": "SELL", "quantity": 1,
                   "price": 120}, TODAY)
    sell = store.add({"date": "2026-02-05", "symbol": "A", "kind": "SELL", "quantity": 4,
                      "price": 120}, TODAY)
    assert [t.kind for t in store.all()] == ["BUY", "SELL"]
    buy_id = store.all()[0].id
    with pytest.raises(ValueError):
        store.delete(buy_id)                      # would leave the sale without shares
    store.delete(sell.id)
    store.delete(buy_id)
    assert store.all() == []


def test_csv_import_is_all_or_nothing(tmp_path):
    store = TransactionStore(tmp_path / "p.sqlite")
    good = pd.DataFrame({"Date": ["2026-01-05", "2026-02-05"], "Symbol": ["A", "A"],
                         "Kind": ["BUY", "SELL"], "Quantity": [10, 5], "Price": [100, 110]})
    with pytest.raises(ValueError, match="hold only 10"):
        store.import_csv(good.assign(Quantity=[10, 50]), TODAY)
    with pytest.raises(ValueError, match="Row 2: Quantity must be more than 0"):
        store.import_csv(good.assign(Quantity=[10, 0]), TODAY)
    assert store.all() == []
    with pytest.raises(ValueError, match="needs columns"):
        store.import_csv(good.drop(columns="Price"), TODAY)
    assert len(store.import_csv(good, TODAY)) == 2
    assert store.export_csv().splitlines()[0] == "date,symbol,kind,quantity,price,charges,note"


def test_check_holdings_with_split_and_bonus():
    check_holdings([T("2026-01-05", "A.NS", "BUY", 10, 100),
                    T("2026-02-02", "A.NS", "SPLIT", 2, 1),
                    T("2026-03-02", "A.NS", "SELL", 20, 60)])
    with pytest.raises(ValueError, match="hold none"):
        check_holdings([T("2026-02-02", "A.NS", "BONUS", 5, 1)])


# --------------------------------------------------------------------------- #
# FIFO engine
# --------------------------------------------------------------------------- #
def standard():
    return [T("2026-01-05", "A.NS", "BUY", 10, 100, 10, 1),   # cost 1,010 -> 101 a share
            T("2026-02-05", "A.NS", "BUY", 10, 120, 0, 2),    # cost 1,200 -> 120 a share
            T("2026-03-05", "A.NS", "SELL", 15, 130, 15, 3),  # proceeds (1,950 - 15) / 15 = 129
            T("2026-03-10", "A.NS", "DIVIDEND", 5, 4, 2, 4)]  # 20 - 2 TDS = 18


def test_fifo_by_hand():
    state = replay(standard())
    first, second = state.closed
    # 10 oldest shares: cost 1,010, proceeds 10 x 129 = 1,290 -> +280
    assert (first.quantity, first.cost, first.proceeds) == (10, 1010, 1290)
    # then 5 of the second lot: cost 600, proceeds 645 -> +45
    assert (second.quantity, second.cost, second.proceeds) == (5, 600, 645)
    assert [lot.quantity for lot in state.lots["A.NS"]] == [5]
    assert state.dividends == {"A.NS": 18}


def test_holdings_and_summary_by_hand():
    state = replay(standard())
    h = holdings_table(state, {"A.NS": (140.0, pd.Timestamp("2026-03-31"))})
    row = h.loc["A.NS"]
    assert (row["quantity"], row["avg_cost"], row["invested"], row["value"]) == (5, 120, 600, 700)
    assert row["unrealised_pct"] == pytest.approx(100 / 600)
    assert row["weight"] == 1.0
    s = summary(state, h)
    assert s == {"invested": 600, "value": 700, "unrealised": 100, "realised": 325,
                 "dividends": 18, "total_pnl": 443}


def test_missing_price_is_missing_not_zero():
    state = replay(standard())
    h = holdings_table(state, {})
    assert np.isnan(h.loc["A.NS", "value"])
    assert np.isnan(summary(state, h)["value"])


def test_split_and_bonus_keep_cost_and_dates():
    txns = [T("2026-01-05", "A.NS", "BUY", 10, 200, 0, 1),
            T("2026-02-02", "A.NS", "SPLIT", 2, 1, 0, 2),      # 20 shares at 100
            T("2026-03-02", "A.NS", "BONUS", 20, 1, 0, 3),     # +20 free shares, new date
            T("2026-03-10", "A.NS", "SELL", 25, 60, 0, 4)]
    state = replay(txns)
    first, second = state.closed
    assert (first.buy_date, first.quantity, first.cost) == (date(2026, 1, 5), 20, 2000)
    assert (second.buy_date, second.quantity, second.cost) == (date(2026, 3, 2), 5, 0)
    assert share_factors(txns) == {"A.NS": [(date(2026, 2, 2), 2.0), (date(2026, 3, 2), 2.0)]}


def test_long_term_means_more_than_twelve_months():
    def trade(sold):
        return ClosedTrade("A.NS", date(2025, 3, 1), sold, 1, 100, 110)
    assert trade(date(2026, 3, 1)).term == "Short term"      # exactly 12 months
    assert trade(date(2026, 3, 2)).term == "Long term"
    table = closed_trades_table(replay(standard()))
    assert list(table.columns)[:3] == ["symbol", "bought", "sold"]
    assert table["return"].iloc[0] == pytest.approx(280 / 1010)


# --------------------------------------------------------------------------- #
# Value history and time-weighted return
# --------------------------------------------------------------------------- #
def test_value_history_and_twr_by_hand():
    txns = [T("2026-01-05", "A.NS", "BUY", 10, 100, 0, 1),
            T("2026-02-05", "A.NS", "BUY", 10, 120, 0, 2),
            T("2026-03-05", "A.NS", "SELL", 15, 130, 0, 3)]
    closes = flat_closes(A=(100, {"2026-01-05": 110}))
    h = value_history(txns, closes)
    days = h[h["flow"] != 0]
    # Day 1: paid 1,000, worth 1,100 at the close -> +10%.
    # 5 Feb: started with 1,100, paid 1,200, ended at 2,200 -> 2,200 / 2,300 - 1.
    # 5 Mar: started with 2,200, ended with 550 + 1,950 cash -> 2,500 / 2,200 - 1.
    assert days["return"].tolist() == pytest.approx([0.1, 2200 / 2300 - 1, 2500 / 2200 - 1])
    assert h["invested"].iloc[-1] == 250
    twr = time_weighted(h)["twr"]
    assert twr == pytest.approx(1.1 * (2200 / 2300) * (2500 / 2200) - 1)


def test_value_history_uses_todays_share_units_after_a_split():
    txns = [T("2026-01-05", "A.NS", "BUY", 10, 200, 0, 1),
            T("2026-02-02", "A.NS", "SPLIT", 2, 1, 0, 2)]
    # Yahoo's adjusted close: 100 for the whole history.
    h = value_history(txns, flat_closes(A=(100, {})))
    assert (h["value"] == 2000).all()


def test_value_history_drops_days_without_prices():
    txns = [T("2026-01-05", "A.NS", "BUY", 1, 100, 0, 1)]
    closes = flat_closes(A=(100, {}))
    closes["A.NS"]["2026-02-02":"2026-02-27"] = np.nan        # 20 days, > 5-day limit
    h = value_history(txns, closes)
    assert pd.Timestamp("2026-02-20") not in h.index
    assert pd.Timestamp("2026-02-03") in h.index               # within 5 days: last close
    assert value_history([], closes).empty


# --------------------------------------------------------------------------- #
# XIRR and the benchmark
# --------------------------------------------------------------------------- #
def test_xirr_matches_known_answers():
    assert xirr([(date(2025, 1, 1), -100), (date(2026, 1, 1), 110)]) == pytest.approx(0.10,
                                                                                       abs=1e-6)
    # Excel's documented XIRR example: 0.373362535 (37.34%).
    flows = [(date(2008, 1, 1), -10000), (date(2008, 3, 1), 2750), (date(2008, 10, 30), 4250),
             (date(2009, 2, 15), 3250), (date(2009, 4, 1), 2750)]
    assert xirr(flows) == pytest.approx(0.373362535, abs=1e-6)
    assert xnpv(xirr(flows), flows) == pytest.approx(0, abs=1e-4)


def test_xirr_without_an_answer():
    assert xirr([(date(2025, 1, 1), -100)]) is None
    assert xirr([(date(2025, 1, 1), -100), (date(2026, 1, 1), -10)]) is None
    assert xirr([(date(2025, 1, 1), -100), (date(2025, 1, 1), 110)]) is None


def test_portfolio_and_benchmark_flows():
    txns = [T("2026-01-05", "A.NS", "BUY", 10, 100, 0, 1),
            T("2026-02-05", "A.NS", "SELL", 5, 120, 0, 2)]
    flows = portfolio_flows(txns, 600.0, date(2026, 3, 31))
    assert flows == [(date(2026, 1, 5), -1000), (date(2026, 2, 5), 600), (date(2026, 3, 31), 600)]
    index = flat_closes(I=(1000, {"2026-02-02": 1100, "2026-03-02": 1210}))["I.NS"]
    out, final = benchmark_flows(txns, index, date(2026, 3, 31))
    # 1,000 buys 1 unit at 1,000; 600 sells 600/1,100 units; the rest is worth 1,210 each.
    assert final == pytest.approx((1 - 600 / 1100) * 1210)
    assert out[-1] == (date(2026, 3, 31), pytest.approx(final))
    assert benchmark_flows(txns, index[index.index > "2026-02-01"], date(2026, 3, 31)) is None


def test_concentration_and_sectors():
    c = concentration(pd.Series([0.25] * 4))
    assert c == {"largest": 0.25, "effective_number": pytest.approx(4)}
    assert concentration(pd.Series([0.9] + [0.1 / 9] * 9))["effective_number"] == \
        pytest.approx(1 / (0.81 + 9 * (0.1 / 9) ** 2))
    assert np.isnan(concentration(pd.Series(dtype=float))["largest"])
    h = pd.DataFrame({"weight": [0.5, 0.3, 0.2]}, index=["A.NS", "B.NS", "C.NS"])
    s = sector_allocation(h, {"A.NS": "Energy", "B.NS": "Energy", "C.NS": None})
    assert s.to_dict() == {"Energy": 0.8, "Unknown": 0.2}


# --------------------------------------------------------------------------- #
# The page (sample data, temporary database)
# --------------------------------------------------------------------------- #
@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setenv(config.DATA_SOURCE_ENV_VAR, "sample")
    monkeypatch.setattr(config, "PORTFOLIO_SAMPLE_DB_PATH", tmp_path / "p.sqlite")
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    at.switch_page("pages/portfolio.py")
    at.run()
    yield at, tmp_path / "p.sqlite"
    st.cache_data.clear()


def test_empty_portfolio_then_example(page):
    at, path = page
    assert not at.exception and not at.error
    assert at.title[0].value == "Portfolio"
    assert any("No transactions yet" in i.value for i in at.info)
    at.button(key="tx_example").click().run()
    assert not at.exception and not at.error
    labels = [m.label for m in at.metric]
    assert labels[:5] == ["Current value", "Invested", "Unrealised P&L",
                          "Realised P&L", "Dividends"]
    assert "XIRR (yearly)" in labels
    assert len(TransactionStore(path).all()) == 8


def test_add_transaction_through_the_form(page):
    at, path = page
    at.segmented_control(key="tx_kind").set_value("BUY")
    at.number_input(key="tx_qty").set_value(10.0)
    at.number_input(key="tx_price").set_value(500.0)
    at.button[0].click().run()                    # the form's "Add transaction"
    assert not at.exception and not at.error
    saved = TransactionStore(path).all()
    assert len(saved) == 1 and saved[0].kind == "BUY"
    # Charges left empty were estimated: about 0.12% of Rs 5,000 for a buy.
    assert 5 < saved[0].charges < 7
    assert "charges estimated" in saved[0].note
