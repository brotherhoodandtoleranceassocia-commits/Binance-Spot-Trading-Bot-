"""Signal-only strategy and fail-closed risk checks.

This module deliberately does not submit orders. The caller must provide
exchange-confirmed, UTC-day realized P&L before any future execution layer
can use the risk gate. Missing/invalid risk data blocks trading.
"""
from dataclasses import dataclass
from math import isfinite
from typing import Iterable, Optional


@dataclass(frozen=True)
class StrategyConfig:
    fast_period: int = 9
    slow_period: int = 21

    def validate(self) -> None:
        if self.fast_period < 2 or self.slow_period <= self.fast_period:
            raise ValueError("Require 2 <= fast_period < slow_period")


def ema(values: Iterable[float], period: int) -> float:
    data = [float(value) for value in values]
    if period < 2 or len(data) < period:
        raise ValueError("Not enough values for EMA")
    if any(not isfinite(value) or value <= 0 for value in data):
        raise ValueError("Prices must be finite and positive")
    alpha = 2.0 / (period + 1.0)
    result = data[0]
    for value in data[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def crossover_signal(closed_closes: Iterable[float],
                     config: StrategyConfig = StrategyConfig()) -> str:
    """Return BUY, SELL, or HOLD using a confirmed fast/slow EMA crossover.

    Requires enough completed closes to compare the previous and latest
    EMA values. No signal is generated from an unfinished candle.
    """
    config.validate()
    prices = [float(value) for value in closed_closes]
    required = config.slow_period + 1
    if len(prices) < required:
        return "HOLD"
    previous = prices[:-1]
    current = prices
    fast_prev = ema(previous[-config.fast_period:], config.fast_period)
    slow_prev = ema(previous[-config.slow_period:], config.slow_period)
    fast_now = ema(current[-config.fast_period:], config.fast_period)
    slow_now = ema(current[-config.slow_period:], config.slow_period)
    if fast_prev <= slow_prev and fast_now > slow_now:
        return "BUY"
    if fast_prev >= slow_prev and fast_now < slow_now:
        return "SELL"
    return "HOLD"


def risk_allows_order(*, order_size_usdt: float, configured_order_limit_usdt: float,
                      realized_daily_pnl_usdt: Optional[float],
                      max_daily_loss_usdt: float) -> bool:
    """Fail-closed daily-loss and order-size gate.

    realized_daily_pnl_usdt must be exchange-reconciled realized P&L for the
    current UTC day. None or non-finite inputs block an order.
    """
    try:
        order_size = float(order_size_usdt)
        order_limit = float(configured_order_limit_usdt)
        max_loss = float(max_daily_loss_usdt)
        if realized_daily_pnl_usdt is None:
            return False
        daily_pnl = float(realized_daily_pnl_usdt)
    except (TypeError, ValueError, OverflowError):
        return False
    if not all(isfinite(value) for value in (order_size, order_limit, max_loss, daily_pnl)):
        return False
    if order_size <= 0 or order_limit <= 0 or max_loss <= 0:
        return False
    if order_size > order_limit:
        return False
    return daily_pnl > -max_loss


def completed_candle_closes(candles: Iterable[Iterable[object]], now_ms: int):
    """Return close prices and latest close time for candles already closed."""
    closes = []
    latest_close_time = None
    for candle in candles:
        try:
            close_time = int(candle[6])
            close_price = float(candle[4])
        except (IndexError, TypeError, ValueError, OverflowError):
            raise ValueError("Malformed Binance kline")
        if not isfinite(close_price) or close_price <= 0:
            raise ValueError("Candle close must be finite and positive")
        if close_time < int(now_ms):
            closes.append(close_price)
            latest_close_time = close_time
    return closes, latest_close_time
