"""
Return calculations.

A *return* is how much an investment grew (or shrank) between two dates, as a
fraction of what you started with. Everything here works on a pandas Series of
prices indexed by date, normally the "Adj Close" column from the data layer.

    simple return   r_t = P_t / P_{t-1} - 1          (what your account shows)
    log return      l_t = ln(P_t / P_{t-1})          (adds up neatly over time)

For one day the two are almost identical (+1.00% simple = +0.995% log). They
drift apart for big moves, and only simple returns can be averaged across
stocks in a portfolio. We use simple returns for reporting and offer log
returns for statistics that assume returns add up over time.
"""

import numpy as np
import pandas as pd

from utils.config import PERIODS_PER_YEAR

_DAYS_PER_YEAR = 365.25  # calendar days, used by CAGR


def check_prices(prices: pd.Series) -> pd.Series:
    """Drop missing values and refuse data we cannot compute a return from."""
    if not isinstance(prices, pd.Series):
        raise TypeError("prices must be a pandas Series.")
    clean = prices.dropna()
    if len(clean) < 2:
        raise ValueError("At least two prices are needed to compute a return.")
    if (clean <= 0).any():
        raise ValueError("Prices must be positive.")
    return clean


# Old private name, kept so existing imports keep working.
_check_prices = check_prices


def periods_per_year(interval: str) -> int:
    """Number of bars in a year for an interval code ("1d" -> 252, "1wk" -> 52)."""
    try:
        return PERIODS_PER_YEAR[interval]
    except KeyError as exc:
        raise ValueError(
            f"Unknown interval '{interval}'. Use one of {list(PERIODS_PER_YEAR)}."
        ) from exc


def simple_returns(prices: pd.Series) -> pd.Series:
    """
    Period-by-period percentage change: P_t / P_{t-1} - 1.

    The first bar has no previous price, so it is dropped rather than set to 0
    (a made-up 0% day would understate volatility).
    """
    prices = check_prices(prices)
    return prices.pct_change().dropna().rename("Return")


def log_returns(prices: pd.Series) -> pd.Series:
    """Natural-log returns: ln(P_t / P_{t-1})."""
    prices = check_prices(prices)
    return np.log(prices / prices.shift(1)).dropna().rename("Log Return")


def cumulative_returns(returns: pd.Series) -> pd.Series:
    """
    Growth of 1 rupee over time, minus the rupee: (1+r1)(1+r2)...(1+rt) - 1.

    Returns compound, they don't add: +10% then -10% leaves you at -1%, not 0%.
    """
    if returns.empty:
        raise ValueError("returns is empty.")
    return ((1 + returns).cumprod() - 1).rename("Cumulative Return")


def total_return(prices: pd.Series) -> float:
    """Return over the whole series: last price / first price - 1."""
    prices = check_prices(prices)
    return float(prices.iloc[-1] / prices.iloc[0] - 1)


def annualized_return(prices: pd.Series) -> float:
    """
    Compound Annual Growth Rate (CAGR) based on calendar time:

        CAGR = (P_end / P_start) ** (365.25 / days) - 1

    Using calendar days (not bar counts) means daily and weekly data for the
    same stock give the same answer. Warning: over a few weeks this
    extrapolates wildly (a +5% month becomes ~+80% a year), so treat short
    periods with suspicion.
    """
    prices = check_prices(prices)
    days = (prices.index[-1] - prices.index[0]).days
    if days <= 0:
        raise ValueError("Prices must span at least one calendar day.")
    growth = prices.iloc[-1] / prices.iloc[0]
    return float(growth ** (_DAYS_PER_YEAR / days) - 1)
