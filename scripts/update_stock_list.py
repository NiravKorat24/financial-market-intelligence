"""
Download the list of every NSE and BSE stock from Yahoo Finance and save it
as data/stock_list.csv, the copy that ships with the project.

Usage (from the project root, with the virtual environment active):
    python -m scripts.update_stock_list

Run it every month or two so new listings (IPOs) and renamed companies show
up, then commit the changed file. It makes about 36 small requests to Yahoo.
"""

import logging
import sys

from data.exceptions import MarketDataError
from data.stock_list import fetch_stock_list, save_stock_list
from utils.config import STOCK_LIST_PATH


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        table = fetch_stock_list()
    except MarketDataError as exc:
        print(f"Failed: {exc}")
        return 1
    save_stock_list(table, STOCK_LIST_PATH)
    counts = table["exchange"].value_counts().to_dict()
    print(f"Saved {len(table)} stocks to {STOCK_LIST_PATH} "
          f"({counts.get('NSE', 0)} NSE, {counts.get('BSE', 0)} BSE-only).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
