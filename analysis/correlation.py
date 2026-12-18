"""
Correlation and beta: do these stocks move together?

Correlation (Pearson's r) measures how closely two series move together, on a
scale from -1 to +1:

    +1   they always move in the same direction, in proportion
     0   no straight-line relationship
    -1   they always move in opposite directions

    r = cov(x, y) / (std(x) * std(y))

**Always correlate returns, never prices.** Two unrelated stocks that both
drifted up over the year will show a price correlation near +1 simply because
both lines slope upwards. Daily returns ask the real question: "on the days
one went up, did the other go up too?" (`test_price_correlation_is_misleading`
shows this with numbers.)

Why it matters: holding two stocks with r near +1 is almost like holding one
stock twice. Low or negative correlation is what makes diversification work.

Beta is the market-specific cousin of correlation:

    beta = cov(stock, market) / var(market)

Beta 1.2 means "on average, when NIFTY moved 1%, this stock moved 1.2%".
Like everything in this project, these describe the past, not the future.
"""

import numpy as np
import pandas as pd

from utils.config import CORRELATION_STRENGTH, ROLLING_CORRELATION_WINDOW


def returns_table(prices: pd.DataFrame) -> pd.DataFrame:
    """
    Simple returns for every column of an aligned price table.

    The first row has no previous price and is dropped (same rule as
    Phase 2's simple_returns). Prices must be aligned and gap-free.
    """
    if not isinstance(prices, pd.DataFrame):
        raise TypeError("prices must be a pandas DataFrame (use align_prices).")
    if len(prices) < 3:
        raise ValueError("At least three prices per stock are needed.")
    if prices.isna().any().any():
        raise ValueError("prices has missing values. Align them with align_prices first.")
    if (prices <= 0).any().any():
        raise ValueError("Prices must be positive.")
    return prices.pct_change().iloc[1:]


def correlation_matrix(returns: pd.DataFrame, method: str = "pearson") -> pd.DataFrame:
    """
    Correlation of every stock with every other stock.

    The diagonal is always 1 (a stock moves exactly with itself) and the
    table is symmetric (corr(A, B) == corr(B, A)).

    method: "pearson" (default, straight-line relationship) or "spearman"
    (rank-based; less affected by one or two extreme days).
    """
    if method not in ("pearson", "spearman"):
        raise ValueError("method must be 'pearson' or 'spearman'.")
    if returns.shape[1] < 2:
        raise ValueError("Need at least two columns to correlate.")
    flat = returns.columns[returns.std(ddof=1) == 0].tolist()
    if flat:
        raise ValueError(f"Correlation is undefined for returns that never change: {flat}.")
    return returns.corr(method=method)


def correlation_strength(r: float) -> str:
    """Describe a coefficient in words, e.g. 0.82 -> 'strong positive'."""
    if np.isnan(r):
        return "undefined"
    word = next(w for lower, w in CORRELATION_STRENGTH if abs(r) >= lower)
    if word.startswith("very weak"):
        return word
    return f"{word} {'positive' if r > 0 else 'negative'}"


def correlation_pairs(matrix: pd.DataFrame) -> pd.DataFrame:
    """
    Every distinct pair from a correlation matrix, most correlated first.

    A matrix of n stocks has n*(n-1)/2 distinct pairs (3 stocks -> 3 pairs,
    5 stocks -> 10 pairs). Each appears once; the diagonal is skipped.

    Returns a DataFrame with columns: Stock A, Stock B, Correlation, Strength.
    """
    names = list(matrix.columns)
    rows = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            r = float(matrix.at[a, b])
            rows.append((a, b, r, correlation_strength(r)))
    pairs = pd.DataFrame(rows, columns=["Stock A", "Stock B", "Correlation", "Strength"])
    return pairs.sort_values("Correlation", ascending=False, ignore_index=True)


def rolling_correlation(returns_a: pd.Series, returns_b: pd.Series,
                        window: int = ROLLING_CORRELATION_WINDOW) -> pd.Series:
    """
    Correlation over a moving window (default 63 bars, about a quarter).

    Correlation is not fixed: stocks that usually move independently often
    all fall together in a crash. This shows how the relationship changed.
    The first window-1 values are NaN (not enough history yet).
    """
    if window < 3:
        raise ValueError("window must be at least 3.")
    a, b = returns_a.align(returns_b, join="inner")
    return a.rolling(window).corr(b).rename("Rolling Correlation")


def beta(stock_returns: pd.Series, market_returns: pd.Series) -> float:
    """
    Sensitivity of a stock to the market.

        beta = cov(stock, market) / var(market)

    Both use ddof=1. beta 1 moves with the market, above 1 amplifies it,
    between 0 and 1 is calmer, below 0 tends to move against it.
    Only dates present in both series are used.
    """
    s, m = stock_returns.align(market_returns, join="inner")
    both = pd.concat([s, m], axis=1).dropna()
    if len(both) < 3:
        raise ValueError("At least three shared returns are needed for beta.")
    s, m = both.iloc[:, 0], both.iloc[:, 1]
    var_m = m.var(ddof=1)
    if var_m == 0:
        return float("nan")
    return float(s.cov(m, ddof=1) / var_m)
