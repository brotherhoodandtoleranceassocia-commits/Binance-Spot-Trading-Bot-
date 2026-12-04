# Free-tier trading safety foundation

## Current state
The existing FastAPI service is an observation-only foundation. Automatic trading and live trading remain disabled.

## Signal module
`strategy.py` provides a completed-candle EMA crossover signal (9/21 by default) and a fail-closed risk gate. It does not connect to Binance and never submits orders.

## Risk gate contract
A future execution layer must supply exchange-reconciled realized P&L for the current UTC day. Missing or invalid P&L blocks orders. Orders above the configured quote limit are blocked. The daily loss threshold blocks new orders once reached.

## Not production-ready for live automation
This module is not connected to the running service. Before any live automation, implement and test:
- exchange fill reconciliation and UTC-day P&L accounting;
- persistent storage (the current SQLite file on a free ephemeral instance is not durable);
- exchange symbol filters, precision, minimum notional, balances and idempotent client order IDs;
- protective exit rules, stale-data checks, clock synchronization and API error handling;
- a full testnet validation and independent review.

Render Free may suspend idle web services, so it cannot guarantee continuous 24/7 execution. No strategy guarantees profit or prevents losses.
