"""
Offline dashboard tests (Phase 6).

These run every page of the real app with Streamlit's AppTest, like the
network tests in test_dashboard.py, but with FMI_DATA_SOURCE=sample so the
prices come from data/sample_provider.py instead of Yahoo. That makes them:

* runnable without internet (and on GitHub Actions, where Yahoo often
  blocks cloud servers),
* repeatable: the made-up prices are the same on every run.

They check that pages render without errors and show the parts we expect.
The maths itself is tested against hand-worked numbers in the other files.
"""

from pathlib import Path

import pytest
import streamlit as st

from utils.config import DATA_SOURCE_ENV_VAR, PERIODS

APP = str(Path(__file__).resolve().parent.parent / "app.py")
PAGES = ["pages/home.py", "pages/stock_analysis.py", "pages/risk_returns.py",
         "pages/compare.py"]


@pytest.fixture(autouse=True)
def sample_data(monkeypatch):
    """Switch the app to sample data and start every test with empty caches."""
    monkeypatch.setenv(DATA_SOURCE_ENV_VAR, "sample")
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()


def run_page(page: str, **state):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP, default_timeout=60)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    if page != PAGES[0]:
        at.switch_page(page)
        at.run()
    return at


def assert_no_errors(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("interval_label", ["Daily", "Weekly"])
def test_every_page_runs(page, interval_label):
    at = run_page(page, interval_label=interval_label)
    assert_no_errors(at)
    assert at.title, "every page has a title"


@pytest.mark.parametrize("period_label", list(PERIODS))
def test_stock_analysis_works_for_every_period(period_label):
    # 1 Month daily is the shortest history; 5 Years weekly the longest.
    at = run_page("pages/stock_analysis.py", period_label=period_label)
    assert_no_errors(at)


def test_sample_mode_is_announced_in_sidebar():
    at = run_page(PAGES[0])
    assert any("Sample data mode" in w.value for w in at.sidebar.warning)


def test_home_shows_nifty_metrics():
    at = run_page(PAGES[0])
    labels = [m.label for m in at.metric]
    assert any(label.startswith("Close on") for label in labels)
    assert "Range in this period" in labels


def test_risk_page_shows_five_headline_metrics():
    at = run_page("pages/risk_returns.py")
    assert [m.label for m in at.metric] == [
        "Total return", "CAGR", "Volatility (annual)", "Sharpe ratio", "Max drawdown"]


def test_unknown_ticker_shows_friendly_error():
    # Same as typing a symbol into the box (AppTest can only pick listed options).
    at = run_page("pages/stock_analysis.py", ticker="INVALIDXYZ")
    assert not at.exception
    assert at.error and "Could not load" in at.error[0].value


def test_compare_page_with_two_stocks_and_no_benchmark():
    at = run_page("pages/compare.py")
    at.multiselect[0].set_value(["TCS", "INFY"]).run()
    at.toggle[-1].set_value(False).run()
    assert_no_errors(at)
