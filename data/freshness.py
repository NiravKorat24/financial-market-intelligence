"""
How fresh is the data on screen, and what kind of data is it?

Every page shows one short line built from this, so nobody mistakes a
yesterday's close for a live price, or sample data for real data:

    End-of-day · last bar 17 Dec 2026 · fetched 18 Dec, 16:42 IST · Yahoo Finance (cached)

Three kinds of data (PriceHistory.data_kind):

- "end-of-day": every bar is a finished trading day (or week). Historical.
- "delayed":    the last bar is today's unfinished bar. Yahoo's NSE quotes are
                about 15 minutes old, so this is DELAYED data, never "live".
- "synthetic":  made-up sample prices (FMI_DATA_SOURCE=sample).

This module has no Streamlit code, so it can be tested on its own.
"""

from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from data.market_data import PriceHistory
from utils.config import MARKET_TIMEZONE, QUOTE_DELAY_MINUTES

# Display name for each provider's `name`.
SOURCE_LABELS: dict[str, str] = {
    "yfinance": "Yahoo Finance",
    "sample data": "Sample data (synthetic)",
}

KIND_LABELS: dict[str, str] = {
    "end-of-day": "End-of-day",
    "delayed": f"Delayed ~{QUOTE_DELAY_MINUTES} min",
    "synthetic": "Synthetic sample",
}

# Badge tone per kind (see dashboard/ui.py badge()).
KIND_TONES: dict[str, str] = {"end-of-day": "neutral", "delayed": "accent",
                              "synthetic": "accent"}


@dataclass(frozen=True)
class Freshness:
    """Everything a freshness label needs, already worked out."""

    kind: str                   # "end-of-day", "delayed" or "synthetic"
    label: str                  # e.g. "End-of-day"
    tone: str                   # badge tone
    source: str                 # e.g. "Yahoo Finance"
    from_cache: bool
    last_bar: pd.Timestamp
    retrieved_at: datetime

    def text(self) -> str:
        """One line for the page, e.g. "End-of-day · last bar 17 Dec 2026 · ..."."""
        fetched = pd.Timestamp(self.retrieved_at)
        if fetched.tzinfo is None:
            fetched = fetched.tz_localize(MARKET_TIMEZONE)
        fetched = fetched.tz_convert(MARKET_TIMEZONE)
        where = f"{self.source} (cached)" if self.from_cache else self.source
        return (f"{self.label} · last bar {self.last_bar:%d %b %Y} · "
                f"fetched {fetched:%d %b, %H:%M} IST · {where}")


def freshness(history: PriceHistory) -> Freshness:
    """Describe one PriceHistory's kind, source and timing."""
    kind = history.data_kind
    return Freshness(kind=kind, label=KIND_LABELS[kind], tone=KIND_TONES[kind],
                     source=SOURCE_LABELS.get(history.source, history.source),
                     from_cache=history.from_cache, last_bar=history.end,
                     retrieved_at=history.retrieved_at)
