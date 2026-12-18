"""
Custom exceptions for the data layer.

Why custom exceptions? The UI (Streamlit, later) needs to show the user a
*specific* message: "that ticker doesn't exist" is a different problem from
"Yahoo is down right now". Raising our own exception types lets callers catch
exactly the case they care about, without depending on yfinance internals.
"""


class MarketDataError(Exception):
    """Base class for every data-layer error. Catch this to catch them all."""


class InvalidTickerError(MarketDataError):
    """The ticker symbol is malformed, unknown or delisted."""


class InvalidParameterError(MarketDataError):
    """An unsupported period or interval was requested."""


class DataUnavailableError(MarketDataError):
    """The provider answered, but no usable rows were left after cleaning."""


class DataProviderError(MarketDataError):
    """The provider could not be reached (network failure, rate limit, outage)."""
