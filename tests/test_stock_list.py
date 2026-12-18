"""
Tests for data/stock_list.py: the list of every NSE and BSE stock.

No network: a fake screener stands in for Yahoo.
"""

from datetime import date

import pandas as pd
import pytest

from data.exceptions import DataProviderError
from data.stock_list import (
    COLUMNS,
    StockList,
    build_stock_list,
    fetch_stock_list,
    label,
    load_stock_list,
    read_stock_list,
    refresh_stock_list,
    save_stock_list,
    search_stocks,
    with_indices,
)
from utils.config import MARKET_INDICES, STOCK_LIST_PATH

NSE = [
    {"symbol": "RELIANCE.NS", "longName": "Reliance Industries Limited", "marketCap": 1.9e13},
    {"symbol": "TATAPOWER.NS", "longName": "The Tata  Power Company Limited",
     "marketCap": 1.2e12},
    {"symbol": "TATASTEEL.NS", "shortName": "TATA STEEL LTD", "marketCap": 2.0e12},
    {"symbol": "TMPV.NS", "longName": "Tata Motors Passenger Vehicles Limited",
     "marketCap": 9.3e11},
    {"symbol": "M&M.NS", "longName": "Mahindra & Mahindra Limited", "marketCap": 4.1e12},
    {"symbol": "011NSETEST.NS", "longName": "Test"},       # NSE dummy symbol
    {"symbol": "NONAME.NS"},                                # no name
    {"symbol": "bad symbol.NS", "longName": "Bad"},         # invalid format
]
BSE = [
    {"symbol": "RELIANCE.BO", "longName": "Reliance Industries Limited",
     "marketCap": 1.9e13},                                   # same symbol as NSE
    {"symbol": "500400.BO", "longName": "Tata Power Company Ltd.",
     "marketCap": 1.2e12},                                   # same company, other symbol
    {"symbol": "SKM.BO", "longName": "SK Minerals & Additives Limited",
     "marketCap": 5.4e9},                                    # BSE only: kept
    {"symbol": "08AGG.BO", "longName": "Some Mutual Fund Segregated Portfolio"},  # no value
]


def fake_screener(pages):
    """A screener answering from {exchange: [rows]} in pages, recording calls."""
    calls = []

    def screen(exchange, offset, size):
        calls.append((exchange, offset, size))
        rows = pages[exchange]
        return {"total": len(rows), "quotes": rows[offset:offset + size]}

    screen.calls = calls
    return screen


def test_build_keeps_nse_and_only_new_bse_stocks():
    table = build_stock_list({"NSI": NSE, "BSE": BSE})
    assert list(table.columns) == COLUMNS
    assert set(table["symbol"]) == {"RELIANCE.NS", "TATAPOWER.NS", "TATASTEEL.NS", "TMPV.NS",
                                    "M&M.NS", "SKM.BO"}
    row = table.set_index("symbol").loc["SKM.BO"]
    assert row["exchange"] == "BSE"
    # Extra spaces in names are tidied, shortName is used when longName is missing.
    names = table.set_index("symbol")["name"]
    assert names["TATAPOWER.NS"] == "The Tata Power Company Limited"
    assert names["TATASTEEL.NS"] == "TATA STEEL LTD"


def test_fetch_pages_through_every_exchange():
    screen = fake_screener({"NSI": NSE, "BSE": BSE})
    table = fetch_stock_list(screen, page_size=3)
    assert len(table) == 6
    # 8 NSE rows in pages of 3 -> offsets 0, 3, 6; 4 BSE rows -> 0, 3.
    assert screen.calls == [("NSI", 0, 3), ("NSI", 3, 3), ("NSI", 6, 3),
                            ("BSE", 0, 3), ("BSE", 3, 3)]


def test_fetch_failure_is_a_provider_error():
    def broken(*_args):
        raise ConnectionError("no internet")

    with pytest.raises(DataProviderError, match="stock list"):
        fetch_stock_list(broken)


def test_fetch_empty_answer_is_a_provider_error():
    with pytest.raises(DataProviderError, match="empty"):
        fetch_stock_list(fake_screener({"NSI": [], "BSE": []}))


def test_save_and_read_round_trip(tmp_path):
    table = build_stock_list({"NSI": NSE + [{"symbol": "NA.NS", "longName": "NA"}],
                              "BSE": BSE})
    path = tmp_path / "list.csv"
    save_stock_list(table, path, as_of=date(2026, 12, 18))
    assert path.read_text().startswith("# as_of=2026-12-18\n")
    back, as_of = read_stock_list(path)
    assert as_of == date(2026, 12, 18)
    pd.testing.assert_frame_equal(back.reset_index(drop=True), table.reset_index(drop=True))
    # A company named "NA" stays a name, not a missing value.
    assert "NA" in back["name"].tolist()


def test_read_file_without_date_line(tmp_path):
    path = tmp_path / "list.csv"
    path.write_text("symbol,name,exchange,market_cap\nTCS.NS,Tata Consultancy,NSE,1\n")
    table, as_of = read_stock_list(path)
    assert as_of is None and table["symbol"].tolist() == ["TCS.NS"]


def test_load_prefers_the_newer_file(tmp_path):
    table = build_stock_list({"NSI": NSE, "BSE": BSE})
    bundled, refreshed = tmp_path / "bundled.csv", tmp_path / "refreshed.csv"
    save_stock_list(table, bundled, as_of=date(2026, 12, 1))
    save_stock_list(table.head(2), refreshed, as_of=date(2026, 12, 18))
    stocks = load_stock_list(bundled, refreshed)
    assert stocks.source == "refreshed" and stocks.as_of == date(2026, 12, 18)
    assert len(stocks) == 2 + len(MARKET_INDICES)

    save_stock_list(table.head(2), refreshed, as_of=date(2026, 11, 1))
    assert load_stock_list(bundled, refreshed).source == "bundled"


def test_load_skips_broken_or_missing_files(tmp_path):
    broken = tmp_path / "broken.csv"
    broken.write_text("# as_of=not-a-date\n")
    stocks = load_stock_list(broken, tmp_path / "missing.csv")
    assert stocks.source == "indices only"
    assert stocks.symbols() == list(MARKET_INDICES)


def test_refresh_saves_and_returns_the_new_list(tmp_path):
    path = tmp_path / "cache" / "list.csv"
    stocks = refresh_stock_list(path, fake_screener({"NSI": NSE, "BSE": BSE}))
    assert stocks.source == "Yahoo Finance" and stocks.as_of == date.today()
    assert read_stock_list(path)[1] == date.today()
    assert "SKM.BO" in stocks.symbols()


def test_with_indices_puts_indices_first_without_duplicates():
    table = pd.DataFrame([{"symbol": "^NSEI", "name": "dup", "exchange": "Index",
                           "market_cap": None},
                          {"symbol": "TCS.NS", "name": "TCS", "exchange": "NSE",
                           "market_cap": 1.0}])
    out = with_indices(table)
    assert out["symbol"].tolist() == [*MARKET_INDICES, "TCS.NS"]
    assert out.set_index("symbol").loc["^NSEI", "name"] == "NIFTY 50"


@pytest.fixture
def table():
    return with_indices(build_stock_list({"NSI": NSE, "BSE": BSE}))


@pytest.mark.parametrize("query, first", [
    ("reliance", "RELIANCE.NS"),
    ("RELIANCE", "RELIANCE.NS"),
    ("tata power", "TATAPOWER.NS"),
    ("m&m", "M&M.NS"),
    ("nifty", "^NSEI"),
    ("sensex", "^BSESN"),
    ("minerals", "SKM.BO"),
])
def test_search_best_match_first(table, query, first):
    assert search_stocks(table, query)["symbol"].iloc[0] == first


def test_search_needs_every_word(table):
    found = search_stocks(table, "tata motors")["symbol"].tolist()
    assert found == ["TMPV.NS"]


def test_search_ties_go_to_the_larger_company(table):
    # All three start with TATA / have a name word "Tata": bigger companies first.
    found = search_stocks(table, "tata", exchanges=["NSE"])["symbol"].tolist()
    assert found == ["TATASTEEL.NS", "TATAPOWER.NS", "TMPV.NS"]


def test_search_empty_query_lists_largest_first_with_limit(table):
    found = search_stocks(table, "  ", exchanges=["NSE", "BSE"], limit=2)
    assert found["symbol"].tolist() == ["RELIANCE.NS", "M&M.NS"]


def test_search_no_match(table):
    assert search_stocks(table, "zzzz").empty


def test_labels():
    names = {"RELIANCE.NS": "Reliance Industries Limited", "^NSEI": "NIFTY 50",
             "SKM.BO": "SK Minerals"}
    assert label("RELIANCE.NS", names) == "RELIANCE · Reliance Industries Limited"
    assert label("^NSEI", names) == "NIFTY 50"
    assert label("SKM.BO", names) == "SKM.BO · SK Minerals"
    assert label("NEWIPO.NS", names) == "NEWIPO"


def test_stock_list_helpers():
    stocks = StockList(pd.DataFrame({"symbol": ["A.NS"], "name": ["A Ltd"],
                                     "exchange": ["NSE"], "market_cap": [1.0]}),
                       "bundled", None)
    assert len(stocks) == 1 and stocks.names() == {"A.NS": "A Ltd"}


def test_bundled_list_is_usable():
    """The CSV in the repo: big, valid symbols, no duplicates, popular stocks in it."""
    table, as_of = read_stock_list(STOCK_LIST_PATH)
    assert as_of is not None
    assert len(table) > 3000
    assert table["symbol"].is_unique
    assert (table["name"].str.len() > 0).all()
    assert {"NSE", "BSE"} <= set(table["exchange"])
    from utils.config import POPULAR_TICKERS
    from utils.helpers import normalize_ticker
    for ticker in POPULAR_TICKERS:
        if not ticker.startswith("^"):
            assert normalize_ticker(ticker) in set(table["symbol"]), ticker
    for symbol in table["symbol"]:
        normalize_ticker(symbol)   # raises if any symbol has an invalid format
