import ccxt
from config import settings

def create_exchange():
    if settings.live_enabled:
        raise RuntimeError(
            'LIVE TRADING IS DISABLED: persistent trade state, exchange reconciliation, '
            'fee-aware PnL accounting, and live-order safeguards are not implemented. '
            'Use TRADING_MODE=paper.'
        )
    options = {'enableRateLimit': True, 'options': {'defaultType': 'spot'}}
    return ccxt.binance(options)
