"""Direct regression tests for exchange fill reconciliation and atomic booking.

All fixtures are local SQLite data. No Binance request or order is submitted.
"""
import sqlite3
import unittest
from decimal import Decimal

from booking import book_reconciled_order
from ledger import (
    initialize_ledger,
    insert_exchange_fills,
    record_order_intent,
    update_order_intent,
    list_unresolved_order_intents,
)
from reconciliation import (
    ReconciliationError,
    aggregate_order_trades,
    compare_order_summary,
    validate_paginated_order_trades,
    validate_recovered_order,
)


def buy_fill(trade_id=10, *, order_id=77, qty="1", quote="100",
             commission="0.001", commission_asset="BTC"):
    return {
        "id": trade_id, "orderId": order_id, "price": "100",
        "qty": qty, "quoteQty": quote, "commission": commission,
        "commissionAsset": commission_asset, "time": 1700000000000,
        "isBuyer": True,
    }


class FillReconciliationTests(unittest.TestCase):
    def test_aggregates_buy_fill_and_base_fee(self):
        result = aggregate_order_trades(
            [buy_fill()], 77, "BTC", "USDT"
        )
        self.assertEqual(result["base_bought"], Decimal("1"))
        self.assertEqual(result["quote_bought"], Decimal("100"))
        self.assertEqual(result["base_commission"], Decimal("0.001"))
        self.assertEqual(result["net_base_delta"], Decimal("0.999"))

    def test_duplicate_trade_ids_are_rejected(self):
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades([buy_fill(), buy_fill()], 77, "BTC", "USDT")

    def test_wrong_order_fill_is_rejected(self):
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades([buy_fill(order_id=78)], 77, "BTC", "USDT")

    def test_invalid_side_flag_is_rejected(self):
        row = buy_fill()
        row["isBuyer"] = "true"
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades([row], 77, "BTC", "USDT")

    def test_negative_commission_is_rejected(self):
        row = buy_fill(commission="-0.1")
        row["isBuyer"] = True
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades([row], 77, "BTC", "USDT")

    def test_order_summary_must_match_fill_totals(self):
        rows = [buy_fill()]
        rows[0]["isBuyer"] = True
        aggregate = aggregate_order_trades(rows, 77, "BTC", "USDT")
        good = {"orderId": 77, "status": "FILLED",
                "executedQty": "1", "cummulativeQuoteQty": "100"}
        self.assertTrue(compare_order_summary(good, aggregate)["matched"])
        bad = dict(good, executedQty="0.9")
        with self.assertRaises(ReconciliationError):
            compare_order_summary(bad, aggregate)

    def test_pagination_requires_exhaustion_and_exact_cursor(self):
        rows = [buy_fill()]
        rows[0]["isBuyer"] = True
        report = validate_paginated_order_trades(
            [{"trades": rows, "has_more": False, "next_from_id": None}],
            77, "BTC", "USDT", page_limit=2, expected_trade_count=1,
        )
        self.assertTrue(report["exhausted"])
        self.assertEqual(report["trade_count"], 1)

    def test_pagination_rejects_page_after_terminal_page(self):
        rows = [buy_fill()]
        rows[0]["isBuyer"] = True
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(
                [
                    {"trades": rows, "has_more": False, "next_from_id": None},
                    {"trades": rows, "has_more": False, "next_from_id": None},
                ],
                77, "BTC", "USDT", page_limit=2,
            )

    def test_recovered_order_must_match_durable_intent(self):
        intent = {"client_order_id": "bot-1", "symbol": "BTCUSDT", "side": "BUY"}
        order = {"clientOrderId": "bot-1", "symbol": "BTCUSDT", "side": "BUY",
                 "orderId": 77, "status": "FILLED",
                 "executedQty": "1", "cummulativeQuoteQty": "100"}
        result = validate_recovered_order(order, intent)
        self.assertTrue(result["requires_fill_reconciliation"])
        self.assertFalse(result["resolved"])
        with self.assertRaises(ReconciliationError):
            validate_recovered_order(dict(order, clientOrderId="other"), intent)

    def test_zero_fill_canceled_order_can_resolve_without_fill_history(self):
        intent = {"client_order_id": "bot-1", "symbol": "BTCUSDT", "side": "BUY"}
        order = {"clientOrderId": "bot-1", "symbol": "BTCUSDT", "side": "BUY",
                 "orderId": 77, "status": "CANCELED",
                 "executedQty": "0", "cummulativeQuoteQty": "0"}
        result = validate_recovered_order(order, intent)
        self.assertTrue(result["terminal_without_fills"])
        self.assertTrue(result["resolved"])


class AtomicBookingTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("""CREATE TABLE position (
            symbol TEXT PRIMARY KEY, qty TEXT NOT NULL, entry_price TEXT NOT NULL,
            opened_at INTEGER NOT NULL, entry_order_id TEXT)""")
        self.con.execute("""CREATE TABLE trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL,
            symbol TEXT NOT NULL, side TEXT NOT NULL, qty TEXT NOT NULL,
            price TEXT NOT NULL, realized_pnl TEXT NOT NULL, reason TEXT NOT NULL,
            order_id TEXT, commission_quote TEXT NOT NULL DEFAULT '0')""")
        initialize_ledger(self.con)
        record_order_intent(
            self.con, "client-77", "BTCUSDT", "BUY", "100", "quote", 1000
        )
        update_order_intent(
            self.con, "client-77", "FILLED", 1001, exchange_order_id="77"
        )
        fill = buy_fill()
        fill["isBuyer"] = True
        insert_exchange_fills(
            self.con, "BTCUSDT", "BUY", [fill], "client-77"
        )

    def tearDown(self):
        self.con.close()

    def book(self, **overrides):
        args = dict(
            con=self.con, client_order_id="client-77", symbol="BTCUSDT",
            order_id="77", side="BUY", expected_fill_ids=[10],
            expected_executed_qty="1", expected_quote_qty="100",
            base_asset="BTC", quote_asset="USDT", booked_at=1002,
            reason="test_fixture",
        )
        args.update(overrides)
        return book_reconciled_order(**args)

    def test_booking_updates_position_and_reconciles_intent(self):
        result = self.book()
        self.assertEqual(Decimal(result["qty"]), Decimal("0.999"))
        position = self.con.execute(
            "SELECT qty,entry_price FROM position WHERE symbol='BTCUSDT'"
        ).fetchone()
        self.assertEqual(Decimal(position["qty"]), Decimal("0.999"))
        self.assertEqual(
            Decimal(position["entry_price"]), Decimal("100") / Decimal("0.999")
        )
        unresolved = list_unresolved_order_intents(self.con)
        self.assertEqual(unresolved, [])

    def test_repeated_booking_is_idempotent(self):
        first = self.book()
        second = self.book()
        self.assertFalse(first["already_booked"])
        self.assertTrue(second["already_booked"])
        self.assertEqual(
            self.con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 1
        )

    def test_fill_id_mismatch_blocks_booking(self):
        from accounting import AccountingError
        with self.assertRaises(AccountingError):
            self.book(expected_fill_ids=[999])

    def test_fill_total_mismatch_blocks_booking(self):
        from accounting import AccountingError
        with self.assertRaises(AccountingError):
            self.book(expected_executed_qty="0.9")

    def test_third_asset_commission_blocks_booking(self):
        from accounting import AccountingError
        self.con.execute(
            "UPDATE exchange_fills SET commission_asset='BNB' WHERE trade_id='10'"
        )
        self.con.commit()
        with self.assertRaises(AccountingError):
            self.book()

    def test_booking_key_cannot_be_reused_for_another_order(self):
        from ledger import LedgerConflict
        self.book()
        self.con.execute("UPDATE accounting_bookings SET order_id='66' WHERE client_order_id='client-77'")
        self.con.commit()
        with self.assertRaises(LedgerConflict):
            self.book()


if __name__ == "__main__":
    unittest.main()
