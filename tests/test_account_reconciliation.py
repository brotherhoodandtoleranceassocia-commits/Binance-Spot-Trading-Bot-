import unittest
from account_reconciliation import (
    AccountReconciliationError, build_account_snapshot_report,
)


class AccountSnapshotReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.market_assets = {
            "BTCUSDT": {"baseAsset": "BTC", "quoteAsset": "USDT"}
        }

    def report(self, **overrides):
        args = {
            "balances": [
                {"asset": "BTC", "free": "0.4", "locked": "0"},
                {"asset": "USDT", "free": "100", "locked": "0"},
            ],
            "open_orders": [],
            "local_positions": [
                {"symbol": "BTCUSDT", "qty": "0.4"}
            ],
            "market_assets": self.market_assets,
            "unresolved_intents": [],
        }
        args.update(overrides)
        return build_account_snapshot_report(**args)

    def test_matching_snapshot_still_never_claims_full_reconciliation(self):
        result = self.report()
        self.assertTrue(result["snapshot_only"])
        self.assertFalse(result["complete"])
        self.assertFalse(result["order_execution_ready"])
        self.assertEqual(result["balance_discrepancies"], [])
        self.assertEqual(result["unclassified_assets"], [])

    def test_balance_mismatch_is_reported(self):
        result = self.report(balances=[
            {"asset": "BTC", "free": "0.3", "locked": "0"},
            {"asset": "USDT", "free": "100", "locked": "0"},
        ])
        self.assertEqual(result["balance_discrepancies"][0]["difference"], "-0.1")
        self.assertTrue(any("balances differ" in item for item in result["blockers"]))

    def test_locked_balance_is_included_in_total(self):
        result = self.report(balances=[
            {"asset": "BTC", "free": "0.1", "locked": "0.3"},
            {"asset": "USDT", "free": "100", "locked": "0"},
        ])
        self.assertEqual(result["balance_discrepancies"], [])

    def test_open_orders_and_unresolved_intents_are_blockers(self):
        result = self.report(
            open_orders=[{"symbol": "BTCUSDT", "orderId": 1}],
            unresolved_intents=[{"client_order_id": "pending"}],
        )
        self.assertEqual(result["open_order_count"], 1)
        self.assertEqual(result["unresolved_intent_count"], 1)
        self.assertEqual(len(result["blockers"]), 3)

    def test_unclassified_nonzero_asset_is_reported(self):
        result = self.report(balances=[
            {"asset": "BTC", "free": "0.4", "locked": "0"},
            {"asset": "USDT", "free": "100", "locked": "0"},
            {"asset": "BNB", "free": "0.2", "locked": "0"},
        ])
        self.assertEqual(result["unclassified_assets"][0]["asset"], "BNB")

    def test_malformed_negative_or_duplicate_balances_fail_closed(self):
        for balances in (
            [{"asset": "BTC", "free": "-1", "locked": "0"}],
            [{"asset": "BTC", "free": "NaN", "locked": "0"}],
            [{"asset": "BTC", "free": "1", "locked": "0"},
             {"asset": "BTC", "free": "1", "locked": "0"}],
        ):
            with self.subTest(balances=balances):
                with self.assertRaises(AccountReconciliationError):
                    self.report(balances=balances)

    def test_missing_market_mapping_fails_closed(self):
        with self.assertRaises(AccountReconciliationError):
            self.report(market_assets={})


if __name__ == "__main__":
    unittest.main()
