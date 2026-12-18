"""
Data loading for the dashboard, with Streamlit's in-memory cache on top.

Two cache layers work together:

1. `st.cache_data` (this file) keeps results in memory for
   DASHBOARD_CACHE_TTL_SECONDS, so clicking around the app is instant.
2. The Parquet disk cache from Phase 1 sits underneath, so restarting the app
   does not download everything again.

The functions here return the same objects the analysis modules already use
(PriceHistory, DataFrames), so the pages stay short.
"""

import os
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from analysis.technical import add_indicators
from analysis.trend import TrendSummary, assess_trend
from data.fundamental_data import (
    CompanyFundamentals,
    FundamentalDataService,
    SampleFundamentalsProvider,
)
from data.market_data import MarketDataService, PriceHistory
from data.sample_provider import SampleDataProvider
from data.stock_list import StockList, load_stock_list, refresh_stock_list
from utils.config import (
    DASHBOARD_CACHE_TTL_SECONDS,
    DATA_SOURCE_ENV_VAR,
    INDICATOR_WARMUP_PERIOD,
    POPULAR_TICKERS,
)
from utils.helpers import normalize_ticker


def data_source() -> str:
    """'sample' when FMI_DATA_SOURCE=sample is set, otherwise 'yahoo'."""
    value = os.environ.get(DATA_SOURCE_ENV_VAR, "yahoo").strip().lower()
    return "sample" if value == "sample" else "yahoo"


def _service(source: str = "yahoo") -> MarketDataService:
    """
    A data service for one load. Building it is cheap: the real caching is
    st.cache_data below plus the Parquet disk cache.

    Not wrapped in st.cache_resource on purpose. When any .py file of the app
    changes (e.g. Streamlit Cloud pulls a new commit), Streamlit re-imports our
    modules, so PriceHistory becomes a new class. A service kept alive across
    that reload would still build objects of the OLD class, and st.cache_data
    then fails to pickle them ("PicklingError ... not the same object"), which
    broke every page of the deployed app until a reboot.
    """
    if source == "sample":
        # Made-up prices, never written to the disk cache so they can't be
        # mistaken for real data later.
        return MarketDataService(provider=SampleDataProvider(), use_cache=False)
    return MarketDataService()


@st.cache_data(ttl=DASHBOARD_CACHE_TTL_SECONDS, show_spinner=False)
def load_history(ticker: str, period: str, interval: str,
                 include_incomplete: bool = False) -> PriceHistory:
    """One stock's clean price history. Raises MarketDataError on failure."""
    return _service(data_source()).get_price_history(ticker, period, interval,
                                        include_incomplete=include_incomplete)


@st.cache_data(ttl=DASHBOARD_CACHE_TTL_SECONDS, show_spinner=False)
def load_many(tickers: tuple[str, ...], period: str, interval: str,
              include_incomplete: bool = False
              ) -> tuple[dict[str, PriceHistory], dict[str, str]]:
    """Several stocks; a bad ticker goes into the errors dict instead of failing."""
    return _service(data_source()).get_multiple(list(tickers), period, interval,
                                   include_incomplete=include_incomplete)


@st.cache_data(ttl=DASHBOARD_CACHE_TTL_SECONDS, show_spinner=False)
def load_fundamentals(symbol: str) -> CompanyFundamentals:
    """
    One company's profile and statements. Raises MarketDataError on failure.

    Sample mode uses a made-up company (never cached to disk). Real data is
    cached on disk for a day by FundamentalDataService.
    """
    if data_source() == "sample":
        return FundamentalDataService(SampleFundamentalsProvider()).get(symbol)
    return FundamentalDataService().get(symbol)


@dataclass
class IndicatorView:
    """Indicators computed on a long history, trimmed to the period on screen."""

    table: pd.DataFrame          # rows inside the chosen period only
    trend: TrendSummary          # trend reading on the latest bar
    warmup_period: str           # how much history the indicators were computed on


def visible_rows(full: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    """Rows from `start` onwards: the part of a longer table that is on screen."""
    return full.loc[full.index >= start]


@st.cache_data(ttl=DASHBOARD_CACHE_TTL_SECONDS, show_spinner=False)
def load_indicators(ticker: str, period: str, interval: str,
                    include_incomplete: bool = False) -> IndicatorView:
    """
    Indicators for the chosen period, with enough earlier history that the SMA
    200 and friends already have values on the first visible bar.
    """
    view = load_history(ticker, period, interval, include_incomplete)
    warmup = INDICATOR_WARMUP_PERIOD[interval][period]
    long = load_history(ticker, warmup, interval, include_incomplete)
    full = add_indicators(long.data)
    return IndicatorView(visible_rows(full, view.start), assess_trend(full, long.ticker), warmup)


# --------------------------------------------------------------------------- #
# The list of every stock (pickers and the Find stocks page)
# --------------------------------------------------------------------------- #
@st.cache_data(show_spinner=False)
def load_stocks() -> StockList:
    """Every NSE stock plus BSE-only stocks, read from disk once per app."""
    return load_stock_list()


def refresh_stocks() -> StockList:
    """Download a fresh list from Yahoo and make every page use it."""
    stocks = refresh_stock_list()
    load_stocks.clear()
    picker_options.clear()
    return stocks


@st.cache_data(show_spinner=False)
def picker_options() -> tuple[list[str], dict[str, str]]:
    """
    (symbols in picker order, symbol -> company name).

    Order: the popular stocks first, then the indices, then everything else
    from the largest company to the smallest, so the most likely choices are
    at the top before you type anything.
    """
    stocks = load_stocks()
    popular = [normalize_ticker(t) for t in POPULAR_TICKERS]
    table = stocks.table.sort_values("market_cap", ascending=False, na_position="last",
                                     kind="stable")
    indices = table.loc[table["exchange"] == "Index", "symbol"].tolist()
    rest = table.loc[table["exchange"] != "Index", "symbol"].tolist()
    options = list(dict.fromkeys(popular + indices + rest))
    return options, stocks.names()
