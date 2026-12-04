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

## Safety
- This branch does not submit real orders and must not be used for live trading.
- API keys are not needed for paper mode. Never paste API keys into chat, source files, commits, screenshots, or GitHub.
- When live trading is implemented, keys must have Spot trading permission only, withdrawals/transfers disabled, and IP restrictions where possible.
- Market orders can slip and trading can lose money. No strategy guarantees profit.

## Run paper mode
1. Install Python 3.12+ and dependencies: `pip install -r requirements.txt`.
2. Copy `.env.example` to `.env`.
3. Keep `TRADING_MODE=paper`.
4. Run: `python bot.py`.

## Remaining before any live deployment
- Implement authenticated read-only Binance account reconciliation for balances and open orders.
- Persist and reconcile actual exchange orders and fills, including partially filled/cancelled orders.
- Calculate realized P/L from actual fills, including commissions and fees.
- Make daily loss limits durable using exchange-derived P/L and a conservative emergency stop.
- Add idempotent order submission, order-status polling, alerting, backtests, and extended paper-forward testing.
- Independently review security, configuration, and operational recovery.

The current paper ledger is durable locally, but it is not an exchange account ledger and is not a production risk control.
