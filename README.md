# Binance Spot Trading Bot

A server-side FastAPI foundation for Binance Spot. It monitors BTCUSDT market data and exposes protected account, event, and market-order endpoints.

## Safety defaults
- Starts in Binance Spot Testnet mode.
- Automatic trading is OFF.
- Live trading is OFF.
- No API keys are stored in this repository.
- The background task is observation-only; it does not invent or execute a trading strategy.

## Deploy
Deploy this repository as a Docker web service. Set environment variables in the hosting provider's secret/environment settings, never in source files.

Required:
- `ADMIN_TOKEN`: long random secret.
- `TRADING_MODE=testnet` initially.
- `BINANCE_API_KEY` and `BINANCE_API_SECRET`: testnet keys for initial connection checks.

Optional:
- `SYMBOL=BTCUSDT`
- `QUOTE_ORDER_SIZE=15` (maximum quote amount accepted per manual order)
- `MAX_DAILY_LOSS=5` (reserved risk setting; automatic risk enforcement is not implemented yet)

## API
- `GET /health` public health check.
- `GET /status` configuration status.
- `GET /market` public ticker and EMA snapshot.
- `GET /account` protected account balances; send `X-Admin-Token`.
- `GET /events` protected event log.
- `POST /orders/market` protected manual market order. JSON: `{"side":"BUY","quote_order_qty":15}`.

## Important before real funds
This is a foundation, not a validated profitable strategy or a production-ready unattended trading system. Do not enable live trading until testnet integration, order sizing, exchange filters, daily-loss enforcement, persistent storage, monitoring, and a strategy with explicit entry/exit rules have been implemented and tested. Binance API keys must have Spot trading only and withdrawals disabled. Keep keys server-side.
