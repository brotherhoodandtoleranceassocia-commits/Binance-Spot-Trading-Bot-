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
    }


def compare_order_summary(order, aggregate, allow_partial=False):
    """Compare a terminal order summary to the independently fetched fills."""
    if not isinstance(order, dict) or not isinstance(aggregate, dict):
        raise ReconciliationError("order summary and fill aggregate are required")
    if str(order.get("orderId")) != aggregate.get("order_id"):
        raise ReconciliationError("order id mismatch")
    accepted_statuses = {"FILLED"}
    if allow_partial:
        accepted_statuses.update({"PARTIALLY_FILLED", "CANCELED", "EXPIRED"})
    if order.get("status") not in accepted_statuses:
        raise ReconciliationError("order status is not eligible for fill comparison")
    executed = _positive_decimal(order.get("executedQty"), "executed quantity")
    quote = _positive_decimal(order.get("cummulativeQuoteQty"), "cumulative quote")
    fill_base = aggregate["base_bought"] + aggregate["base_sold"]
    fill_quote = aggregate["quote_bought"] + aggregate["quote_sold"]
    if executed != fill_base or quote != fill_quote:
        raise ReconciliationError("order totals do not match complete trade fills")
    return {"matched": True, "order_id": aggregate["order_id"]}


def validate_paginated_order_trades(
    pages, order_id, base_asset, quote_asset, page_limit, expected_trade_count=None
):
    """Validate caller-supplied pages of Binance myTrades rows.

    The caller must fetch each page from the exchange using the returned
    fromId cursor and must determine has_more from the actual API response.
    This function validates the supplied evidence; it does not perform HTTP
    requests or independently prove that the caller fetched every page.
    """
    if not isinstance(pages, list) or not pages:
        raise ReconciliationError("trade history pages are required")
    if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1:
        raise ReconciliationError("page limit must be a positive integer")
    if expected_trade_count is not None and (
        isinstance(expected_trade_count, bool)
        or not isinstance(expected_trade_count, int)
        or expected_trade_count < 1
    ):
        raise ReconciliationError("expected trade count must be a positive integer")

    all_rows = []
    seen_ids = set()
    previous_last_id = None
    exhausted = False

    for page_index, page in enumerate(pages):
        if exhausted:
            raise ReconciliationError("pages supplied after terminal page")
        if not isinstance(page, dict):
            raise ReconciliationError("invalid page envelope")
        rows = page.get("trades")
        has_more = page.get("has_more")
        next_from_id = page.get("next_from_id")
        if not isinstance(rows, list) or not rows:
            raise ReconciliationError("empty or invalid trade history page")
        if not isinstance(has_more, bool):
            raise ReconciliationError("page exhaustion flag is required")
        if len(rows) > page_limit:
            raise ReconciliationError("page exceeds requested limit")

        page_ids = []
        for row in rows:
            if not isinstance(row, dict):
                raise ReconciliationError("invalid trade row")
            raw_id = row.get("id")
            if isinstance(raw_id, bool):
                raise ReconciliationError("invalid trade id")
            try:
                trade_id = int(raw_id)
            except (TypeError, ValueError):
                raise ReconciliationError("invalid trade id")
            if str(trade_id) != str(raw_id):
                raise ReconciliationError("invalid trade id")
            if trade_id in seen_ids:
                raise ReconciliationError("duplicate trade id across pages")
            if page_ids and trade_id <= page_ids[-1]:
                raise ReconciliationError("trade ids are not strictly increasing")
            if previous_last_id is not None and trade_id <= previous_last_id:
                raise ReconciliationError("page does not advance beyond previous cursor")
            seen_ids.add(trade_id)
            page_ids.append(trade_id)

        if has_more:
            if len(rows) != page_limit:
                raise ReconciliationError("short page cannot claim more results")
            if isinstance(next_from_id, bool):
                raise ReconciliationError("invalid next page cursor")
            try:
                cursor = int(next_from_id)
            except (TypeError, ValueError):
                raise ReconciliationError("next page cursor is required")
            if str(cursor) != str(next_from_id) or cursor != page_ids[-1] + 1:
                raise ReconciliationError("next page cursor must continue immediately after the last trade id")
        else:
            if next_from_id is not None:
                raise ReconciliationError("terminal page must not provide another cursor")
            exhausted = True

        previous_last_id = page_ids[-1]
        all_rows.extend(rows)

    if not exhausted:
        raise ReconciliationError("trade history was not exhausted")
    if expected_trade_count is not None and len(all_rows) != expected_trade_count:
        raise ReconciliationError("trade count does not match expected count")

    aggregate = aggregate_order_trades(all_rows, order_id, base_asset, quote_asset)
    return {
        "exhausted": True,
        "page_count": len(pages),
        "trade_count": len(all_rows),
        "aggregate": aggregate,
    }


def validate_recovered_order(order, intent):
    """Validate a read-only GET /api/v3/order result against a durable intent.

    Returns whether fill history is required. This never authorizes resubmission
    or execution; missing/ambiguous exchange evidence raises ReconciliationError.
    """
    if not isinstance(order, dict) or not isinstance(intent, dict):
        raise ReconciliationError("exchange order and durable intent are required")
    expected_client_id = str(intent.get("client_order_id", ""))
    actual_client_id = str(order.get("clientOrderId", ""))
    if not expected_client_id or actual_client_id != expected_client_id:
        raise ReconciliationError("exchange client order id does not match durable intent")
    if str(order.get("symbol", "")).upper() != str(intent.get("symbol", "")).upper():
        raise ReconciliationError("exchange order symbol does not match durable intent")
    if str(order.get("side", "")).upper() != str(intent.get("side", "")).upper():
        raise ReconciliationError("exchange order side does not match durable intent")
    order_id = order.get("orderId")
    if order_id is None or str(order_id).strip() == "":
        raise ReconciliationError("exchange order id is missing")

    status = str(order.get("status", "")).upper()
    allowed = {"NEW", "PARTIALLY_FILLED", "FILLED", "CANCELED", "REJECTED", "EXPIRED"}
    if status not in allowed:
        raise ReconciliationError("exchange order status is not recognized")
    try:
        executed = Decimal(str(order.get("executedQty", "0")))
        quote = Decimal(str(order.get("cummulativeQuoteQty", "0")))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ReconciliationError("invalid exchange order execution totals") from exc
    if (not executed.is_finite() or not quote.is_finite()
            or executed < 0 or quote < 0):
        raise ReconciliationError("invalid exchange order execution totals")
    if (executed == 0) != (quote == 0):
        raise ReconciliationError("exchange order totals are internally inconsistent")
    if status == "FILLED" and executed <= 0:
        raise ReconciliationError("filled order has no executed quantity")
    if status == "PARTIALLY_FILLED" and executed <= 0:
        raise ReconciliationError("partially filled order has no executed quantity")
    if status == "NEW" and executed > 0:
        raise ReconciliationError("NEW order unexpectedly reports executed quantity")
    if status == "REJECTED" and executed > 0:
        raise ReconciliationError("rejected order unexpectedly reports executed quantity")

    terminal_no_fill = status in {"CANCELED", "REJECTED", "EXPIRED"} and executed == 0
    return {
        "order_id": str(order_id),
        "status": status,
        "executed_qty": executed,
        "cumulative_quote_qty": quote,
        "requires_fill_reconciliation": executed > 0,
        "terminal_without_fills": terminal_no_fill,
        "resolved": terminal_no_fill,
    }
