"""Fail-closed primitives for reconciling Binance trade fills.

This module is deliberately read-only and does not submit exchange orders.
It validates a complete, de-duplicated trade-fill set for one order. It does
not by itself prove account-wide reconciliation or authorize execution.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation


class ReconciliationError(ValueError):
    """Raised when exchange fill evidence is incomplete or contradictory."""


def _positive_decimal(value, field):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ReconciliationError(f"invalid {field}") from exc
    if not number.is_finite() or number <= 0:
        raise ReconciliationError(f"invalid {field}")
    return number


def aggregate_order_trades(trades, order_id, base_asset, quote_asset):
    """Validate and aggregate Binance /api/v3/myTrades rows for one order.

    Trade IDs must be unique, every row must belong to order_id, and each
    quantity/quoteQty/commission must be valid. Returns Decimal totals and
    per-asset commissions. Missing fills are not inferred from order status.
    """
    if not isinstance(trades, list) or not trades:
        raise ReconciliationError("no trade fills supplied")
    if not order_id or not base_asset or not quote_asset:
        raise ReconciliationError("order and market identifiers are required")

    seen = set()
    base_bought = Decimal("0")
    base_sold = Decimal("0")
    quote_bought = Decimal("0")
    quote_sold = Decimal("0")
    commissions = defaultdict(Decimal)
    trade_count = 0

    for row in trades:
        if not isinstance(row, dict) or str(row.get("orderId")) != str(order_id):
            raise ReconciliationError("trade row does not belong to requested order")
        trade_id = row.get("id")
        if trade_id is None or str(trade_id) in seen:
            raise ReconciliationError("missing or duplicate trade id")
        seen.add(str(trade_id))

        qty = _positive_decimal(row.get("qty"), "trade quantity")
        quote_qty = _positive_decimal(row.get("quoteQty"), "trade quote quantity")
        commission = Decimal(str(row.get("commission", "0")))
        commission_asset = str(row.get("commissionAsset", ""))
        if not commission.is_finite() or commission < 0:
            raise ReconciliationError("invalid commission")
        if commission > 0 and not commission_asset:
            raise ReconciliationError("commission asset missing")
        if commission > 0:
            commissions[commission_asset] += commission

        buyer = row.get("isBuyer")
        if not isinstance(buyer, bool):
            raise ReconciliationError("trade side flag missing")
        if buyer:
            base_bought += qty
            quote_bought += quote_qty
        else:
            base_sold += qty
            quote_sold += quote_qty
        trade_count += 1

    base_fee = commissions.get(base_asset, Decimal("0"))
    quote_fee = commissions.get(quote_asset, Decimal("0"))
    net_base_delta = base_bought - base_sold - base_fee
    return {
        "order_id": str(order_id),
        "trade_count": trade_count,
        "base_bought": base_bought,
        "base_sold": base_sold,
        "quote_bought": quote_bought,
        "quote_sold": quote_sold,
        "commission_by_asset": dict(commissions),
        "base_commission": base_fee,
        "quote_commission": quote_fee,
        "net_base_delta": net_base_delta,
        "complete_for_order": True,
    }


def compare_order_summary(order, aggregate):
    """Compare a terminal order summary to the independently fetched fills."""
    if not isinstance(order, dict) or not isinstance(aggregate, dict):
        raise ReconciliationError("order summary and fill aggregate are required")
    if str(order.get("orderId")) != aggregate.get("order_id"):
        raise ReconciliationError("order id mismatch")
    if order.get("status") != "FILLED":
        raise ReconciliationError("order is not terminal FILLED")
    executed = _positive_decimal(order.get("executedQty"), "executed quantity")
    quote = _positive_decimal(order.get("cummulativeQuoteQty"), "cumulative quote")
    fill_base = aggregate["base_bought"] + aggregate["base_sold"]
    fill_quote = aggregate["quote_bought"] + aggregate["quote_sold"]
    if executed != fill_base or quote != fill_quote:
        raise ReconciliationError("order totals do not match complete trade fills")
    return {"matched": True, "order_id": aggregate["order_id"]}
