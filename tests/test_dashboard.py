"""
Tests for the Streamlit dashboard.

The offline test checks a helper. The network tests run every page of the
real app with Streamlit's testing tool (AppTest), which executes the scripts
without a browser, and fail if any page raises an error.

    pytest tests/test_dashboard.py              # all, needs internet
    pytest -m "not network"                     # skip the live ones
"""

from pathlib import Path

import pandas as pd
import pytest

from dashboard.data import visible_rows


def test_visible_rows_trims_warmup_history():
    full = pd.DataFrame({"x": range(5)}, index=pd.bdate_range("2025-01-01", periods=5))
    shown = visible_rows(full, pd.Timestamp("2025-01-03"))
    assert list(shown["x"]) == [2, 3, 4]


PAGES = ["pages/home.py", "pages/stock_analysis.py", "pages/risk_returns.py",
         "pages/compare.py", "pages/strategy_lab.py"]


def run_page(page: str, **state):
    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app), default_timeout=120)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    if page != PAGES[0]:
        at.switch_page(page)
        at.run()
    return at


@pytest.mark.network
@pytest.mark.parametrize("page", PAGES)
def test_every_page_runs_without_errors(page):
    at = run_page(page)
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.network
@pytest.mark.parametrize("page", PAGES[1:])
def test_pages_run_with_weekly_bars_and_live_bar(page):
    at = run_page(page, interval_label="Weekly", period_label="2 Years",
                  include_incomplete=True)
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.network
def test_short_period_still_works():
    at = run_page("pages/stock_analysis.py", period_label="1 Month")
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]
