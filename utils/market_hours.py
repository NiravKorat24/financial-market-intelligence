"""
NSE trading hours: is the market open, and is a price bar finished yet?

Why this matters: if you download daily data at 11:00 on a trading day, Yahoo
includes a bar for *today* that is still forming. Its "Close" is just the
latest trade, its Volume is a fraction of a full day, and its High/Low can
still change. Treat it as a finished day and you get a fake daily return, a
too-small volume bar and indicators that shift every time you refresh.

The same is true of weekly data: until Friday's close, this week's bar is
incomplete.

A bar is **complete** once its trading period has ended and the official close
has had time to settle:

    daily bar dated D   -> complete after D      15:30 IST + BAR_SETTLE_MINUTES
    weekly bar dated W  -> complete after Friday 15:30 IST + BAR_SETTLE_MINUTES
                           of W's week (Yahoo dates weekly bars by Monday)

Holidays: NSE's official holiday list (utils/config.py NSE_HOLIDAYS) is used,
so on Christmas the app says "closed: Christmas", not "open". For a year whose
list is not loaded yet, only weekends are known; `holiday_calendar_covers()`
tells the dashboard to say so. A week whose Friday is a holiday is complete
after Thursday's close.

Every function takes `now` as an argument (default: the real current time) so
the tests can pretend it is any day and time.
"""

from datetime import time

import pandas as pd

from utils.config import (
    BAR_SETTLE_MINUTES,
    MARKET_CLOSE_TIME,
    MARKET_OPEN_TIME,
    MARKET_TIMEZONE,
    NSE_HOLIDAY_YEARS,
    NSE_HOLIDAYS,
)

_OPEN = time.fromisoformat(MARKET_OPEN_TIME)
_CLOSE = time.fromisoformat(MARKET_CLOSE_TIME)


def now_ist() -> pd.Timestamp:
    """The current time in India (timezone-aware)."""
    return pd.Timestamp.now(tz=MARKET_TIMEZONE)


def to_ist(moment: pd.Timestamp | None = None) -> pd.Timestamp:
    """
    Make any timestamp timezone-aware in IST.

    None means "now". A timezone-naive timestamp is assumed to already be IST
    (that is how the data layer stores dates).
    """
    if moment is None:
        return now_ist()
    moment = pd.Timestamp(moment)
    if moment.tzinfo is None:
        return moment.tz_localize(MARKET_TIMEZONE)
    return moment.tz_convert(MARKET_TIMEZONE)


def _at(day: pd.Timestamp, clock: time) -> pd.Timestamp:
    """`day` (any time) moved to the given clock time, in IST."""
    day = to_ist(day).normalize()
    return day + pd.Timedelta(hours=clock.hour, minutes=clock.minute)


def holiday_name(moment: pd.Timestamp | None = None) -> str | None:
    """Name of the NSE holiday on that date, or None if it is not one."""
    return NSE_HOLIDAYS.get(f"{to_ist(moment):%Y-%m-%d}")


def holiday_calendar_covers(moment: pd.Timestamp | None = None) -> bool:
    """True when the official holiday list for that year is loaded."""
    return to_ist(moment).year in NSE_HOLIDAY_YEARS


def is_trading_day(moment: pd.Timestamp | None = None) -> bool:
    """Monday to Friday, and not an NSE holiday in the loaded holiday list."""
    moment = to_ist(moment)
    return moment.weekday() < 5 and holiday_name(moment) is None


def is_market_open(moment: pd.Timestamp | None = None) -> bool:
    """True during the regular session: weekdays 09:15 to 15:30 IST."""
    moment = to_ist(moment)
    return (is_trading_day(moment)
            and _at(moment, _OPEN) <= moment < _at(moment, _CLOSE))


def last_market_close(moment: pd.Timestamp | None = None) -> pd.Timestamp:
    """
    The most recent weekday 15:30 IST at or before `moment`.

    Used by the cache: data saved before this moment may be missing the final
    numbers of the last session, so it should be downloaded again.
    """
    moment = to_ist(moment)
    close = _at(moment, _CLOSE)
    if moment < close:
        close -= pd.Timedelta(days=1)
    while not is_trading_day(close):     # step back over weekends and holidays
        close -= pd.Timedelta(days=1)
    return close


def bar_final_time(bar_date: pd.Timestamp, interval: str) -> pd.Timestamp:
    """When the bar dated `bar_date` becomes final (IST), for "1d" or "1wk"."""
    day = to_ist(bar_date).normalize()
    if interval == "1wk":
        # Move to the Friday of that bar's week (weekday(): Monday 0 ... Friday 4),
        # then back over holidays to the week's last trading day.
        monday = day - pd.Timedelta(days=day.weekday())
        day = monday + pd.Timedelta(days=4)
        while day > monday and not is_trading_day(day):
            day -= pd.Timedelta(days=1)
    elif interval != "1d":
        raise ValueError(f"Unsupported interval '{interval}'. Use '1d' or '1wk'.")
    return _at(day, _CLOSE) + pd.Timedelta(minutes=BAR_SETTLE_MINUTES)


def is_bar_complete(bar_date: pd.Timestamp, interval: str,
                    moment: pd.Timestamp | None = None) -> bool:
    """True once the bar's trading period has ended and its close has settled."""
    return to_ist(moment) >= bar_final_time(bar_date, interval)


def last_settled_close(moment: pd.Timestamp | None = None) -> pd.Timestamp:
    """
    The most recent moment a daily bar became final: last close + settle time.

    Data saved before this moment may hold a bar that was still forming then,
    so the cache treats it as stale.
    """
    settle = pd.Timedelta(minutes=BAR_SETTLE_MINUTES)
    return last_market_close(to_ist(moment) - settle) + settle
