import sqlite3
import unittest

from ledger import (
    LedgerConflict, initialize_ledger, insert_exchange_fills,
    record_order_intent, update_order_intent,
    mark_interrupted_submissions_unknown, list_unresolved_order_intents,
    mark_order_accounting_reconciled,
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

    def test_transaction_safe_ledger_writes_roll_back_together(self):
        with self.assertRaises(RuntimeError):
            with self.con:
                record_order_intent(
                    self.con, "tx-order", "BTCUSDT", "BUY", "15", "quote",
                    100, commit=False,
                )
                update_order_intent(
                    self.con, "tx-order", "FILLED", 101,
                    exchange_order_id=99, commit=False,
                )
                raise RuntimeError("simulate crash before transaction commit")
        row = self.con.execute(
            "SELECT client_order_id FROM order_intents WHERE client_order_id=?",
            ("tx-order",),
        ).fetchone()
        self.assertIsNone(row)

    def test_ledger_helpers_keep_default_commit_behavior(self):
        record_order_intent(
            self.con, "committed-order", "BTCUSDT", "BUY", "15", "quote", 100
        )
        row = self.con.execute(
            "SELECT client_order_id FROM order_intents WHERE client_order_id=?",
            ("committed-order",),
        ).fetchone()
        self.assertIsNotNone(row)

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

    def test_restart_marks_inflight_submission_unknown_and_never_resubmits(self):
        record_order_intent(self.con, "bot-crash", "BTCUSDT", "BUY", "15", "quote", 100)
        changed = mark_interrupted_submissions_unknown(self.con, 200)
        self.assertEqual(changed, 1)
        rows = list_unresolved_order_intents(self.con, "BTCUSDT")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "UNKNOWN")
        with self.assertRaises(LedgerConflict):
            record_order_intent(self.con, "bot-crash", "BTCUSDT", "BUY", "15", "quote", 201)

    def test_restart_keeps_partial_fill_unresolved(self):
        record_order_intent(self.con, "bot-partial", "BTCUSDT", "BUY", "15", "quote", 100)
        update_order_intent(self.con, "bot-partial", "PARTIALLY_FILLED", 110, exchange_order_id=44)
        self.assertEqual(mark_interrupted_submissions_unknown(self.con, 200), 0)
        rows = list_unresolved_order_intents(self.con)
        self.assertEqual(rows[0]["status"], "PARTIALLY_FILLED")

    def test_filled_exchange_order_remains_unresolved_until_accounting_complete(self):
        record_order_intent(self.con, "bot-filled-crash", "BTCUSDT", "BUY", "15", "quote", 100)
        update_order_intent(self.con, "bot-filled-crash", "FILLED", 110, exchange_order_id=99)
        pending = list_unresolved_order_intents(self.con, "BTCUSDT")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["status"], "FILLED")
        self.assertEqual(pending[0]["accounting_status"], "PENDING")
        mark_order_accounting_reconciled(self.con, "bot-filled-crash", 120)
        self.assertEqual(list_unresolved_order_intents(self.con, "BTCUSDT"), [])

    def test_rejects_invalid_fill(self):
        fill = {"id": 9, "orderId": 55, "price": "0", "qty": "0.2",
                "quoteQty": "20", "commission": "0", "commissionAsset": "",
                "time": 1234}
        with self.assertRaises(ValueError):
            insert_exchange_fills(self.con, "BTCUSDT", "BUY", [fill])


if __name__ == "__main__":
    unittest.main()
