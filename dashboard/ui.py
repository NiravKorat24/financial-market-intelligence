"""
Small reusable pieces of the dashboard's user interface.

Pages import these so that the sidebar, error messages and chart display look
and behave the same everywhere.
"""

from collections.abc import Callable
from typing import TypeVar

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.data import data_source, picker_options
from data.exceptions import MarketDataError
from data.market_data import PriceHistory
from data.stock_list import label
from utils.config import (
    DATA_SOURCE_ENV_VAR,
    DEFAULT_INTERVAL,
    DEFAULT_PERIOD,
    INTERVALS,
    MARKET_INDICES,
    PERIODS,
)
from utils.helpers import normalize_ticker
from utils.market_hours import is_market_open, last_market_close, now_ist
from visualization.theme import Theme, get_theme

T = TypeVar("T")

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
        st.header("Settings")
        period_labels = list(PERIODS)
        st.selectbox("Period", period_labels, key="period_label",
                     index=list(PERIODS.values()).index(DEFAULT_PERIOD))
        interval_labels = list(INTERVALS)
        st.radio("Bars", interval_labels, key="interval_label", horizontal=True,
                 index=list(INTERVALS.values()).index(DEFAULT_INTERVAL))
        st.toggle("Include today's live bar", key="include_incomplete", value=False,
                  help="During market hours (09:15 to 15:30 IST) today's bar is still "
                       "forming. It is left out by default so every bar is final.")
        market_status()
        if data_source() == "sample":
            st.warning("Sample data mode: these prices are made up "
                       f"({DATA_SOURCE_ENV_VAR}=sample), not real market data.")
        st.caption(DISCLAIMER)


def settings() -> tuple[str, str, bool]:
    """(period code, interval code, include live bar) from the sidebar."""
    period = PERIODS[st.session_state.get("period_label", "1 Year")]
    interval = INTERVALS[st.session_state.get("interval_label", "Daily")]
    return period, interval, bool(st.session_state.get("include_incomplete", False))


def market_status() -> None:
    now = now_ist()
    if is_market_open(now):
        st.markdown(f"**NSE open** · {now:%H:%M} IST")
    else:
        close = last_market_close(now)
        st.markdown(f"**NSE closed** · {now:%H:%M} IST  \nLast close {close:%a %d %b, %H:%M}")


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


def data_notes(history: PriceHistory) -> None:
    """Where the data came from and anything the cleaning step changed."""
    source = "cache" if history.from_cache else history.source
    st.caption(f"{history.ticker} · {history.start:%d %b %Y} to {history.end:%d %b %Y} · "
               f"{len(history.data)} bars · from {source}")
    if history.includes_incomplete_bar:
        st.warning(f"The last bar ({history.incomplete_bar:%d %b}) is still forming: "
                   "its close, volume and indicators will change until the market closes.")
    for note in history.cleaning.notes:
        if "still forming" in note and history.includes_incomplete_bar:
            continue
        st.caption(note)


def download_button(table: pd.DataFrame, filename: str, label: str = "Download CSV") -> None:
    st.download_button(label, table.to_csv().encode("utf-8"), file_name=filename,
                       mime="text/csv")
