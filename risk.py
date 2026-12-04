from dataclasses import dataclass
from datetime import datetime, timezone

@dataclass
class Position:
    amount: float
    entry_price: float

class RiskManager:
    """In-memory risk controls for paper testing only; not restart-safe."""
    def __init__(self, stop_loss_pct: float, take_profit_pct: float, max_daily_loss: float):
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.max_daily_loss = max_daily_loss
        self.realized_daily_pnl = 0.0
        self._utc_day = self._today()

    @staticmethod
    def _today():
        return datetime.now(timezone.utc).date()

    def _roll_day(self):
        today = self._today()
        if today != self._utc_day:
            self._utc_day = today
            self.realized_daily_pnl = 0.0

    def trading_allowed(self) -> bool:
        self._roll_day()
        return self.realized_daily_pnl > -self.max_daily_loss

    def record_close(self, position: Position, exit_price: float) -> float:
        self._roll_day()
        pnl = (exit_price - position.entry_price) * position.amount
        self.realized_daily_pnl += pnl
        return pnl

    def exit_reason(self, position: Position, price: float) -> str | None:
        change = (price - position.entry_price) / position.entry_price
        if change <= -self.stop_loss_pct:
            return 'stop_loss'
        if change >= self.take_profit_pct:
            return 'take_profit'
        return None
