"""
Portfolio returns and risk.

Two kinds of return answer two questions:

- **XIRR** (money-weighted): the yearly rate your actual rupees earned, given
  when you added and took out money. It is what your bank-deposit comparison
  should use, and what Indian mutual fund statements call XIRR.
- **Time-weighted return** (TWR): how the holdings performed regardless of
  when money came in. Use it to judge stock picking; it is how fund managers
  are compared.

The benchmark comparison asks: if the same rupees had gone into NIFTY 50 on
the same dates (and come out on the same dates), what would XIRR have been?
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

import numpy as np
import pandas as pd

from analysis.risk import max_drawdown
from portfolio.models import BUY, Transaction
from utils.config import PERIODS_PER_YEAR


def xnpv(rate: float, flows: list[tuple[date, float]]) -> float:
    """Net present value with actual day counts (365-day years), like Excel's XNPV."""
    t0 = flows[0][0]
    return sum(amount / (1 + rate) ** ((d - t0).days / 365) for d, amount in flows)


def xirr(flows: Iterable[tuple[date, float]]) -> float | None:
    """
    The yearly rate r that makes XNPV(r) = 0 (Excel's XIRR).

    Needs at least one outflow (-) and one inflow (+). Solved by bisection
    between -99.99% and +10,000% a year, which always converges when a
    root exists in that range. Returns None when there is no answer (for
    example all money in, nothing back) or the dates span less than a day.
    """
    flows = sorted((d, float(a)) for d, a in flows if a)
    if len(flows) < 2 or not any(a < 0 for _, a in flows) or not any(a > 0 for _, a in flows):
        return None
    if flows[-1][0] == flows[0][0]:
        return None
    low, high = -0.9999, 100.0
    f_low, f_high = xnpv(low, flows), xnpv(high, flows)
    if np.sign(f_low) == np.sign(f_high):
        return None
    for _ in range(200):
        mid = (low + high) / 2
        f_mid = xnpv(mid, flows)
        if abs(f_mid) < 1e-7 or high - low < 1e-10:
            return mid
        if np.sign(f_mid) == np.sign(f_low):
            low, f_low = mid, f_mid
        else:
            high = mid
    return (low + high) / 2


def portfolio_flows(transactions: Iterable[Transaction], value: float, as_of: date
                    ) -> list[tuple[date, float]]:
    """Your cash flows (buys -, sells and dividends +) plus today's value as a final +."""
    flows = [(t.date, t.cash_flow) for t in transactions]
    if value and not np.isnan(value):
        flows.append((as_of, value))
    return flows


def benchmark_flows(transactions: Iterable[Transaction], index_close: pd.Series,
                    as_of: date) -> tuple[list[tuple[date, float]], float] | None:
    """
    The same cash flows, invested in the index instead.

    Each buy's rupees buy index units at that day's close (or the last close
    before it); each sell's and dividend's rupees sell units. The units left
    are valued at the index's last close on or before `as_of`. Returns
    (flows, final value), or None if the index has no close before the
    first transaction or the units would go negative (more taken out than
    the index position was worth).
    """
    close = index_close.dropna().sort_index()
    units, flows = 0.0, []
    for t in sorted(transactions, key=lambda t: (t.date, t.kind != BUY)):
        before = close[close.index <= pd.Timestamp(t.date)]
        if before.empty:
            return None
        units -= t.cash_flow / float(before.iloc[-1])   # buy: cash_flow < 0 -> units up
        if units < -1e-9:
            return None
        flows.append((t.date, t.cash_flow))
    last = close[close.index <= pd.Timestamp(as_of)]
    if last.empty:
        return None
    final = units * float(last.iloc[-1])
    if final > 0:
        flows.append((as_of, final))
    return flows, final


def time_weighted(history: pd.DataFrame, interval: str = "1d") -> dict[str, float]:
    """
    Time-weighted total return, annualised volatility and max drawdown from
    value_history's daily `return` column. NaN when there are under 2 returns.
    """
    r = history["return"].dropna() if len(history) else pd.Series(dtype=float)
    if len(r) < 2:
        return {"twr": np.nan, "volatility": np.nan, "max_drawdown": np.nan}
    growth = (1 + r).cumprod()
    dd = max_drawdown(growth)
    return {"twr": float(growth.iloc[-1] - 1),
            "volatility": float(r.std(ddof=1) * np.sqrt(PERIODS_PER_YEAR[interval])),
            "max_drawdown": float(dd.depth)}


def concentration(weights: pd.Series) -> dict[str, float]:
    """
    Largest holding's weight and the effective number of holdings,
    1 / sum(weight^2): 10 equal holdings give 10; one 90% holding plus nine
    small ones gives about 1.2, however many stocks are listed.
    """
    w = weights.dropna()
    w = w[w > 0]
    if w.empty:
        return {"largest": np.nan, "effective_number": np.nan}
    w = w / w.sum()
    return {"largest": float(w.max()), "effective_number": float(1 / (w ** 2).sum())}


def sector_allocation(holdings: pd.DataFrame, sectors: dict[str, str | None]) -> pd.Series:
    """Weight per sector; stocks without a known sector are grouped as 'Unknown'."""
    if holdings.empty:
        return pd.Series(dtype=float)
    labels = holdings.index.map(lambda s: sectors.get(s) or "Unknown")
    return holdings["weight"].groupby(labels).sum().sort_values(ascending=False)
