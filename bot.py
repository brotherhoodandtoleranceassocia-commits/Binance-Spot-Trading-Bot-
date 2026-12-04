import logging, time
from config import settings
from exchange import create_exchange
from strategy import signal
from risk import RiskManager, Position
from state import StateStore
from market_data import closed_ohlcv

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('spot-bot')

class SpotBot:
    def __init__(self):
        self.exchange = create_exchange()
        self.store = StateStore(settings.state_db_path)
        self.position: Position | None = self.store.load_position()
        self.risk = RiskManager(
            settings.stop_loss_pct,
            settings.take_profit_pct,
            settings.max_daily_loss_quote,
            initial_daily_pnl=self.store.get_daily_pnl()
        )
        if self.position:
            log.warning('Restored persisted PAPER position amount=%s entry=%s; verify ledger before continuing',
                        self.position.amount, self.position.entry_price)

    def run_once(self):
        raw_candles = self.exchange.fetch_ohlcv(settings.symbol, timeframe=settings.timeframe, limit=100)
        candles = closed_ohlcv(raw_candles, settings.timeframe)
        closes = [float(c[4]) for c in candles]
        if len(closes) < 60:
            log.warning('Not enough closed candles; waiting')
            return
        price = closes[-1]
        action = signal(closes)
        log.info('mode=%s symbol=%s price=%s signal=%s daily_pnl=%s',
                 settings.trading_mode, settings.symbol, price, action, self.risk.realized_daily_pnl)

        # Existing positions must remain eligible for exits even after the daily entry limit is hit.
        if self.position:
            reason = self.risk.exit_reason(self.position, price)
            if action == 'sell' or reason:
                close_reason = reason or 'strategy'
                pnl, daily_total = self.store.close_position(self.position, price, close_reason)
                self.risk.record_close(self.position, price)
                log.info('PAPER SELL amount=%s reason=%s estimated_gross_pnl=%s daily_pnl=%s',
                         self.position.amount, close_reason, pnl, daily_total)
                self.position = None
            return

        if not self.risk.trading_allowed():
            log.error('Daily loss limit reached; new entries halted')
            return

        if action == 'buy':
            quote = settings.quote_order_size
            amount = float(self.exchange.amount_to_precision(settings.symbol, quote / price))
            if amount <= 0:
                log.warning('Calculated order amount is zero; skipping')
                return
            new_position = Position(amount=amount, entry_price=price)
            self.store.save_position(new_position)
            self.position = new_position
            log.info('PAPER BUY amount=%s quote=%s; position persisted', amount, quote)

if __name__ == '__main__':
    bot = SpotBot()
    while True:
        try:
            bot.run_once()
        except Exception:
            log.exception('Bot cycle failed; inspect persisted state before restarting')
        time.sleep(settings.poll_seconds)
