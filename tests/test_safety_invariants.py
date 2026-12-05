"""Regression tests for fail-closed accounting and recovery invariants.

Run with: python -m unittest discover -s tests -v
These tests use only local fixtures; they never connect to Binance or place orders.
"""
import unittest
from decimal import Decimal

from accounting import (
    AccountingError,
    calculate_buy_projection,
    calculate_sell_projection,
    calculate_sell_ledger_projection,
)
from account_reconciliation import (
    AccountReconciliationError,
    build_account_snapshot_report,
)
from history_audit import (
    HistoryAuditError,
    audit_symbol_trade_pages,
    fetch_symbol_trade_history,
)


class AccountingInvariantTests(unittest.TestCase):
    def test_buy_base_fee_reduces_inventory_without_double_charging_cost(self):
        result = calculate_buy_projection("1", "100", "0.01", "2")
        self.assertEqual(result["net_received_qty"], Decimal("0.99"))
        self.assertEqual(result["added_cost"], Decimal("102"))
        self.assertEqual(result["qty"], Decimal("0.99"))
        self.assertEqual(result["average_cost"], Decimal("102") / Decimal("0.99"))

    def test_buy_combines_existing_inventory_at_weighted_average(self):
        result = calculate_buy_projection(
            "1", "100", "0", "0", existing_qty="1", existing_avg_cost="80"
        )
        self.assertEqual(result["qty"], Decimal("2"))
        self.assertEqual(result["total_cost"], Decimal("180"))
        self.assertEqual(result["average_cost"], Decimal("90"))

    def test_buy_rejects_base_fee_that_consumes_fill(self):
        with self.assertRaises(AccountingError):
            calculate_buy_projection("1", "100", "1", "0")

    def test_buy_rejects_non_finite_values(self):
        for value in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value), self.assertRaises(AccountingError):
                calculate_buy_projection(value, "100", "0", "0")

    def test_sell_accounts_for_base_fee_as_inventory_consumption(self):
        result = calculate_sell_projection("2", "10", "1", "15", "0.1", "0.5")
        self.assertEqual(result["remaining_qty"], Decimal("0.9"))
        self.assertEqual(result["cost_removed"], Decimal("11"))
        self.assertEqual(result["net_proceeds"], Decimal("14.5"))
        self.assertEqual(result["realized_pnl"], Decimal("3.5"))

    def test_sell_rejects_overselling_including_base_fee(self):
        with self.assertRaises(AccountingError):
            calculate_sell_projection("1", "10", "1", "15", "0.001", "0")

    def test_sell_rejects_fees_above_proceeds(self):
        with self.assertRaises(AccountingError):
            calculate_sell_projection("1", "10", "0.5", "5", "0", "5.01")

    def test_legacy_ledger_fee_adjustment_matches_true_realized_pnl(self):
        result = calculate_sell_ledger_projection("2", "10", "1", "15", "0.1", "0.5")
        self.assertEqual(
            result["gross_realized_pnl"] - result["commission_quote"],
            result["realized_pnl"],
        )


class AccountSnapshotInvariantTests(unittest.TestCase):
    def build_report(self, **overrides):
        args = dict(
            balances=[{"asset": "BTC", "free": "1", "locked": "0"},
                      {"asset": "USDT", "free": "100", "locked": "0"}],
            open_orders=[],
            local_positions=[{"symbol": "BTCUSDT", "qty": "1"}],
            market_assets={"BTCUSDT": {"baseAsset": "BTC", "quoteAsset": "USDT"}},
            unresolved_intents=[],
        )
        args.update(overrides)
        return build_account_snapshot_report(**args)

    def test_snapshot_never_authorizes_execution_even_when_balances_match(self):
        report = self.build_report()
        self.assertTrue(report["snapshot_only"])
        self.assertFalse(report["complete"])
        self.assertFalse(report["order_execution_ready"])

    def test_open_orders_and_unresolved_intents_are_blockers(self):
        report = self.build_report(
            open_orders=[{"symbol": "BTCUSDT", "orderId": 7}],
            unresolved_intents=[{"client_order_id": "local-7"}],
        )
        self.assertEqual(report["open_order_count"], 1)
        self.assertEqual(report["unresolved_intent_count"], 1)
        self.assertGreaterEqual(len(report["blockers"]), 3)

    def test_balance_mismatch_is_reported(self):
        report = self.build_report(
            balances=[{"asset": "BTC", "free": "0.9", "locked": "0"},
                      {"asset": "USDT", "free": "100", "locked": "0"}]
        )
        self.assertEqual(report["balance_discrepancies"][0]["asset"], "BTC")

    def test_unknown_nonzero_asset_is_unclassified(self):
        report = self.build_report(
            balances=[{"asset": "BTC", "free": "1", "locked": "0"},
                      {"asset": "USDT", "free": "100", "locked": "0"},
                      {"asset": "XYZ", "free": "2", "locked": "0"}]
        )
        self.assertEqual(report["unclassified_assets"][0]["asset"], "XYZ")

    def test_duplicate_balance_rows_fail_closed(self):
        with self.assertRaises(AccountReconciliationError):
            self.build_report(
                balances=[{"asset": "BTC", "free": "1", "locked": "0"},
                          {"asset": "BTC", "free": "1", "locked": "0"}]
            )


class HistoryAuditInvariantTests(unittest.TestCase):
    def trade(self, trade_id, symbol="BTCUSDT"):
        return {"id": trade_id, "symbol": symbol}

    def test_valid_pages_require_terminal_short_page(self):
        report = audit_symbol_trade_pages(
            [
                {"from_id": 0, "trades": [self.trade(0), self.trade(2)]},
                {"from_id": 3, "trades": [self.trade(5)]},
            ],
            symbol="BTCUSDT",
            requested_from_id=0,
            page_limit=2,
        )
        self.assertTrue(report["pagination_exhausted"])
        self.assertEqual(report["trade_count"], 3)
        self.assertFalse(report["account_history_complete"])
        self.assertFalse(report["order_execution_ready"])

    def test_duplicate_trade_ids_are_rejected(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [
                    {"from_id": 0, "trades": [self.trade(1), self.trade(2)]},
                    {"from_id": 3, "trades": [self.trade(2)]},
                ],
                symbol="BTCUSDT", requested_from_id=0, page_limit=2,
            )

    def test_cursor_mismatch_is_rejected(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [
                    {"from_id": 0, "trades": [self.trade(1), self.trade(2)]},
                    {"from_id": 2, "trades": [self.trade(3)]},
                ],
                symbol="BTCUSDT", requested_from_id=0, page_limit=2,
            )

    def test_wrong_symbol_is_rejected(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [{"from_id": 0, "trades": [self.trade(1, "ETHUSDT")]}],
                symbol="BTCUSDT", requested_from_id=0, page_limit=2,
            )

    def test_full_page_without_followup_is_rejected(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [{"from_id": 0, "trades": [self.trade(1), self.trade(2)]}],
                symbol="BTCUSDT", requested_from_id=0, page_limit=2,
            )


class HistoryFetcherTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetcher_advances_cursor_and_stops_on_short_page(self):
        calls = []

        async def fetch_page(symbol, from_id, limit):
            calls.append((symbol, from_id, limit))
            if len(calls) == 1:
                return [{"id": 10, "symbol": symbol}, {"id": 12, "symbol": symbol}]
            return [{"id": 15, "symbol": symbol}]

        report = await fetch_symbol_trade_history(
            fetch_page, symbol="btcusdt", from_id=10, page_limit=2
        )
        self.assertEqual(calls, [("BTCUSDT", 10, 2), ("BTCUSDT", 13, 2)])
        self.assertEqual(report["trade_count"], 3)
        self.assertFalse(report["lifetime_coverage_proven"])
        self.assertFalse(report["writes_performed"])

    async def test_page_safety_limit_fails_closed(self):
        async def endless_full_page(symbol, from_id, limit):
            return [{"id": from_id, "symbol": symbol},
                    {"id": from_id + 1, "symbol": symbol}]

        with self.assertRaises(HistoryAuditError):
            await fetch_symbol_trade_history(
                endless_full_page, symbol="BTCUSDT", page_limit=2, max_pages=1
            )


if __name__ == "__main__":
    unittest.main()
