"""Deterministic average-cost accounting math for validated exchange fills.

This module is pure: it performs no database or exchange I/O. Fee amounts for
non-base assets must already be valued in the market quote asset from trusted
fill evidence; the module never invents a conversion rate.
"""
from decimal import Decimal, InvalidOperation


class AccountingError(ValueError):
    """Raised when fill or inventory values cannot be booked safely."""


def _amount(value, field, *, allow_zero=False):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise AccountingError(f"invalid {field}") from exc
    if not result.is_finite() or result < 0 or (not allow_zero and result == 0):
        raise AccountingError(f"invalid {field}")
    return result


def calculate_buy_projection(gross_base_qty, gross_quote_cost,
                             base_fee_qty, non_base_fee_quote,
                             existing_qty="0", existing_avg_cost="0"):
    """Return a weighted-average inventory projection for one BUY fill set.

    Base-asset fees reduce received inventory, but are not added a second time
    to quote cost. Quote/third-asset fees are included in quote cost.
    """
    gross_base = _amount(gross_base_qty, "gross base quantity")
    quote_cost = _amount(gross_quote_cost, "gross quote cost")
    base_fee = _amount(base_fee_qty, "base fee quantity", allow_zero=True)
    other_fees = _amount(non_base_fee_quote, "non-base fees in quote", allow_zero=True)
    old_qty = _amount(existing_qty, "existing quantity", allow_zero=True)
    old_avg = _amount(existing_avg_cost, "existing average cost", allow_zero=True)
    if old_qty == 0 and old_avg != 0:
        raise AccountingError("average cost cannot exist without inventory")
    if old_qty > 0 and old_avg <= 0:
        raise AccountingError("existing inventory must have a positive average cost")
    net_received = gross_base - base_fee
    if net_received <= 0:
        raise AccountingError("base commission consumes the entire buy fill")
    added_cost = quote_cost + other_fees
    total_qty = old_qty + net_received
    total_cost = old_qty * old_avg + added_cost
    if total_qty <= 0 or total_cost <= 0:
        raise AccountingError("invalid resulting inventory")
    return {
        "qty": total_qty,
        "average_cost": total_cost / total_qty,
        "net_received_qty": net_received,
        "added_cost": added_cost,
        "total_cost": total_cost,
    }


def calculate_sell_projection(position_qty, average_cost, gross_base_sold,
                              gross_quote_proceeds, base_fee_qty,
                              non_base_fee_quote):
    """Return remaining inventory and realized PnL for a SELL fill set.

    Base-asset fees consume inventory at its average cost. Quote/third-asset
    fees reduce proceeds. A sell may be partial; overselling fails closed.
    """
    held = _amount(position_qty, "position quantity")
    avg = _amount(average_cost, "average cost")
    sold = _amount(gross_base_sold, "gross sold quantity")
    proceeds = _amount(gross_quote_proceeds, "gross quote proceeds")
    base_fee = _amount(base_fee_qty, "base fee quantity", allow_zero=True)
    other_fees = _amount(non_base_fee_quote, "non-base fees in quote", allow_zero=True)
    consumed = sold + base_fee
    if consumed > held:
        raise AccountingError("sell fill and base fee exceed tracked inventory")
    cost_removed = consumed * avg
    net_proceeds = proceeds - other_fees
    if net_proceeds < 0:
        raise AccountingError("non-base sell fees exceed gross quote proceeds")
    remaining = held - consumed
    return {
        "remaining_qty": remaining,
        "consumed_qty": consumed,
        "cost_removed": cost_removed,
        "net_proceeds": net_proceeds,
        "realized_pnl": net_proceeds - cost_removed,
        "remaining_average_cost": avg if remaining > 0 else Decimal("0"),
    }



def calculate_sell_ledger_projection(position_qty, average_cost, gross_base_sold,
                                     gross_quote_proceeds, base_fee_qty,
                                     non_base_fee_quote):
    """Return inventory projection plus the legacy gross-PnL/fee ledger fields.

    The commission_quote field includes the quote-equivalent inventory cost
    consumed by base-asset fees, so daily PnL (gross PnL minus commission)
    equals the true average-cost realized PnL exactly once.
    """
    projection = calculate_sell_projection(
        position_qty=position_qty,
        average_cost=average_cost,
        gross_base_sold=gross_base_sold,
        gross_quote_proceeds=gross_quote_proceeds,
        base_fee_qty=base_fee_qty,
        non_base_fee_quote=non_base_fee_quote,
    )
    sold = _amount(gross_base_sold, "gross sold quantity")
    proceeds = _amount(gross_quote_proceeds, "gross quote proceeds")
    avg = _amount(average_cost, "average cost")
    gross_pnl = proceeds - (sold * avg)
    commission_quote = gross_pnl - projection["realized_pnl"]
    if commission_quote < 0:
        raise AccountingError("sell fee adjustment cannot be negative")
    return {
        **projection,
        "gross_realized_pnl": gross_pnl,
        "commission_quote": commission_quote,
    }
