import unittest
from unittest.mock import PropertyMock, patch

from exchange import create_exchange
from risk import Position, RiskManager
from strategy import ema, rsi, signal


class StrategyTests(unittest.TestCase):
    def test_ema_requires_enough_values(self):
        with self.assertRaises(ValueError):
            ema([1.0, 2.0], 3)

    def test_rsi_flat_market_is_neutral(self):
        self.assertEqual(rsi([10.0] * 20), 50.0)

    def test_signal_holds_when_history_is_short(self):
        self.assertEqual(signal([100.0] * 20), "hold")


class RiskTests(unittest.TestCase):
    def setUp(self):
        self.risk = RiskManager(0.02, 0.04, 10.0)

    def test_stop_loss_exit(self):
        position = Position(amount=1.0, entry_price=100.0)
        self.assertEqual(self.risk.exit_reason(position, 98.0), "stop_loss")

    def test_take_profit_exit(self):
        position = Position(amount=1.0, entry_price=100.0)
        self.assertEqual(self.risk.exit_reason(position, 104.0), "take_profit")

    def test_daily_loss_limit_blocks_new_entries(self):
        position = Position(amount=2.0, entry_price=100.0)
        self.risk.record_close(position, 94.0)
        self.assertFalse(self.risk.trading_allowed())


class LiveModeGuardTests(unittest.TestCase):
    def test_live_mode_fails_closed_before_exchange_creation(self):
        with patch.object(type(__import__("config").settings), "live_enabled",
                          new_callable=PropertyMock, return_value=True):
            with self.assertRaisesRegex(RuntimeError, "LIVE TRADING IS DISABLED"):
                create_exchange()


if __name__ == "__main__":
    unittest.main()
