import os
import sqlite3
import tempfile
import unittest

from order_safety import (
    OrderSafetyError, init_order_guard, make_client_order_id,
    reserve_order_intent, validate_market_order,
)


class OrderSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        self.con = sqlite3.connect(self.tmp.name)
        init_order_guard(self.con)

    def tearDown(self):
        self.con.close()
        os.unlink(self.tmp.name)

    def test_client_id_is_deterministic_and_bounded(self):
        first = make_client_order_id("ema:BTCUSDT:5m:closed-candle-123")
        self.assertEqual(first, make_client_order_id("ema:BTCUSDT:5m:closed-candle-123"))
        self.assertTrue(first.startswith("bot_"))
        self.assertLessEqual(len(first), 36)

    def test_duplicate_intent_is_rejected(self):
        cid = make_client_order_id("signal-1")
        reserve_order_intent(self.con, client_order_id=cid, symbol="BTCUSDT",
                             side="BUY", quote_amount="15", created_at_ms=1000)
        with self.assertRaises(OrderSafetyError):
            reserve_order_intent(self.con, client_order_id=cid, symbol="BTCUSDT",
                                 side="BUY", quote_amount="15", created_at_ms=1001)

    def test_buy_checks_free_quote_balance_and_cap(self):
        filters = {"minNotional": "5", "maxNotional": "100"}
        good = validate_market_order(side="BUY", quote_amount="15",
            quote_free="20", base_free="0", symbol_filters=filters, max_quote_amount="15")
        self.assertTrue(good["valid"])
        with self.assertRaises(OrderSafetyError):
            validate_market_order(side="BUY", quote_amount="21",
                quote_free="20", base_free="0", symbol_filters=filters, max_quote_amount="50")
        with self.assertRaises(OrderSafetyError):
            validate_market_order(side="BUY", quote_amount="15",
                quote_free="20", base_free="0", symbol_filters=filters, max_quote_amount="10")

    def test_sell_requires_base_quantity_and_checks_base_balance(self):
        filters = {"minNotional": "5"}
        with self.assertRaises(OrderSafetyError):
            validate_market_order(side="SELL", quote_amount="15",
                quote_free="0", base_free="0.001", symbol_filters=filters, max_quote_amount="50")
        with self.assertRaises(OrderSafetyError):
            validate_market_order(side="SELL", quote_amount="15",
                quote_free="0", base_free="0.001", base_qty="0.002",
                symbol_filters=filters, max_quote_amount="50")
        self.assertTrue(validate_market_order(side="SELL", quote_amount="15",
            quote_free="0", base_free="0.01", base_qty="0.002",
            symbol_filters=filters, max_quote_amount="50")["valid"])

    def test_exchange_notional_limits_are_enforced(self):
        filters = {"minNotional": "10", "maxNotional": "20"}
        for amount in ("5", "21"):
            with self.assertRaises(OrderSafetyError):
                validate_market_order(side="BUY", quote_amount=amount,
                    quote_free="100", base_free="0", symbol_filters=filters,
                    max_quote_amount="50")

    def test_non_finite_and_invalid_values_fail_closed(self):
        with self.assertRaises(OrderSafetyError):
            validate_market_order(side="BUY", quote_amount="NaN",
                quote_free="100", base_free="0", symbol_filters={},
                max_quote_amount="50")


if __name__ == "__main__":
    unittest.main()
