import logging, time
from config import settings
from exchange import create_exchange
from strategy import signal
from risk import RiskManager, Position

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('spot-bot')

class SpotBot:
    def __init__(self):
        self.exchange = create_exchange()
        self.risk = RiskManager(settings.stop_loss_pct, settings.take_profit_pct, settings.max_daily_loss_quote)
        self.position: Position | None = None

    def run_once(self):
        candles = self.exchange.fetch_ohlcv(settings.symbol, timeframe=settings.timeframe, limit=100)
        closes = [float(c[4]) for c in candles[:-1]]  # ignore still-forming candle
        price = closes[-1]
        action = signal(closes)
        log.info('mode=%s symbol=%s price=%s signal=%s', settings.trading_mode, settings.symbol, price, action)
        if not self.risk.trading_allowed():
            log.error('Daily loss limit reached; trading halted')
            return
        if self.position:
            reason = self.risk.exit_reason(self.position, price)
            if action == 'sell' or reason:
                if settings.live_enabled:
                    order = self.exchange.create_market_sell_order(settings.symbol, self.position.amount)
                    log.info('SELL order submitted: %s reason=%s', order.get('id'), reason or 'strategy')
                else:
                    log.info('PAPER SELL amount=%s reason=%s', self.position.amount, reason or 'strategy')
                self.position = None
        elif action == 'buy':
            quote = settings.quote_order_size
            amount = float(self.exchange.amount_to_precision(settings.symbol, quote / price))
            if amount <= 0:
                log.warning('Calculated order amount is zero; skipping')
                return
            if settings.live_enabled:
                order = self.exchange.create_market_buy_order(settings.symbol, amount)
                log.warning('LIVE BUY submitted: %s', order.get('id'))
            else:
                log.info('PAPER BUY amount=%s quote=%s', amount, quote)
            self.position = Position(amount=amount, entry_price=price)

if __name__ == '__main__':
    bot = SpotBot()
    while True:
        try:
            bot.run_once()
        except Exception:
            log.exception('Bot cycle failed; no automatic retry of an order is attempted')
        time.sleep(settings.poll_seconds)
