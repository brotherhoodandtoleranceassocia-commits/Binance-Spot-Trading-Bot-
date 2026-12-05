import unittest
from decimal import Decimal

from accounting import (
    AccountingError, calculate_buy_projection, calculate_sell_projection,
    calculate_sell_ledger_projection,
)


class AverageCostAccountingTests(unittest.TestCase):
    def test_buy_deducts_base_fee_without_double_charging_it(self):
        result = calculate_buy_projection(
            gross_base_qty="1", gross_quote_cost="100",
            base_fee_qty="0.01", non_base_fee_quote="0.5",
        )
        self.assertEqual(result["qty"], Decimal("0.99"))
        self.assertEqual(result["added_cost"], Decimal("100.5"))
        self.assertEqual(result["average_cost"], Decimal("100.5") / Decimal("0.99"))

    def test_buy_merges_existing_inventory_using_weighted_average_cost(self):
        result = calculate_buy_projection(
            gross_base_qty="2", gross_quote_cost="180",
            base_fee_qty="0", non_base_fee_quote="1",
            existing_qty="1", existing_avg_cost="100",
        )
        self.assertEqual(result["qty"], Decimal("3"))
        self.assertEqual(result["total_cost"], Decimal("281"))
        self.assertEqual(result["average_cost"], Decimal("281") / Decimal("3"))

    def test_sell_accounts_base_fee_at_inventory_cost(self):
        result = calculate_sell_projection(
            position_qty="1", average_cost="100",
            gross_base_sold="0.4", gross_quote_proceeds="48",
            base_fee_qty="0.01", non_base_fee_quote="0.2",
        )
        self.assertEqual(result["remaining_qty"], Decimal("0.59"))
        self.assertEqual(result["cost_removed"], Decimal("41"))
        self.assertEqual(result["net_proceeds"], Decimal("47.8"))
        self.assertEqual(result["realized_pnl"], Decimal("6.8"))

    def test_sell_ledger_fields_reconcile_to_average_cost_pnl(self):
        result = calculate_sell_ledger_projection(
            position_qty="1", average_cost="100",
            gross_base_sold="0.4", gross_quote_proceeds="48",
            base_fee_qty="0.01", non_base_fee_quote="0.2",
        )
        self.assertEqual(result["gross_realized_pnl"], Decimal("8"))
        self.assertEqual(result["commission_quote"], Decimal("1.2"))
        self.assertEqual(
            result["gross_realized_pnl"] - result["commission_quote"],
            result["realized_pnl"],
        )
        self.assertEqual(result["realized_pnl"], Decimal("6.8"))

    def test_sell_fees_cannot_exceed_gross_quote_proceeds(self):
        with self.assertRaises(AccountingError):
            calculate_sell_projection(
                position_qty="1", average_cost="10",
                gross_base_sold="0.1", gross_quote_proceeds="1",
                base_fee_qty="0", non_base_fee_quote="1.01",
            )

    def test_sell_ledger_projection_rejects_negative_fee_adjustment(self):
        with self.assertRaises(AccountingError):
            calculate_sell_ledger_projection(
                position_qty="1", average_cost="10",
                gross_base_sold="0.1", gross_quote_proceeds="1",
                base_fee_qty="0", non_base_fee_quote="2",
            )

    def test_partial_sell_preserves_average_cost(self):
        result = calculate_sell_projection(
            position_qty="1", average_cost="100",
            gross_base_sold="0.25", gross_quote_proceeds="30",
            base_fee_qty="0", non_base_fee_quote="0",
        )
        self.assertEqual(result["remaining_qty"], Decimal("0.75"))
        self.assertEqual(result["remaining_average_cost"], Decimal("100"))

    def test_sell_that_exceeds_inventory_fails_closed(self):
        with self.assertRaises(AccountingError):
            calculate_sell_projection(
                position_qty="0.5", average_cost="100",
                gross_base_sold="0.5", gross_quote_proceeds="60",
                base_fee_qty="0.001", non_base_fee_quote="0",
            )

    def test_unknown_fee_valuation_is_not_silently_invented(self):
        with self.assertRaises(AccountingError):
            calculate_buy_projection(
                gross_base_qty="1", gross_quote_cost="100",
                base_fee_qty="0", non_base_fee_quote="NaN",
            )

    def test_existing_inventory_requires_a_positive_cost_basis(self):
        with self.assertRaises(AccountingError):
            calculate_buy_projection(
                gross_base_qty="1", gross_quote_cost="100",
                base_fee_qty="0", non_base_fee_quote="0",
                existing_qty="0.5", existing_avg_cost="0",
            )

    def test_base_fee_cannot_consume_entire_buy(self):
        with self.assertRaises(AccountingError):
            calculate_buy_projection(
                gross_base_qty="1", gross_quote_cost="100",
                base_fee_qty="1", non_base_fee_quote="0",
            )


if __name__ == "__main__":
    unittest.main()
