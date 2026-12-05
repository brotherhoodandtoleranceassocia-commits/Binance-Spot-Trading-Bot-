import unittest

from symbol_coverage import collect_local_symbols


class LocalSymbolUniverseTests(unittest.TestCase):
    def test_unions_sources_deduplicates_and_normalizes(self):
        result = collect_local_symbols(
            ["btcusdt", "ETHUSDT"], ["BTCUSDT", "SOLUSDT"], ["ethusdt"]
        )
        self.assertEqual(result["symbols"], ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
        self.assertEqual(result["invalid_values"], [])

    def test_keeps_invalid_values_visible_instead_of_silently_dropping(self):
        result = collect_local_symbols(["", None, "BTC/USDT", "TOO-LONG-SYMBOL-123"])
        self.assertEqual(result["symbols"], [])
        self.assertEqual(len(result["invalid_values"]), 4)

    def test_empty_universe_is_valid_and_explicit(self):
        self.assertEqual(collect_local_symbols([], None), {
            "symbols": [], "invalid_values": []
        })


if __name__ == "__main__":
    unittest.main()
