# Binance Spot Trading Bot

Automated Binance Spot bot scaffold with EMA/RSI signals and paper-trading risk checks.

## Current operating mode
**Paper trading only. Real Binance order submission is deliberately blocked in this version.** Setting `TRADING_MODE=live` causes startup to fail closed. This prevents accidental real orders while critical production safeguards are unfinished.

## Safety
- The bot can eventually be configured to submit real market orders, but this branch does not enable that capability.
- API keys are not needed for paper mode. Never paste API keys into chat, source files, commits, screenshots, or GitHub.
- When live trading is implemented, keys must have Spot trading permission only, withdrawals/transfers disabled, and IP restrictions where possible.
- Market orders can slip and trading can lose money. No strategy guarantees profit.

## Run paper mode
1. Install Python 3.12+ and dependencies: `pip install -r requirements.txt`.
2. Copy `.env.example` to `.env`.
3. Keep `TRADING_MODE=paper`.
4. Run: `python bot.py`.

## Remaining before any live deployment
- Persist positions and the trade ledger across restarts.
- Reconcile open orders and base/quote balances with Binance before every trading cycle.
- Calculate realized P/L from actual fills, including commissions and fees.
- Make daily loss limits durable and enforce a hard stop after exchange/network uncertainty.
- Add idempotent order submission, order-status polling, alerting, backtests, and extended paper-forward testing.
- Independently review security, configuration, and operational recovery.

The current risk counter is in-memory and its P/L is an estimate for paper testing; it is not a production risk control.
