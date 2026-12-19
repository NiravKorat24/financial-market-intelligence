"""
From transactions to holdings: FIFO lots, realised and unrealised profit, and
the portfolio's value on every trading day.

FIFO (first in, first out): a sale uses up the oldest shares first. It's the
method Indian tax rules use for shares held in demat form, so the realised
profits and holding periods here line up with a broker's tax P&L report
(charges are handled the same way: added to the buy cost, taken off the sale).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

import numpy as np
import pandas as pd

from portfolio.models import (
    BONUS,
    BUY,
    DIVIDEND,
    SELL,
    SPLIT,
    ClosedTrade,
    Lot,
    PortfolioState,
    Transaction,
)


def ordered(transactions: Iterable[Transaction]) -> list[Transaction]:
    """Date order; on the same day buys come before sells, then the order entered."""
    return sorted(transactions, key=lambda t: (t.date, t.kind != BUY, t.id or 0))


def replay(transactions: Iterable[Transaction]) -> PortfolioState:
    """
    Apply every transaction in order and return the open lots, closed trades
    and dividends. Raises ValueError if a sale is larger than the shares held.
    """
    state = PortfolioState()
    for t in ordered(transactions):
        if t.kind == BUY:
            state.lots.setdefault(t.symbol, []).append(
                Lot(t.symbol, t.date, t.quantity, t.price, (t.value + t.charges) / t.quantity))
        elif t.kind == SELL:
            lots = state.lots.get(t.symbol, [])
            if t.quantity > sum(lot.quantity for lot in lots) + 1e-9:
                raise ValueError(f"On {t.date} you sell {t.quantity:g} {t.symbol} but hold "
                                 f"only {sum(lot.quantity for lot in lots):g}.")
            per_share = (t.value - t.charges) / t.quantity
            left = t.quantity
            while left > 1e-9:
                lot = lots[0]
                used = min(lot.quantity, left)
                state.closed.append(ClosedTrade(t.symbol, lot.buy_date, t.date, used,
                                                used * lot.cost_per_share, used * per_share))
                lot.quantity -= used
                left -= used
                if lot.quantity <= 1e-9:
                    lots.pop(0)
        elif t.kind == DIVIDEND:
            state.dividends[t.symbol] = state.dividends.get(t.symbol, 0.0) + t.value - t.charges
        elif t.kind in (SPLIT, BONUS):
            lots = state.lots.get(t.symbol, [])
            if not lots:
                raise ValueError(f"On {t.date} there is a {t.kind.lower()} for {t.symbol} "
                                 "but you hold none.")
            if t.kind == SPLIT:
                # Same money, more (or fewer) shares: cost per share and price scale down.
                for lot in lots:
                    lot.quantity *= t.quantity
                    lot.cost_per_share /= t.quantity
                    lot.price /= t.quantity
            else:
                lots.append(Lot(t.symbol, t.date, t.quantity, 0.0, 0.0))
    return state


def share_factors(transactions: Iterable[Transaction]) -> dict[str, list[tuple[date, float]]]:
    """
    For each symbol, its splits and bonuses as (date, factor): how many shares
    each share held just before became. Yahoo's closes are adjusted for these
    over the whole history, so share counts before an event are scaled by the
    later factors to match them.
    """
    held: dict[str, float] = {}
    out: dict[str, list[tuple[date, float]]] = {}
    for t in ordered(transactions):
        have = held.get(t.symbol, 0.0)
        if t.kind == BUY:
            held[t.symbol] = have + t.quantity
        elif t.kind == SELL:
            held[t.symbol] = have - t.quantity
        elif t.kind in (SPLIT, BONUS) and have > 0:
            factor = t.quantity if t.kind == SPLIT else (have + t.quantity) / have
            out.setdefault(t.symbol, []).append((t.date, factor))
            held[t.symbol] = have * factor
    return out


HOLDING_COLUMNS = ["quantity", "avg_cost", "invested", "price", "price_date", "value",
                   "unrealised", "unrealised_pct", "weight", "first_bought"]


def holdings_table(state: PortfolioState,
                   prices: dict[str, tuple[float, pd.Timestamp]]) -> pd.DataFrame:
    """
    One row per stock you still hold.

    avg_cost = what the open shares cost per share, buy charges included
    (FIFO: only the shares not yet sold). Value and unrealised profit use the
    last close in `prices`; a stock with no price has them missing, not zero.
    Unrealised profit does not take off the charges a sale would cost.
    """
    rows = {}
    for symbol in state.symbols:
        lots = state.lots[symbol]
        qty = sum(lot.quantity for lot in lots)
        invested = sum(lot.quantity * lot.cost_per_share for lot in lots)
        price, when = prices.get(symbol, (np.nan, pd.NaT))
        value = qty * price if pd.notna(price) else np.nan
        rows[symbol] = {"quantity": qty, "avg_cost": invested / qty, "invested": invested,
                        "price": price, "price_date": when, "value": value,
                        "unrealised": value - invested,
                        "unrealised_pct": (value - invested) / invested,
                        "first_bought": min(lot.buy_date for lot in lots)}
    table = pd.DataFrame.from_dict(rows, orient="index", columns=HOLDING_COLUMNS)
    total = table["value"].sum(min_count=1)
    table["weight"] = table["value"] / total if pd.notna(total) and total else np.nan
    table.index.name = "symbol"
    return table.sort_values("value", ascending=False, na_position="last")


def summary(state: PortfolioState, holdings: pd.DataFrame) -> dict[str, float]:
    """Headline numbers. `value` is NaN if any holding has no price."""
    realised = sum(t.pnl for t in state.closed)
    dividends = sum(state.dividends.values())
    invested = float(holdings["invested"].sum()) if len(holdings) else 0.0
    value = (float(holdings["value"].sum()) if holdings["value"].notna().all() else np.nan) \
        if len(holdings) else 0.0
    unrealised = value - invested
    return {"invested": invested, "value": value, "unrealised": unrealised,
            "realised": realised, "dividends": dividends,
            "total_pnl": unrealised + realised + dividends}


def closed_trades_table(state: PortfolioState) -> pd.DataFrame:
    rows = [{"symbol": t.symbol, "bought": t.buy_date, "sold": t.sell_date,
             "quantity": t.quantity, "cost": t.cost, "proceeds": t.proceeds, "pnl": t.pnl,
             "return": t.pnl / t.cost if t.cost else np.nan, "days_held": t.holding_days,
             "term": t.term} for t in state.closed]
    cols = ["symbol", "bought", "sold", "quantity", "cost", "proceeds", "pnl", "return",
            "days_held", "term"]
    return pd.DataFrame(rows, columns=cols).sort_values("sold", ascending=False,
                                                         ignore_index=True)


# --------------------------------------------------------------------------- #
# Value over time
# --------------------------------------------------------------------------- #
# A stock missing a close on a day (holiday-only listing, suspension) keeps its
# last close for at most this many trading days; after that its value is
# unknown and the day is left out instead of guessed.
MAX_STALE_DAYS = 5


def value_history(transactions: Iterable[Transaction], closes: dict[str, pd.Series],
                  end: date | None = None) -> pd.DataFrame:
    """
    The portfolio on every trading day from the first transaction.

    Columns:
      value     market value of the shares held at that day's close
      invested  money put in so far (buys) minus money taken out (sells,
                dividends): your net contribution
      flow      that day's contribution (+ in, - out)
      return    the day's time-weighted return:
                (value + money out) / (previous value + money in) - 1,
                so adding or taking out money is not counted as a gain or loss

    Holdings change at the close of the transaction day. Days on which any
    held stock has no usable close are dropped. Share counts are expressed in
    today's units (after splits and bonuses), because Yahoo's closes are.
    """
    txns = ordered(transactions)
    if not txns:
        return pd.DataFrame(columns=["value", "invested", "flow", "return"])
    start = pd.Timestamp(txns[0].date)
    symbols = sorted({t.symbol for t in txns if t.kind in (BUY, SELL)})
    frame = pd.DataFrame({s: closes[s] for s in symbols if s in closes})
    frame = frame[frame.index >= start]
    if end is not None:
        frame = frame[frame.index <= pd.Timestamp(end)]
    if frame.empty:
        return pd.DataFrame(columns=["value", "invested", "flow", "return"])
    frame = frame.ffill(limit=MAX_STALE_DAYS)
    dates = frame.index

    shares = pd.DataFrame(0.0, index=dates, columns=symbols)
    money_in = pd.Series(0.0, index=dates)     # paid for buys, charges included
    money_out = pd.Series(0.0, index=dates)    # received from sells and dividends
    factors = share_factors(txns)
    for t in txns:
        if t.kind in (SPLIT, BONUS):
            continue          # already in the share counts, scaled below
        # A transaction on a non-trading day counts from the next trading day.
        pos = dates.searchsorted(pd.Timestamp(t.date))
        if pos >= len(dates):
            continue
        day = dates[pos]
        # In today's share units: times every later split or bonus factor.
        units = t.quantity * float(np.prod([f for d, f in factors.get(t.symbol, [])
                                            if d > t.date] or [1.0]))
        if t.kind == BUY:
            shares.loc[day:, t.symbol] += units
        elif t.kind == SELL:
            shares.loc[day:, t.symbol] -= units
        if t.cash_flow < 0:
            money_in[day] += -t.cash_flow
        else:
            money_out[day] += t.cash_flow

    priced = frame.reindex(columns=symbols)
    held = shares.gt(1e-9)
    usable = ~(held & priced.isna()).any(axis=1)
    value = (shares * priced.fillna(0)).sum(axis=1)
    out = pd.DataFrame({"value": value, "flow": money_in - money_out,
                        "money_in": money_in, "money_out": money_out})
    out["invested"] = out["flow"].cumsum()
    out = out[usable]
    # Exact for trades done during the day: what you started with plus what
    # you paid in, against what you ended with plus what you took out.
    #   return = (value + money out) / (previous value + money in) - 1
    # A buy above the close shows as a loss that day, a sale above it as a gain.
    base = out["value"].shift(1).fillna(0) + out["money_in"]
    out["return"] = ((out["value"] + out["money_out"]) / base - 1).where(base > 0)
    return out[["value", "invested", "flow", "return"]]
