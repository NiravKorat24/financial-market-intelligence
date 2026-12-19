"""
The portfolio's building blocks: transactions, open lots and closed trades.

A transaction is what you did (buy, sell, dividend). Everything else (lots,
holdings, profit, returns) is calculated from the list of transactions, so
there is one source of truth and nothing to get out of sync.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from utils.helpers import normalize_ticker

BUY, SELL, DIVIDEND = "BUY", "SELL", "DIVIDEND"
SPLIT, BONUS = "SPLIT", "BONUS"
KINDS: tuple[str, ...] = (BUY, SELL, DIVIDEND, SPLIT, BONUS)
# Corporate actions change the number of shares but move no money.
SHARE_EVENTS: tuple[str, ...] = (SPLIT, BONUS)

# Listed equity held for more than 12 months counts as long-term under the
# Income-tax Act (section 2(42A)); 12 months or less is short-term. We only
# label trades; tax rates change with budgets, so no tax is calculated.
LONG_TERM_MONTHS: int = 12


@dataclass(frozen=True)
class Transaction:
    """
    One thing you did.

    BUY / SELL: `quantity` whole shares at `price` rupees each, plus `charges`
    (brokerage, STT, stamp duty, exchange and SEBI fees, GST, DP charge) in
    rupees for the whole order.
    DIVIDEND: `quantity` shares that received `price` rupees per share
    (amount = quantity x price); `charges` is any tax deducted (TDS).
    SPLIT: `quantity` is the ratio, new shares per old share (2 for a split of
    one share into two; 0.5 for a 2-into-1 consolidation). Cost and buy dates
    carry over. `price` is unused (stored as 1).
    BONUS: `quantity` bonus shares received, at zero cost, acquired on this
    date (as Indian tax rules treat them). `price` is unused (stored as 1).
    """

    date: date
    symbol: str
    kind: str
    quantity: float
    price: float
    charges: float = 0.0
    note: str = ""
    id: int | None = None

    @property
    def value(self) -> float:
        """Quantity x price, before charges (0 for splits and bonuses)."""
        return 0.0 if self.kind in SHARE_EVENTS else self.quantity * self.price

    @property
    def cash_flow(self) -> float:
        """Money in (+) or out (-) of your pocket, charges included."""
        if self.kind in SHARE_EVENTS:
            return 0.0
        if self.kind == BUY:
            return -(self.value + self.charges)
        return self.value - self.charges


def validate(raw: dict, today: date) -> Transaction:
    """
    Check one transaction and return it cleaned. Raises ValueError with a
    plain message on the first problem found.
    """
    kind = str(raw.get("kind", "")).strip().upper()
    if kind not in KINDS:
        raise ValueError(f"Type must be one of {', '.join(KINDS)}, not '{raw.get('kind')}'.")
    try:
        symbol = normalize_ticker(str(raw.get("symbol", "")))
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if symbol.startswith("^"):
        raise ValueError(f"'{symbol}' is an index; you can't hold an index directly.")
    when = raw.get("date")
    try:
        when = date.fromisoformat(str(when)[:10]) if not isinstance(when, date) else when
    except ValueError as exc:
        raise ValueError(f"Date '{raw.get('date')}' is not a date (use YYYY-MM-DD).") from exc
    if when > today:
        raise ValueError(f"Date {when} is in the future.")
    if kind in SHARE_EVENTS:
        raw = {**raw, "price": 1.0, "charges": 0.0}
    try:
        quantity = float(raw.get("quantity"))
        price = float(raw.get("price"))
        charges = float(raw.get("charges") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("Quantity, price and charges must be numbers.") from exc
    if quantity <= 0:
        raise ValueError("Quantity must be more than 0.")
    if kind in (BUY, SELL, BONUS) and quantity != int(quantity):
        raise ValueError("NSE shares trade in whole numbers: quantity must be a whole number.")
    if kind == SPLIT and quantity == 1:
        raise ValueError("A split ratio of 1 changes nothing: use new shares per old share, "
                         "e.g. 2 for a 1-into-2 split.")
    if price <= 0:
        raise ValueError("Price must be more than 0.")
    if charges < 0:
        raise ValueError("Charges can't be negative.")
    note = str(raw.get("note") or "").strip()[:200]
    return Transaction(when, symbol, kind, quantity, price, charges, note, raw.get("id"))


@dataclass
class Lot:
    """Shares bought together and not yet sold (what FIFO sells from first)."""

    symbol: str
    buy_date: date
    quantity: float
    price: float
    cost_per_share: float          # price + buy charges spread over the shares


@dataclass(frozen=True)
class ClosedTrade:
    """Part or all of one lot, sold: the realised profit of that piece."""

    symbol: str
    buy_date: date
    sell_date: date
    quantity: float
    cost: float                    # what those shares cost, buy charges included
    proceeds: float                # what they sold for, sell charges taken off

    @property
    def pnl(self) -> float:
        return self.proceeds - self.cost

    @property
    def holding_days(self) -> int:
        return (self.sell_date - self.buy_date).days

    @property
    def term(self) -> str:
        """'Long term' if sold more than 12 calendar months after buying."""
        cutoff = (pd.Timestamp(self.buy_date) + pd.DateOffset(months=LONG_TERM_MONTHS)).date()
        return "Long term" if self.sell_date > cutoff else "Short term"


@dataclass
class PortfolioState:
    """The result of replaying every transaction in order."""

    lots: dict[str, list[Lot]] = field(default_factory=dict)
    closed: list[ClosedTrade] = field(default_factory=list)
    dividends: dict[str, float] = field(default_factory=dict)   # symbol -> net rupees

    def quantity(self, symbol: str) -> float:
        return sum(lot.quantity for lot in self.lots.get(symbol, []))

    @property
    def symbols(self) -> list[str]:
        return sorted(s for s, lots in self.lots.items() if lots)
