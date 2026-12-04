from dataclasses import dataclass

@dataclass
class Position:
    amount: float
    entry_price: float

class RiskManager:
    def __init__(self, stop_loss_pct: float, take_profit_pct: float, max_daily_loss: float):
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.max_daily_loss = max_daily_loss
        self.realized_daily_pnl = 0.0

    def trading_allowed(self) -> bool:
        return self.realized_daily_pnl > -self.max_daily_loss

    def exit_reason(self, position: Position, price: float) -> str | None:
        change = (price - position.entry_price) / position.entry_price
        if change <= -self.stop_loss_pct:
            return 'stop_loss'
        if change >= self.take_profit_pct:
            return 'take_profit'
        return None
