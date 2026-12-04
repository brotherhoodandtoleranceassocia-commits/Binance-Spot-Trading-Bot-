import unittest

from strategy import StrategyConfig, completed_candle_closes, crossover_signal, ema, risk_allows_order


class StrategyTests(unittest.TestCase):
    def test_completed_candle_filter_excludes_open_candle(self):
        candles = [
            [0, 0, 0, 0, "100", 0, 1000],
            [0, 0, 0, 0, "101", 0, 2000],
            [0, 0, 0, 0, "999", 0, 3000],
        ]
        closes, latest = completed_candle_closes(candles, 3000)
        self.assertEqual(closes, [100.0, 101.0])
        self.assertEqual(latest, 2000)

    def test_completed_candle_filter_rejects_malformed_data(self):
        with self.assertRaises(ValueError):
            completed_candle_closes([[0, 0, 0]], 5000)

    def test_ema_rejects_insufficient_data(self):
        with self.assertRaises(ValueError):
            ema([100], 9)

    def test_config_rejects_invalid_periods(self):
        with self.assertRaises(ValueError):
            StrategyConfig(21, 9).validate()

    def test_signal_holds_with_insufficient_data(self):
        self.assertEqual(crossover_signal([100, 101, 102]), "HOLD")

    def test_risk_gate_fails_closed_without_exchange_pnl(self):
        self.assertFalse(risk_allows_order(
            order_size_usdt=10, configured_order_limit_usdt=15,
            realized_daily_pnl_usdt=None, max_daily_loss_usdt=5))

    def test_risk_gate_blocks_at_daily_loss_limit(self):
        self.assertFalse(risk_allows_order(
            order_size_usdt=10, configured_order_limit_usdt=15,
            realized_daily_pnl_usdt=-5, max_daily_loss_usdt=5))

    def test_risk_gate_blocks_oversized_order(self):
        self.assertFalse(risk_allows_order(
            order_size_usdt=16, configured_order_limit_usdt=15,
            realized_daily_pnl_usdt=0, max_daily_loss_usdt=5))

    def test_risk_gate_blocks_invalid_pnl(self):
        self.assertFalse(risk_allows_order(
            order_size_usdt=10, configured_order_limit_usdt=15,
            realized_daily_pnl_usdt="unknown", max_daily_loss_usdt=5))

    def test_buy_signal_on_upward_crossover(self):
        self.assertEqual(crossover_signal([100] * 21 + [110]), "BUY")

    def test_sell_signal_on_downward_crossover(self):
        self.assertEqual(crossover_signal([110] * 21 + [100]), "SELL")

    def test_risk_gate_allows_within_limits(self):
        self.assertTrue(risk_allows_order(
            order_size_usdt=10, configured_order_limit_usdt=15,
            realized_daily_pnl_usdt=-1, max_daily_loss_usdt=5))


if __name__ == "__main__":
    unittest.main()
