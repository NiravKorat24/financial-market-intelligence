"""
Phase 2 check: print return, volatility and drawdown metrics for a ticker.

Usage (from the project root, with the virtual environment active):
    python -m scripts.analyze_stock                      # RELIANCE.NS, 1y, daily
    python -m scripts.analyze_stock TCS 2y 1wk           # any ticker/period/interval
"""

import sys

from analysis.performance import summarize
from analysis.returns import periods_per_year, simple_returns
from analysis.risk import rolling_volatility
from data.exceptions import MarketDataError
from data.market_data import MarketDataService
from utils.config import RETURNS_PRICE_COLUMN


def main(argv: list[str]) -> int:
    ticker = argv[0] if len(argv) > 0 else "RELIANCE.NS"
    period = argv[1] if len(argv) > 1 else "1y"
    interval = argv[2] if len(argv) > 2 else "1d"

    try:
        history = MarketDataService().get_price_history(ticker, period, interval)
    except MarketDataError as exc:
        print(f"\nERROR ({type(exc).__name__}): {exc}")
        return 1

    summary = summarize(history)
    print(f"\n{history.ticker}  ({period}, {interval}, prices: {RETURNS_PRICE_COLUMN})\n")
    print(summary.to_frame().to_string(header=False))

    rets = simple_returns(history.data[RETURNS_PRICE_COLUMN])
    vol = rolling_volatility(rets, periods_per_year(interval)).dropna()
    if not vol.empty:
        print(f"\nRolling volatility: calmest {vol.min():.1%} ({vol.idxmin().date()}), "
              f"stormiest {vol.max():.1%} ({vol.idxmax().date()})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
