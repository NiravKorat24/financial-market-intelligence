"""
Small, generic helper functions shared across the project.
"""

import re

from utils.config import DEFAULT_EXCHANGE_SUFFIX

# Letters, digits, '&', '-' and '.', optionally starting with '^' (indices
# such as ^NSEI). Examples: RELIANCE, M&M.NS, BAJAJ-AUTO.NS, ^NSEI.
_TICKER_PATTERN = re.compile(r"^\^?[A-Z0-9&\-]+(\.[A-Z]{1,3})?$")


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

    if not _TICKER_PATTERN.match(cleaned):
        raise ValueError(f"'{symbol}' is not a valid ticker symbol format.")

    if not cleaned.startswith("^") and "." not in cleaned:
        cleaned += default_suffix

    return cleaned
