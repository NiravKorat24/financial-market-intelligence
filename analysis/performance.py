"""
One-call performance summary for a stock, combining returns.py and risk.py.

    >>> from data.market_data import get_price_history
    >>> from analysis.performance import summarize
    >>> summary = summarize(get_price_history("RELIANCE", "1y", "1d"))
    >>> print(summary.to_frame())
"""

from dataclasses import asdict, dataclass

import pandas as pd

from analysis.returns import (
    annualized_return,
    periods_per_year,
    simple_returns,
    total_return,
)
from analysis.risk import MaxDrawdown, annualized_volatility, max_drawdown, sharpe_ratio
from data.market_data import PriceHistory
from utils.config import MIN_DAYS_FOR_ANNUALISED, RETURNS_PRICE_COLUMN, RISK_FREE_RATE


@dataclass
class PerformanceSummary:
    ticker: str
    interval: str
    start: pd.Timestamp
    end: pd.Timestamp
    bars: int
    total_return: float
    annualized_return: float
    annualized_volatility: float
    sharpe_ratio: float
    risk_free_rate: float
    max_drawdown: MaxDrawdown
    best_period: tuple[pd.Timestamp, float]
    worst_period: tuple[pd.Timestamp, float]
    positive_periods_pct: float
    short_history: bool          # True: annualised numbers are unreliable

    def to_frame(self) -> pd.DataFrame:
        """Human-readable two-column table (Metric, Value) for printing or the UI."""
        mdd = self.max_drawdown
        unit = "day" if self.interval == "1d" else "week"
        recovery = mdd.recovery_date.date() if mdd.recovered else "not yet recovered"
        rows = [
            ("Period", f"{self.start.date()} to {self.end.date()} ({self.bars} bars)"),
            ("Total return", f"{self.total_return:+.2%}"),
            ("Annualised return (CAGR)", f"{self.annualized_return:+.2%}"
             + ("  (short history, unreliable)" if self.short_history else "")),
            ("Annualised volatility", f"{self.annualized_volatility:.2%}"),
            (f"Sharpe ratio (rf {self.risk_free_rate:.1%})", f"{self.sharpe_ratio:.2f}"),
            ("Max drawdown", f"{mdd.depth:.2%}"),
            ("  peak -> trough", f"{mdd.peak_date.date()} -> {mdd.trough_date.date()} "
                                 f"({mdd.decline_days} days)"),
            ("  recovered on", str(recovery)),
            (f"Best {unit}", f"{self.best_period[1]:+.2%} on {self.best_period[0].date()}"),
            (f"Worst {unit}", f"{self.worst_period[1]:+.2%} on {self.worst_period[0].date()}"),
            (f"Positive {unit}s", f"{self.positive_periods_pct:.1%}"),
        ]
        return pd.DataFrame(rows, columns=["Metric", "Value"]).set_index("Metric")

    def to_dict(self) -> dict:
        return asdict(self)


def summarize(history: PriceHistory,
              risk_free_rate: float = RISK_FREE_RATE) -> PerformanceSummary:
    """Compute every Phase 2 metric for one PriceHistory from the data layer."""
    prices = history.data[RETURNS_PRICE_COLUMN]
    ppy = periods_per_year(history.interval)
    rets = simple_returns(prices)
    days = (prices.index[-1] - prices.index[0]).days

    return PerformanceSummary(
        ticker=history.ticker,
        interval=history.interval,
        start=prices.index[0],
        end=prices.index[-1],
        bars=len(prices),
        total_return=total_return(prices),
        annualized_return=annualized_return(prices),
        annualized_volatility=annualized_volatility(rets, ppy),
        sharpe_ratio=sharpe_ratio(rets, ppy, risk_free_rate),
        risk_free_rate=risk_free_rate,
        max_drawdown=max_drawdown(prices),
        best_period=(rets.idxmax(), float(rets.max())),
        worst_period=(rets.idxmin(), float(rets.min())),
        positive_periods_pct=float((rets > 0).mean()),
        short_history=days < MIN_DAYS_FOR_ANNUALISED,
    )
