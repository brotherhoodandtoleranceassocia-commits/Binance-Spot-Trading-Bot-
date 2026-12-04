# Order journal

`order_journal.py` provides durable local order-intent storage and guarded order-state
transitions. It does not connect to Binance and never submits/cancels orders.

Important usage rule: persist a unique client order ID before any future exchange request.
If the request times out or its result is ambiguous, transition the same record to
`unknown`, then query Binance using that exact client ID. Do not submit a replacement order
until the exchange outcome has been resolved. Unknown outcomes are intentionally not allowed
to transition back to `submitting`.

Run tests with:

```bash
python -m unittest tests.test_order_journal -v
```

This is a safety primitive, not a completed live execution engine. The caller must still
implement authenticated exchange lookups, fill reconciliation, durable risk limits, and
operational alerting before any real trading can be enabled.
