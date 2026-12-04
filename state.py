import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from risk import Position

class StateStore:
    """Durable local SQLite ledger for paper positions and estimated gross P/L."""
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS open_position (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    amount REAL NOT NULL CHECK (amount > 0),
                    entry_price REAL NOT NULL CHECK (entry_price > 0),
                    opened_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    amount REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    gross_pnl REAL NOT NULL,
                    reason TEXT NOT NULL,
                    closed_at TEXT NOT NULL,
                    utc_day TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS daily_pnl (
                    utc_day TEXT PRIMARY KEY,
                    gross_pnl REAL NOT NULL DEFAULT 0
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=10000")
        return db

    @staticmethod
    def _now():
        return datetime.now(timezone.utc)

    def load_position(self) -> Position | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT amount, entry_price FROM open_position WHERE id=1"
            ).fetchone()
        return Position(amount=float(row[0]), entry_price=float(row[1])) if row else None

    def save_position(self, position: Position):
        now = self._now().isoformat()
        with self._connect() as db:
            db.execute("""
                INSERT INTO open_position(id, amount, entry_price, opened_at)
                VALUES(1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    amount=excluded.amount,
                    entry_price=excluded.entry_price,
                    opened_at=excluded.opened_at
            """, (position.amount, position.entry_price, now))

    def get_daily_pnl(self) -> float:
        day = self._now().date().isoformat()
        with self._connect() as db:
            row = db.execute(
                "SELECT gross_pnl FROM daily_pnl WHERE utc_day=?", (day,)
            ).fetchone()
        return float(row[0]) if row else 0.0

    def close_position(self, position: Position, exit_price: float, reason: str) -> tuple[float, float]:
        now = self._now()
        day = now.date().isoformat()
        pnl = (exit_price - position.entry_price) * position.amount
        with self._connect() as db:
            row = db.execute(
                "SELECT amount, entry_price FROM open_position WHERE id=1"
            ).fetchone()
            if row is None:
                raise RuntimeError("No persisted open position; refusing to record a close")
            if abs(float(row[0]) - position.amount) > 1e-12 or abs(float(row[1]) - position.entry_price) > 1e-12:
                raise RuntimeError("Persisted position differs from memory; manual reconciliation required")
            db.execute("""
                INSERT INTO trades(amount, entry_price, exit_price, gross_pnl, reason, closed_at, utc_day)
                VALUES(?, ?, ?, ?, ?, ?, ?)
            """, (position.amount, position.entry_price, exit_price, pnl, reason, now.isoformat(), day))
            db.execute("""
                INSERT INTO daily_pnl(utc_day, gross_pnl) VALUES(?, ?)
                ON CONFLICT(utc_day) DO UPDATE SET gross_pnl=gross_pnl + excluded.gross_pnl
            """, (day, pnl))
            db.execute("DELETE FROM open_position WHERE id=1")
            total = db.execute(
                "SELECT gross_pnl FROM daily_pnl WHERE utc_day=?", (day,)
            ).fetchone()[0]
        return pnl, float(total)
