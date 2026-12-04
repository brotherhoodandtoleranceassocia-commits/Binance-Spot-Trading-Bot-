# Binance Spot Trading Bot

A FastAPI service for Binance Spot with a guarded EMA 9/21 crossover strategy.

## Current safety configuration
- Binance Spot Testnet is the default.
- Automatic trading is OFF by default (`AUTO_TRADE=false`).
- Trading kill switch is ON by default (`TRADING_KILL_SWITCH=true`) and blocks both automatic and manual order submission.
- Live trading is OFF by default (`LIVE_TRADING_ENABLED=false`).
- No API keys or secrets are stored in this repository.
- The strategy evaluates completed 5-minute candles and checks protective exits between candle closes.
- Entry: bullish EMA 9/21 crossover while no position is open.
- Exit: bearish EMA crossover, configured stop loss, or configured take profit.
- New entries are blocked after the configured daily realized-loss threshold is reached.

## Deploy
Deploy as a Docker web service. Set secrets only in the hosting provider's environment settings.

Required for authenticated exchange access:
- `ADMIN_TOKEN`: long random secret.
- `BINANCE_API_KEY` and `BINANCE_API_SECRET`: begin with Binance Spot Testnet credentials.
- `TRADING_MODE=testnet` for initial validation.

Strategy and risk settings:
- `AUTO_TRADE=false` (keep off until Testnet checks pass).
- `TRADING_KILL_SWITCH=true` (default; blocks all order submissions). Do not turn it off until the safety gates are met.
- `LIVE_TRADING_ENABLED=false` (do not enable for Testnet).
- `SYMBOL=BTCUSDT`
- `QUOTE_ORDER_SIZE=15` (per-entry quote amount; hard cap is 100).
- `MAX_DAILY_LOSS=5` (realized-loss threshold in quote currency; estimate excludes fees).
- `STOP_LOSS_PCT=1.0`
- `TAKE_PROFIT_PCT=2.0`
- `POLL_SECONDS=60`

## API
- `GET /health`: health check.
- `GET /status`: mode, strategy, risk settings, and current position.
- `GET /market`: current price and EMA signal.
- `GET /strategy/preview`: strategy snapshot without placing an order.
- `GET /risk`: daily realized PnL estimate and risk status.
- `GET /account`: protected account balances; send `X-Admin-Token`.
- `GET /events`, `GET /trades`: protected event and trade history.
- `POST /orders/market`: protected manual market order.

## Important limitations before live use
This strategy is an example rule set, not a validated profitable system and not investment advice. EMA crossovers can lose money in sideways or fast markets. PnL is an estimate and currently excludes commissions and slippage. Partial fills, exchange outages, and network failures require additional reconciliation and alerting.

The current SQLite database is local to the service. Render's free web service does not provide durable local storage, so bot state and history can be lost on restart/redeploy. Do not enable unattended automatic trading on this free deployment. Before any live deployment, move state to durable storage (managed PostgreSQL or a persistent disk), test on Testnet over an extended period, verify order reconciliation and fees, add alerts, and review all risk limits. API keys must be restricted to Spot trading only, with withdrawals disabled. Never put keys in GitHub.
