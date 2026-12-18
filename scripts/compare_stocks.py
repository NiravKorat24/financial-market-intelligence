"""
Phase 4 check: compare stocks, show their correlation and a trend summary each.

Usage (from the project root, with the virtual environment active):
    python -m scripts.compare_stocks                              # 4 large caps vs NIFTY, 1y
    python -m scripts.compare_stocks TCS INFY WIPRO               # your own list
    python -m scripts.compare_stocks TCS INFY --period 2y --interval 1wk

The benchmark (NIFTY 50, ^NSEI) is always added so you can see beta and
whether each stock beat the market.
"""

import argparse
import sys

import pandas as pd

from analysis.comparison import (
    align_prices,
    compare_performance,
    dates_dropped,
    format_comparison,
    normalize_prices,
)
from analysis.correlation import correlation_matrix, correlation_pairs, returns_table
from analysis.trend import trend_summary
from data.market_data import MarketDataService
from utils.config import BENCHMARK_TICKER, CROSS_SLOW_SMA

DEFAULT_TICKERS = ["RELIANCE", "TCS", "HDFCBANK", "INFY"]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare NSE stocks.")
    parser.add_argument("tickers", nargs="*", default=DEFAULT_TICKERS)
    parser.add_argument("--period", default="1y")
    parser.add_argument("--interval", default="1d")
    args = parser.parse_args(argv)

    service = MarketDataService()
    tickers = [t for t in args.tickers if t.upper() != BENCHMARK_TICKER] + [BENCHMARK_TICKER]
    found, errors = service.get_multiple(tickers, args.period, args.interval)
    for ticker, message in errors.items():
        print(f"Skipped {ticker}: {message}")
    if len(found) < 2:
        print("\nNeed at least two stocks with data to compare.")
        return 1

    try:
        prices = align_prices(found)
    except ValueError as exc:
        print(f"\nERROR: {exc}")
        return 1
    benchmark = BENCHMARK_TICKER if BENCHMARK_TICKER in prices.columns else None

    print(f"\nComparison over {prices.index[0].date()} to {prices.index[-1].date()} "
          f"({len(prices)} shared bars, {args.interval}, Adj Close)")
    dropped = {k: v for k, v in dates_dropped(found, prices).items() if v}
    if dropped:
        print(f"Dates dropped to line the stocks up: {dropped}")

    with pd.option_context("display.width", 140):
        print("\n" + format_comparison(
            compare_performance(prices, args.interval, benchmark)).to_string())

        growth = normalize_prices(prices)
        print("\nGrowth of 100 (first, middle, last shared date):")
        print(growth.iloc[[0, len(growth) // 2, -1]].round(1).to_string())

        matrix = correlation_matrix(returns_table(prices))
        print("\nCorrelation of daily returns:" if args.interval == "1d"
              else "\nCorrelation of weekly returns:")
        print(matrix.round(2).to_string())
        pairs = correlation_pairs(matrix)
        pairs["Correlation"] = pairs["Correlation"].round(2)
        print("\nPairs, most to least correlated:")
        print(pairs.to_string(index=False))

    print("\nTrend summaries (indicators on Close):")
    for ticker in found:
        # The SMA 200 needs 200+ bars; fetch 2 years of daily data for the trend view.
        period = "2y" if args.interval == "1d" and args.period in ("1mo", "3mo", "6mo", "1y") \
            else args.period
        history = service.get_price_history(ticker, period, args.interval)
        summary = trend_summary(history)
        print(f"\n- {summary.narrative()}")
    print(f"\n(Trend readings use {period} of history so SMA {CROSS_SLOW_SMA} has a value.)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
