"""
Tests for the Stage 1 accuracy and freshness fixes:

- NSE holidays in the market clock (closed on Christmas, weekly bars that end
  on a Thursday when Friday is a holiday).
- "Delayed", never "live", in the market status.
- A cached download keeps the time it was really downloaded.
- Freshness labels: end-of-day, delayed, synthetic.
- Dated NSE transaction fees, the liquidity warning and the value of an open
  trade after the costs of selling it.

All offline: pytest tests/test_accuracy_stage1.py -v
"""

import os
import time

import pandas as pd
import pytest

from analysis.backtest import CostModel, CostSchedule, backtest_metrics, run_backtest
from dashboard.ui import market_status_text
from data.cache import DiskCache
from data.freshness import freshness
from data.market_data import MarketDataService
from data.sample_provider import SampleDataProvider
from tests.test_data_layer import GOOD_ROWS, FakeProvider, make_raw
from utils import config
from utils.market_hours import (
    bar_final_time,
    holiday_calendar_covers,
    holiday_name,
    is_market_open,
    is_trading_day,
    last_market_close,
)

IST = "Asia/Kolkata"


def ist(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz=IST)


# --------------------------------------------------------------------------- #
# Holidays
# --------------------------------------------------------------------------- #
def test_christmas_2026_is_a_holiday_not_a_trading_day():
    assert holiday_name(ist("2026-12-25 11:00")) == "Christmas"
    assert not is_trading_day(ist("2026-12-25 11:00"))
    assert not is_market_open(ist("2026-12-25 11:00"))
    assert is_market_open(ist("2026-12-24 11:00"))       # the day before is normal


def test_last_close_skips_holidays_and_weekends():
    # Christmas (Friday 25 Dec) then a weekend: Monday morning's last close is Thursday.
    assert last_market_close(ist("2026-12-25 12:00")) == ist("2026-12-24 15:30")
    assert last_market_close(ist("2026-12-28 09:00")) == ist("2026-12-24 15:30")


def test_weekly_bar_ends_on_thursday_when_friday_is_a_holiday():
    # Week of 30 Mar 2026: Good Friday is 3 Apr, so the week closes Thursday 2 Apr.
    assert bar_final_time(pd.Timestamp("2026-03-30"), "1wk") == ist("2026-04-02 16:00")
    # A normal week still ends on Friday.
    assert bar_final_time(pd.Timestamp("2026-12-14"), "1wk") == ist("2026-12-18 16:00")


def test_holiday_list_coverage_is_reported():
    assert holiday_calendar_covers(ist("2026-06-01"))
    assert not holiday_calendar_covers(ist("2027-06-01"))


def test_every_listed_holiday_is_a_weekday_in_a_covered_year():
    for day in config.NSE_HOLIDAYS:
        stamp = pd.Timestamp(day)
        assert stamp.weekday() < 5, day
        assert stamp.year in config.NSE_HOLIDAY_YEARS


# --------------------------------------------------------------------------- #
# Market status wording
# --------------------------------------------------------------------------- #
def test_open_market_says_delayed_not_live():
    dot, text, note = market_status_text(ist("2026-12-18 11:10"))
    assert text == "NSE open"
    assert "delayed" in note and "live" not in note.lower()


def test_holiday_status_names_the_holiday():
    _, text, note = market_status_text(ist("2026-12-25 11:00"))
    assert text == "NSE closed: Christmas"
    assert "Thu 24 Dec" in note


def test_status_warns_when_no_holiday_list_for_the_year():
    _, text, note = market_status_text(ist("2027-01-05 18:00"))
    assert text == "NSE closed"
    assert "no holiday list loaded for 2027" in note


# --------------------------------------------------------------------------- #
# Retrieved time and freshness
# --------------------------------------------------------------------------- #
def test_cached_data_keeps_its_real_download_time(tmp_path):
    service = MarketDataService(FakeProvider(make_raw(GOOD_ROWS)), DiskCache(tmp_path),
                                clock=lambda: pd.Timestamp.now(tz=IST))
    service.get_price_history("RELIANCE", "1mo", "1d")
    # Pretend the file was written 2 minutes ago (still fresh for the cache).
    path = next(tmp_path.glob("*.parquet"))
    two_minutes_ago = time.time() - 120
    os.utime(path, (two_minutes_ago, two_minutes_ago))
    # Make sure the cache treats it as fresh: saved after the last settled close.
    service.clock = lambda: pd.Timestamp(two_minutes_ago + 60, unit="s", tz="UTC")

    cached = service.get_price_history("RELIANCE", "1mo", "1d")

    assert cached.from_cache
    written = pd.Timestamp(two_minutes_ago, unit="s", tz="UTC")
    assert abs(pd.Timestamp(cached.retrieved_at) - written) < pd.Timedelta(seconds=1)


def test_fresh_download_time_comes_from_the_clock(tmp_path):
    moment = ist("2026-12-18 17:00")
    service = MarketDataService(FakeProvider(make_raw(GOOD_ROWS)), DiskCache(tmp_path),
                                use_cache=False, clock=lambda: moment)
    result = service.get_price_history("RELIANCE", "1mo", "1d")
    assert pd.Timestamp(result.retrieved_at) == moment


def test_freshness_end_of_day_from_cache(tmp_path):
    service = MarketDataService(FakeProvider(make_raw(GOOD_ROWS)), DiskCache(tmp_path),
                                use_cache=False, clock=lambda: ist("2026-12-18 17:05"))
    result = service.get_price_history("RELIANCE", "1mo", "1d")
    result.from_cache = True
    info = freshness(result)
    assert info.kind == "end-of-day" and info.tone == "neutral"
    assert info.text() == ("End-of-day · last bar 03 Jan 2024 · fetched 18 Dec, 17:05 IST"
                           " · fake (cached)")


def test_freshness_delayed_when_unfinished_bar_is_included(tmp_path):
    rows = [("2026-12-16", 100, 105, 99, 104, 104, 1000),
            ("2026-12-17", 104, 106, 102, 105, 105, 1200),
            ("2026-12-18", 105, 107, 101, 106, 106, 300)]
    service = MarketDataService(FakeProvider(make_raw(rows)), DiskCache(tmp_path),
                                use_cache=False, clock=lambda: ist("2026-12-18 11:10"))
    live = service.get_price_history("RELIANCE", "1mo", "1d", include_incomplete=True)
    assert live.data_kind == "delayed"
    assert freshness(live).label == "Delayed ~15 min"
    finished = service.get_price_history("RELIANCE", "1mo", "1d")
    assert finished.data_kind == "end-of-day"


def test_sample_data_is_labelled_synthetic():
    service = MarketDataService(SampleDataProvider(), use_cache=False)
    result = service.get_price_history("RELIANCE", "3mo", "1d")
    assert result.synthetic and result.data_kind == "synthetic"
    assert freshness(result).source == "Sample data (synthetic)"


# --------------------------------------------------------------------------- #
# Dated charges
# --------------------------------------------------------------------------- #
def test_cost_schedule_uses_the_fee_in_force_on_the_trade_date():
    schedule = CostSchedule()
    assert schedule.on(pd.Timestamp("2024-06-03")).exchange_rate == 0.0000322
    assert schedule.on(pd.Timestamp("2025-06-02")).exchange_rate == 0.0000297
    assert schedule.on(pd.Timestamp("2026-03-01")).exchange_rate == 0.0000307
    assert not schedule.before_first
    assert schedule.on(pd.Timestamp("2020-01-01")).exchange_rate == 0.0000325
    assert schedule.before_first


def test_todays_rate_matches_the_last_schedule_entry():
    assert config.NSE_DELIVERY_CHARGES["exchange_rate"] == config.NSE_TRANSACTION_FEE_HISTORY[-1][1]
    assert CostSchedule().table()["NSE fee (%)"].iloc[-1] == pytest.approx(0.00307)


def test_schedule_keeps_brokerage_settings():
    model = CostSchedule(brokerage_rate=0.003, brokerage_cap=20).on(pd.Timestamp("2025-01-01"))
    assert model.brokerage_rate == 0.003 and model.brokerage_cap == 20


def test_schedule_needs_history():
    with pytest.raises(ValueError):
        CostSchedule(history=())


def prices(opens, start, volume=1_000_000):
    idx = pd.bdate_range(start, periods=len(opens))
    df = pd.DataFrame({"Open": opens, "Close": opens}, index=idx, dtype=float)
    df["High"], df["Low"], df["Volume"] = df["Open"], df["Open"], volume
    return df


def test_backtest_charges_the_2024_fee_on_a_2024_trade():
    df = prices([100.0] * 6, "2024-06-03")
    pos = pd.Series([1, 1, 0, 0, 0, 0], index=df.index)
    dated = run_backtest(df, pos, 100_000, CostSchedule(), 0.0)
    today = run_backtest(df, pos, 100_000, CostModel(), 0.0)
    # Same trade: the NSE fee in June 2024 was 0.00322%, higher than today's 0.00307%.
    assert dated.total_costs > today.total_costs
    old = CostModel(exchange_rate=0.0000322)
    shares = dated.trades["Shares"].iloc[0]
    expected = old.cost("buy", shares * 100) + old.cost("sell", shares * 100)
    assert dated.total_costs == pytest.approx(expected)


def test_backtest_notes_trades_before_the_fee_history():
    df = prices([100.0] * 4, "2022-01-03")
    pos = pd.Series([1, 0, 0, 0], index=df.index)
    result = run_backtest(df, pos, 100_000, CostSchedule(), 0.0)
    assert any("earliest NSE fee" in note for note in result.notes)


# --------------------------------------------------------------------------- #
# Liquidity and open trades
# --------------------------------------------------------------------------- #
def test_large_orders_are_flagged():
    df = prices([100.0] * 5, "2025-01-01", volume=1_000)   # 1,000 shares a day
    pos = pd.Series([1, 1, 0, 0, 0], index=df.index)
    result = run_backtest(df, pos, 100_000, CostModel.free(), 0.0)
    # ~1,000 shares is far above 5% of 1,000 = 50, on the buy and the sell.
    assert result.large_orders == 2
    assert any("traded volume" in note for note in result.notes)


def test_small_orders_are_not_flagged():
    df = prices([100.0] * 5, "2025-01-01", volume=10_000_000)
    pos = pd.Series([1, 1, 0, 0, 0], index=df.index)
    assert run_backtest(df, pos, 100_000, CostModel.free(), 0.0).large_orders == 0


def test_open_trade_net_value_subtracts_selling_costs():
    df = prices([100.0, 100.0, 110.0, 120.0], "2025-01-01")
    pos = pd.Series(1, index=df.index)
    result = run_backtest(df, pos, 100_000, CostModel(), 0.0)
    shares = int(result.equity["Shares"].iloc[-1])
    sell_cost = CostModel().cost("sell", shares * 120.0)
    assert result.exit_costs_if_sold == pytest.approx(sell_cost)
    assert result.final_value_net == pytest.approx(result.final_value - sell_cost)
    metrics = backtest_metrics(result)
    assert metrics["final_value_net"] == pytest.approx(result.final_value_net)


def test_closed_account_has_no_exit_costs():
    df = prices([100.0, 100.0, 110.0, 120.0], "2025-01-01")
    pos = pd.Series([1, 0, 0, 0], index=df.index)
    result = run_backtest(df, pos, 100_000, CostModel(), 0.0)
    assert result.exit_costs_if_sold == 0
    assert result.final_value_net == result.final_value


def test_risk_free_rate_has_a_source_and_date():
    assert 0 < config.RISK_FREE_RATE < 0.2
    assert config.RISK_FREE_RATE_SOURCE
    assert pd.Timestamp(config.RISK_FREE_RATE_AS_OF) <= pd.Timestamp("2026-12-31")
