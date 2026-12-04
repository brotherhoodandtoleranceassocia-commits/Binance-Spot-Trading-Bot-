import unittest
from strategy import ema, rsi, signal

class StrategyTests(unittest.TestCase):
    def test_ema_returns_value(self):
        self.assertGreater(ema([1,2,3,4,5], 3), 0)
    def test_rsi_flat_market_is_100(self):
        self.assertEqual(rsi([10] * 16), 100.0)
    def test_signal_waits_for_enough_data(self):
        self.assertEqual(signal([1.0] * 20), 'hold')

if __name__ == '__main__':
    unittest.main()
