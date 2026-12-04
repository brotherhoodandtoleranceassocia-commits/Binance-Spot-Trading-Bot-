"""Durable, exchange-agnostic order journal. It never submits exchange orders."""
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

STATUSES = {
    'intent', 'submitting', 'submitted', 'partially_filled',
    'filled', 'canceled', 'rejected', 'unknown',
}
TERMINAL = {'filled', 'canceled', 'rejected'}
TRANSITIONS = {
    'intent': {'submitting', 'rejected'},
    'submitting': {'submitted', 'partially_filled', 'filled', 'rejected', 'unknown'},
    'submitted': {'partially_filled', 'filled', 'canceled', 'rejected', 'unknown'},
    'partially_filled': {'partially_filled', 'filled', 'canceled', 'unknown'},
    # An unknown outcome may only be resolved after querying Binance by client ID.
    'unknown': {'submitted', 'partially_filled', 'filled', 'canceled', 'rejected'},
    'filled': set(), 'canceled': set(), 'rejected': set(),
}


@dataclass(frozen=True)
class OrderRecord:
    client_order_id: str
    symbol: str
    side: str
    order_type: str
    quantity: str
    status: str
    exchange_order_id: str | None
    filled_quantity: str
    average_price: str | None
    created_at: str
    updated_at: str


class OrderJournal:
    """SQLite order-intent ledger with unique client IDs and guarded status transitions.

    A timeout after an exchange submission must be recorded as 'unknown'. The caller
    must query the exchange by the same client_order_id before resolving that status.
    Never generate a new client ID to retry an order with an unknown outcome.
    """
    def __init__(self, db_path: str):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute('''
                CREATE TABLE IF NOT EXISTS order_journal (
                    client_order_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL CHECK(side IN ('buy','sell')),
                    order_type TEXT NOT NULL,
                    quantity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    exchange_order_id TEXT,
                    filled_quantity TEXT NOT NULL DEFAULT '0',
                    average_price TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            ''')
            db.execute('CREATE INDEX IF NOT EXISTS idx_order_journal_status ON order_journal(status)')

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA busy_timeout=10000')
        return db

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    def create_intent(self, *, client_order_id: str, symbol: str, side: str,
                      order_type: str, quantity: str) -> OrderRecord:
        if not client_order_id or len(client_order_id) > 36:
            raise ValueError('client_order_id must contain 1 to 36 characters')
        if not symbol or side not in {'buy', 'sell'} or not order_type or not quantity:
            raise ValueError('symbol, valid side, order_type, and quantity are required')
        now = self._now()
        with self._connect() as db:
            db.execute('''INSERT INTO order_journal
                (client_order_id, symbol, side, order_type, quantity, status,
                 filled_quantity, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'intent', '0', ?, ?)''',
                (client_order_id, symbol, side, order_type, str(quantity), now, now))
        return self.get(client_order_id)

    def get(self, client_order_id: str) -> OrderRecord:
        with self._connect() as db:
            row = db.execute('''SELECT client_order_id, symbol, side, order_type,
                quantity, status, exchange_order_id, filled_quantity, average_price,
                created_at, updated_at FROM order_journal WHERE client_order_id=?''',
                (client_order_id,)).fetchone()
        if row is None:
            raise KeyError(client_order_id)
        return OrderRecord(*row)

    def transition(self, client_order_id: str, new_status: str, *,
                   exchange_order_id: str | None = None,
                   filled_quantity: str | None = None,
                   average_price: str | None = None,\n                   exchange_confirmed: bool = False) -> OrderRecord:
        if new_status not in STATUSES:
            raise ValueError(f'unsupported order status: {new_status}')
        now = self._now()
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status FROM order_journal WHERE client_order_id=?',
                             (client_order_id,)).fetchone()
            if row is None:
                raise KeyError(client_order_id)
            old_status = row[0]
            if old_status == 'unknown' and not exchange_confirmed:\n                raise ValueError('unknown outcome requires exchange_confirmed=True after querying Binance')\n            if new_status not in TRANSITIONS[old_status]:
                raise ValueError(f'invalid order transition: {old_status} -> {new_status}')
            db.execute('''UPDATE order_journal SET status=?,
                exchange_order_id=COALESCE(?, exchange_order_id),
                filled_quantity=COALESCE(?, filled_quantity),
                average_price=COALESCE(?, average_price), updated_at=?
                WHERE client_order_id=?''',
                (new_status, exchange_order_id, filled_quantity, average_price, now, client_order_id))
        return self.get(client_order_id)

    def unresolved(self) -> list[OrderRecord]:
        with self._connect() as db:
            ids = db.execute("SELECT client_order_id FROM order_journal WHERE status NOT IN ('filled','canceled','rejected') ORDER BY created_at").fetchall()
        return [self.get(row[0]) for row in ids]

    def has_unknown_outcome(self) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT 1 FROM order_journal WHERE status='unknown' LIMIT 1").fetchone()
        return row is not None

