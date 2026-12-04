import ccxt
from config import settings

def create_exchange():
    if settings.live_enabled and (not settings.binance_api_key or not settings.binance_api_secret):
        raise RuntimeError('Live mode requires Binance API credentials in the private .env file')
    options = {'enableRateLimit': True, 'options': {'defaultType': 'spot'}}
    if settings.live_enabled:
        options.update({'apiKey': settings.binance_api_key, 'secret': settings.binance_api_secret})
    return ccxt.binance(options)
