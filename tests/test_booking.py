import sqlite3
import unittest
from decimal import Decimal

from booking import book_reconciled_order
from ledger import (
    initialize_ledger, record_order_intent, update_order_intent,
    insert_exchange_fills, list_unresolved_order_intents,
)


class AtomicBookingTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("""CREATE TABLE position (
            symbol TEXT PRIMARY KEY, qty TEXT NOT NULL, entry_price TEXT NOT NULL,
            opened_at INTEGER NOT NULL, entry_order_id TEXT)""")
        self.con.execute("""CREATE TABLE trades (
            id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, symbol TEXT NOT NULL,
            side TEXT NOT NULL, qty TEXT NOT NULL, price TEXT NOT NULL,
            realized_pnl TEXT NOT NULL, reason TEXT NOT NULL, order_id TEXT,
            commission_quote TEXT NOT NULL DEFAULT '0')""")
        initialize_ledger(self.con)

    def tearDown(self):
        self.con.close()

    def add_intent_and_fills(self, side, client_id, order_id, fills):
        amount = sum((Decimal(str(f["qty"])) for f in fills), Decimal("0"))
        record_order_intent(
            self.con, client_id, "BTCUSDT", side, str(amount), "base", 10
        )
        update_order_intent(
            self.con, client_id, "FILLED", 11, exchange_order_id=order_id
        )
        insert_exchange_fills(
            self.con, "BTCUSDT", side, fills, client_id
        )

    def book(self, side, client_id, order_id, fills, reason="test"):
        return book_reconciled_order(
            self.con, client_order_id=client_id, symbol="BTCUSDT",
            order_id=order_id, side=side,
            expected_fill_ids=[f["id"] for f in fills],
            expected_executed_qty=sum((Decimal(str(f["qty"])) for f in fills), Decimal("0")),
            expected_quote_qty=sum((Decimal(str(f["quoteQty"])) for f in fills), Decimal("0")),
            base_asset="BTC", quote_asset="USDT", booked_at=12, reason=reason,
        )

    def test_buy_booking_is_weighted_atomic_and_replay_is_noop(self):
        self.con.execute(
            "INSERT INTO position VALUES(?,?,?,?,?)",
            ("BTCUSDT", "1", "80", 1, "prior-order"),
        )
        fills = [
            {"id": 11, "orderId": 501, "price": "100", "qty": "0.4",
             "quoteQty": "40", "commission": "0.004", "commissionAsset": "BTC", "time": 10},
            {"id": 12, "orderId": 501, "price": "100", "qty": "0.6",
             "quoteQty": "60", "commission": "0.2", "commissionAsset": "USDT", "time": 11},
        ]
        self.add_intent_and_fills("BUY", "buy-501", 501, fills)
        with self.con:
            result = self.book("BUY", "buy-501", 501, fills)
        self.assertEqual(Decimal(result["qty"]), Decimal("0.996"))
        expected_avg = Decimal("180.2") / Decimal("1.996")
        pos = self.con.execute("SELECT qty,entry_price FROM position WHERE symbol='BTCUSDT'").fetchone()
        self.assertEqual(Decimal(pos["qty"]), Decimal("1.996"))
        self.assertEqual(Decimal(pos["entry_price"]), expected_avg)
        replay = self.book("BUY", "buy-501", 501, fills)
        self.assertTrue(replay["already_booked"])
        with self.assertRaises(ValueError):
            book_reconciled_order(
                self.con, client_order_id="buy-501", symbol="BTCUSDT",
                order_id=501, side="BUY", expected_fill_ids=[11, 99],
                expected_executed_qty="1", expected_quote_qty="100",
                base_asset="BTC", quote_asset="USDT", booked_at=13,
            )
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM accounting_bookings").fetchone()[0], 1)
        self.assertEqual(list_unresolved_order_intents(self.con), [])

    def test_sell_booking_uses_average_cost_for_base_fee(self):
        self.con.execute(
            "INSERT INTO position VALUES(?,?,?,?,?)",
            ("BTCUSDT", "1", "100", 1, "buy-previous"),
        )
        fills = [
            {"id": 21, "orderId": 601, "price": "120", "qty": "0.3",
             "quoteQty": "36", "commission": "0.01", "commissionAsset": "BTC", "time": 10},
            {"id": 22, "orderId": 601, "price": "120", "qty": "0.1",
             "quoteQty": "12", "commission": "0.2", "commissionAsset": "USDT", "time": 11},
        ]
        self.add_intent_and_fills("SELL", "sell-601", 601, fills)
        with self.con:
            result = self.book("SELL", "sell-601", 601, fills)
        self.assertEqual(Decimal(result["realized_pnl"]), Decimal("6.8"))
        pos = self.con.execute("SELECT qty FROM position WHERE symbol='BTCUSDT'").fetchone()
        self.assertEqual(Decimal(pos["qty"]), Decimal("0.59"))
        trade = self.con.execute("SELECT realized_pnl,commission_quote FROM trades").fetchone()
        self.assertEqual(Decimal(trade["realized_pnl"]) - Decimal(trade["commission_quote"]), Decimal("6.8"))

    def test_booking_rolls_back_position_trade_marker_and_intent_together(self):
        fills = [{
            "id": 31, "orderId": 701, "price": "100", "qty": "1",
            "quoteQty": "100", "commission": "0", "commissionAsset": "", "time": 10,
        }]
        self.add_intent_and_fills("BUY", "buy-701", 701, fills)
        with self.assertRaises(RuntimeError):
            with self.con:
                self.book("BUY", "buy-701", 701, fills)
                raise RuntimeError("simulated process failure before commit")
        self.assertIsNone(self.con.execute("SELECT * FROM position").fetchone())
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM accounting_bookings").fetchone()[0], 0)
        self.assertEqual(list_unresolved_order_intents(self.con)[0]["accounting_status"], "PENDING")

    def test_incomplete_durable_fill_set_is_rejected(self):
        fills = [{
            "id": 41, "orderId": 801, "price": "100", "qty": "1",
            "quoteQty": "100", "commission": "0", "commissionAsset": "", "time": 10,
        }]
        self.add_intent_and_fills("BUY", "buy-801", 801, fills)
        with self.assertRaises(ValueError):
            book_reconciled_order(
                self.con, client_order_id="buy-801", symbol="BTCUSDT",
                order_id=801, side="BUY", expected_fill_ids=[41, 42],
                expected_executed_qty="1", expected_quote_qty="100",
                base_asset="BTC", quote_asset="USDT", booked_at=12,
            )
        self.assertIsNone(self.con.execute("SELECT * FROM position").fetchone())

    def test_legacy_buy_already_reflected_in_position_is_not_replayed(self):
        fills = [{
            "id": 61, "orderId": 1001, "price": "100", "qty": "1",
            "quoteQty": "100", "commission": "0", "commissionAsset": "", "time": 10,
        }]
        self.add_intent_and_fills("BUY", "legacy-buy-1001", 1001, fills)
        self.con.execute(
            "INSERT INTO position VALUES(?,?,?,?,?)",
            ("BTCUSDT", "1", "100", 10, "1001"),
        )
        with self.assertRaises(ValueError):
            self.book("BUY", "legacy-buy-1001", 1001, fills)
        pos = self.con.execute("SELECT qty FROM position WHERE symbol='BTCUSDT'").fetchone()
        self.assertEqual(pos["qty"], "1")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 0)

    def test_legacy_sell_trade_is_not_replayed(self):
        fills = [{
            "id": 71, "orderId": 1101, "price": "120", "qty": "0.4",
            "quoteQty": "48", "commission": "0", "commissionAsset": "", "time": 10,
        }]
        self.add_intent_and_fills("SELL", "legacy-sell-1101", 1101, fills)
        self.con.execute(
            "INSERT INTO position VALUES(?,?,?,?,?)",
            ("BTCUSDT", "0.6", "100", 1, "prior-buy"),
        )
        self.con.execute(
            "INSERT INTO trades(ts,symbol,side,qty,price,realized_pnl,reason,order_id,commission_quote) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (11, "BTCUSDT", "SELL", "0.4", "120", "8", "legacy", "1101", "0"),
        )
        with self.assertRaises(ValueError):
            self.book("SELL", "legacy-sell-1101", 1101, fills)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 1)
        self.assertEqual(
            self.con.execute("SELECT qty FROM position WHERE symbol='BTCUSDT'").fetchone()["qty"],
            "0.6",
        )

    def test_unvalued_third_asset_fee_fails_closed(self):
        fills = [{
            "id": 51, "orderId": 901, "price": "100", "qty": "1",
            "quoteQty": "100", "commission": "0.01", "commissionAsset": "BNB", "time": 10,
        }]
        self.add_intent_and_fills("BUY", "buy-901", 901, fills)
        with self.assertRaises(ValueError):
            self.book("BUY", "buy-901", 901, fills)
        self.assertIsNone(self.con.execute("SELECT * FROM position").fetchone())


if __name__ == "__main__":
    unittest.main()
