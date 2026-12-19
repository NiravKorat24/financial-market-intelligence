"""
Storing your transactions: one SQLite file in user_data/ (never committed).

SQLite is a single file that ships with Python, so there's nothing to install
or run. The file lives on the computer running the app. On a shared online
deployment everyone using the app would share it: there are no user accounts,
so this is a single-user, local tool, not a secure multi-user service.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from datetime import date
from pathlib import Path

import pandas as pd

from portfolio.models import BONUS, BUY, SELL, SPLIT, Transaction, validate
from utils.config import PORTFOLIO_DB_PATH

COLUMNS = ["id", "date", "symbol", "kind", "quantity", "price", "charges", "note"]
CSV_COLUMNS = COLUMNS[1:]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    date     TEXT    NOT NULL,
    symbol   TEXT    NOT NULL,
    kind     TEXT    NOT NULL CHECK (kind IN ('BUY', 'SELL', 'DIVIDEND', 'SPLIT', 'BONUS')),
    quantity REAL    NOT NULL CHECK (quantity > 0),
    price    REAL    NOT NULL CHECK (price > 0),
    charges  REAL    NOT NULL DEFAULT 0 CHECK (charges >= 0),
    note     TEXT    NOT NULL DEFAULT ''
)
"""


def check_holdings(transactions: Iterable[Transaction]) -> None:
    """
    Replay in date order and raise ValueError if any sell is for more shares
    than were held on that date (you can't sell what you don't own).
    """
    held: dict[str, float] = {}
    ordered = sorted(transactions, key=lambda t: (t.date, t.kind != BUY, t.id or 0))
    for t in ordered:
        if t.kind == BUY:
            held[t.symbol] = held.get(t.symbol, 0) + t.quantity
        elif t.kind == SELL:
            have = held.get(t.symbol, 0)
            if t.quantity > have + 1e-9:
                raise ValueError(f"On {t.date} you sell {t.quantity:g} {t.symbol} but hold "
                                 f"only {have:g} then.")
            held[t.symbol] = have - t.quantity
        elif t.kind in (SPLIT, BONUS):
            have = held.get(t.symbol, 0)
            if have <= 1e-9:
                raise ValueError(f"On {t.date} there is a {t.kind.lower()} for {t.symbol} "
                                 "but you hold none then.")
            held[t.symbol] = have * t.quantity if t.kind == SPLIT else have + t.quantity


class TransactionStore:
    """Add, list, delete, import and export transactions in one SQLite file."""

    def __init__(self, path: Path | None = None) -> None:
        # Looked up at call time so tests can point it at a temporary folder.
        self.path = Path(path) if path is not None else Path(PORTFOLIO_DB_PATH)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.execute(_SCHEMA)
        return conn

    def all(self) -> list[Transaction]:
        """Every transaction, oldest first."""
        if not self.path.exists():
            return []
        with closing(self._connect()) as conn:
            rows = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM transactions "
                                "ORDER BY date, id").fetchall()
        return [Transaction(date.fromisoformat(r[1]), r[2], r[3], r[4], r[5], r[6], r[7], r[0])
                for r in rows]

    def table(self) -> pd.DataFrame:
        rows = [{"id": t.id, "date": t.date, "symbol": t.symbol, "kind": t.kind,
                 "quantity": t.quantity, "price": t.price, "charges": t.charges,
                 "note": t.note} for t in self.all()]
        return pd.DataFrame(rows, columns=COLUMNS)

    def add(self, raw: dict, today: date) -> Transaction:
        """Validate and save one transaction. Raises ValueError if it's not valid."""
        return self.add_many([raw], today)[0]

    def add_many(self, raws: list[dict], today: date) -> list[Transaction]:
        """
        Validate every row, check no sell exceeds the shares held, then save
        all of them or none (one database transaction).
        """
        new = []
        for i, raw in enumerate(raws, start=1):
            try:
                new.append(validate({**raw, "id": None}, today))
            except ValueError as exc:
                raise ValueError(f"Row {i}: {exc}" if len(raws) > 1 else str(exc)) from exc
        check_holdings([*self.all(), *new])
        saved = []
        with closing(self._connect()) as conn, conn:
            for t in new:
                cur = conn.execute(
                    "INSERT INTO transactions (date, symbol, kind, quantity, price, charges, "
                    "note) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (t.date.isoformat(), t.symbol, t.kind, t.quantity, t.price, t.charges,
                     t.note))
                saved.append(Transaction(t.date, t.symbol, t.kind, t.quantity, t.price,
                                         t.charges, t.note, cur.lastrowid))
        return saved

    def delete(self, transaction_id: int) -> None:
        """Delete one transaction, unless that would leave a sell without shares."""
        remaining = [t for t in self.all() if t.id != transaction_id]
        check_holdings(remaining)
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))

    def clear(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM transactions")

    # CSV --------------------------------------------------------------------
    def export_csv(self) -> str:
        return self.table()[CSV_COLUMNS].to_csv(index=False)

    def import_csv(self, frame: pd.DataFrame, today: date) -> list[Transaction]:
        """
        Add rows from a CSV with columns date, symbol, kind, quantity, price
        and optionally charges and note. All rows are added or none.
        """
        frame = frame.rename(columns=lambda c: str(c).strip().lower())
        missing = {"date", "symbol", "kind", "quantity", "price"} - set(frame.columns)
        if missing:
            raise ValueError(f"The CSV needs columns: {', '.join(sorted(missing))}.")
        if frame.empty:
            raise ValueError("The CSV has no rows.")
        rows = frame.where(frame.notna(), None).to_dict("records")
        return self.add_many(rows, today)
