# Binance Spot Trading Bot

Automated Binance Spot bot scaffold with EMA/RSI signals, position stop-loss/take-profit checks, and a daily realized-loss guard.

## Safety first
- This software can submit real market orders when `TRADING_MODE=live`.
- It starts in `paper` mode. Live trading requires explicit configuration and valid Binance API credentials.
- Create API keys with **Spot trading only**. Disable withdrawals and transfers. Restrict the key by IP where possible.
- Never paste API keys into chat, source files, commits, screenshots, or GitHub. Store them only as private server environment variables.
- Start with a small amount you can afford to lose. Market orders can slip; losses are possible. This is not investment advice.
- The daily loss guard tracks realized P/L only in the running process; it is not yet persistent across restarts. Do not treat this scaffold as production-hardened.

## Run
1. Install Python 3.12+ and dependencies: `pip install -r requirements.txt`.
2. Copy `.env.example` to `.env` and configure symbol/limits.
3. Keep `TRADING_MODE=paper` while validating connectivity and strategy behavior.
4. For live orders only after independent testing, set `TRADING_MODE=live` and add credentials privately on the host.
5. Run: `python bot.py`.

## Current limitations
Single symbol and one in-memory position; no persistent trade ledger, dashboard, backtester, alerting, or robust reconciliation after process restart. These are required before unattended production deployment.
