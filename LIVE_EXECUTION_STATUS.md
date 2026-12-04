# Live execution readiness status

## Snapshot preservation

The development snapshot was preserved in branch
`backup/production-hardening-2026-12-04`, pointing to commit
`89d68cfed5085b38b4e4ecb2ea7fa47c9f360590`.

Continue all new work on `production-hardening`; do not rewrite or delete the backup branch.

## Newly added in production-hardening

- `order_preflight.py` validates proposed Spot order quantity, amount step, min/max amount,
  min/max notional, available base/quote balance, and a configurable quote fee buffer.
- `tests/test_order_preflight.py` covers valid buy, insufficient funds, sell balance,
  step-size mismatch, minimum notional, and non-finite input cases.
- A local isolated check of the five principal acceptance/rejection paths passed.

## Important limitation

The preflight module is currently a standalone validation building block. It is not connected
to the bot's execution loop and it does not submit, cancel, or reconcile exchange orders.
The existing `exchange.py` live-mode guard remains in place. The application is still
paper-only and is not ready for real funds.

## Next engineering tasks

1. Add durable order-intent and exchange-order tables with unique client order IDs.
2. Build an exchange adapter with explicit Spot-only permissions and safe handling of
   unknown submission outcomes, partial fills, cancel/replace, and rate limits.
3. Integrate preflight using live Binance market filters and fresh account balances.
4. Reconcile open orders, balances, and actual fills after restart and before each entry.
5. Calculate realized P/L from actual fills and commissions; enforce durable daily loss caps.
6. Add authenticated control/status API and Android dashboard without embedding exchange secrets.
7. Run repository CI, integration tests against mocks/test environment, security review,
   and prolonged paper-forward testing before considering any live activation.

No real order has been submitted by these changes.
