"""
Cleaning and validation of raw OHLCV price data.

Raw data from any provider can contain problems: duplicate dates, empty rows,
impossible prices (High below Low), or timezone-aware timestamps that make
joins between stocks awkward. This module turns raw data into a predictable,
clean DataFrame and reports exactly what it changed.

Design rule: we never invent prices. Bad rows are *dropped*, not filled in,
because a forward-filled price is a made-up observation that would distort
returns and volatility later.
"""

import logging
from dataclasses import dataclass, field

import pandas as pd

from utils.config import ACTION_COLUMNS, PRICE_COLUMNS

logger = logging.getLogger(__name__)

_OHLC = ["Open", "High", "Low", "Close"]


@dataclass
class CleaningReport:
    """A record of what clean_price_data() changed, for logging and the UI."""

    rows_in: int = 0
    rows_out: int = 0
    duplicates_removed: int = 0
    empty_rows_removed: int = 0
    invalid_rows_removed: int = 0
    placeholder_rows_removed: int = 0
    adj_close_missing: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def rows_removed(self) -> int:
        return self.rows_in - self.rows_out


def clean_price_data(raw: pd.DataFrame) -> tuple[pd.DataFrame, CleaningReport]:
    """
    Clean a raw OHLCV DataFrame.

    Steps, in order:
        1. Check the required columns exist.
        2. Make the index a sorted, timezone-naive DatetimeIndex named "Date".
        3. Remove duplicate dates (keep the most recent download of that date).
        4. Coerce every price/volume column to numbers.
        5. Remove rows with no Close price (nothing to analyse on that day).
        6. Remove rows that break basic price logic (negative prices,
           High < Low, Close outside the High-Low range).
        7. Remove "placeholder" bars: zero volume AND Open == High == Low ==
           Close. Yahoo sometimes emits these on exchange holidays; keeping
           them would add fake 0% return days and understate volatility.
        8. If the provider gave no Adjusted Close, copy Close and flag it.

    Args:
        raw: DataFrame with at least Open, High, Low, Close, Volume columns
             and a date-like index.

    Returns:
        (clean DataFrame, CleaningReport)

    Raises:
        ValueError: if required columns are missing.
    """
    report = CleaningReport(rows_in=len(raw))
    df = raw.copy()

    # 1. Required columns --------------------------------------------------
    required = _OHLC + ["Volume"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Price data is missing required columns: {missing}")

    # 2. Index: datetime, timezone-naive, sorted --------------------------
    df.index = pd.to_datetime(df.index)
    if df.index.tz is not None:
        # Keep the local (exchange) calendar date, then drop the tz label so
        # that data from different stocks lines up on plain dates.
        df.index = df.index.tz_localize(None)
    df.index = df.index.normalize()
    df.index.name = "Date"
    df = df.sort_index()

    # 3. Duplicate dates ---------------------------------------------------
    dup_mask = df.index.duplicated(keep="last")
    report.duplicates_removed = int(dup_mask.sum())
    df = df[~dup_mask]

    # 4. Numeric types -----------------------------------------------------
    numeric_cols = [c for c in PRICE_COLUMNS + ACTION_COLUMNS if c in df.columns]
    df[numeric_cols] = df[numeric_cols].apply(pd.to_numeric, errors="coerce")

    # 5. Rows without a Close price ---------------------------------------
    empty_mask = df["Close"].isna()
    report.empty_rows_removed = int(empty_mask.sum())
    df = df[~empty_mask]

    # 6. Impossible prices -------------------------------------------------
    prices = df[_OHLC]
    invalid_mask = (
        (prices <= 0).any(axis=1)
        | (df["High"] < df["Low"])
        | (df["Close"] > df["High"])
        | (df["Close"] < df["Low"])
    )
    report.invalid_rows_removed = int(invalid_mask.sum())
    df = df[~invalid_mask]

    # 7. Placeholder bars (holidays) -----------------------------------------
    flat = (df["Open"] == df["High"]) & (df["High"] == df["Low"]) & (df["Low"] == df["Close"])
    placeholder_mask = flat & (df["Volume"] == 0)
    report.placeholder_rows_removed = int(placeholder_mask.sum())
    if report.placeholder_rows_removed:
        report.notes.append(
            "Removed zero-volume placeholder bar(s) on: "
            + ", ".join(d.strftime("%Y-%m-%d") for d in df.index[placeholder_mask])
        )
    df = df[~placeholder_mask]

    # 8. Adjusted Close ----------------------------------------------------
    if "Adj Close" not in df.columns or df["Adj Close"].isna().all():
        df["Adj Close"] = df["Close"]
        report.adj_close_missing = True
        report.notes.append(
            "Provider returned no Adjusted Close; using Close as a fallback."
        )
    else:
        # A few individual gaps: fall back to Close for just those days.
        gaps = df["Adj Close"].isna()
        if gaps.any():
            df.loc[gaps, "Adj Close"] = df.loc[gaps, "Close"]
            report.notes.append(
                f"{int(gaps.sum())} missing Adjusted Close value(s) replaced by Close."
            )

    # Volume: a missing volume is reported, not invented.
    if df["Volume"].isna().any():
        report.notes.append(
            f"{int(df['Volume'].isna().sum())} row(s) have missing Volume."
        )

    # Final column order: prices first, then corporate actions if present.
    ordered = PRICE_COLUMNS + [c for c in ACTION_COLUMNS if c in df.columns]
    df = df[ordered]

    report.rows_out = len(df)
    if report.rows_removed:
        logger.info(
            "Cleaning removed %d row(s): %d duplicate, %d empty, %d invalid, "
            "%d placeholder.",
            report.rows_removed,
            report.duplicates_removed,
            report.empty_rows_removed,
            report.invalid_rows_removed,
            report.placeholder_rows_removed,
        )
    return df, report


def split_incomplete_bar(df: pd.DataFrame, interval: str,
                         now: pd.Timestamp | None = None
                         ) -> tuple[pd.DataFrame, pd.Timestamp | None]:
    """
    Separate a still-forming last bar from the finished ones.

    During NSE hours Yahoo includes today's bar (or this week's) while trading
    is still going on. Only the *last* row can be incomplete, because every
    earlier bar belongs to a period that has already ended.

    Args:
        df: clean price data (tz-naive dates, as returned by clean_price_data).
        interval: "1d" or "1wk".
        now: the time to judge by (default: now in India). Tests pass a fixed time.

    Returns:
        (finished bars only, date of the incomplete bar or None). The input is
        not modified.
    """
    # Imported here: utils.market_hours is small, but keeping the import local
    # makes it obvious this is the only cleaning step that depends on the clock.
    from utils.market_hours import is_bar_complete

    if df.empty:
        return df, None
    last = df.index[-1]
    if is_bar_complete(last, interval, now):
        return df, None
    return df.iloc[:-1], last
