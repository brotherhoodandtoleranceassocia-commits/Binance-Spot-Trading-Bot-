# Binance Spot Trading Bot

A FastAPI service for Binance Spot with a guarded EMA 9/21 crossover strategy.

## Current safety configuration
- Binance Spot Testnet is the default.
- Automatic trading is OFF by default (`AUTO_TRADE=false`).
- Live trading is OFF by default (`LIVE_TRADING_ENABLED=false`).
- No API keys or secrets are stored in this repository.
- The strategy evaluates completed 5-minute candles and checks protective exits between candle closes.
- Entry: bullish EMA 9/21 crossover while no position is open.
- Exit: bearish EMA crossover, configured stop loss, or configured take profit.
- New entries are blocked after the configured daily realized-loss threshold is reached.
- Market buys are checked against Binance market-lot quantity and minimum-notional filters before submission.
- Strategy decisions are blocked when the latest completed candle is stale or has an invalid future timestamp.

## Deploy
Deploy as a Docker web service. Set secrets only in the hosting provider's environment settings.

Required for authenticated exchange access:
- `ADMIN_TOKEN`: long random secret.
- `BINANCE_API_KEY` and `BINANCE_API_SECRET`: begin with Binance Spot Testnet credentials.
- `TRADING_MODE=testnet` for initial validation.

Strategy and risk settings:
- `AUTO_TRADE=false` (keep off until Testnet checks pass).
- `LIVE_TRADING_ENABLED=false` (do not enable for Testnet).
- `SYMBOL=BTCUSDT`
- `QUOTE_ORDER_SIZE=15` (per-entry quote amount; hard cap is 100).
- `MAX_DAILY_LOSS=5` (realized-loss threshold in quote currency; fee-adjusted estimate depends on complete Binance fill/commission data).
- `STOP_LOSS_PCT=1.0`
- `TAKE_PROFIT_PCT=2.0`
- `POLL_SECONDS=60`

## Operator panel
- `GET /operator`: authenticated operator UI (enter the admin token in the page).
- `GET /operator/api/status`: protected runtime, market, readiness, and read-only non-zero balance snapshot.
- `POST /operator/api/stop`: persistently disables the operator execution gate.
- `POST /operator/api/start`: enables the gate only if all live-mode, durable-storage, credential, and reconciliation gates pass. It currently refuses to start because full exchange/account reconciliation is not implemented.
- The trading loop now requires both `AUTO_TRADE=true` and the persisted operator enable flag. The default remains stopped.
- This panel does not remove the code-level execution gate or enable real-money trading. Do not deploy live until the reconciliation work and independent release checks are complete.

## API
- `GET /health`: health check.
- `GET /status`: mode, strategy, risk settings, and current position.
- `GET /market`: current price and EMA signal.
- `GET /strategy/preview`: strategy snapshot without placing an order.
- `GET /risk`: daily realized PnL estimate and risk status.
- `GET /account`: protected account balances; send `X-Admin-Token`.
- `GET /reconciliation/account`: protected, read-only Spot account snapshot comparing all returned balances and open orders with locally tracked positions. It reports discrepancies and unclassified assets, but explicitly does **not** prove complete all-symbol historical trade, deposit, withdrawal, transfer, or dust reconciliation.
- `GET /reconciliation/history/{symbol}`: protected, read-only paginated `GET /api/v3/myTrades` audit for one explicitly named symbol, starting at `fromId=0`, with a 100-page request cap. It validates cursor progression, symbol identity, duplicate IDs, and pagination exhaustion. It does **not** prove lifetime history retention or account-wide coverage, and never writes fills or changes positions.
- `GET /reconciliation/history?max_symbols=10`: protected, read-only bounded audit of symbols present in local positions, trades, order intents, persisted fills, plus the configured symbol. It reports queried, unqueried, invalid, and unlisted symbols separately. The default cap is 10 symbols and the hard cap is 25; each symbol has at most 100 `myTrades` pages. This local universe cannot discover symbols never represented in local records and is not proof of complete account history.
- `GET /orders/unresolved` and `POST /orders/reconcile`: protected local-intent recovery diagnostics. Recovery only performs read-only Binance requests and local transactional accounting; it never resubmits or cancels an exchange order.
- `GET /events`, `GET /trades`: protected event and trade history.
- `POST /orders/market`: intentionally disabled with HTTP 423 until full manual-order fill accounting is implemented.

## Important limitations before live use
This strategy is an example rule set, not a validated profitable system and not investment advice. EMA crossovers can lose money in sideways or fast markets. Reported PnL is an estimate: commission conversion is handled when Binance supplies fill-level commission details, but slippage, incomplete fills, and reconciliation gaps can still affect results. No profit or loss outcome is guaranteed.

The app supports PostgreSQL through `DATABASE_URL` and SQLite through `DATABASE_PATH`. SQLite on Render's free web service is ephemeral; state and history can be lost on restart or redeploy. Do not enable unattended automatic trading until a durable Neon/Postgres connection is configured and verified on the deployed service. A pre-order safety gate now blocks execution when open orders exist, the exchange account cannot be verified, or available base-asset balance is below the tracked position. This is a conservative check, not complete reconciliation of all fills and account activity.

The account snapshot endpoint is diagnostic only and always returns `complete=false` and `order_execution_ready=false`. Before any live deployment: complete all-symbol historical trade and account-activity reconciliation (including manual/external trades, deposits, withdrawals, transfers, and dust), verify restart recovery against durable PostgreSQL, add monitoring and alerts, run extended Testnet operation, and review all risk limits. The code-level order gate and master kill switch must remain enabled until a separate audited release explicitly authorizes otherwise. API keys must be restricted to Spot trading only, with withdrawals disabled. Never put keys in GitHub.
