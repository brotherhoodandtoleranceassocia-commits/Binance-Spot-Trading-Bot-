# Production Hardening Plan — Binance Spot Bot

This branch is the protected development line for a production-capable Binance Spot service.
It is intentionally **not live-trading enabled yet**. The current bot remains paper-only and
`exchange.py` rejects `TRADING_MODE=live`. Do not remove that guard until every gate below
has been implemented, tested, and reviewed.

## Target architecture

- **Trading engine (server):** Python service; owns strategy, exchange access, risk checks,
  durable state, order lifecycle, and recovery. The Android app must never hold Binance secrets.
- **Binance adapter:** Spot-only API access. Dedicated API key, trading permission only,
  withdrawals/transfers disabled, IP allowlist enabled, and least-privilege server access.
- **Persistent database:** PostgreSQL for production state (SQLite remains local development only).
- **Control API:** authenticated status/start/stop/configuration endpoints. A stop request must
  prevent new entries and preserve the ability to safely manage an already-open position.
- **Android client:** dashboard and remote controls only; no exchange credentials and no direct orders.

## Mandatory live-trading release gates

1. Reconcile balances, open orders, and bot-owned positions before every strategy cycle and
   after every restart. Any unknown order, balance mismatch, or ambiguous exchange response
   must halt new entries and raise an alert.
2. Persist order intents before submission. Use deterministic client order IDs, query by that ID
   after timeouts, and never blindly resubmit an order whose exchange outcome is unknown.
3. Track every order state, including NEW, PARTIALLY_FILLED, FILLED, CANCELED, EXPIRED, and
   REJECTED. Position quantity and cost basis must come from actual fills, not candle estimates.
4. Compute realized and unrealized P/L from exchange fills and commissions in the correct assets.
   Daily loss limits must survive restarts and use a conservative valuation of fees and slippage.
5. Enforce symbol filters (min quantity, step size, min notional, precision), available quote/base
   balance, maximum order size, maximum exposure, and a hard daily loss cap on the server.
6. Add a global kill switch, stale-market-data guard, API error circuit breaker, clock drift checks,
   rate-limit handling, structured audit logs, and operator alerts.
7. Add automated unit/integration tests with mocked exchange responses, duplicate-submit tests,
   partial-fill tests, restart/recovery tests, and failure-injection tests.
8. Run backtests and a sustained paper-forward period. A successful build alone is not evidence
   that a strategy is profitable or safe.
9. Complete an independent security review and an explicit operator acceptance before enabling
   live orders. Start with a deliberately small user-selected order size; never assume an amount.

## Deployment constraints

A free hosting tier is not a reliable 24/7 production guarantee; free instances may sleep, restart,
or have limited storage. Use a persistent database and a host plan that explicitly supports
always-on workers before claiming continuous operation. Keep all credentials in server-side
secret settings, never in GitHub, Android resources, APK assets, or chat.

## Current verified state

- `feature/spot-bot-core` contains a paper trading scaffold and read-only account reconciliation.
- `android-apk` currently has the same paper-only README; this does not prove a release APK exists.
- Real order submission is blocked in the current engine.
- This branch preserves that safety block while production work is completed.

## Release acceptance

A release may be called **real/live-capable** only after all mandatory gates above pass, the
live execution path is independently reviewed, and a signed Android release is built and tested.
Until then, label builds as development/paper-only and do not connect an API key with trading
permissions.
