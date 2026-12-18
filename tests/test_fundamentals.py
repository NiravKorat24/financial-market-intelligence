"""
Tests for Stage 2: the fundamentals data service, ratio calculations, growth,
trends, rule-based notes, charts and the Stock analysis tabs.

The companies below are small hand-made fixtures, with numbers chosen so each
expected ratio can be checked by hand (worked out in the comments). They are
test data only, never shown in the app.

    pytest tests/test_fundamentals.py -v
"""

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from analysis.fundamentals import (
    analyze,
    fiscal_label,
    format_inr,
    growth_rate,
    margin_trend,
    market_cap,
    normalize_debt_to_equity,
    normalize_dividend_yield,
    quarter_label,
    statement_trend,
    trailing_price_to_sales,
)
from data.exceptions import DataUnavailableError, InvalidTickerError
from data.fundamental_data import (
    STATEMENTS,
    CompanyFundamentals,
    FundamentalDataService,
    FundamentalsCache,
    FundamentalsProvider,
    SampleFundamentalsProvider,
)
from utils.config import DATA_SOURCE_ENV_VAR
from visualization.charts import financials_bar_chart, margin_chart
from visualization.theme import LIGHT

FY = pd.to_datetime(["2026-03-31", "2025-03-31", "2024-03-31"])
QTRS = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])


def statement(rows: dict[str, list[float]], dates=FY) -> pd.DataFrame:
    """Rows = line items, columns = period ends (newest first), like yfinance."""
    return pd.DataFrame(rows, index=dates[:len(next(iter(rows.values())))]).T


def company(info=None, **tables) -> CompanyFundamentals:
    statements = {name: tables.get(name, pd.DataFrame()) for name in STATEMENTS}
    return CompanyFundamentals("TEST.NS", info or {}, statements, "test",
                               datetime(2026, 12, 18, 17, 0))


# An ordinary manufacturer. Revenue 1,000 -> 800 (FY25) -> 700 (FY24).
INCOME = statement({
    "Total Revenue": [1000.0, 800.0, 700.0],
    "Gross Profit": [400.0, 300.0, 280.0],
    "Operating Income": [200.0, 150.0, 140.0],
    "EBIT": [200.0, 150.0, 140.0],
    "Interest Expense": [20.0, 20.0, 20.0],
    "Net Income": [120.0, 100.0, 90.0],
    "Diluted EPS": [12.0, 10.0, 9.0],
})
BALANCE = statement({
    "Stockholders Equity": [700.0, 500.0, 450.0],
    "Total Assets": [1300.0, 1100.0, 1000.0],
    "Total Debt": [350.0, 300.0, 280.0],
    "Current Assets": [400.0, 350.0, 300.0],
    "Current Liabilities": [200.0, 220.0, 210.0],
    "Cash And Cash Equivalents": [80.0, 60.0, 50.0],
})
CASHFLOW = statement({"Operating Cash Flow": [150.0, 110.0, 100.0],
                      "Free Cash Flow": [90.0, 60.0, 40.0]})
INFO = {"longName": "Test Industries", "sector": "Industrials", "currentPrice": 240.0,
        "trailingPE": 20.0, "trailingEps": 12.0, "priceToBook": 3.0,
        "dividendRate": 6.0, "dividendYield": 2.5, "marketCap": 2400.0}


def standard() -> CompanyFundamentals:
    return company(INFO, income_annual=INCOME, balance_annual=BALANCE,
                   cashflow_annual=CASHFLOW)


# --------------------------------------------------------------------------- #
# Units and small helpers
# --------------------------------------------------------------------------- #
def test_dividend_yield_prefers_rate_over_price():
    # 6 / 240 = 2.5%; the percent field is ignored when the unit is certain.
    value, basis = normalize_dividend_yield({"dividendRate": 6.0, "currentPrice": 240.0,
                                             "dividendYield": 999})
    assert value == pytest.approx(0.025)
    assert "Dividend per share" in basis


def test_dividend_yield_percent_field_is_divided_by_100():
    value, _ = normalize_dividend_yield({"dividendYield": 1.92})
    assert value == pytest.approx(0.0192)
    assert normalize_dividend_yield({})[0] is None


def test_yahoo_debt_to_equity_is_a_percentage():
    assert normalize_debt_to_equity(44.3) == pytest.approx(0.443)
    assert normalize_debt_to_equity(None) is None


def test_growth_refuses_negative_or_zero_base():
    assert growth_rate(120, 100) == (pytest.approx(0.2), None)
    value, reason = growth_rate(50, -10)
    assert value is None and "not meaningful" in reason
    assert growth_rate(None, 100)[0] is None


def test_fiscal_and_quarter_labels():
    assert fiscal_label(pd.Timestamp("2026-03-31")) == "FY2026"
    assert fiscal_label(pd.Timestamp("2025-12-31")) == "FY ending Dec 2025"
    assert quarter_label(pd.Timestamp("2026-09-30")) == "Jul-Sep 2026"


def test_format_inr_uses_crore_and_lakh_crore():
    assert format_inr(5e9) == "Rs 500 cr"
    assert format_inr(1.7e13) == "Rs 17.00 lakh cr"
    assert format_inr(None) == "N/A"


# --------------------------------------------------------------------------- #
# Ratios
# --------------------------------------------------------------------------- #
def test_profitability_ratios_by_hand():
    r = analyze(standard())
    # ROE = 120 / average(700, 500) = 120 / 600 = 20%
    assert r.metric("roe").value == pytest.approx(0.20)
    assert "average" in r.metric("roe").basis and "FY2026" in r.metric("roe").basis
    # ROA = 120 / average(1300, 1100) = 10%
    assert r.metric("roa").value == pytest.approx(0.10)
    assert r.metric("net_margin").value == pytest.approx(0.12)
    assert r.metric("operating_margin").value == pytest.approx(0.20)
    assert r.metric("gross_margin").value == pytest.approx(0.40)


def test_health_ratios_by_hand():
    r = analyze(standard())
    assert r.metric("debt_to_equity").value == pytest.approx(0.5)      # 350 / 700
    assert r.metric("current_ratio").value == pytest.approx(2.0)       # 400 / 200
    assert r.metric("interest_coverage").value == pytest.approx(10.0)  # 200 / 20
    assert r.metric("cash").value == 80 and r.metric("total_debt").value == 350


def test_valuation_and_growth_by_hand():
    r = analyze(standard())
    assert r.metric("pe").value == 20
    assert r.metric("earnings_yield").value == pytest.approx(0.05)     # 12 / 240
    assert r.metric("dividend_yield").value == pytest.approx(0.025)
    assert r.metric("revenue_growth").value == pytest.approx(0.25)     # 1000 / 800 - 1
    assert r.metric("net_income_growth").value == pytest.approx(0.20)
    assert r.metric("eps_growth").value == pytest.approx(0.20)


def test_loss_making_company_has_no_pe_and_says_why():
    info = {**INFO, "trailingPE": None, "trailingEps": -3.0}
    income = statement({"Total Revenue": [1000.0, 900.0], "Net Income": [-50.0, 40.0]})
    r = analyze(company(info, income_annual=income, balance_annual=BALANCE))
    pe = r.metric("pe")
    assert not pe.available and "loss" in pe.missing_reason
    assert pe.display() == "N/A"
    # Growth into a loss is computed (base is positive); growth out of a loss is not.
    assert r.metric("net_income_growth").value == pytest.approx(-2.25)
    assert any("net loss" in o.text for o in r.observations)


def test_missing_statements_give_reasons_not_errors():
    r = analyze(company({"longName": "Empty Co"}))
    for metrics in r.sections().values():
        for m in metrics:
            if not m.available:
                assert m.missing_reason, m.key
    assert r.metric("roe").missing_reason
    assert any("no annual income statement" in n for n in r.notes)
    assert r.table()["Value"].eq("N/A").sum() >= 15


def test_debt_to_equity_falls_back_to_yahoo_field_in_percent():
    balance = statement({"Stockholders Equity": [700.0, 500.0]})
    r = analyze(company({**INFO, "debtToEquity": 44.3}, income_annual=INCOME,
                        balance_annual=balance))
    m = r.metric("debt_to_equity")
    assert m.value == pytest.approx(0.443) and "percent" in m.basis


def test_bank_ratios_are_marked_not_meaningful():
    income = statement({"Operating Revenue": [500.0, 450.0], "Net Interest Income": [300.0, 280.0],
                        "Interest Expense": [400.0, 380.0], "Net Income": [100.0, 90.0]})
    balance = statement({"Stockholders Equity": [800.0, 700.0], "Total Assets": [9000.0, 8000.0],
                         "Total Debt": [1500.0, 1400.0]})
    r = analyze(company({"sector": "Financial Services", "longName": "Test Bank"},
                        income_annual=income, balance_annual=balance))
    assert r.is_financial
    for key in ("debt_to_equity", "current_ratio", "interest_coverage", "operating_margin"):
        assert not r.metric(key).available
        assert "bank" in r.metric(key).missing_reason.lower()
    assert r.metric("net_margin").value == pytest.approx(0.2)   # 100 / Operating Revenue 500
    assert "Operating Revenue" in r.metric("net_margin").basis
    assert any("bank or financial company" in o.text for o in r.observations)


def test_quarterly_year_on_year_growth_and_missing_quarter():
    q = statement({"Total Revenue": [130.0, 125.0, 120.0, 110.0, 100.0],
                   "Net Income": [13.0, 12.0, 11.0, 10.0, np.nan]}, QTRS)
    r = analyze(company(INFO, income_annual=INCOME, income_quarterly=q))
    # Jul-Sep 2026 vs Jul-Sep 2025: 130 / 100 - 1 = 30%
    assert r.metric("revenue_growth_q").value == pytest.approx(0.30)
    m = r.metric("net_income_growth_q")
    assert not m.available and "Jul-Sep 2025" in m.missing_reason


def test_market_cap_from_shares_when_yahoo_has_none():
    balance = statement({"Ordinary Shares Number": [10.0, 10.0]})
    value, basis = market_cap(company({"currentPrice": 240.0}, balance_annual=balance))
    assert value == 2400 and "calculated" in basis


def test_trailing_price_to_sales_needs_four_consecutive_quarters():
    q = statement({"Total Revenue": [130.0, 125.0, 120.0, 110.0, 100.0]}, QTRS)
    f = company({"marketCap": 4850.0}, income_quarterly=q)
    value, basis = trailing_price_to_sales(f)
    assert value == pytest.approx(4850 / 485)          # 130 + 125 + 120 + 110 = 485
    assert "4 quarters" in basis
    gap = statement({"Total Revenue": [130.0, 120.0, 110.0, 100.0]},
                    pd.to_datetime(["2026-09-30", "2026-03-31", "2025-12-31", "2025-09-30"]))
    assert trailing_price_to_sales(company({"marketCap": 1.0}, income_quarterly=gap)) is None


# --------------------------------------------------------------------------- #
# Observations
# --------------------------------------------------------------------------- #
def test_high_roe_with_high_debt_is_flagged():
    balance = statement({"Stockholders Equity": [500.0, 500.0], "Total Debt": [600.0, 600.0]})
    r = analyze(company(INFO, income_annual=INCOME, balance_annual=balance))
    texts = [o.text for o in r.observations]
    assert any("ROE is relatively high" in t and "debt-to-equity is also elevated" in t
               for t in texts)
    assert all("buy" not in t.lower() and "sell" not in t.lower() for t in texts)


def test_negative_free_cash_flow_with_profit_is_noted():
    cash = statement({"Operating Cash Flow": [60.0, 50.0], "Free Cash Flow": [-30.0, 10.0]})
    r = analyze(company(INFO, income_annual=INCOME, balance_annual=BALANCE,
                        cashflow_annual=cash))
    rules = [o.rule for o in r.observations]
    assert "net income > 0 and free cash flow < 0" in rules
    assert any("operating cash flow <" in rule for rule in rules)   # 60 < 80% of 120


# --------------------------------------------------------------------------- #
# Trends
# --------------------------------------------------------------------------- #
def test_statement_trend_is_oldest_first_and_keeps_gaps():
    income = statement({"Total Revenue": [1000.0, np.nan, 700.0],
                        "Net Income": [120.0, 100.0, 90.0]})
    trend = statement_trend(company(income_annual=income), ["Revenue", "Net income"])
    assert list(trend.index) == ["FY2024", "FY2025", "FY2026"]
    assert np.isnan(trend.loc["FY2025", "Revenue"])           # a gap, never a zero
    assert trend.loc["FY2026", "Net income"] == 120


def test_margin_trend():
    margins = margin_trend(standard())
    assert margins.loc["FY2026", "Net margin"] == pytest.approx(0.12)
    assert margins.loc["FY2024", "Operating margin"] == pytest.approx(0.2)


def test_trend_rejects_bad_frequency():
    with pytest.raises(ValueError):
        statement_trend(standard(), ["Revenue"], "monthly")


# --------------------------------------------------------------------------- #
# Data service and cache
# --------------------------------------------------------------------------- #
class CountingProvider(FundamentalsProvider):
    name = "counting"

    def __init__(self):
        self.calls = 0

    def fetch(self, symbol):
        self.calls += 1
        return dict(INFO), {"income_annual": INCOME, "balance_annual": BALANCE,
                            "income_quarterly": pd.DataFrame(),
                            "balance_quarterly": pd.DataFrame(),
                            "cashflow_annual": CASHFLOW, "cashflow_quarterly": pd.DataFrame()}


def test_service_caches_on_disk_and_round_trips_statements(tmp_path):
    provider = CountingProvider()
    service = FundamentalDataService(provider, FundamentalsCache(tmp_path))
    first = service.get("TEST")
    second = service.get("TEST")
    assert provider.calls == 1
    assert not first.from_cache and second.from_cache
    assert second.symbol == "TEST.NS"
    pd.testing.assert_frame_equal(second.statement("income_annual"),
                                  first.statement("income_annual"), check_freq=False,
                                  check_names=False)
    assert second.info["longName"] == "Test Industries"
    assert second.statement("cashflow_quarterly").empty


def test_service_refetches_after_ttl(tmp_path):
    provider = CountingProvider()
    service = FundamentalDataService(provider, FundamentalsCache(tmp_path), ttl_seconds=-1)
    service.get("TEST")
    service.get("TEST")
    assert provider.calls == 2


def test_service_rejects_indices_and_bad_symbols(tmp_path):
    service = FundamentalDataService(CountingProvider(), FundamentalsCache(tmp_path))
    with pytest.raises(DataUnavailableError):
        service.get("^NSEI")
    with pytest.raises(InvalidTickerError):
        service.get("not a ticker!")


def test_sample_company_is_synthetic_consistent_and_never_cached(tmp_path):
    service = FundamentalDataService(SampleFundamentalsProvider(), FundamentalsCache(tmp_path))
    f = service.get("RELIANCE")
    assert f.synthetic and "synthetic" in f.info["longName"]
    assert not any(tmp_path.iterdir())
    again = service.get("RELIANCE")
    pd.testing.assert_frame_equal(f.statement("income_annual"), again.statement("income_annual"))
    r = analyze(f)
    assert all(m.available for m in r.profitability)
    assert any("Synthetic" in n for n in r.notes)
    with pytest.raises(InvalidTickerError):
        service.get("INVALIDXYZ")


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #
def test_single_series_bar_chart_marks_losses():
    table = pd.DataFrame({"Net income": [5e8, -2e8]}, index=["FY2025", "FY2026"])
    fig = financials_bar_chart(table, LIGHT, "Net profit")
    bar = fig.data[0]
    assert list(bar.y) == [50.0, -20.0]                       # Rs crore
    assert bar.marker.color[1] == LIGHT.down and bar.marker.color[0] == LIGHT.primary
    assert bar.customdata[1] == "loss"                        # not colour alone


def test_chart_builders_refuse_empty_tables():
    with pytest.raises(ValueError):
        financials_bar_chart(pd.DataFrame(), LIGHT)
    with pytest.raises(ValueError):
        margin_chart(pd.DataFrame(), LIGHT)


def test_margin_chart_has_one_line_per_margin():
    fig = margin_chart(margin_trend(standard()), LIGHT)
    assert {t.name for t in fig.data} == {"Operating margin", "Net margin"}


# --------------------------------------------------------------------------- #
# Page (offline, sample data)
# --------------------------------------------------------------------------- #
@pytest.fixture
def sample_mode(monkeypatch):
    monkeypatch.setenv(DATA_SOURCE_ENV_VAR, "sample")
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def run_stock_page(ticker: str) -> AppTest:
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"),
                           default_timeout=60)
    at.session_state["ticker"] = ticker
    at.run()
    at.switch_page("pages/stock_analysis.py").run()
    return at


def test_stock_page_has_fundamentals_tabs(sample_mode):
    at = run_stock_page("RELIANCE.NS")
    assert not at.exception and not at.error
    labels = [t.label for t in at.tabs]
    for name in ("Overview", "Technical analysis", "Fundamentals", "Financial statements",
                 "Valuation"):
        assert name in labels
    assert any(m.label == "Return on equity" for m in at.metric)


def test_index_page_explains_missing_fundamentals(sample_mode):
    at = run_stock_page("^NSEI")
    assert not at.exception and not at.error
    assert any("Indices have no company financials" in i.value for i in at.info)


# --------------------------------------------------------------------------- #
# Live Yahoo data (pytest -m network)
# --------------------------------------------------------------------------- #
@pytest.mark.network
def test_yahoo_fundamentals_for_an_it_company_and_a_bank(tmp_path):
    from data.fundamental_data import YFinanceFundamentalsProvider

    service = FundamentalDataService(YFinanceFundamentalsProvider(), FundamentalsCache(tmp_path))
    tcs = analyze(service.get("TCS"))
    assert not tcs.is_financial
    assert tcs.metric("roe").available and tcs.metric("revenue_growth").available
    assert tcs.latest_annual is not None and tcs.latest_annual.month == 3
    bank = analyze(service.get("HDFCBANK"))
    assert bank.is_financial and not bank.metric("current_ratio").available
