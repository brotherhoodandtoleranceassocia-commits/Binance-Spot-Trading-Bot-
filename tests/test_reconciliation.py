import unittest
from decimal import Decimal

from reconciliation import (
    ReconciliationError,
    aggregate_order_trades,
    compare_order_summary,
    validate_paginated_order_trades,
)


class OrderFillReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": 10, "orderId": 7, "qty": "0.4", "quoteQty": "40",
             "commission": "0.001", "commissionAsset": "BTC", "isBuyer": True},
            {"id": 11, "orderId": 7, "qty": "0.6", "quoteQty": "60",
             "commission": "0.1", "commissionAsset": "USDT", "isBuyer": True},
        ]

    def test_aggregates_unique_fills_and_asset_commissions(self):
        result = aggregate_order_trades(self.rows, 7, "BTC", "USDT")
        self.assertEqual(result["base_bought"], Decimal("1.0"))
        self.assertEqual(result["quote_bought"], Decimal("100"))
        self.assertEqual(result["base_commission"], Decimal("0.001"))
        self.assertEqual(result["quote_commission"], Decimal("0.1"))
        self.assertEqual(result["net_base_delta"], Decimal("0.999"))

    def test_rejects_duplicate_trade_ids(self):
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades(self.rows + [self.rows[0]], 7, "BTC", "USDT")

    def test_rejects_fill_for_another_order(self):
        wrong = [dict(self.rows[0], orderId=8)]
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades(wrong, 7, "BTC", "USDT")

    def test_rejects_missing_or_invalid_fill_fields(self):
        for patch in ({"qty": "0"}, {"quoteQty": "NaN"},
                      {"commission": "-1"}, {"isBuyer": None}):
            row = dict(self.rows[0], **patch)
            with self.subTest(patch=patch), self.assertRaises(ReconciliationError):
                aggregate_order_trades([row], 7, "BTC", "USDT")

    def test_rejects_empty_fill_history(self):
        with self.assertRaises(ReconciliationError):
            aggregate_order_trades([], 7, "BTC", "USDT")

    def test_order_summary_must_match_fill_totals(self):
        aggregate = aggregate_order_trades(self.rows, 7, "BTC", "USDT")
        result = compare_order_summary({
            "orderId": 7, "status": "FILLED",
            "executedQty": "1.0", "cummulativeQuoteQty": "100"
        }, aggregate)
        self.assertTrue(result["matched"])

    def test_order_summary_mismatch_is_blocked(self):
        aggregate = aggregate_order_trades(self.rows, 7, "BTC", "USDT")
        with self.assertRaises(ReconciliationError):
            compare_order_summary({
                "orderId": 7, "status": "FILLED",
                "executedQty": "0.9", "cummulativeQuoteQty": "100"
            }, aggregate)

    def test_partial_order_is_blocked(self):
        aggregate = aggregate_order_trades(self.rows, 7, "BTC", "USDT")
        with self.assertRaises(ReconciliationError):
            compare_order_summary({
                "orderId": 7, "status": "PARTIALLY_FILLED",
                "executedQty": "1.0", "cummulativeQuoteQty": "100"
            }, aggregate)

    def test_partial_order_can_be_compared_without_being_marked_complete(self):
        aggregate = aggregate_order_trades(self.rows, 7, "BTC", "USDT")
        result = compare_order_summary({
            "orderId": 7, "status": "PARTIALLY_FILLED",
            "executedQty": "1.0", "cummulativeQuoteQty": "100"
        }, aggregate, allow_partial=True)
        self.assertTrue(result["matched"])


if __name__ == "__main__":
    unittest.main()


class PaginatedTradeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": 10, "orderId": 7, "qty": "0.4", "quoteQty": "40",
             "commission": "0.001", "commissionAsset": "BTC", "isBuyer": True},
            {"id": 11, "orderId": 7, "qty": "0.6", "quoteQty": "60",
             "commission": "0.1", "commissionAsset": "USDT", "isBuyer": True},
        ]

    def test_accepts_exhausted_ordered_pages_and_aggregates(self):
        pages = [
            {"trades": [self.rows[0]], "has_more": True, "next_from_id": 11},
            {"trades": [self.rows[1]], "has_more": False, "next_from_id": None},
        ]
        result = validate_paginated_order_trades(
            pages, 7, "BTC", "USDT", page_limit=1, expected_trade_count=2
        )
        self.assertTrue(result["exhausted"])
        self.assertEqual(result["page_count"], 2)
        self.assertEqual(result["aggregate"]["net_base_delta"], Decimal("0.999"))

    def test_rejects_missing_final_page(self):
        pages = [{"trades": [self.rows[0]], "has_more": True, "next_from_id": 11}]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 1)

    def test_rejects_short_page_claiming_more(self):
        pages = [{"trades": [self.rows[0]], "has_more": True, "next_from_id": 11},
                 {"trades": [self.rows[1]], "has_more": False, "next_from_id": None}]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 2)

    def test_rejects_non_advancing_cursor(self):
        pages = [{"trades": [self.rows[0]], "has_more": True, "next_from_id": 10},
                 {"trades": [self.rows[1]], "has_more": False, "next_from_id": None}]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 1)

    def test_rejects_cursor_that_skips_trade_ids(self):
        pages = [
            {"trades": [self.rows[0]], "has_more": True, "next_from_id": 15},
            {"trades": [self.rows[1]], "has_more": False, "next_from_id": None},
        ]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 1)

    def test_rejects_page_before_requested_cursor(self):
        pages = [{"trades": [self.rows[0]], "has_more": True, "next_from_id": 11},
                 {"trades": [dict(self.rows[1], id=10)], "has_more": False,
                  "next_from_id": None}]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 1)

    def test_rejects_duplicate_ids_across_pages(self):
        pages = [{"trades": [self.rows[0]], "has_more": True, "next_from_id": 11},
                 {"trades": [self.rows[0]], "has_more": False, "next_from_id": None}]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 1)

    def test_rejects_trade_count_mismatch(self):
        pages = [{"trades": self.rows, "has_more": False, "next_from_id": None}]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(
                pages, 7, "BTC", "USDT", 2, expected_trade_count=3
            )

    def test_rejects_pages_after_exhaustion(self):
        pages = [
            {"trades": [self.rows[0]], "has_more": False, "next_from_id": None},
            {"trades": [self.rows[1]], "has_more": False, "next_from_id": None},
        ]
        with self.assertRaises(ReconciliationError):
            validate_paginated_order_trades(pages, 7, "BTC", "USDT", 1)


class RecoveredOrderValidationTests(unittest.TestCase):
    def setUp(self):
        from reconciliation import validate_recovered_order
        self.validate = validate_recovered_order
        self.intent = {
            "client_order_id": "bot-recovery-1",
            "symbol": "BTCUSDT",
            "side": "BUY",
        }
        self.order = {
            "clientOrderId": "bot-recovery-1",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "orderId": 501,
            "status": "FILLED",
            "executedQty": "0.01",
            "cummulativeQuoteQty": "500",
        }

    def test_matching_filled_order_requires_fill_reconciliation(self):
        result = self.validate(self.order, self.intent)
        self.assertTrue(result["requires_fill_reconciliation"])
        self.assertFalse(result["resolved"])
        self.assertEqual(result["order_id"], "501")

    def test_verified_terminal_zero_fill_can_be_resolved(self):
        order = dict(self.order, status="CANCELED", executedQty="0",
                     cummulativeQuoteQty="0")
        result = self.validate(order, self.intent)
        self.assertTrue(result["terminal_without_fills"])
        self.assertTrue(result["resolved"])

    def test_client_id_symbol_and_side_mismatches_fail_closed(self):
        for patch in ({"clientOrderId": "other"}, {"symbol": "ETHUSDT"},
                      {"side": "SELL"}):
            with self.subTest(patch=patch), self.assertRaises(ReconciliationError):
                self.validate(dict(self.order, **patch), self.intent)

    def test_unknown_or_inconsistent_order_state_fails_closed(self):
        for patch in ({"status": "PENDING_CANCEL"},
                      {"status": "FILLED", "executedQty": "0",
                       "cummulativeQuoteQty": "0"},
                      {"status": "NEW", "executedQty": "0.1",
                       "cummulativeQuoteQty": "10"},
                      {"executedQty": "-1"}):
            with self.subTest(patch=patch), self.assertRaises(ReconciliationError):
                self.validate(dict(self.order, **patch), self.intent)
