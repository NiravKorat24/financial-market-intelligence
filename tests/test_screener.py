"""
Stage 3: market snapshot and stock screener.

Offline: fake screeners, downloaders and share lookups stand in for Yahoo, and
the screen runs on small hand-made tables whose answers can be worked out by
hand. One network test checks the real snapshot.
"""

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import analysis.screener as screener
from analysis.fundamentals import analyze
from analysis.screener import (
    FAIL,
    MATCH,
    NEEDS_DATA,
    NO_MATCH,
    NOT_LOADED,
    PASS,
    PRESETS,
    UNKNOWN,
    Filter,
    ScreenStore,
    build_screen_data,
    evaluate_filter,
    export_table,
    market_cap_bands,
    quote_metrics,
    result_table,
    run_screen,
    technical_metrics,
    universe,
)
from data.cache import DiskCache
from data.exceptions import DataProviderError
from data.fundamental_data import (
    FundamentalDataService,
    FundamentalsCache,
    SampleFundamentalsProvider,
)
from data.market_snapshot import (
    SNAPSHOT_COLUMNS,
    PricePanel,
    QuoteSnapshot,
    SampleSnapshotProvider,
    build_snapshot,
    fetch_price_panel,
    fetch_quote_rows,
    fetch_quote_snapshot,
    fill_missing_market_caps,
    instrument_kind,
    snapshot_row,
)
from utils.config import DATA_SOURCE_ENV_VAR, YAHOO_SECTORS

APP = str(Path(__file__).resolve().parent.parent / "app.py")
NOW = datetime(2026, 12, 18, 16, 0)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def quote(symbol, **over):
    """A Yahoo screener quote with sensible defaults (units as Yahoo sends them)."""
    base = {"symbol": symbol, "longName": f"{symbol} Ltd", "regularMarketPrice": 100.0,
            "regularMarketChangePercent": 1.5, "regularMarketVolume": 1e6,
            "averageDailyVolume3Month": 1e6, "fiftyTwoWeekHigh": 125.0,
            "fiftyTwoWeekLow": 80.0, "marketCap": 1e12, "trailingPE": 20.0,
            "priceToBook": 4.0, "dividendYield": 1.2, "epsTrailingTwelveMonths": 5.0,
            "bookValue": 25.0, "regularMarketTime": 1797588000}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def snapshot_of(rows: list[dict]) -> QuoteSnapshot:
    return QuoteSnapshot(build_snapshot(rows), "test", NOW)


def bars(closes, end="2026-12-18", volume=1000.0) -> pd.DataFrame:
    closes = np.asarray(closes, dtype=float)
    idx = pd.bdate_range(end=end, periods=len(closes))
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes,
                         "Adj Close": closes, "Volume": volume}, index=idx)


# --------------------------------------------------------------------------- #
# Snapshot
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("symbol,name,kind", [
    ("RELIANCE.NS", "Reliance Industries Limited", "Stock"),
    ("ABC-SM.NS", "ABC Ltd", "SME stock"),
    ("NIFTYBEES.NS", "Nippon India ETF Nifty 50 BeES", "ETF"),
    ("LIQUIDIETF.NS", "ICICI PRU LIQUID", "ETF"),
    ("EMBASSY-RR.NS", "EMBASSY OFFICE PARKS REIT", "REIT / InvIT"),
    ("IRBINVIT-IV.NS", "IRB INVIT FUND", "REIT / InvIT"),
    ("SANSERA-BL.NS", "SANSERA-BL.NS", "Block deal"),
    ("011NSETEST.NS", "011NSETEST.NS", "Test symbol"),
])
def test_instrument_kind(symbol, name, kind):
    assert instrument_kind(symbol, name) == kind


def test_snapshot_row_converts_percent_fields_to_fractions():
    row = snapshot_row(quote("ABC.NS"), "Technology")
    assert row["change_1d"] == pytest.approx(0.015)
    assert row["dividend_yield"] == pytest.approx(0.012)
    assert row["sector"] == "Technology"
    assert row["kind"] == "Stock"
    assert row["quote_time"].tz is not None and str(row["quote_time"].tz) == "Asia/Kolkata"


def test_snapshot_row_market_cap_from_shares_is_flagged():
    row = snapshot_row(quote("ABC.NS", marketCap=None, sharesOutstanding=3e9), None)
    assert row["market_cap"] == pytest.approx(3e11)
    assert row["market_cap_calculated"]
    row = snapshot_row(quote("ABC.NS", marketCap=None), None)
    assert np.isnan(row["market_cap"]) and not row["market_cap_calculated"]


def test_build_snapshot_merges_duplicates_and_keeps_sector():
    rows = [snapshot_row(quote("A.NS", trailingPE=None), "Energy"),
            snapshot_row(quote("A.NS", trailingPE=12.0), None),
            snapshot_row(quote("B.NS"), None)]
    table = build_snapshot(rows)
    assert list(table.columns) == SNAPSHOT_COLUMNS
    assert table.loc["A.NS", "sector"] == "Energy"
    # The sector answer had no P/E but the catch-all answer did: keep it.
    assert table.loc["A.NS", "pe"] == 12.0
    assert pd.isna(table.loc["B.NS", "sector"])
    assert build_snapshot([]).empty


def fake_screener(by_sector: dict, calls: list | None = None):
    def screen(sector, offset, size):
        if calls is not None:
            calls.append((sector, offset))
        quotes = by_sector.get(sector, [])
        return {"total": len(quotes), "quotes": quotes[offset:offset + size]}
    return screen


def test_fetch_quote_rows_pages_through_every_sector():
    calls = []
    screen = fake_screener({"Energy": [quote(f"E{i}.NS") for i in range(5)],
                            None: [quote("X.NS")]}, calls)
    rows = fetch_quote_rows(screen, page_size=2)
    assert len(rows) == 6
    assert ("Energy", 4) in calls
    assert {s for s, _ in calls} == {*YAHOO_SECTORS, None}


def test_fetch_quote_rows_failure_is_a_provider_error():
    def broken(*_args):
        raise ConnectionError("offline")
    with pytest.raises(DataProviderError, match="did not answer"):
        fetch_quote_rows(broken)


def test_fill_missing_market_caps_only_for_traded_companies():
    table = build_snapshot([
        snapshot_row(quote("BIG.NS", marketCap=None, regularMarketPrice=200.0), None),
        snapshot_row(quote("ETF.NS", longName="Some ETF", marketCap=None), None),
        snapshot_row(quote("NOSHARES.NS", marketCap=None), None),
        snapshot_row(quote("HAS.NS"), None),
    ])
    asked = []

    def lookup(symbol):
        asked.append(symbol)
        return 1e9 if symbol == "BIG.NS" else None

    filled = fill_missing_market_caps(table, lookup)
    assert filled == ["BIG.NS"]
    assert set(asked) == {"BIG.NS", "NOSHARES.NS"}       # never the ETF or HAS
    assert table.loc["BIG.NS", "market_cap"] == pytest.approx(2e11)
    assert table.loc["BIG.NS", "market_cap_calculated"]
    assert pd.isna(table.loc["NOSHARES.NS", "market_cap"])
    assert fill_missing_market_caps(table, lookup, limit=0) == []


def test_snapshot_cache_round_trip(tmp_path):
    screen = fake_screener({"Energy": [quote("A.NS")]})
    first = fetch_quote_snapshot(screen, tmp_path, 600, shares_lookup=lambda s: None)
    assert not first.from_cache and len(first.table) == 1
    second = fetch_quote_snapshot(lambda *a: pytest.fail("should use the cache"), tmp_path,
                                  600)
    assert second.from_cache
    assert second.table.loc["A.NS", "sector"] == "Energy"
    assert second.quote_time == first.quote_time


def test_snapshot_cache_from_an_older_version_is_refetched(tmp_path):
    pd.DataFrame({"name": ["old"]}, index=["A.NS"]).to_parquet(tmp_path / "nse_quotes.parquet")
    snap = fetch_quote_snapshot(fake_screener({None: [quote("A.NS")]}), tmp_path, 600,
                                shares_lookup=lambda s: None)
    assert not snap.from_cache and "kind" in snap.table


def test_snapshot_with_no_stocks_is_an_error(tmp_path):
    with pytest.raises(DataProviderError, match="no stocks"):
        fetch_quote_snapshot(fake_screener({}), tmp_path, 600)


def test_sample_snapshot_is_synthetic_and_repeatable():
    sample = SampleSnapshotProvider(["A.NS", "B.NS"], {"A.NS": "Alpha"})
    snap = fetch_quote_snapshot(sample=sample)
    assert snap.synthetic and "Synthetic" in snap.notes[0]
    assert snap.table.loc["A.NS", "name"] == "Alpha"
    again = fetch_quote_snapshot(sample=sample)
    assert snap.table["price"].equals(again.table["price"])


# --------------------------------------------------------------------------- #
# Price panel
# --------------------------------------------------------------------------- #
def test_price_panel_uses_cache_and_reports_missing(tmp_path):
    calls = []

    def downloader(symbols, period):
        calls.append(list(symbols))
        return {s: bars(np.linspace(100, 120, 60), end="2026-12-17")
                for s in symbols if s != "GONE.NS"}

    cache = DiskCache(tmp_path)
    panel = fetch_price_panel(["A.NS", "B.NS", "GONE.NS"], "1y", downloader, cache,
                              chunk_size=2)
    assert calls == [["A.NS", "B.NS"], ["GONE.NS"]]
    assert panel.missing == ["GONE.NS"]
    assert panel.as_of == pd.Timestamp("2026-12-17")
    again = fetch_price_panel(["A.NS", "B.NS"], "1y", downloader, cache)
    assert len(calls) == 2                                   # both came from cache
    assert again.prices["A.NS"]["Close"].iloc[-1] == pytest.approx(120)


def test_sample_price_panel_is_synthetic():
    panel = fetch_price_panel(["A.NS"], "1y", sample=True)
    assert panel.synthetic and not panel.missing and len(panel.prices["A.NS"]) > 200


# --------------------------------------------------------------------------- #
# Filters
# --------------------------------------------------------------------------- #
def test_filter_validation():
    with pytest.raises(ValueError, match="Unknown"):
        Filter("nope", low=1)
    with pytest.raises(ValueError, match="low or a high"):
        Filter("pe")
    with pytest.raises(ValueError, match="low is above high"):
        Filter("pe", low=20, high=10)
    with pytest.raises(ValueError, match="flag"):
        Filter("above_sma200")
    with pytest.raises(ValueError, match="choice"):
        Filter("sector")


def test_filter_describe_and_round_trip():
    assert Filter("pe", low=0, high=20).describe() == "P/E ratio 0.00x to 20.00x"
    assert Filter("roe_ttm", low=0.15).describe() == "ROE (EPS / book value) at least 15.0%"
    assert Filter("market_cap", high=1e12).describe() == "Market cap at most ₹100,000 cr"
    assert Filter("above_sma200", flag=False).describe() == "Above 200-day SMA: no"
    for flt in (Filter("pe", high=15), Filter("band", choices=("Large cap", "Mid cap")),
                Filter("above_sma50", flag=True)):
        assert Filter.from_dict(json.loads(json.dumps(flt.to_dict()))) == flt


def test_evaluate_number_filter_gives_three_answers():
    values = pd.Series([10.0, 25.0, np.nan], index=["a", "b", "c"])
    status = evaluate_filter(Filter("pe", low=5, high=20), values)
    assert status.tolist() == [PASS, FAIL, UNKNOWN]


def test_evaluate_limits_are_inclusive():
    values = pd.Series([5.0, 20.0], index=["a", "b"])
    assert evaluate_filter(Filter("pe", low=5, high=20), values).tolist() == [PASS, PASS]


def test_loss_making_company_fails_a_pe_ceiling_but_is_unknown_for_a_floor():
    values = pd.Series([np.nan, np.nan], index=["loss", "nodata"])
    reasons = pd.Series(["Loss-making (trailing EPS ≤ 0), so P/E is not meaningful",
                         "Yahoo has no trailing P/E"], index=values.index)
    assert evaluate_filter(Filter("pe", high=15), values, reasons).tolist() == [FAIL, UNKNOWN]
    assert evaluate_filter(Filter("pe", low=5), values, reasons).tolist() == [UNKNOWN, UNKNOWN]


def test_evaluate_flag_and_choice():
    flags = pd.Series([True, False, np.nan], index=list("abc"), dtype=object)
    assert evaluate_filter(Filter("above_sma200", flag=True), flags).tolist() == \
        [PASS, FAIL, UNKNOWN]
    sectors = pd.Series(["Energy", "Technology", None], index=list("abc"))
    assert evaluate_filter(Filter("sector", choices=("Energy",)), sectors).tolist() == \
        [PASS, FAIL, UNKNOWN]


# --------------------------------------------------------------------------- #
# Market-cap bands and universe
# --------------------------------------------------------------------------- #
def test_market_cap_bands_by_rank_companies_only():
    rows = [snapshot_row(quote(f"S{i:03d}.NS", marketCap=1e13 - i * 1e10), None)
            for i in range(300)]
    rows.append(snapshot_row(quote("BIGETF.NS", longName="Huge ETF", marketCap=1e15), None))
    rows.append(snapshot_row(quote("NOCAP.NS", marketCap=None), None))
    table = build_snapshot(rows)
    bands = market_cap_bands(table)
    assert bands.loc["S000.NS", "band"] == "Large cap" and bands.loc["S000.NS", "cap_rank"] == 1
    assert bands.loc["S099.NS", "band"] == "Large cap"
    assert bands.loc["S100.NS", "band"] == "Mid cap"
    assert bands.loc["S249.NS", "band"] == "Mid cap"
    assert bands.loc["S250.NS", "band"] == "Small cap"
    # The ETF is the biggest number in the table but is not a company.
    assert pd.isna(bands.loc["BIGETF.NS", "band"])
    assert pd.isna(bands.loc["NOCAP.NS", "band"])
    assert universe(table, 3) == ["S000.NS", "S001.NS", "S002.NS"]


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def test_quote_metrics_by_hand():
    table = build_snapshot([
        snapshot_row(quote("A.NS"), "Energy"),
        snapshot_row(quote("LOSS.NS", trailingPE=None, epsTrailingTwelveMonths=-3.0), None),
        snapshot_row(quote("NEG.NS", bookValue=-10.0, priceToBook=None), None),
    ])
    values, reasons = quote_metrics(table)
    assert values.loc["A.NS", "roe_ttm"] == pytest.approx(5 / 25)
    assert values.loc["A.NS", "from_52w_high"] == pytest.approx(1 - 100 / 125)
    assert pd.isna(values.loc["LOSS.NS", "pe"])
    assert reasons.loc["LOSS.NS", "pe"].startswith("Loss-making")
    assert values.loc["LOSS.NS", "roe_ttm"] == pytest.approx(-3 / 25)
    assert pd.isna(values.loc["NEG.NS", "roe_ttm"])
    assert reasons.loc["NEG.NS", "roe_ttm"] == "Book value is zero or negative"
    assert reasons.loc["A.NS", "pe"] == ""


def test_technical_metrics_on_a_steady_rise():
    closes = np.arange(1, 301, dtype=float)              # 1, 2, ... 300
    out = technical_metrics(bars(closes))
    assert out["above_sma20"] and out["above_sma50"] and out["above_sma200"]
    assert out["change_1m"] == pytest.approx(300 / 279 - 1)
    assert out["change_3m"] == pytest.approx(300 / 237 - 1)
    assert out["rsi"] == pytest.approx(100)              # no down days at all
    assert out["avg_volume_20d"] == pytest.approx(1000)
    assert out["bollinger_b"] > 0.5
    # 300 business days cover more than a year.
    assert not np.isnan(out["change_1y"])


def test_technical_metrics_with_short_history_are_missing_not_zero():
    out = technical_metrics(bars(np.linspace(100, 90, 40)))
    assert np.isnan(out["above_sma50"]) and np.isnan(out["above_sma200"])
    assert out["above_sma20"] is False
    assert np.isnan(out["change_3m"]) and np.isnan(out["change_1y"])


# --------------------------------------------------------------------------- #
# Screen data and results
# --------------------------------------------------------------------------- #
def small_world(stale: bool = False):
    snap = snapshot_of([
        snapshot_row(quote("A.NS", marketCap=3e12, trailingPE=10.0), "Energy"),
        snapshot_row(quote("B.NS", marketCap=2e12, trailingPE=30.0), "Technology"),
        snapshot_row(quote("C.NS", marketCap=1e12, trailingPE=None), "Energy"),
    ])
    rising = bars(np.linspace(50, 100, 260))
    prices = {"A.NS": rising, "B.NS": bars(np.linspace(100, 50, 260)),
              "C.NS": bars(np.linspace(50, 100, 260), end="2026-12-10" if stale
                           else "2026-12-18")}
    panel = PricePanel(prices, [], "1y", NOW)
    return snap, panel


def test_build_screen_data_marks_stale_prices_unknown():
    snap, panel = small_world(stale=True)
    data = build_screen_data(snap, ["A.NS", "B.NS", "C.NS"], panel)
    assert data.prices_as_of == pd.Timestamp("2026-12-18")
    assert data.values.loc["A.NS", "above_sma200"] is True
    assert data.values.loc["B.NS", "above_sma200"] is False
    assert pd.isna(data.values.loc["C.NS", "above_sma200"])
    assert "prices end 10 Dec 2026" in data.reasons.loc["C.NS", "rsi"]
    assert data.reasons.loc["A.NS", "debt_to_equity"] == NOT_LOADED
    assert data.sectors == ["Energy", "Technology"]


def test_build_screen_data_without_prices_or_with_missing_symbol():
    snap, _ = small_world()
    data = build_screen_data(snap, ["A.NS", "NOT_IN_SNAPSHOT.NS"])
    assert list(data.values.index) == ["A.NS"]
    assert data.reasons.loc["A.NS", "rsi"] == "price history not loaded"
    panel = PricePanel({}, ["A.NS"], "1y", NOW)
    data = build_screen_data(snap, ["A.NS"], panel)
    assert data.reasons.loc["A.NS", "rsi"] == "Yahoo returned no price history"
    assert any("No price history" in n for n in data.notes)


def test_financial_reports_fill_financial_metrics():
    snap, panel = small_world()
    f = FundamentalDataService(SampleFundamentalsProvider()).get("A.NS")
    report = analyze(f)
    data = build_screen_data(snap, ["A.NS", "B.NS"], panel, {"A.NS": report})
    assert data.financials_loaded == 1
    assert data.values.loc["A.NS", "debt_to_equity"] == pytest.approx(
        report.metric("debt_to_equity").value)
    assert data.values.loc["A.NS", "profit_growth"] == pytest.approx(
        report.metric("net_income_growth").value)
    assert data.reasons.loc["B.NS", "debt_to_equity"] == NOT_LOADED


def test_run_screen_and_overall_result():
    snap, panel = small_world()
    data = build_screen_data(snap, ["A.NS", "B.NS", "C.NS"], panel)
    result = run_screen(data, [Filter("pe", high=20), Filter("above_sma200", flag=True)])
    assert result.result.to_dict() == {"A.NS": MATCH, "B.NS": NO_MATCH, "C.NS": NEEDS_DATA}
    assert result.counts == {MATCH: 1, NEEDS_DATA: 1, NO_MATCH: 1}
    assert result.unknown_reasons["C.NS"] == "P/E ratio: Yahoo has no trailing P/E"
    assert result.unknown_reasons["A.NS"] == ""
    # No filters: everything matches, nothing is hidden.
    assert set(run_screen(data, []).result) == {MATCH}


def test_unknown_data_is_never_dropped_from_the_table():
    snap, panel = small_world()
    data = build_screen_data(snap, ["A.NS", "B.NS", "C.NS"], panel)
    result = run_screen(data, [Filter("debt_to_equity", high=0.5)])
    table = result_table(data, result)
    assert len(table) == 3
    assert set(table["result"]) == {NEEDS_DATA}
    assert "debt_to_equity" in table.columns


def test_result_table_order_and_export_units():
    snap, panel = small_world()
    data = build_screen_data(snap, ["A.NS", "B.NS", "C.NS"], panel)
    result = run_screen(data, [Filter("pe", high=20), Filter("roe_ttm", low=0.1)])
    table = result_table(data, result)
    assert list(table.index) == ["A.NS", "C.NS", "B.NS"]       # match, unknown, fail
    out = export_table(data, result)
    assert out.loc[0, "ROE (EPS / book value) (%)"] == pytest.approx(20.0)
    assert out.loc[0, "Market cap (Rs crore)"] == pytest.approx(300000)
    assert out.loc[0, "source"] == "test"


def test_every_preset_runs():
    snap, panel = small_world()
    data = build_screen_data(snap, ["A.NS", "B.NS", "C.NS"], panel)
    for preset in PRESETS.values():
        assert preset.filters and preset.description
        assert len(run_screen(data, preset.filters).result) == 3


# --------------------------------------------------------------------------- #
# Saved screens
# --------------------------------------------------------------------------- #
def test_screen_store_round_trip(tmp_path):
    store = ScreenStore(tmp_path / "screens.json")
    assert store.names() == []
    filters = [Filter("pe", high=15), Filter("sector", choices=("Energy",))]
    store.save("Cheap energy", filters, 250)
    assert store.names() == ["Cheap energy"]
    assert store.load("Cheap energy") == (filters, 250)
    store.delete("Cheap energy")
    assert store.names() == []
    with pytest.raises(KeyError):
        store.load("Cheap energy")


def test_screen_store_rejects_bad_names_and_survives_bad_files(tmp_path):
    path = tmp_path / "screens.json"
    store = ScreenStore(path)
    with pytest.raises(ValueError):
        store.save("", [Filter("pe", high=15)])
    with pytest.raises(ValueError):
        store.save("<script>", [Filter("pe", high=15)])
    path.write_text("not json")
    assert store.names() == []
    path.write_text(json.dumps({"Old": {"filters": [{"metric": "gone", "low": 1},
                                                    {"metric": "pe", "high": 9}]}}))
    assert store.load("Old") == ([Filter("pe", high=9)], None)


def test_screen_store_default_path_follows_config(tmp_path, monkeypatch):
    monkeypatch.setattr(screener, "SAVED_SCREENS_PATH", tmp_path / "x.json")
    assert ScreenStore().path == tmp_path / "x.json"


def test_get_cached_never_downloads(tmp_path):
    class Boom(SampleFundamentalsProvider):
        synthetic = False

        def fetch(self, symbol):
            raise AssertionError("no network in get_cached")

    service = FundamentalDataService(Boom(), FundamentalsCache(tmp_path))
    assert service.get_cached("A.NS") is None
    info, statements = SampleFundamentalsProvider().fetch("A.NS")
    FundamentalsCache(tmp_path).set("A.NS", info, statements)
    cached = service.get_cached("A.NS")
    assert cached is not None and cached.from_cache


# --------------------------------------------------------------------------- #
# The page (sample data)
# --------------------------------------------------------------------------- #
@pytest.fixture
def sample_app(monkeypatch, tmp_path):
    monkeypatch.setenv(DATA_SOURCE_ENV_VAR, "sample")
    monkeypatch.setattr(screener, "SAVED_SCREENS_PATH", tmp_path / "screens.json")
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["screen_universe"] = 100
    at.run()
    at.switch_page("pages/find_stocks.py")
    at.run()
    yield at
    st.cache_data.clear()


def no_errors(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def screen_table(at):
    return next(d for d in at.dataframe if d.key == "screen_table").value


def test_page_shows_every_stock_without_filters(sample_app):
    at = sample_app
    no_errors(at)
    assert at.title[0].value == "Stock screener"
    assert len(screen_table(at)) == 100
    assert any("Synthetic sample data" in h.proto.body for h in at.get("html"))


def test_page_preset_then_remove_filter(sample_app):
    at = sample_app
    at.selectbox(key="screen_preset").set_value("Undervalued candidates").run()
    at.button(key="apply_preset").click().run()
    no_errors(at)
    assert len(at.session_state["screen_filters"]) == 3
    table = screen_table(at)
    assert set(table["result"]) <= {"✓ Match", "? Unknown"}
    assert [f["metric"] for f in at.session_state["screen_filters"]] == ["pe", "pb", "roe_ttm"]
    at.button(key="remove_filter_0").click().run()
    no_errors(at)
    assert len(at.session_state["screen_filters"]) == 2


def test_page_add_filter_and_save_screen(sample_app, tmp_path):
    at = sample_app
    at.selectbox(key="add_metric").set_value("Valuation · P/E ratio").run()
    at.number_input(key="add_high_pe").set_value(25.0).run()
    at.button(key="add_filter").click().run()
    no_errors(at)
    assert at.session_state["screen_filters"] == [{"metric": "pe", "high": 25.0}]
    at.text_input(key="save_screen_name").set_value("My screen").run()
    at.button(key="save_screen").click().run()
    no_errors(at)
    assert ScreenStore(tmp_path / "screens.json").names() == ["My screen"]


def test_page_financial_filter_offers_to_load_financials(sample_app):
    at = sample_app
    at.selectbox(key="screen_preset").set_value("Low debt").run()
    at.button(key="apply_preset").click().run()
    no_errors(at)
    # Sample mode has (synthetic) financials for every stock, so none are missing.
    table = screen_table(at)
    assert "debt_to_equity" in table.columns
    assert not any(b.key == "load_financials" for b in at.button)


# --------------------------------------------------------------------------- #
# Network
# --------------------------------------------------------------------------- #
@pytest.mark.network
def test_live_snapshot_and_bands(tmp_path):
    snap = fetch_quote_snapshot(cache_dir=tmp_path)
    table = snap.table
    assert len(table) > 3000
    assert {"RELIANCE.NS", "TCS.NS", "HDFCBANK.NS"} <= set(table.index)
    bands = market_cap_bands(table)
    assert bands.loc["RELIANCE.NS", "band"] == "Large cap"
    assert table.loc["TCS.NS", "market_cap"] > 1e12
    assert 0 < table.loc["RELIANCE.NS", "dividend_yield"] < 0.05
