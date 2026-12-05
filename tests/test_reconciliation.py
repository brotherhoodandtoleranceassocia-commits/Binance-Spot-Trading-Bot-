import unittest
from decimal import Decimal

from reconciliation import (
    ReconciliationError,
    aggregate_order_trades,
    compare_order_summary,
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


if __name__ == "__main__":
    unittest.main()
