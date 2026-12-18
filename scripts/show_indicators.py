"""
Phase 3 check: print technical indicators for a ticker.

Usage (from the project root, with the virtual environment active):
    python -m scripts.show_indicators                    # RELIANCE.NS, 1y, daily
    python -m scripts.show_indicators TCS 2y 1d          # any ticker/period/interval
"""

import sys

import pandas as pd

from analysis.indicators import crossovers
from analysis.technical import add_indicators, technical_snapshot
from data.exceptions import MarketDataError
from data.market_data import MarketDataService
from utils.config import CROSS_FAST_SMA, CROSS_SLOW_SMA, INDICATOR_PRICE_COLUMN


def main(argv: list[str]) -> int:
    ticker = argv[0] if len(argv) > 0 else "RELIANCE.NS"
    period = argv[1] if len(argv) > 1 else "1y"
    interval = argv[2] if len(argv) > 2 else "1d"

    try:
        history = MarketDataService().get_price_history(ticker, period, interval)
    except MarketDataError as exc:
        print(f"\nERROR ({type(exc).__name__}): {exc}")
        return 1

    snap = technical_snapshot(history)
    print(f"\n{history.ticker}  ({period}, {interval}, prices: {INDICATOR_PRICE_COLUMN})\n")
    print(snap.to_frame().to_string(header=False))

    table = add_indicators(history.data)
    cols = [INDICATOR_PRICE_COLUMN, "SMA 20", "RSI 14", "MACD", "MACD Signal", "BB %B", "ATR 14"]
    with pd.option_context("display.float_format", "{:,.2f}".format, "display.width", 120):
        print("\nLast 5 bars:")
        print(table[cols].tail().to_string())

    ma = crossovers(table[f"SMA {CROSS_FAST_SMA}"], table[f"SMA {CROSS_SLOW_SMA}"])
    if not ma.empty:
        print(f"\nSMA {CROSS_FAST_SMA}/{CROSS_SLOW_SMA} crosses in this period:")
        for date, direction in ma.items():
            print(f"  {date.date()}  {'golden cross' if direction > 0 else 'death cross'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
