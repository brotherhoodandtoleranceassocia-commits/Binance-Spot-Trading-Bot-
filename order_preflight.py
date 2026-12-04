from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class PreflightResult:
    accepted: bool
    amount: Decimal
    notional: Decimal
    reason: str


def _decimal(value, field: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field} must be a valid decimal")
    if not number.is_finite():
        raise ValueError(f"{field} must be finite")
    return number


def validate_spot_order(*, side, amount, price, available_balance, min_amount=0,
                        max_amount=None, amount_step=0, min_notional=0,
                        max_notional=None, quote_fee_buffer='0.01'):
    """Validate a proposed Spot quantity locally; this function never submits orders.

    available_balance is base asset for sells and quote asset for buys. Callers must
    still use current exchange filters and reconcile actual fills.
    """
    side = str(side).lower()
    if side not in {'buy', 'sell'}:
        raise ValueError('side must be buy or sell')
    qty = _decimal(amount, 'amount')
    px = _decimal(price, 'price')
    balance = _decimal(available_balance, 'available_balance')
    min_qty = _decimal(min_amount, 'min_amount')
    step = _decimal(amount_step, 'amount_step')
    min_value = _decimal(min_notional, 'min_notional')
    fee_buffer = _decimal(quote_fee_buffer, 'quote_fee_buffer')
    if qty <= 0 or px <= 0:
        return PreflightResult(False, qty, qty * px, 'amount and price must be positive')
    if balance < 0 or min_qty < 0 or step < 0 or min_value < 0:
        raise ValueError('balances and exchange filters cannot be negative')
    if fee_buffer < 0 or fee_buffer >= 1:
        raise ValueError('quote_fee_buffer must be >= 0 and < 1')
    if qty < min_qty:
        return PreflightResult(False, qty, qty * px, 'amount is below exchange minimum')
    if max_amount is not None and qty > _decimal(max_amount, 'max_amount'):
        return PreflightResult(False, qty, qty * px, 'amount exceeds configured/exchange maximum')
    if step > 0 and qty % step != 0:
        return PreflightResult(False, qty, qty * px, 'amount does not conform to exchange step size')
    notional = qty * px
    if notional < min_value:
        return PreflightResult(False, qty, notional, 'notional is below exchange minimum')
    if max_notional is not None and notional > _decimal(max_notional, 'max_notional'):
        return PreflightResult(False, qty, notional, 'notional exceeds exchange maximum')
    required = qty if side == 'sell' else notional * (Decimal('1') + fee_buffer)
    if required > balance:
        return PreflightResult(False, qty, notional, 'insufficient available balance including fee buffer')
    return PreflightResult(True, qty, notional, 'preflight passed; no order was submitted')
