# Pre-live safety audit — 2026-12-05

## Decision
**NO-GO for unattended live trading.** This audit branch is documentation-only. It does not change the deployed Render service and does not enable live trading.

## Verified deployment state
- Render service: `binance-spot-trading-bot`
- Deployed branch: `production-foundation`
- Render plan: Free, one instance, Frankfurt
- Auto-deploy: enabled on commits to the configured branch
- Latest inspected deployment: live; deployment completed successfully
- Runtime logs show application startup and successful HTTP 200 responses for `/health`, `/status`, and `/docs`.
- No Binance account authentication or order execution has been proven by these checks.
- Render service configuration reports an empty health-check path, despite `render.yaml` declaring `/health`; verify this discrepancy in Render before relying on health-based deploy gating.

## Code reviewed on `feature/ema-risk-managed-testnet`
- EMA 9/21 crossover entry/exit logic exists.
- Stop-loss and take-profit checks exist.
- Daily realized-loss threshold blocks new entries.
- Live mode and automatic trading default to disabled.
- Dockerfile and pinned Python dependencies exist.
- CI workflow runs Python compilation and 9 unit tests covering quantity rounding, kill-switch default, daily-loss boundary behavior, and stale/future candle rejection. This is a basic regression suite, not exchange integration validation.

## Blocking defects before any live or unattended use
1. **Ephemeral state:** strategy position, trade history, and candle marker are stored in local SQLite. A free Render web service has no durable disk configured. Restart/redeploy can lose state and the bot may no longer know an exchange position exists.
2. **No exchange reconciliation:** startup does not reconcile the local position against Binance balances, open orders, and recent fills.
3. **Partial fills:** the sell path deletes the local position after a sell response without proving the entire tracked position was closed. Partial fills can leave untracked exposure.
4. **Uncertain order outcomes:** a network timeout after Binance accepted an order can lead to a retry without idempotent client order IDs and reconciliation.
5. **Fees and PnL:** realized PnL is approximate and does not fully account for commissions, quote-asset conversions, slippage, or all fill details. Daily loss enforcement therefore is not a hard verified loss cap.
6. **Position sizing and filters:** minimum notional, quantity precision, and exchange-specific filters need consistent validation on both entry and exit. Current logic does not robustly handle every symbol/quote asset.
7. **Risk execution gaps:** stop-loss is polling-based and may execute materially below the configured threshold during fast markets, outages, or sleeping instances.
8. **Strategy validation:** EMA crossover parameters have not been backtested with fees/slippage or forward-tested over a meaningful Testnet period. No profitability claim is supported.
9. **Operational controls:** a default-on master kill switch now blocks manual and automatic orders, and the strategy rejects candles older than 10 minutes. There is still no verified alerting or robust restart recovery.

## Required gates
- Keep `TRADING_MODE=testnet`, `AUTO_TRADE=false`, and `LIVE_TRADING_ENABLED=false` until all gates pass.
- Move state to durable storage and test restart/redeploy recovery.
- Add Binance order/fill reconciliation and unique client order IDs.
- Handle partial fills, commissions, dust balances, and exchange filters.
- Enforce daily loss using reconciled net PnL and fees; the default-on kill switch exists but must remain enabled until all other gates pass.
- Extend stale market-data protection to cover ticker/candle timestamp divergence and API-outage protections; add operator alerts.
- Add automated unit/integration tests for duplicate submissions, timeouts, partial fills, restart recovery, loss-limit boundaries, and symbol filters.
- Run Testnet for an extended period and review every order and position manually.
- Only then consider a separate, explicitly reviewed live deployment. API keys must be Spot-trading-only with withdrawals disabled and must remain in Render secret settings, never GitHub.

## Latest safety-branch changes
- Added a fail-closed master trading kill switch, enabled by default.
- Added a guard preventing automatic trading on Render's ephemeral filesystem unless the database path is under `/var/data`.
- Added Binance client order IDs and timeout reconciliation attempts to reduce duplicate-order risk; this is not full order reconciliation.
- Added stale-candle rejection (10-minute maximum age by default) and meaningful daily-loss boundary tests.
- GitHub Actions run for the latest test commit completed successfully: compileall and unit-test discovery passed.
- These changes exist only on `safety-audit-2026-12-05`; Render remains configured to deploy `production-foundation`. No deployment or live trading was enabled.


## Additional validation added
- Market BUY sizing now checks Binance `MARKET_LOT_SIZE` (preferred for market orders) and the exchange minimum notional before submitting.
- Added tests for valid minimum sizing, insufficient quote notional, insufficient market quantity, and invalid zero step size.
- GitHub Actions passed for commit `dfd462050a2e7e7b3142f4e31a61a2b70ee0f886`, including compileall and unittest discovery. The later README-only documentation commit has its own workflow queued at the time of this update.


## Execution-path hardening (2026-12-05)
- The master kill switch and live-mode disabled guard are now checked again inside both buy and sell execution functions, not only in the polling loop or HTTP route.
- Buy and sell handlers now require Binance to report `FILLED` or `PARTIALLY_FILLED` with positive executed quantity and quote quantity before changing local position/trade records. Unexpected/nonterminal responses are logged as unresolved and do not mutate local position state.
- Added async regression tests proving the internal buy and sell functions return blocked while the master kill switch is enabled.
- CI for the execution-gate code commit `555f0c7335b441a421c88bec207e9c3c0f96336f` completed successfully (compileall and unittest discovery). The subsequent test-only commit is saved on this branch; its own workflow run was not yet returned by GitHub when checked.
- Still not production-ready: this does not replace full account/balance/open-order/trade reconciliation, fee-aware PnL, persistent state, or extended Testnet validation.


## Manual-order fail-closed guard (2026-12-05)
- The authenticated `POST /orders/market` endpoint now returns HTTP 423 and does not submit an exchange order. Manual order responses previously bypassed the bot's durable position/trade and commission accounting.
- Added a regression test that asserts the endpoint remains blocked pending full fill reconciliation.
- This is a safety restriction, not a completed manual-order reconciliation implementation. The endpoint must remain disabled until fills, fees, partial fills, uncertain outcomes, and restart recovery are handled consistently with the automated paths.


## Hard order-execution gate (2026-12-05)
- Added a code-level constant `FULL_EXCHANGE_RECONCILIATION_IMPLEMENTED = False`.
- Both automatic BUY and SELL functions now return a blocked result before contacting the exchange unless this code-level gate is deliberately changed after full reconciliation is implemented and reviewed.
- The status endpoint reports `full_exchange_reconciliation_implemented=false` and `order_execution_ready=false`.
- Added regression tests proving both automatic order paths remain blocked even when the ordinary master kill switch is temporarily set to false.
- Manual `POST /orders/market` remains blocked with HTTP 423.
- This is a fail-closed safety barrier, not a substitute for implementing reconciliation. Do not change the hard gate to true until order/fill history, partial fills, commissions, uncertain submissions, account balances, durable persistence, and restart recovery are reconciled and tested.


## Partial-fill execution hardening (2026-12-05)
- Automatic BUY and SELL bookkeeping now accepts only a terminal `FILLED` response with positive executed quantity and quote quantity.
- `PARTIALLY_FILLED`, non-terminal, zero-fill, and malformed amount responses remain unresolved and do not update local position/trade records as completed orders.
- Added four regression tests for fully filled, partial, zero-fill, and malformed responses.
- This is an additional fail-closed guard. It does not implement fill-history reconciliation, and the hard order-execution gate remains disabled.


## Readiness diagnostics endpoint (2026-12-05)
- Added `GET /readiness` to report whether the database write/read/delete probe passes and list outstanding safety blockers.
- The endpoint always reports `ready=false` and `order_execution_ready=false`; it cannot enable trading or submit orders.
- Database configuration is reported separately from the live probe result. A passing probe alone does not prove Neon is configured on the deployed Render service or that restart recovery works.
- Added regression tests for the permanently fail-closed readiness result and missing/unverified durable storage.


## Current-head clarification (2026-12-05)
- The historical sections above describe earlier commits and are retained as an audit trail; their branch names, test counts, and statements about pending CI are not current deployment facts.
- Current reviewed safety branch: `safety-audit-2026-12-05`; current reviewed HEAD: `a2f1e5fbd452d57a128bfdf749042a7056cf402b`.
- GitHub Actions for that exact HEAD completed successfully: the Python safety-check workflow ran `compileall` and `python -m unittest discover -s tests -v`; the Python validation workflow completed compilation and application import/route validation.
- Passing CI validates the checked code paths only. It does not establish Neon connectivity from Render, persistent restart recovery, Binance account reconciliation, Testnet endurance, profitability, or readiness for live execution.
- The hard-coded full-reconciliation gate remains false; automated BUY/SELL and manual market orders remain blocked. No deployment or exchange order was performed by this audit update.
