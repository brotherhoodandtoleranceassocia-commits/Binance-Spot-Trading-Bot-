# Binance Spot Trading Bot

Automated Binance Spot bot scaffold with EMA/RSI signals and paper-trading risk checks.

## Current operating mode
**Paper trading only. Real Binance order submission is deliberately blocked in this version.** Setting `TRADING_MODE=live` causes startup to fail closed. This prevents accidental real orders while critical production safeguards are unfinished.

## Durable paper state
- Paper positions and closed trades are stored in `data/bot_state.sqlite3` using SQLite.
- Open paper positions are restored after a restart.
- Estimated gross P/L is recorded in a UTC-day ledger and used to block new entries after the configured daily loss limit.
- An existing position can still be closed after the daily entry limit is reached.
- Back up the SQLite database before manually editing or deleting it.
- The ledger is an estimate based on candle prices; it excludes actual exchange fills, commissions, spread, and slippage.

## Read-only Binance reconciliation
- `reconcile.py` reads the selected Spot pair's free/locked balances and open orders.
- It never creates, cancels, or modifies orders.
- Run it locally only after putting a dedicated **read-only** Binance API key and secret in your ignored local `.env` file.
- Do not enable Spot trading, withdrawals, or transfers on this read-only key; use IP restrictions where possible.
- The reconciliation output is a snapshot, not yet an automated live-order recovery system.

## Safety
- This branch does not submit real orders and must not be used for live trading.
- Never paste API keys into chat, source files, commits, screenshots, or GitHub.
- Market orders can slip and trading can lose money. No strategy guarantees profit.

## Run paper mode
1. Install Python 3.12+ and dependencies: `pip install -r requirements.txt`.
2. Copy `.env.example` to `.env`.
3. Keep `TRADING_MODE=paper`.
4. Run: `python bot.py`.

## Run read-only reconciliation
Run `python reconcile.py` locally with a dedicated read-only key configured in `.env`. The key must not have trading, withdrawal, or transfer permissions.

## Remaining before any live deployment
- Automate reconciliation before any strategy decision and halt on discrepancies.
- Persist and reconcile actual exchange orders and fills, including partially filled/cancelled orders.
- Calculate realized P/L from actual fills, including commissions and fees.
- Make daily loss limits durable using exchange-derived P/L and a conservative emergency stop.
- Add idempotent order submission, order-status polling, alerting, backtests, and extended paper-forward testing.
- Independently review security, configuration, and operational recovery.

The paper ledger is durable locally, but it is not an exchange account ledger and is not a production risk control.
