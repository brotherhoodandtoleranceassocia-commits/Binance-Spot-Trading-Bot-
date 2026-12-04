"""Validation helpers for exchange OHLCV market data."""
from math import isfinite
import re

_TIMEFRAME = re.compile(r"^(\d+)([smhdw])$")
_UNIT_MS = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}


def timeframe_to_ms(timeframe: str) -> int:
    match = _TIMEFRAME.fullmatch(str(timeframe).strip())
    if not match:
        raise ValueError("Unsupported timeframe; use values such as 1m, 5m, 1h, 1d")
    amount, unit = int(match.group(1)), match.group(2)
    if amount <= 0:
        raise ValueError("Timeframe must be positive")
    return amount * _UNIT_MS[unit]


def closed_ohlcv(candles, timeframe: str, *, now_ms: int | None = None,
                 max_stale_intervals: int = 3) -> list[list[float]]:
    """Return validated, chronologically ordered closed candles only.

    OHLCV rows use exchange milliseconds: [timestamp, open, high, low, close, volume].
    Reject malformed, duplicate, out-of-order, impossible, future, or stale data.
    The current still-forming candle is ignored, never used for a strategy decision.
    """
    import time
    interval = timeframe_to_ms(timeframe)
    if max_stale_intervals < 1:
        raise ValueError("max_stale_intervals must be at least 1")
    current = int(time.time() * 1000) if now_ms is None else int(now_ms)
    validated = []
    previous_timestamp = None
    for row in candles:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            raise ValueError("Malformed OHLCV row")
        try:
            timestamp = int(row[0])
            values = [float(value) for value in row[1:6]]
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("OHLCV row contains invalid numeric values") from exc
        if not all(isfinite(value) for value in values):
            raise ValueError("OHLCV row contains non-finite values")
        open_price, high, low, close, volume = values
        if timestamp < 0 or timestamp > current:
            raise ValueError("OHLCV timestamp is negative or in the future")
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            raise ValueError("OHLCV timestamps must be strictly increasing and unique")
        if min(open_price, high, low, close) <= 0 or volume < 0:
            raise ValueError("OHLC prices must be positive and volume cannot be negative")
        if high < max(open_price, close, low) or low > min(open_price, close, high):
            raise ValueError("OHLC candle has impossible high/low values")
        previous_timestamp = timestamp
        if timestamp + interval <= current:
            validated.append([timestamp, *values])
    if not validated:
        raise ValueError("No completed candles available")
    last_close_time = validated[-1][0] + interval
    if current - last_close_time > interval * max_stale_intervals:
        raise ValueError("Latest completed market candle is stale; strategy cycle halted")
    return validated
