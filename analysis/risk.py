"""
Risk measures: volatility, drawdown and the Sharpe ratio.

Return tells you how much a stock went up. Risk tells you how bumpy and how
painful the ride was. Two stocks can both return 15% in a year, one smoothly
and one with a 40% crash in the middle; these functions tell them apart.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from analysis.returns import check_prices
from utils.config import ROLLING_VOLATILITY_WINDOW


# --------------------------------------------------------------------------- #
# Volatility
# --------------------------------------------------------------------------- #
def annualized_volatility(returns: pd.Series, periods_per_year: int) -> float:
    """
    Standard deviation of returns, scaled to one year.

        sigma_annual = sigma_period * sqrt(periods_per_year)

    Why the square root? If each day is independent, *variances* add up over
    time, so 252 days have 252x the variance of one day, and standard
    deviation is the square root of variance. ddof=1 gives the sample standard
    deviation (we only see a sample of the stock's possible returns).
    """
    returns = returns.dropna()
    if len(returns) < 2:
        raise ValueError("At least two returns are needed to measure volatility.")
    return float(returns.std(ddof=1) * np.sqrt(periods_per_year))


def rolling_volatility(returns: pd.Series, periods_per_year: int,
                       window: int = ROLLING_VOLATILITY_WINDOW) -> pd.Series:
    """
    Annualised volatility over a moving window (default 21 bars, about a month).

    The first window-1 values are NaN on purpose: there isn't enough history
    yet, and we don't invent numbers. Useful for spotting calm vs stormy
    periods on a chart.
    """
    if window < 2:
        raise ValueError("window must be at least 2.")
    vol = returns.rolling(window).std(ddof=1) * np.sqrt(periods_per_year)
    return vol.rename("Rolling Volatility")


# --------------------------------------------------------------------------- #
# Drawdown
# --------------------------------------------------------------------------- #
def drawdown_series(prices: pd.Series) -> pd.DataFrame:
    """
    How far below its previous high the price is, on every date.

        running peak  = highest price seen so far
        drawdown      = price / running peak - 1      (0 at a new high, else < 0)

    Returns a DataFrame with columns Price, Peak, Drawdown.
    """
    prices = check_prices(prices)
    peak = prices.cummax()
    return pd.DataFrame({
        "Price": prices,
        "Peak": peak,
        "Drawdown": prices / peak - 1,
    })


@dataclass
class MaxDrawdown:
    """The single worst peak-to-trough fall in a price series."""

    depth: float                         # e.g. -0.23 means a 23% fall
    peak_date: pd.Timestamp              # last high before the fall
    trough_date: pd.Timestamp            # lowest point
    recovery_date: pd.Timestamp | None   # first date back at the old peak (None = not yet)

    @property
    def decline_days(self) -> int:
        """Calendar days from peak to trough."""
        return (self.trough_date - self.peak_date).days

    @property
    def recovered(self) -> bool:
        return self.recovery_date is not None


def max_drawdown(prices: pd.Series) -> MaxDrawdown:
    """
    Find the largest peak-to-trough fall and whether the price has recovered.

    If the price only ever went up, depth is 0 and all dates are the first date.
    """
    dd = drawdown_series(prices)
    trough_date = dd["Drawdown"].idxmin()
    depth = float(dd["Drawdown"].min())

    if depth == 0:
        first = dd.index[0]
        return MaxDrawdown(0.0, first, first, first)

    # The peak is the last date before the trough where the price was at its high.
    before = dd.loc[:trough_date]
    peak_date = before[before["Price"] == before["Peak"]].index[-1]
    peak_price = dd.at[peak_date, "Price"]

    after = dd.loc[trough_date:]
    recovered = after[after["Price"] >= peak_price]
    recovery_date = recovered.index[0] if not recovered.empty else None

    return MaxDrawdown(depth, peak_date, trough_date, recovery_date)


# --------------------------------------------------------------------------- #
# Sharpe ratio
# --------------------------------------------------------------------------- #
def sharpe_ratio(returns: pd.Series, periods_per_year: int,
                 risk_free_rate: float) -> float:
    """
    Return earned per unit of risk, above what a risk-free T-bill would pay.

        Sharpe = (mean excess return per period / std per period) * sqrt(ppy)

    where excess return = r_t - risk_free_rate / periods_per_year.
    Rough guide: < 0 lost to T-bills, ~0.5 ordinary, > 1 good, > 2 rare.
    It is a historical description, not a forecast.
    """
    returns = returns.dropna()
    if len(returns) < 2:
        raise ValueError("At least two returns are needed for a Sharpe ratio.")
    excess = returns - risk_free_rate / periods_per_year
    std = excess.std(ddof=1)
    if std == 0 or np.isnan(std):
        return float("nan")
    return float(excess.mean() / std * np.sqrt(periods_per_year))


# --------------------------------------------------------------------------- #
# Sortino and Calmar ratios (Stage 6)
# --------------------------------------------------------------------------- #
def downside_deviation(returns: pd.Series, periods_per_year: int,
                       target: float = 0.0) -> float:
    """
    Annualised "bad" volatility: only returns below the target count.

        downside_dev = sqrt( mean( min(r_t - target, 0)^2 ) ) * sqrt(ppy)

    Returns above the target count as 0, but they stay in the average (we divide
    by ALL periods, not just the bad ones). That is the standard definition
    (Sortino & Price, 1994) and it keeps a rare loss from looking huge.
    """
    returns = returns.dropna()
    if len(returns) < 2:
        raise ValueError("At least two returns are needed for downside deviation.")
    shortfall = np.minimum(returns - target, 0.0)
    return float(np.sqrt((shortfall ** 2).mean()) * np.sqrt(periods_per_year))


def sortino_ratio(returns: pd.Series, periods_per_year: int,
                  risk_free_rate: float) -> float:
    """
    Like Sharpe, but it divides by downside deviation instead of all volatility.

        Sortino = mean excess return per period * ppy / downside deviation

    with the per-period risk-free rate as the target. Sharpe punishes a stock
    for jumping UP as much as for falling; Sortino only punishes the falls.
    NaN when there was never a period below the target (nothing to divide by).
    """
    returns = returns.dropna()
    if len(returns) < 2:
        raise ValueError("At least two returns are needed for a Sortino ratio.")
    target = risk_free_rate / periods_per_year
    downside = downside_deviation(returns, periods_per_year, target)
    if downside == 0:
        return float("nan")
    return float((returns - target).mean() * periods_per_year / downside)


def calmar_ratio(cagr: float, max_drawdown_depth: float) -> float:
    """
    Yearly growth per unit of worst fall: CAGR / |max drawdown|.

    A Calmar of 1 means the account grew each year by as much as its worst
    peak-to-trough fall. Professionals usually measure it over 3 years; over a
    short window one lucky or unlucky month dominates it. NaN when there was no
    drawdown at all (nothing to divide by) or the CAGR is unknown.
    """
    if max_drawdown_depth >= 0 or np.isnan(cagr) or np.isnan(max_drawdown_depth):
        return float("nan")
    return float(cagr / abs(max_drawdown_depth))
