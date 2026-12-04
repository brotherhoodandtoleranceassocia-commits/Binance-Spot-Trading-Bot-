import unittest
from risk import Position, RiskManager
from strategy import ema, rsi, signal

class StrategyTests(unittest.TestCase):
    def test_ema_returns_value(self):
        self.assertGreater(ema([1,2,3,4,5], 3), 0)

    def test_rsi_flat_market_is_100(self):
        self.assertEqual(rsi([10] * 16), 100.0)

    def test_rsi_flat_market_is_neutral(self):
        self.assertEqual(rsi([10] * 16), 50.0)

    def test_signal_waits_for_enough_data(self):
        self.assertEqual(signal([1.0] * 20), 'hold')

class RiskTests(unittest.TestCase):
    def setUp(self):
        self.risk = RiskManager(0.02, 0.04, 10)

    def test_closed_trade_updates_realized_pnl(self):
        pnl = self.risk.record_close(Position(amount=2, entry_price=100), 95)
        self.assertEqual(pnl, -10)
        self.assertFalse(self.risk.trading_allowed())

    def test_profit_increases_daily_pnl(self):
        pnl = self.risk.record_close(Position(amount=2, entry_price=100), 105)
        self.assertEqual(pnl, 10)
        self.assertEqual(self.risk.realized_daily_pnl, 10)

if __name__ == '__main__':
    unittest.main()
