"""
Phase 1 check: download real data for one ticker and describe it.

Usage (from the project root, with the virtual environment active):
    python -m scripts.fetch_sample                     # RELIANCE.NS, 1y, daily
    python -m scripts.fetch_sample TCS 6mo 1wk         # any ticker/period/interval
"""

import logging
import sys

import pandas as pd

from data.exceptions import MarketDataError
from data.market_data import MarketDataService


def main(argv: list[str]) -> int:
    ticker = argv[0] if len(argv) > 0 else "RELIANCE.NS"
    period = argv[1] if len(argv) > 1 else "1y"
    interval = argv[2] if len(argv) > 2 else "1d"

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    pd.set_option("display.width", 140)
    pd.set_option("display.max_columns", 20)

    service = MarketDataService()
    try:
        result = service.get_price_history(ticker, period, interval)
    except MarketDataError as exc:
        print(f"\nERROR ({type(exc).__name__}): {exc}")
        return 1

    df = result.data
    print(f"\nTicker      : {result.ticker}")
    print(f"Source      : {result.source} ({'cache' if result.from_cache else 'live download'})")
    print(f"Range       : {result.start.date()} to {result.end.date()}")
    print(f"Rows        : {len(df)} ({interval} bars)")
    print(f"Cleaning    : {result.cleaning.rows_removed} row(s) removed; "
          f"notes={result.cleaning.notes or 'none'}")
    print("\nColumns and types:")
    print(df.dtypes.to_string())
    print("\nFirst 5 rows:")
    print(df.head().round(2).to_string())
    print("\nLast 5 rows:")
    print(df.tail().round(2).to_string())
    print("\nSummary statistics:")
    summary_cols = ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
    print(df[summary_cols].describe().round(2).to_string())

    actions = df[(df.get("Dividends", 0) > 0) | (df.get("Stock Splits", 0) > 0)]
    if not actions.empty:
        print("\nCorporate actions in this period:")
        print(actions[["Close", "Adj Close", "Dividends", "Stock Splits"]].round(2).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
