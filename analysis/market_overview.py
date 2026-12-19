"""
Market overview: how the whole market moved, not one stock.

Four views, each from data the app already loads:

1. Index returns (`index_returns`): NIFTY 50, SENSEX, NIFTY Bank, midcaps,
   India VIX and the NSE sector indices over 1 day, 1 week, 1 month,
   3 months, year to date and 1 year, from their daily closes.
2. Breadth (`market_breadth`): how many NSE companies rose, fell or stayed
   flat today, and how many are at a 52-week high or low, from the quote
   snapshot (Stage 3).
3. Trend breadth (`trend_breadth`): the share of the largest companies
   trading above their 50-day and 200-day averages, from the price panel.
4. Movers (`top_movers`) and Yahoo-sector moves (`sector_moves`).

Dates are never mixed: an index whose last close is older than the others'
is kept in the table but marked stale and left out of rankings, and breadth
only counts quotes from the snapshot's own trading day.

Nothing here predicts anything. These are descriptions of the last session
and the recent past.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from data.market_snapshot import COMPANY_KINDS

# Trading days in each look-back window (1 week = 5 sessions, and so on).
RETURN_WINDOWS: dict[str, int] = {"1D": 1, "1W": 5, "1M": 21, "3M": 63}
WINDOW_LABELS: dict[str, str] = {"1D": "1 day", "1W": "1 week", "1M": "1 month",
                                 "3M": "3 months", "YTD": "Year to date", "1Y": "1 year"}


# --------------------------------------------------------------------------- #
# Index returns
# --------------------------------------------------------------------------- #
def window_returns(close: pd.Series) -> dict[str, float]:
    """
    Returns over each window, as fractions, from one series of daily closes.

    YTD runs from the last close of the previous calendar year; 1Y from the
    last close on or before the same date a year earlier. A window longer
    than the history is NaN, never a shorter window passed off as the full one.
    """
    close = close.dropna().astype(float)
    out: dict[str, float] = {}
    last = close.iloc[-1] if len(close) else np.nan
    for key, bars in RETURN_WINDOWS.items():
        out[key] = float(last / close.iloc[-1 - bars] - 1) if len(close) > bars else np.nan
    if len(close) == 0:
        out["YTD"] = out["1Y"] = np.nan
        return out
    end = close.index[-1]
    before_year = close[close.index < pd.Timestamp(year=end.year, month=1, day=1)]
    out["YTD"] = float(last / before_year.iloc[-1] - 1) if len(before_year) else np.nan
    year_ago = end - pd.DateOffset(years=1)
    earlier = close[close.index <= year_ago]
    # Must reach back to within a week of the date, or the window is too short.
    covers = len(earlier) and earlier.index[-1] >= year_ago - pd.Timedelta(days=7)
    out["1Y"] = float(last / earlier.iloc[-1] - 1) if covers else np.nan
    return out


def index_returns(closes: dict[str, pd.Series], names: dict[str, str]) -> pd.DataFrame:
    """
    One row per index: name, last close, its date, each window's return and
    `stale` (True if its last close is older than the most common last date).

    Indices with no data are left out; the caller lists them separately.
    """
    rows = []
    for symbol, close in closes.items():
        close = close.dropna()
        if close.empty:
            continue
        rows.append({"symbol": symbol, "name": names.get(symbol, symbol),
                     "close": float(close.iloc[-1]), "date": close.index[-1],
                     **window_returns(close)})
    if not rows:
        return pd.DataFrame(columns=["name", "close", "date", *WINDOW_LABELS, "stale"])
    table = pd.DataFrame(rows).set_index("symbol")
    common = table["date"].mode().iloc[0]
    table["stale"] = table["date"] < common
    return table


def ranked(table: pd.DataFrame, window: str) -> pd.Series:
    """One window's returns for the up-to-date indices, best first (stale ones left out)."""
    fresh = table[~table["stale"]]
    return fresh.set_index("name")[window].dropna().sort_values(ascending=False)


# --------------------------------------------------------------------------- #
# Breadth
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Breadth:
    """Advancers, decliners and 52-week extremes for one trading day."""

    date: pd.Timestamp | None
    advancing: int
    declining: int
    unchanged: int
    new_highs: int
    new_lows: int
    left_out: int            # companies whose last quote is from an earlier day

    @property
    def total(self) -> int:
        return self.advancing + self.declining + self.unchanged

    @property
    def advance_decline_ratio(self) -> float | None:
        """Advancers / decliners; None when nothing fell."""
        return self.advancing / self.declining if self.declining else None

    @property
    def advancing_share(self) -> float | None:
        return self.advancing / self.total if self.total else None


def market_breadth(snapshot: pd.DataFrame) -> Breadth:
    """
    Breadth across NSE companies (main board and SME; no ETFs or REITs).

    Only companies quoted on the snapshot's most common quote date count:
    a stock that did not trade today has yesterday's change in its quote,
    which would mix two days. They are counted in `left_out` instead.
    A 52-week high or low means today's price is at (or beyond) Yahoo's
    52-week high or low.
    """
    companies = snapshot[snapshot["kind"].isin(COMPANY_KINDS)]
    dates = companies["quote_time"].dropna().dt.tz_localize(None).dt.normalize()
    if dates.empty:
        return Breadth(None, 0, 0, 0, 0, 0, len(companies))
    day = dates.mode().iloc[0]
    today = companies.loc[dates.index[dates == day]]
    change = today["change_1d"].dropna()
    price = today["price"]
    return Breadth(
        date=day,
        advancing=int((change > 0).sum()),
        declining=int((change < 0).sum()),
        unchanged=int((change == 0).sum()),
        new_highs=int((price >= today["high_52w"]).sum()),
        new_lows=int((price <= today["low_52w"]).sum()),
        left_out=len(companies) - len(today),
    )


def trend_breadth(prices: dict[str, pd.DataFrame], as_of: pd.Timestamp | None
                  ) -> dict[str, float | int]:
    """
    Share of stocks above their 50-day and 200-day simple moving averages.

    Uses Close, like the charts. Stocks whose prices end before `as_of`, or
    that have too little history for an average, are not counted in that
    average's share (`counted_50`, `counted_200` say how many were).
    """
    above = {50: 0, 200: 0}
    counted = {50: 0, 200: 0}
    for df in prices.values():
        if as_of is not None and df.index.max() < as_of:
            continue
        close = df["Close"].astype(float)
        for window in (50, 200):
            if len(close) >= window:
                counted[window] += 1
                above[window] += int(close.iloc[-1] > close.tail(window).mean())
    return {
        "above_50": above[50] / counted[50] if counted[50] else np.nan,
        "above_200": above[200] / counted[200] if counted[200] else np.nan,
        "counted_50": counted[50], "counted_200": counted[200],
    }


# --------------------------------------------------------------------------- #
# Movers and sectors
# --------------------------------------------------------------------------- #
def _todays_companies(snapshot: pd.DataFrame, size: int | None) -> pd.DataFrame:
    """Companies quoted on the snapshot's main day, optionally the `size` largest."""
    companies = snapshot[snapshot["kind"].isin(COMPANY_KINDS)].copy()
    dates = companies["quote_time"].dt.tz_localize(None).dt.normalize()
    if dates.notna().any():
        companies = companies[dates == dates.mode().iloc[0]]
    if size is not None:
        companies = companies.dropna(subset=["market_cap"]).nlargest(size, "market_cap")
    return companies


def top_movers(snapshot: pd.DataFrame, size: int = 500, count: int = 10,
               max_move: float = 0.20) -> dict[str, pd.DataFrame]:
    """
    Biggest gainers and losers, and the most traded, among the `size` largest
    companies. Limiting to large companies keeps out illiquid stocks whose
    one-trade "jumps" say little about the market.

    A day change beyond `max_move` (20%, NSE's widest daily price band) is
    almost always a split, bonus or demerger that Yahoo's day change does not
    adjust for (e.g. -50% on a 1:1 bonus). Those go into "suspect" instead
    of topping the gainers or losers.

    Traded value = price x volume (rupees), Yahoo's day volume.
    """
    pool = _todays_companies(snapshot, size)
    pool = pool.assign(traded_value=pool["price"] * pool["volume"])
    cols = ["name", "sector", "price", "change_1d", "traded_value", "market_cap"]
    moved = pool.dropna(subset=["change_1d"])
    suspect = moved["change_1d"].abs() > max_move
    moved, odd = moved[~suspect], moved[suspect]
    return {
        "suspect": odd[cols],
        "gainers": moved[moved["change_1d"] > 0].nlargest(count, "change_1d")[cols],
        "losers": moved[moved["change_1d"] < 0].nsmallest(count, "change_1d")[cols],
        "active": pool.dropna(subset=["traded_value"]).nlargest(count, "traded_value")[cols],
    }


def sector_moves(snapshot: pd.DataFrame, size: int | None = 500,
                 max_move: float = 0.20) -> pd.DataFrame:
    """
    Today's move per Yahoo sector among the `size` largest companies:
    stocks counted, share rising, median change and market-cap-weighted change.
    Companies without a sector are left out (Yahoo gives none for them).
    """
    pool = _todays_companies(snapshot, size).dropna(subset=["sector", "change_1d"])
    # Leave out likely corporate actions (see top_movers), which would skew the averages.
    pool = pool[pool["change_1d"].abs() <= max_move]
    if pool.empty:
        return pd.DataFrame(columns=["stocks", "rising", "median_change", "weighted_change"])

    def summary(group: pd.DataFrame) -> pd.Series:
        weights = group["market_cap"].fillna(0)
        weighted = (float((group["change_1d"] * weights).sum() / weights.sum())
                    if weights.sum() > 0 else np.nan)
        return pd.Series({"stocks": len(group), "rising": float((group["change_1d"] > 0).mean()),
                          "median_change": float(group["change_1d"].median()),
                          "weighted_change": weighted})

    rows = {sector: summary(group) for sector, group in pool.groupby("sector")}
    table = pd.DataFrame(rows).T
    table["stocks"] = table["stocks"].astype(int)
    return table.sort_values("weighted_change", ascending=False)
