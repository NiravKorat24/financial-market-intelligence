"""
Small, generic helper functions shared across the project.
"""

import re

from utils.config import DEFAULT_EXCHANGE_SUFFIX

# Letters, digits, '&', '-' and '.', optionally starting with '^' (indices
# such as ^NSEI). Examples: RELIANCE, M&M.NS, BAJAJ-AUTO.NS, ^NSEI.
# A valid Yahoo symbol: optional ^ (index), letters/digits/&/_/-, optional .NS/.BO suffix.
# The underscore is for NSE indices such as NIFTY_FIN_SERVICE.NS.
# data/stock_list.py uses the same pattern, so every listed symbol is accepted here.
TICKER_PATTERN = re.compile(r"^\^?[A-Z0-9&_\-]+(\.[A-Z]{1,3})?$")


def normalize_ticker(symbol: str, default_suffix: str = DEFAULT_EXCHANGE_SUFFIX) -> str:
    """
    Clean a user-typed ticker into the format Yahoo Finance expects.

    - Strips spaces and converts to upper case: " reliance " -> "RELIANCE"
    - Adds the NSE suffix when no exchange is given: "RELIANCE" -> "RELIANCE.NS"
    - Leaves indices (starting with '^') and explicit suffixes alone.

    Raises:
        ValueError: if the symbol is empty or contains illegal characters.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("Ticker symbol must be a non-empty string.")

    cleaned = symbol.strip().upper()

    if not TICKER_PATTERN.match(cleaned):
        raise ValueError(f"'{symbol}' is not a valid ticker symbol format.")

    if not cleaned.startswith("^") and "." not in cleaned:
        cleaned += default_suffix

    return cleaned
