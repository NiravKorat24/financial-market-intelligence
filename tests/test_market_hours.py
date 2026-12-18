"""
Tests for NSE market hours and the handling of unfinished (live) bars.

Every test passes a fixed "now", so the results do not depend on when you run
them. Reference week: Monday 2026-12-14 to Friday 2026-12-18; 19-20 Dec is a
weekend. Times are India time (IST) unless they say otherwise.
"""

import pandas as pd
import pytest

from data.cache import DiskCache
from data.data_cleaning import split_incomplete_bar
from data.market_data import MarketDataService
from tests.test_data_layer import FakeProvider, make_raw
from utils.market_hours import (
    bar_final_time,
    is_bar_complete,
    is_market_open,
    last_market_close,
    last_settled_close,
    to_ist,
)


def ist(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz="Asia/Kolkata")


# --------------------------------------------------------------------------- #
# Market hours
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("moment, expected", [
    ("2026-12-18 09:14", False),   # Friday, one minute before the open
    ("2026-12-18 09:15", True),    # open
    ("2026-12-18 11:10", True),
    ("2026-12-18 15:29", True),
    ("2026-12-18 15:30", False),   # closed exactly at 15:30
    ("2026-12-19 11:00", False),   # Saturday
    ("2026-12-20 11:00", False),   # Sunday
])
def test_is_market_open(moment, expected):
    assert is_market_open(ist(moment)) is expected


def test_to_ist_converts_other_timezones_and_assumes_naive_is_ist():
    # 05:40 UTC is 11:10 in India (UTC+5:30).
    assert to_ist(pd.Timestamp("2026-12-18 05:40", tz="UTC")) == ist("2026-12-18 11:10")
    assert to_ist(pd.Timestamp("2026-12-18 11:10")) == ist("2026-12-18 11:10")


@pytest.mark.parametrize("moment, expected", [
    ("2026-12-18 16:00", "2026-12-18 15:30"),   # after Friday's close
    ("2026-12-18 11:00", "2026-12-17 15:30"),   # during Friday: Thursday's close
    ("2026-12-19 12:00", "2026-12-18 15:30"),   # Saturday: Friday's close
    ("2026-12-21 09:00", "2026-12-18 15:30"),   # Monday before the open: Friday
])
def test_last_market_close(moment, expected):
    assert last_market_close(ist(moment)) == ist(expected)


def test_last_settled_close_waits_for_settle_time():
    # 15:45 is after the close but before 16:00, so Thursday's close is the
    # last *settled* one.
    assert last_settled_close(ist("2026-12-18 15:45")) == ist("2026-12-17 16:00")
    assert last_settled_close(ist("2026-12-18 16:05")) == ist("2026-12-18 16:00")


def test_bar_final_time_daily_and_weekly():
    assert bar_final_time(pd.Timestamp("2026-12-18"), "1d") == ist("2026-12-18 16:00")
    # Weekly bar dated Monday 14th is final after Friday 18th's close.
    assert bar_final_time(pd.Timestamp("2026-12-14"), "1wk") == ist("2026-12-18 16:00")
    # Even if Yahoo dated a weekly bar mid-week, it still ends on that Friday.
    assert bar_final_time(pd.Timestamp("2026-12-16"), "1wk") == ist("2026-12-18 16:00")
    with pytest.raises(ValueError):
        bar_final_time(pd.Timestamp("2026-12-18"), "1h")


@pytest.mark.parametrize("bar, interval, moment, expected", [
    ("2026-12-18", "1d", "2026-12-18 11:10", False),   # today, market open
    ("2026-12-18", "1d", "2026-12-18 15:45", False),   # closed, not settled yet
    ("2026-12-18", "1d", "2026-12-18 16:00", True),
    ("2026-12-17", "1d", "2026-12-18 11:10", True),    # yesterday is finished
    ("2026-12-14", "1wk", "2026-12-17 18:00", False),  # Thursday evening
    ("2026-12-14", "1wk", "2026-12-19 10:00", True),   # Saturday
])
def test_is_bar_complete(bar, interval, moment, expected):
    assert is_bar_complete(pd.Timestamp(bar), interval, ist(moment)) is expected


# --------------------------------------------------------------------------- #
# split_incomplete_bar
# --------------------------------------------------------------------------- #
DAILY = pd.DataFrame(
    {"Close": [100.0, 101.0, 102.0]},
    index=pd.DatetimeIndex(["2026-12-16", "2026-12-17", "2026-12-18"], name="Date"),
)


def test_split_removes_todays_bar_during_market_hours():
    finished, incomplete = split_incomplete_bar(DAILY, "1d", ist("2026-12-18 11:10"))
    assert incomplete == pd.Timestamp("2026-12-18")
    assert list(finished.index.strftime("%m-%d")) == ["12-16", "12-17"]
    assert len(DAILY) == 3                     # input untouched


def test_split_keeps_everything_after_the_close():
    finished, incomplete = split_incomplete_bar(DAILY, "1d", ist("2026-12-18 17:00"))
    assert incomplete is None
    assert len(finished) == 3


def test_split_handles_empty_frames():
    finished, incomplete = split_incomplete_bar(DAILY.iloc[:0], "1d", ist("2026-12-18 11:10"))
    assert finished.empty and incomplete is None


# --------------------------------------------------------------------------- #
# MarketDataService with a fake clock
# --------------------------------------------------------------------------- #
ROWS = [
    ("2026-12-16", 100, 105, 99, 104, 104, 1000),
    ("2026-12-17", 104, 106, 102, 105, 105, 1200),
    ("2026-12-18", 105, 107, 101, 106, 106, 300),     # forming during the session
]


def service(tmp_path, moment, use_cache=False):
    provider = FakeProvider(make_raw(ROWS))
    svc = MarketDataService(provider, DiskCache(tmp_path), use_cache=use_cache,
                            clock=lambda: ist(moment))
    return svc, provider


def test_service_leaves_out_live_bar_by_default(tmp_path):
    svc, _ = service(tmp_path, "2026-12-18 11:10")
    result = svc.get_price_history("TEST", "1mo", "1d")
    assert result.end == pd.Timestamp("2026-12-17")
    assert result.incomplete_bar == pd.Timestamp("2026-12-18")
    assert result.includes_incomplete_bar is False
    assert any("left out" in note for note in result.cleaning.notes)


def test_service_can_include_live_bar_and_flags_it(tmp_path):
    svc, _ = service(tmp_path, "2026-12-18 11:10")
    result = svc.get_price_history("TEST", "1mo", "1d", include_incomplete=True)
    assert result.end == pd.Timestamp("2026-12-18")
    assert result.includes_incomplete_bar is True


def test_service_keeps_all_bars_after_settle(tmp_path):
    svc, _ = service(tmp_path, "2026-12-18 18:00")
    result = svc.get_price_history("TEST", "1mo", "1d")
    assert result.end == pd.Timestamp("2026-12-18")
    assert result.incomplete_bar is None
    assert result.cleaning.notes == []


def test_cache_saved_during_session_is_stale_after_close(tmp_path):
    # Real "now" is used for file times, so pretend the clock is far in the
    # future: the file was clearly written before that day's settled close.
    svc, provider = service(tmp_path, "2026-12-18 11:10", use_cache=True)
    svc.get_price_history("TEST", "1mo", "1d")
    svc.get_price_history("TEST", "1mo", "1d")
    assert provider.calls == 1                 # same session: cache reused

    later = MarketDataService(provider, DiskCache(tmp_path),
                              clock=lambda: pd.Timestamp.now(tz="Asia/Kolkata")
                              + pd.Timedelta(days=7))
    later.get_price_history("TEST", "1mo", "1d")
    assert provider.calls == 2                 # a close happened since: re-download


def test_cache_get_respects_saved_after(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("X.NS", "1mo", "1d", DAILY)
    assert cache.get("X.NS", "1mo", "1d", 3600) is not None
    future = pd.Timestamp.now().timestamp() + 60
    assert cache.get("X.NS", "1mo", "1d", 3600, saved_after=future) is None
