"""Durable, idempotent storage primitives for exchange orders and fills.

These helpers never call an exchange or submit orders. They accept a DB-API
connection; SQL is compatible with SQLite and PostgreSQL.
"""
import json
from decimal import Decimal, InvalidOperation


class LedgerConflict(ValueError):
    """Raised when an idempotency key is reused for different exchange data."""


def initialize_ledger(con):
    con.execute("""CREATE TABLE IF NOT EXISTS order_intents (
        client_order_id TEXT PRIMARY KEY,
        symbol TEXT NOT NULL,
        side TEXT NOT NULL,
        requested_amount TEXT NOT NULL,
        amount_kind TEXT NOT NULL,
        status TEXT NOT NULL,
        accounting_status TEXT NOT NULL DEFAULT 'PENDING',
        exchange_order_id TEXT,
        response_json TEXT,
        created_at BIGINT NOT NULL,
        updated_at BIGINT NOT NULL
    )""")
    # Existing deployments need a safe additive migration.
    if hasattr(con, "connection"):
        con.execute("ALTER TABLE order_intents ADD COLUMN IF NOT EXISTS accounting_status TEXT NOT NULL DEFAULT 'PENDING'")
    else:
        try:
            con.execute("ALTER TABLE order_intents ADD COLUMN accounting_status TEXT NOT NULL DEFAULT 'PENDING'")
        except Exception as exc:
            if "duplicate column" not in str(exc).lower():
                raise

    con.execute("""CREATE TABLE IF NOT EXISTS exchange_fills (
        symbol TEXT NOT NULL,
        trade_id TEXT NOT NULL,
        order_id TEXT NOT NULL,
        client_order_id TEXT,
        side TEXT NOT NULL,
        price TEXT NOT NULL,
        qty TEXT NOT NULL,
        quote_qty TEXT NOT NULL,
        commission TEXT NOT NULL,
        commission_asset TEXT NOT NULL,
        trade_time BIGINT NOT NULL,
        raw_json TEXT NOT NULL,
        PRIMARY KEY (symbol, trade_id)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS accounting_bookings (
        client_order_id TEXT PRIMARY KEY,
        symbol TEXT NOT NULL,
        order_id TEXT NOT NULL,
        side TEXT NOT NULL,
        fill_count INTEGER NOT NULL,
        result_json TEXT NOT NULL,
        booked_at BIGINT NOT NULL
    )""")
    con.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_accounting_bookings_exchange_order "
        "ON accounting_bookings(symbol,order_id)"
    )
    con.commit()


def record_order_intent(con, client_order_id, symbol, side, requested_amount,
                        amount_kind, now, *, commit=True):
    if not all(str(v).strip() for v in (
        client_order_id, symbol, side, requested_amount, amount_kind
    )):
        raise ValueError("order intent fields are required")
    if side not in ("BUY", "SELL") or amount_kind not in ("quote", "base"):
        raise ValueError("invalid order side or amount kind")
    amount = Decimal(str(requested_amount))
    if not amount.is_finite() or amount <= 0:
        raise ValueError("requested amount must be positive and finite")
    values = (str(client_order_id), str(symbol), side, str(amount),
              amount_kind, "SUBMITTING", int(now), int(now))
    cursor = con.execute("""INSERT INTO order_intents
        (client_order_id,symbol,side,requested_amount,amount_kind,status,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(client_order_id) DO NOTHING""", values)
    if getattr(cursor, "rowcount", 0) != 1:
        row = con.execute(
            "SELECT symbol,side,requested_amount,amount_kind FROM order_intents WHERE client_order_id=?",
            (str(client_order_id),)
        ).fetchone()
        expected = (str(symbol), side, str(amount), amount_kind)
        actual = tuple(row[k] for k in ("symbol", "side", "requested_amount", "amount_kind"))
        if actual != expected:
            raise LedgerConflict("client order id already belongs to a different order intent")
        raise LedgerConflict("client order id already exists; resubmission is blocked")
    if commit:
        con.commit()
    return str(client_order_id)


def update_order_intent(con, client_order_id, status, now,
                        exchange_order_id=None, response=None, *, commit=True):
    allowed = {"SUBMITTING", "UNKNOWN", "NEW", "PARTIALLY_FILLED",
               "FILLED", "CANCELED", "REJECTED", "EXPIRED"}
    if status not in allowed:
        raise ValueError("unsupported order status")
    row = con.execute(
        "SELECT status FROM order_intents WHERE client_order_id=?",
        (str(client_order_id),)
    ).fetchone()
    if row is None:
        raise LedgerConflict("order intent does not exist")
    current = row["status"]
    if current in {"FILLED", "CANCELED", "REJECTED", "EXPIRED"} and status != current:
        raise LedgerConflict("terminal order status cannot be changed")
    if current == "UNKNOWN" and status == "SUBMITTING":
        raise LedgerConflict("unknown order cannot return to submitting")
    if current == "PARTIALLY_FILLED" and status in {"NEW", "SUBMITTING"}:
        raise LedgerConflict("partially filled order cannot move backwards")
    encoded = json.dumps(response, sort_keys=True, separators=(",", ":")) if response is not None else None
    con.execute("""UPDATE order_intents SET status=?, exchange_order_id=COALESCE(?,exchange_order_id),
        response_json=COALESCE(?,response_json), updated_at=? WHERE client_order_id=?""",
        (status, str(exchange_order_id) if exchange_order_id is not None else None,
         encoded, int(now), str(client_order_id)))
    if commit:
        con.commit()


def mark_order_accounting_reconciled(con, client_order_id, now, *, commit=True):
    """Mark only the local accounting projection complete; never changes exchange status."""
    cursor = con.execute(
        "UPDATE order_intents SET accounting_status='RECONCILED', updated_at=? "
        "WHERE client_order_id=?",
        (int(now), str(client_order_id))
    )
    if getattr(cursor, "rowcount", 0) != 1:
        raise LedgerConflict("order intent does not exist")
    if commit:
        con.commit()


def insert_exchange_fills(con, symbol, side, rows, client_order_id=None, *, commit=True):
    if side not in ("BUY", "SELL") or not isinstance(rows, list) or not rows:
        raise ValueError("side and non-empty fill rows are required")
    inserted = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid fill row")
        try:
            trade_id = str(int(row["id"]))
            order_id = str(int(row["orderId"]))
            price = Decimal(str(row["price"]))
            qty = Decimal(str(row["qty"]))
            quote_qty = Decimal(str(row["quoteQty"]))
            commission = Decimal(str(row.get("commission", "0")))
            trade_time = int(row.get("time", 0))
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError("invalid exchange fill fields") from exc
        if any(not n.is_finite() or n <= 0 for n in (price, qty, quote_qty)):
            raise ValueError("fill price and quantities must be positive and finite")
        if not commission.is_finite() or commission < 0 or trade_time < 0:
            raise ValueError("invalid fill commission or timestamp")
        asset = str(row.get("commissionAsset", ""))
        if commission > 0 and not asset:
            raise ValueError("commission asset is required")
        raw = json.dumps(row, sort_keys=True, separators=(",", ":"))
        values = (str(symbol), trade_id, order_id,
                  str(client_order_id) if client_order_id else None, side,
                  str(price), str(qty), str(quote_qty), str(commission), asset,
                  trade_time, raw)
        cursor = con.execute("""INSERT INTO exchange_fills
            (symbol,trade_id,order_id,client_order_id,side,price,qty,quote_qty,
             commission,commission_asset,trade_time,raw_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,trade_id) DO NOTHING""", values)
        if getattr(cursor, "rowcount", 0) == 1:
            inserted += 1
        else:
            existing = con.execute(
                "SELECT order_id,side,price,qty,quote_qty,commission,commission_asset,raw_json "
                "FROM exchange_fills WHERE symbol=? AND trade_id=?",
                (str(symbol), trade_id)
            ).fetchone()
            expected = (order_id, side, str(price), str(qty), str(quote_qty),
                        str(commission), asset, raw)
            actual = tuple(existing[k] for k in (
                "order_id", "side", "price", "qty", "quote_qty",
                "commission", "commission_asset", "raw_json"
            ))
            if actual != expected:
                raise LedgerConflict("exchange trade id already exists with different fill data")
    if commit:
        con.commit()
    return inserted



def mark_interrupted_submissions_unknown(con, now, *, commit=True):
    """After process restart, never assume an interrupted submission was rejected."""
    cursor = con.execute(
        "UPDATE order_intents SET status='UNKNOWN', updated_at=? WHERE status='SUBMITTING'",
        (int(now),)
    )
    if commit:
        con.commit()
    return max(0, int(getattr(cursor, "rowcount", 0)))


def list_unresolved_order_intents(con, symbol=None):
    sql = ("SELECT client_order_id,symbol,side,requested_amount,amount_kind,status,"
           "accounting_status,exchange_order_id,created_at,updated_at FROM order_intents "
           "WHERE (status IN ('SUBMITTING','UNKNOWN','NEW','PARTIALLY_FILLED') "
           "OR accounting_status='PENDING')")
    params = ()
    if symbol is not None:
        sql += " AND symbol=?"
        params = (str(symbol),)
    sql += " ORDER BY created_at ASC"
    rows = con.execute(sql, params).fetchall()
    return [dict(row) for row in rows]
