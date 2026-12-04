"""Fail-closed order intent, balance, and exchange-filter checks.

This module does not submit orders. It provides deterministic client IDs and
atomic intent reservation for a future reviewed execution adapter.
"""
import hashlib
import re
import sqlite3
from decimal import Decimal, InvalidOperation


class OrderSafetyError(ValueError):
    pass


def _d(value, field):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise OrderSafetyError(f"Invalid {field}")
    if not result.is_finite():
        raise OrderSafetyError(f"Invalid {field}")
    return result


def make_client_order_id(strategy_key):
    key = str(strategy_key).strip()
    if not key or len(key) > 256:
        raise OrderSafetyError("Invalid strategy key")
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return "bot_" + digest


def init_order_guard(con):
    con.execute("""CREATE TABLE IF NOT EXISTS order_intents (
        client_order_id TEXT PRIMARY KEY,
        symbol TEXT NOT NULL,
        side TEXT NOT NULL CHECK(side IN ('BUY','SELL')),
        quote_amount TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('reserved','submitted','unknown','reconciled','rejected')),
        created_at_ms INTEGER NOT NULL
    )""")
    con.commit()


def reserve_order_intent(con, *, client_order_id, symbol, side, quote_amount, created_at_ms):
    symbol, side = str(symbol).upper(), str(side).upper()
    amount = _d(quote_amount, "quote amount")
    if not re.fullmatch(r"bot_[0-9a-f]{32}", str(client_order_id)):
        raise OrderSafetyError("Invalid deterministic client order ID")
    if not symbol or side not in ("BUY", "SELL") or amount <= 0 or int(created_at_ms) <= 0:
        raise OrderSafetyError("Invalid order intent")
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT INTO order_intents VALUES(?,?,?,?,?,?)",
                    (client_order_id, symbol, side, str(amount), "reserved", int(created_at_ms)))
        con.commit()
    except sqlite3.IntegrityError as exc:
        con.rollback()
        raise OrderSafetyError("Duplicate order intent; reconcile existing client ID before retry") from exc
    except Exception:
        con.rollback()
        raise
    return client_order_id


_ALLOWED_TRANSITIONS = {
    "reserved": {"submitted", "unknown", "rejected"},
    "submitted": {"unknown", "reconciled", "rejected"},
    "unknown": {"reconciled", "rejected"},
    "reconciled": set(),
    "rejected": set(),
}


def transition_order_intent(con, *, client_order_id, new_state):
    """Advance an intent monotonically; never re-arm or resubmit an existing ID."""
    if new_state not in {"submitted", "unknown", "reconciled", "rejected"}:
        raise OrderSafetyError("Invalid target order state")
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT state FROM order_intents WHERE client_order_id=?",
            (client_order_id,),
        ).fetchone()
        if row is None:
            raise OrderSafetyError("Unknown order intent")
        old_state = row[0]
        if new_state not in _ALLOWED_TRANSITIONS[old_state]:
            raise OrderSafetyError(f"Unsafe order state transition: {old_state} -> {new_state}")
        con.execute("UPDATE order_intents SET state=? WHERE client_order_id=?",
                    (new_state, client_order_id))
        con.commit()
    except Exception:
        con.rollback()
        raise
    return new_state


def mark_interrupted_intents_unknown(con, *, older_than_ms):
    """After restart, quarantine stale reserved/submitted intents; never retry them."""
    con.execute("BEGIN IMMEDIATE")
    try:
        cur = con.execute(
            "UPDATE order_intents SET state='unknown' "
            "WHERE state IN ('reserved','submitted') AND created_at_ms<=?",
            (int(older_than_ms),),
        )
        count = cur.rowcount
        con.commit()
        return count
    except Exception:
        con.rollback()
        raise


def validate_market_order(*, side, quote_amount, quote_free, base_free,
                          symbol_filters, max_quote_amount, base_qty=None):
    """Validate a quote-sized MARKET order against balances and symbol filters."""
    side = str(side).upper()
    amount = _d(quote_amount, "order amount")
    quote_balance = _d(quote_free, "quote free balance")
    base_balance = _d(base_free, "base free balance")
    cap = _d(max_quote_amount, "configured order cap")
    if side not in ("BUY", "SELL"):
        raise OrderSafetyError("Invalid order side")
    if min(amount, quote_balance, base_balance, cap) < 0 or amount == 0:
        raise OrderSafetyError("Order amount or balances out of range")
    if amount > cap:
        raise OrderSafetyError("Order exceeds configured order cap")
    if side == "BUY" and amount > quote_balance:
        raise OrderSafetyError("Insufficient free quote balance")
    if side == "SELL":
        if base_qty is None:
            raise OrderSafetyError("Sell quantity must be derived from a fresh price before balance validation")
        sell_qty = _d(base_qty, "base quantity")
        if sell_qty <= 0 or sell_qty > base_balance:
            raise OrderSafetyError("Insufficient free base balance")

    filters = symbol_filters if isinstance(symbol_filters, dict) else {}
    min_notional = _d(filters.get("minNotional", "0"), "minimum notional")
    max_notional = _d(filters.get("maxNotional", "1E50"), "maximum notional")
    if amount < min_notional:
        raise OrderSafetyError("Order is below exchange minimum notional")
    if amount > max_notional:
        raise OrderSafetyError("Order exceeds exchange maximum notional")
    return {"valid": True, "side": side, "quote_amount": str(amount)}
