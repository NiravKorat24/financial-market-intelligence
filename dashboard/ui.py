"""
Small reusable pieces of the dashboard's user interface.

Pages import these so that the sidebar, error messages and chart display look
and behave the same everywhere.
"""

from collections.abc import Callable
from html import escape
from pathlib import Path
from typing import TypeVar

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.data import data_source, picker_options
from dashboard.style import tone_color
from data.exceptions import MarketDataError
from data.freshness import freshness
from data.market_data import PriceHistory
from data.stock_list import label
from utils.config import (
    DATA_SOURCE_ENV_VAR,
    DEFAULT_INTERVAL,
    DEFAULT_PERIOD,
    INTERVALS,
    MARKET_INDICES,
    NSE_HOLIDAYS_SOURCE,
    PERIODS,
    QUOTE_DELAY_MINUTES,
)
from utils.helpers import normalize_ticker
from utils.market_hours import (
    holiday_calendar_covers,
    holiday_name,
    is_market_open,
    last_market_close,
    now_ist,
)
from visualization.theme import Theme, get_theme

T = TypeVar("T")

ASSETS = Path(__file__).resolve().parent.parent / "assets"

DISCLAIMER = ("Historical analysis for learning only. Not investment advice, and "
              "nothing here predicts future prices.")


# --------------------------------------------------------------------------- #
# Shared settings (sidebar)
# --------------------------------------------------------------------------- #
def sidebar_settings() -> None:
    """
    Period, interval and live-bar controls, drawn once in app.py.

    Each widget has a `key`, so its value lives in st.session_state and every
    page can read it with `settings()`, and it survives switching pages.
    """
    with st.sidebar:
        market_status()
        st.subheader("Settings")
        period_labels = list(PERIODS)
        st.selectbox("Period", period_labels, key="period_label",
                     index=list(PERIODS.values()).index(DEFAULT_PERIOD))
        interval_labels = list(INTERVALS)
        st.radio("Bars", interval_labels, key="interval_label", horizontal=True,
                 index=list(INTERVALS.values()).index(DEFAULT_INTERVAL))
        st.toggle("Include today's unfinished bar", key="include_incomplete", value=False,
                  help="During market hours (09:15 to 15:30 IST) today's bar is still "
                       "forming. It is left out by default so every bar is final. "
                       f"If you include it, its prices are about {QUOTE_DELAY_MINUTES} "
                       "minutes old (Yahoo's NSE quotes are delayed), not live.")
        if data_source() == "sample":
            st.warning("Sample data mode: these prices are made up "
                       f"({DATA_SOURCE_ENV_VAR}=sample), not real market data.")
        st.caption(DISCLAIMER)


def settings() -> tuple[str, str, bool]:
    """(period code, interval code, include live bar) from the sidebar."""
    period = PERIODS[st.session_state.get("period_label", "1 Year")]
    interval = INTERVALS[st.session_state.get("interval_label", "Daily")]
    return period, interval, bool(st.session_state.get("include_incomplete", False))


def market_status_text(now: pd.Timestamp) -> tuple[str, str, str]:
    """
    (dot class, headline, detail) for the sidebar market indicator.

    Kept separate from the Streamlit call so it can be tested at any moment.
    Data here is never called "live": Yahoo's NSE quotes are delayed.
    """
    if is_market_open(now):
        return ("live", "NSE open",
                f"{now:%H:%M} IST · prices delayed ~{QUOTE_DELAY_MINUTES} min")
    close = last_market_close(now)
    holiday = holiday_name(now)
    if holiday and now.weekday() < 5:
        return "", f"NSE closed: {holiday}", f"Last close {close:%a %d %b, %H:%M} IST"
    detail = f"Last close {close:%a %d %b, %H:%M} IST"
    if not holiday_calendar_covers(now):
        detail += f" · no holiday list loaded for {now.year}"
    return "", "NSE closed", detail


def market_status() -> None:
    """NSE open/closed (holidays included), with a pulsing dot while trading."""
    dot, text, note = market_status_text(now_ist())
    st.html(f'<div class="fmi-status" title="Holidays: {escape(NSE_HOLIDAYS_SOURCE)}">'
            f'<span class="fmi-dot {dot}"></span>'
            f"<div><b>{escape(text)}</b><small>{escape(note)}</small></div></div>")


def brand_logo() -> None:
    """App logo at the top of the sidebar (a full wordmark, or the icon when collapsed)."""
    theme = current_theme()
    st.logo(str(ASSETS / f"logo_{theme.name}.svg"), size="large",
            icon_image=str(ASSETS / "logo_icon.svg"))


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
def ticker_picker(label_text: str = "Stock", key: str = "ticker",
                  default: str = "RELIANCE.NS") -> str:
    """
    A searchable list of every NSE stock (and BSE-only stocks and indices).

    Type part of a name or symbol to filter it, e.g. "tata pow". A symbol that
    is not in the list can still be typed in and is used as it is.
    """
    options, names = picker_options()
    current = st.session_state.get(key)
    if current and current not in options:
        # Set by the Find stocks page or typed in earlier: keep it selectable.
        options = [current, *options]
    # The index is only a starting value: once the widget has a value in
    # session_state, passing it again makes Streamlit show a warning.
    start = {} if current else {"index": options.index(default)}
    choice = st.selectbox(label_text, options, key=key, accept_new_options=True,
                          format_func=lambda s: label(s, names), **start,
                          help=f"{len(options):,} stocks and indices. Type a company name "
                               "or symbol to search. '.NS' is added to a typed NSE "
                               "symbol; BSE symbols end in '.BO'.")
    return valid_ticker_or_stop(choice)


def valid_ticker_or_stop(raw: str) -> str:
    try:
        return normalize_ticker(raw)
    except ValueError as exc:
        st.error(str(exc))
        st.stop()


def display_name(ticker: str) -> str:
    """RELIANCE.NS -> RELIANCE, ^NSEI -> NIFTY 50 (for titles and legends)."""
    if ticker in MARKET_INDICES:
        return MARKET_INDICES[ticker]
    return ticker.removesuffix(".NS")


# --------------------------------------------------------------------------- #
# Design-system components
#
# Small building blocks that every page uses, so a new page (for example a
# backtesting or broker page) looks like the others without copying CSS.
# Their styles live in dashboard/style.py. Text is passed through
# html.escape, so a stock name can never break the page's HTML.
# --------------------------------------------------------------------------- #
def page_header(title: str, subtitle: str | None = None, eyebrow: str | None = None) -> None:
    """Title block at the top of a page: small accent label, title, one-line summary."""
    if eyebrow:
        st.html(f'<div class="fmi-eyebrow">{escape(eyebrow)}</div>')
    st.title(title, anchor=False)
    if subtitle:
        st.html(f'<p class="fmi-subtitle">{escape(subtitle)}</p>')


def section(title: str, caption: str | None = None) -> None:
    """A heading that starts a new part of the page, with an optional explanation."""
    note = f"<p>{escape(caption)}</p>" if caption else ""
    st.html(f'<div class="fmi-section"><h3>{escape(title)}</h3>{note}</div>')


def badge_html(text: str, tone: str = "neutral") -> str:
    """
    A small rounded label coloured by meaning: "up", "down", "neutral" or "accent".

    Returned as HTML so it can sit inside other markup; use `badge()` to show it.
    """
    arrow = {"up": "▲ ", "down": "▼ "}.get(tone, "")
    color = tone_color(current_theme(), tone)
    return (f'<span class="fmi-badge" style="color:{color}">'
            f"{arrow}{escape(text)}</span>")


def badge(text: str, tone: str = "neutral") -> None:
    st.html(badge_html(text, tone))


def score_tone(score: float | None, threshold: float = 0.2) -> str:
    """Map a -1..+1 score to a badge tone: clearly positive is up, clearly negative down."""
    if score is None:
        return "neutral"
    if score >= threshold:
        return "up"
    if score <= -threshold:
        return "down"
    return "neutral"


def card(key: str, **kwargs):
    """
    A bordered container styled as a card (surface colour, shadow, hover lift).

    `key` must be unique on the page; it becomes the CSS class st-key-fmi-card-<key>.
    Use it like `with card("trend"): ...`.
    """
    return st.container(border=True, key=f"fmi-card-{key}", **kwargs)


def nav_card(page: str, label: str, icon: str, description: str) -> None:
    """A card that links to another page, with a one-line description."""
    with card(f"nav-{Path(page).stem}", height="stretch"):
        st.page_link(page, label=label, icon=icon)
        st.caption(description)


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #
def current_theme() -> Theme:
    """Chart colours that match Streamlit's light or dark mode."""
    theme_type = getattr(getattr(st.context, "theme", None), "type", None)
    return get_theme(dark=theme_type == "dark")


def show_chart(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", theme=None,
                    config={"displaylogo": False, "scrollZoom": False})


def load_or_stop(loader: Callable[[], T], what: str) -> T:
    """Run a data loader; on a data error show a friendly message and stop the page."""
    try:
        with st.spinner(f"Loading {what}..."):
            return loader()
    except MarketDataError as exc:
        st.error(f"Could not load {what}: {exc}")
        st.stop()


def freshness_line(history: PriceHistory) -> None:
    """One line saying what kind of data this is, how old, and where it came from."""
    info = freshness(history)
    st.html(f'<div class="fmi-freshness">{badge_html(info.label, info.tone)}'
            f"<small>{escape(info.text().split(' · ', 1)[1])}</small></div>")


def data_notes(history: PriceHistory) -> None:
    """Freshness, the period covered, and anything the cleaning step changed."""
    freshness_line(history)
    st.caption(f"{history.ticker} · {history.start:%d %b %Y} to {history.end:%d %b %Y} · "
               f"{len(history.data)} bars")
    if history.includes_incomplete_bar:
        st.warning(f"The last bar ({history.incomplete_bar:%d %b}) is still forming and its "
                   f"prices are delayed about {QUOTE_DELAY_MINUTES} minutes: its close, "
                   "volume and indicators will change until the market closes.")
    for note in history.cleaning.notes:
        if "still forming" in note and history.includes_incomplete_bar:
            continue
        st.caption(note)


def download_button(table: pd.DataFrame, filename: str, label: str = "Download CSV") -> None:
    st.download_button(label, table.to_csv().encode("utf-8"), file_name=filename,
                       mime="text/csv")
