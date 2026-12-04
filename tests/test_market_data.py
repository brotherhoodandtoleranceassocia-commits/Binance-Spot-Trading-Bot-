import unittest
from market_data import closed_ohlcv, timeframe_to_ms


class MarketDataTests(unittest.TestCase):
    def test_timeframe_parser(self):
        self.assertEqual(timeframe_to_ms('5m'), 300000)
        self.assertEqual(timeframe_to_ms('1h'), 3600000)
        with self.assertRaises(ValueError):
            timeframe_to_ms('0m')

    def test_ignores_current_incomplete_candle(self):
        rows = [[0, 100, 105, 99, 103, 10], [300000, 103, 106, 102, 104, 12]]
        result = closed_ohlcv(rows, '5m', now_ms=500000)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 0)

    def test_rejects_duplicate_timestamps(self):
        rows = [[0, 100, 105, 99, 103, 10], [0, 103, 106, 102, 104, 12]]
        with self.assertRaisesRegex(ValueError, 'strictly increasing'):
            closed_ohlcv(rows, '5m', now_ms=600000)

    def test_rejects_impossible_high_low(self):
        rows = [[0, 100, 99, 98, 100, 10]]
        with self.assertRaisesRegex(ValueError, 'impossible'):
            closed_ohlcv(rows, '5m', now_ms=600000)

    def test_rejects_non_finite_price(self):
        rows = [[0, 100, float('nan'), 98, 100, 10]]
        with self.assertRaisesRegex(ValueError, 'non-finite'):
            closed_ohlcv(rows, '5m', now_ms=600000)

    def test_rejects_stale_market_data(self):
        rows = [[0, 100, 105, 99, 103, 10]]
        with self.assertRaisesRegex(ValueError, 'stale'):
            closed_ohlcv(rows, '5m', now_ms=1_500_001, max_stale_intervals=3)


if __name__ == '__main__':
    unittest.main()
