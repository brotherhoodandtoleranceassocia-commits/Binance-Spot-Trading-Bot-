"""SQLite FIFO trade ledger.

Only quote-asset commissions are accepted for realized-P&L accounting.
Unsupported commission assets fail closed; callers must not treat an
incomplete ledger as authoritative risk data.
"""
import sqlite3
from math import isfinite


SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_fills (
    symbol TEXT NOT NULL,
    trade_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    side TEXT NOT NULL CHECK(side IN ('BUY', 'SELL')),
    qty REAL NOT NULL CHECK(qty > 0),
    quote_qty REAL NOT NULL CHECK(quote_qty > 0),
    commission REAL NOT NULL CHECK(commission >= 0),
    commission_asset TEXT NOT NULL,
    quote_asset TEXT NOT NULL,
    fill_time_ms INTEGER NOT NULL,
    PRIMARY KEY(symbol, trade_id)
);
CREATE TABLE IF NOT EXISTS fifo_lots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    source_trade_id TEXT NOT NULL,
    remaining_qty REAL NOT NULL CHECK(remaining_qty >= 0),
    unit_cost REAL NOT NULL CHECK(unit_cost >= 0)
);
CREATE TABLE IF NOT EXISTS realized_pnl (
    symbol TEXT NOT NULL,
    trade_id TEXT NOT NULL,
    pnl_quote REAL NOT NULL,
    fill_time_ms INTEGER NOT NULL,
    PRIMARY KEY(symbol, trade_id)
);
"""


class LedgerError(ValueError):
    pass


def connect(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    con.commit()
    return con


def record_fill(con, *, symbol, trade_id, order_id, side, qty, quote_qty,
                commission, commission_asset, quote_asset, fill_time_ms):
    """Record one exchange fill once and update FIFO realized P&L atomically."""
    symbol = str(symbol).upper()
    side = str(side).upper()
    trade_id = str(trade_id)
    quote_asset = str(quote_asset).upper()
    commission_asset = str(commission_asset).upper()
    try:
        qty, quote_qty, commission = float(qty), float(quote_qty), float(commission)
        fill_time_ms = int(fill_time_ms)
    except (TypeError, ValueError, OverflowError):
        raise LedgerError("Invalid numeric fill fields")
    if not symbol or not trade_id or side not in ("BUY", "SELL"):
        raise LedgerError("Invalid fill identity or side")
    if not all(isfinite(v) for v in (qty, quote_qty, commission)):
        raise LedgerError("Non-finite fill values")
    if qty <= 0 or quote_qty <= 0 or commission < 0 or fill_time_ms <= 0:
        raise LedgerError("Fill values out of range")
    if commission_asset not in (quote_asset, symbol.removesuffix(quote_asset)):
        raise LedgerError("Unsupported commission asset; P&L reconciliation blocked")

    existing = con.execute(
        "SELECT 1 FROM trade_fills WHERE symbol=? AND trade_id=?",
        (symbol, trade_id)).fetchone()
    if existing:
        return {"inserted": False, "realized_pnl": None}

    con.execute("SAVEPOINT fill_record")
    try:
        con.execute("""INSERT INTO trade_fills
            (symbol,trade_id,order_id,side,qty,quote_qty,commission,
             commission_asset,quote_asset,fill_time_ms)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (symbol, trade_id, str(order_id), side, qty, quote_qty,
             commission, commission_asset, quote_asset, fill_time_ms))

        if side == "BUY":
            fee_quote = commission if commission_asset == quote_asset else 0.0
            unit_cost = (quote_qty + fee_quote) / qty
            con.execute("""INSERT INTO fifo_lots
                (symbol,source_trade_id,remaining_qty,unit_cost)
                VALUES(?,?,?,?)""", (symbol, trade_id, qty, unit_cost))
            pnl = 0.0
        else:
            fee_quote = commission if commission_asset == quote_asset else 0.0
            net_proceeds = quote_qty - fee_quote
            remaining = qty
            cost = 0.0
            lots = con.execute("""SELECT id,remaining_qty,unit_cost
                FROM fifo_lots WHERE symbol=? AND remaining_qty>0
                ORDER BY id""", (symbol,)).fetchall()
            for lot in lots:
                if remaining <= 1e-12:
                    break
                matched = min(remaining, lot["remaining_qty"])
                cost += matched * lot["unit_cost"]
                new_qty = lot["remaining_qty"] - matched
                con.execute("UPDATE fifo_lots SET remaining_qty=? WHERE id=?",
                            (max(0.0, new_qty), lot["id"]))
                remaining -= matched
            if remaining > max(1e-10, qty * 1e-9):
                raise LedgerError("Sell fill exceeds reconciled FIFO inventory")
            pnl = net_proceeds - cost
            con.execute("""INSERT INTO realized_pnl(symbol,trade_id,pnl_quote,fill_time_ms)
                VALUES(?,?,?,?)""", (symbol, trade_id, pnl, fill_time_ms))
        con.execute("RELEASE SAVEPOINT fill_record")
        con.commit()
        return {"inserted": True, "realized_pnl": pnl if side == "SELL" else 0.0}
    except Exception:
        con.execute("ROLLBACK TO SAVEPOINT fill_record")
        con.execute("RELEASE SAVEPOINT fill_record")
        con.rollback()
        raise


def realized_pnl_utc_day(con, *, symbol, quote_asset, day_start_ms, day_end_ms):
    """Return complete ledger P&L for UTC day; caller must reconcile all fills."""
    if int(day_end_ms) <= int(day_start_ms):
        raise LedgerError("Invalid UTC day range")
    rows = con.execute("""SELECT pnl_quote FROM realized_pnl
        WHERE symbol=? AND fill_time_ms>=? AND fill_time_ms<?""",
        (str(symbol).upper(), int(day_start_ms), int(day_end_ms))).fetchall()
    return sum(float(row["pnl_quote"]) for row in rows)
