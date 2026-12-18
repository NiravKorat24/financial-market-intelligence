"""
Comparing several stocks side by side.

Phase 2 described one stock at a time. Comparing two stocks fairly needs three
things this module takes care of:

1. **Same dates.** If one stock has a year of data and the other only six
   months, their returns are not comparable. `align_prices` keeps only the
   dates every stock traded on (an "inner join") and never fills gaps.
2. **Same starting point.** RELIANCE trades near ₹1,300 and TCS near ₹2,500, so
   plotting raw prices on one chart says nothing. `normalize_prices` rebases
   every line to 100 on the first shared date: 120 later means "+20%".
3. **Same yardstick.** `compare_performance` runs the Phase 2 metrics on the
   aligned prices, so every row covers exactly the same period.

    >>> from data.market_data import MarketDataService
    >>> from analysis.comparison import align_prices, compare_performance
    >>> found, errors = MarketDataService().get_multiple(["RELIANCE", "TCS", "^NSEI"])
    >>> prices = align_prices(found)
    >>> print(compare_performance(prices, "1d", benchmark="^NSEI"))
"""

from collections.abc import Mapping

import pandas as pd

from analysis.correlation import beta, returns_table
from analysis.returns import annualized_return, periods_per_year, total_return
from analysis.risk import annualized_volatility, max_drawdown, sharpe_ratio
from data.market_data import PriceHistory
from utils.config import (
    MIN_COMMON_BARS,
    NORMALIZE_BASE,
    RETURNS_PRICE_COLUMN,
    RISK_FREE_RATE,
)


def align_prices(prices: Mapping[str, PriceHistory | pd.Series],
                 column: str = RETURNS_PRICE_COLUMN,
                 min_common_bars: int = MIN_COMMON_BARS) -> pd.DataFrame:
    """
    Put several price series into one table, keeping only shared dates.

    Args:
        prices: name -> PriceHistory (from the data layer) or a price Series.
        column: which price column to take from a PriceHistory (default Adj Close).
        min_common_bars: refuse if fewer shared dates than this remain.

    Returns:
        DataFrame, one column per stock (in the order given), one row per date
        on which *every* stock has a price. Nothing is filled in.
    """
    if len(prices) < 2:
        raise ValueError("Give at least two stocks to compare.")

    columns = {}
    for name, item in prices.items():
        series = item.data[column] if isinstance(item, PriceHistory) else item
        if not isinstance(series, pd.Series):
            raise TypeError(f"{name}: expected a PriceHistory or a pandas Series.")
        columns[name] = series.dropna()

    table = pd.concat(columns, axis=1, join="inner").sort_index()
    if len(table) < min_common_bars:
        raise ValueError(
            f"Only {len(table)} dates are shared by all stocks (need {min_common_bars}). "
            "Use a longer period, or check that the stocks overlap in time."
        )
    return table


def dates_dropped(prices: Mapping[str, PriceHistory | pd.Series],
                  aligned: pd.DataFrame,
                  column: str = RETURNS_PRICE_COLUMN) -> dict[str, int]:
    """How many of each stock's own dates were dropped by `align_prices`."""
    dropped = {}
    for name, item in prices.items():
        series = item.data[column] if isinstance(item, PriceHistory) else item
        dropped[name] = int((~series.dropna().index.isin(aligned.index)).sum())
    return dropped


def normalize_prices(prices: pd.DataFrame, base: float = NORMALIZE_BASE) -> pd.DataFrame:
    """
    Rebase every column so it starts at `base` (default 100).

        normalised_t = base * P_t / P_first

    A reading of 135 means the stock is up 35% since the first date; 80 means
    down 20%. Now stocks priced at ₹100 and ₹10,000 fit on one chart.
    """
    if prices.empty:
        raise ValueError("prices is empty.")
    if prices.isna().any().any():
        raise ValueError("prices has missing values. Align them with align_prices first.")
    if (prices <= 0).any().any():
        raise ValueError("Prices must be positive.")
    return prices / prices.iloc[0] * base


def relative_performance(prices: pd.DataFrame, benchmark: str) -> pd.DataFrame:
    """
    How far ahead of (or behind) the benchmark each stock is, over time.

        relative_t = (P_t / P_first) / (B_t / B_first) - 1

    +0.10 means the stock has grown 10% more than the benchmark since the
    start (in growth terms: 1.32 vs 1.20 gives 1.32 / 1.20 - 1 = +10%).
    The benchmark column itself is left out.
    """
    if benchmark not in prices.columns:
        raise KeyError(f"Benchmark '{benchmark}' is not one of the columns.")
    growth = prices / prices.iloc[0]
    relative = growth.div(growth[benchmark], axis=0) - 1
    return relative.drop(columns=benchmark)


def compare_performance(prices: pd.DataFrame, interval: str,
                        benchmark: str | None = None,
                        risk_free_rate: float = RISK_FREE_RATE) -> pd.DataFrame:
    """
    Phase 2 metrics for every stock, over exactly the same dates.

    Args:
        prices: aligned prices from `align_prices` (Adj Close by default).
        interval: "1d" or "1wk", used to annualise.
        benchmark: optional column name (e.g. "^NSEI"). When given, two more
            columns are added: Beta and "vs benchmark" (total return minus the
            benchmark's total return, in percentage points).
        risk_free_rate: annual rate for the Sharpe ratio.

    Returns:
        DataFrame indexed by stock with numeric columns (fractions, not
        percents): Total return, CAGR, Volatility, Sharpe, Max drawdown
        [, Beta, vs benchmark]. Use `format_comparison` to print it.
    """
    if prices.isna().any().any():
        raise ValueError("prices has missing values. Align them with align_prices first.")
    if benchmark is not None and benchmark not in prices.columns:
        raise KeyError(f"Benchmark '{benchmark}' is not one of the columns.")

    ppy = periods_per_year(interval)
    rets = returns_table(prices)
    rows = {}
    for name in prices.columns:
        p = prices[name]
        rows[name] = {
            "Total return": total_return(p),
            "CAGR": annualized_return(p),
            "Volatility": annualized_volatility(rets[name], ppy),
            "Sharpe": sharpe_ratio(rets[name], ppy, risk_free_rate),
            "Max drawdown": max_drawdown(p).depth,
        }
    table = pd.DataFrame.from_dict(rows, orient="index")
    table.index.name = "Stock"

    if benchmark is not None:
        table["Beta"] = [beta(rets[name], rets[benchmark]) for name in prices.columns]
        table["vs benchmark"] = table["Total return"] - table.at[benchmark, "Total return"]
    return table


def format_comparison(table: pd.DataFrame) -> pd.DataFrame:
    """Turn `compare_performance` output into readable strings for printing."""
    percent_signed = ["Total return", "CAGR"]
    percent = ["Volatility", "Max drawdown"]
    two_dp = ["Sharpe", "Beta"]
    out = pd.DataFrame(index=table.index)
    for col in table.columns:
        if col in percent_signed:
            out[col] = table[col].map("{:+.2%}".format)
        elif col in percent:
            out[col] = table[col].map("{:.2%}".format)
        elif col == "vs benchmark":
            # A difference of two percentages is in percentage points, not percent.
            out[col] = table[col].map(lambda x: f"{x * 100:+.2f} pts")
        elif col in two_dp:
            out[col] = table[col].map("{:.2f}".format)
        else:
            out[col] = table[col]
    return out
