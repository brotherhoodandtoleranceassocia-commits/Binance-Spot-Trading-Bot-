"""Atomic, idempotent projection of validated exchange fills into local accounting.

The caller must own the database transaction. This module never commits and
never calls the exchange. Only fills already validated and persisted in
exchange_fills may be booked.
"""
import json
from decimal import Decimal, InvalidOperation

from accounting import (
    AccountingError,
    calculate_buy_projection,
    calculate_sell_ledger_projection,
)
from ledger import LedgerConflict, mark_order_accounting_reconciled


def _d(value, name):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise AccountingError(f"invalid {name}") from exc
    if not result.is_finite() or result < 0:
        raise AccountingError(f"invalid {name}")
    return result


def book_reconciled_order(
    con, *, client_order_id, symbol, order_id, side, expected_fill_ids,
    expected_executed_qty, expected_quote_qty, base_asset, quote_asset,
    booked_at, reason="exchange_recovery",
):
    """Book one complete order exactly once inside the caller's transaction.

    The fill set is checked against the durable exchange_fills rows and the
    exchange order totals before any position or trade mutation. A unique
    accounting_bookings row is written in the same transaction as all
    accounting changes and the intent reconciliation marker.
    """
    client_order_id = str(client_order_id)
    symbol = str(symbol).upper()
    order_id = str(order_id)
    side = str(side).upper()
    if not all((client_order_id, symbol, order_id, base_asset, quote_asset)):
        raise ValueError("booking identifiers and market assets are required")
    if side not in {"BUY", "SELL"}:
        raise ValueError("unsupported booking side")

    prior = con.execute(
        "SELECT symbol,order_id,side,fill_count,result_json FROM accounting_bookings "
        "WHERE client_order_id=?",
        (client_order_id,),
    ).fetchone()

    ids = {str(int(item)) for item in expected_fill_ids}
    if not ids:
        raise AccountingError("cannot book an order without validated fills")

    rows = con.execute(
        "SELECT trade_id,order_id,client_order_id,side,price,qty,quote_qty,"
        "commission,commission_asset FROM exchange_fills "
        "WHERE symbol=? AND order_id=? AND client_order_id=? AND side=? "
        "ORDER BY trade_id",
        (symbol, order_id, client_order_id, side),
    ).fetchall()
    stored_ids = {str(row["trade_id"]) for row in rows}
    if stored_ids != ids:
        raise AccountingError("durable fill set does not match validated order fill set")

    gross_qty = sum((_d(row["qty"], "fill quantity") for row in rows), Decimal("0"))
    gross_quote = sum((_d(row["quote_qty"], "fill quote quantity") for row in rows), Decimal("0"))
    if gross_qty != _d(expected_executed_qty, "expected executed quantity"):
        raise AccountingError("durable fill quantity does not match exchange order summary")
    if gross_quote != _d(expected_quote_qty, "expected quote quantity"):
        raise AccountingError("durable fill quote total does not match exchange order summary")

    base_fee_qty = Decimal("0")
    quote_fees = Decimal("0")
    for row in rows:
        fee = _d(row["commission"], "fill commission")
        asset = str(row["commission_asset"] or "")
        if fee == 0:
            continue
        if asset == base_asset:
            base_fee_qty += fee
        elif asset == quote_asset:
            quote_fees += fee
        else:
            raise AccountingError("third-asset commission requires trusted fill-time valuation")

    if prior is not None:
        if (prior["symbol"], str(prior["order_id"]), prior["side"]) != (
            symbol, order_id, side
        ):
            raise LedgerConflict("booking key already belongs to different order data")
        if int(prior["fill_count"]) != len(rows):
            raise LedgerConflict("previous booking fill count differs from durable fill evidence")
        result = json.loads(prior["result_json"])
        result["already_booked"] = True
        return result

    # Legacy releases updated positions/trades outside a booking transaction
    # and left their order intents pending. Never replay those orders blindly.
    legacy_trade = con.execute(
        "SELECT 1 FROM trades WHERE order_id=? LIMIT 1", (order_id,)
    ).fetchone()
    legacy_position = con.execute(
        "SELECT 1 FROM position WHERE symbol=? AND entry_order_id=? LIMIT 1",
        (symbol, order_id),
    ).fetchone()
    if legacy_trade is not None or legacy_position is not None:
        raise AccountingError(
            "legacy order may already be reflected in local accounting; manual reconciliation required"
        )

    existing = con.execute(
        "SELECT qty,entry_price,opened_at,entry_order_id FROM position WHERE symbol=?",
        (symbol,),
    ).fetchone()
    timestamp = int(booked_at)
    average_price = gross_quote / gross_qty
    if side == "BUY":
        old_qty = existing["qty"] if existing else "0"
        old_avg = existing["entry_price"] if existing else "0"
        projection = calculate_buy_projection(
            gross_base_qty=gross_qty,
            gross_quote_cost=gross_quote,
            base_fee_qty=base_fee_qty,
            non_base_fee_quote=quote_fees,
            existing_qty=old_qty,
            existing_avg_cost=old_avg,
        )
        opened_at = int(existing["opened_at"]) if existing else timestamp
        con.execute(
            "INSERT INTO position(symbol,qty,entry_price,opened_at,entry_order_id) "
            "VALUES(?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET "
            "qty=excluded.qty,entry_price=excluded.entry_price,"
            "opened_at=excluded.opened_at,entry_order_id=excluded.entry_order_id",
            (symbol, str(projection["qty"]), str(projection["average_cost"]),
             opened_at, order_id),
        )
        gross_pnl = Decimal("0")
        commission_quote = Decimal("0")
        booked_qty = projection["net_received_qty"]
        realized_pnl = Decimal("0")
        remaining_qty = projection["qty"]
    else:
        if existing is None:
            raise AccountingError("sell order has no tracked inventory to consume")
        projection = calculate_sell_ledger_projection(
            position_qty=existing["qty"],
            average_cost=existing["entry_price"],
            gross_base_sold=gross_qty,
            gross_quote_proceeds=gross_quote,
            base_fee_qty=base_fee_qty,
            non_base_fee_quote=quote_fees,
        )
        if projection["remaining_qty"] > 0:
            con.execute(
                "UPDATE position SET qty=? WHERE symbol=?",
                (str(projection["remaining_qty"]), symbol),
            )
        else:
            con.execute("DELETE FROM position WHERE symbol=?", (symbol,))
        gross_pnl = projection["gross_realized_pnl"]
        commission_quote = projection["commission_quote"]
        booked_qty = gross_qty
        realized_pnl = projection["realized_pnl"]
        remaining_qty = projection["remaining_qty"]

    con.execute(
        "INSERT INTO trades(ts,symbol,side,qty,price,realized_pnl,reason,order_id,commission_quote) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (timestamp, symbol, side, str(booked_qty), str(average_price),
         str(gross_pnl), str(reason), order_id, str(commission_quote)),
    )
    result = {
        "client_order_id": client_order_id,
        "symbol": symbol,
        "order_id": order_id,
        "side": side,
        "fill_count": len(rows),
        "qty": str(booked_qty),
        "average_price": str(average_price),
        "realized_pnl": str(realized_pnl),
        "remaining_qty": str(remaining_qty),
        "already_booked": False,
    }
    con.execute(
        "INSERT INTO accounting_bookings(client_order_id,symbol,order_id,side,"
        "fill_count,result_json,booked_at) VALUES(?,?,?,?,?,?,?)",
        (client_order_id, symbol, order_id, side, len(rows),
         json.dumps(result, sort_keys=True, separators=(",", ":")), timestamp),
    )
    mark_order_accounting_reconciled(con, client_order_id, timestamp, commit=False)
    return result
