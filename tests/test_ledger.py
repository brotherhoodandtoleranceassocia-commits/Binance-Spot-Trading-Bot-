import sqlite3
import unittest

from ledger import (
    LedgerConflict, initialize_ledger, insert_exchange_fills,
    record_order_intent, update_order_intent,
)


class DurableLedgerTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        initialize_ledger(self.con)

    def tearDown(self):
        self.con.close()

    def test_reused_client_id_blocks_resubmission(self):
        record_order_intent(self.con, "bot-1", "BTCUSDT", "BUY", "15", "quote", 100)
        with self.assertRaises(LedgerConflict):
            record_order_intent(self.con, "bot-1", "BTCUSDT", "BUY", "15", "quote", 101)
        count = self.con.execute("SELECT COUNT(*) AS n FROM order_intents").fetchone()["n"]
        self.assertEqual(count, 1)

    def test_client_id_cannot_be_reused_for_different_intent(self):
        record_order_intent(self.con, "bot-1", "BTCUSDT", "BUY", "15", "quote", 100)
        with self.assertRaises(LedgerConflict):
            record_order_intent(self.con, "bot-1", "BTCUSDT", "SELL", "0.1", "base", 101)

    def test_unknown_and_terminal_order_transitions(self):
        record_order_intent(self.con, "bot-1", "BTCUSDT", "BUY", "15", "quote", 100)
        update_order_intent(self.con, "bot-1", "UNKNOWN", 101)
        with self.assertRaises(LedgerConflict):
            update_order_intent(self.con, "bot-1", "SUBMITTING", 102)
        update_order_intent(self.con, "bot-1", "FILLED", 103, exchange_order_id=55)
        with self.assertRaises(LedgerConflict):
            update_order_intent(self.con, "bot-1", "PARTIALLY_FILLED", 104)

    def test_fill_insert_is_idempotent(self):
        fill = {"id": 9, "orderId": 55, "price": "100", "qty": "0.2",
                "quoteQty": "20", "commission": "0.001",
                "commissionAsset": "BTC", "time": 1234}
        self.assertEqual(insert_exchange_fills(self.con, "BTCUSDT", "BUY", [fill]), 1)
        self.assertEqual(insert_exchange_fills(self.con, "BTCUSDT", "BUY", [fill]), 0)
        count = self.con.execute("SELECT COUNT(*) AS n FROM exchange_fills").fetchone()["n"]
        self.assertEqual(count, 1)

    def test_trade_id_cannot_be_reused_for_different_fill(self):
        fill = {"id": 9, "orderId": 55, "price": "100", "qty": "0.2",
                "quoteQty": "20", "commission": "0", "commissionAsset": "",
                "time": 1234}
        insert_exchange_fills(self.con, "BTCUSDT", "BUY", [fill])
        changed = dict(fill, qty="0.3", quoteQty="30")
        with self.assertRaises(LedgerConflict):
            insert_exchange_fills(self.con, "BTCUSDT", "BUY", [changed])

    def test_rejects_invalid_fill(self):
        fill = {"id": 9, "orderId": 55, "price": "0", "qty": "0.2",
                "quoteQty": "20", "commission": "0", "commissionAsset": "",
                "time": 1234}
        with self.assertRaises(ValueError):
            insert_exchange_fills(self.con, "BTCUSDT", "BUY", [fill])


if __name__ == "__main__":
    unittest.main()
