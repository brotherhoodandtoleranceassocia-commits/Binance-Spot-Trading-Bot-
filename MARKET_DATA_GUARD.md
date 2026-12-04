# Market data validation

The bot now validates OHLCV data before calculating signals. The helper ignores the current
unfinished candle and rejects malformed values, duplicate/out-of-order timestamps, impossible
high/low values, negative volume, future timestamps, and stale latest candles.

The strategy loop uses only validated completed candles. A validation error halts that cycle;
the outer loop logs the exception and waits for the next poll.

This is a data-integrity guard, not a guarantee that exchange data or a strategy is profitable.
