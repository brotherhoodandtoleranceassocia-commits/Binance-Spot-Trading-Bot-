import unittest
from decimal import Decimal
from order_preflight import validate_spot_order


class OrderPreflightTests(unittest.TestCase):
    def test_valid_buy_includes_fee_buffer(self):
        result = validate_spot_order(side='buy', amount='0.001', price='50000',
                                     available_balance='51', min_amount='0.0001',
                                     amount_step='0.0001', min_notional='10')
        self.assertTrue(result.accepted)
        self.assertEqual(result.notional, Decimal('50.000'))
        self.assertIn('no order was submitted', result.reason)

    def test_buy_rejects_insufficient_quote_balance_with_fee_buffer(self):
        result = validate_spot_order(side='buy', amount='0.001', price='50000',
                                     available_balance='50.20', quote_fee_buffer='0.01')
        self.assertFalse(result.accepted)
        self.assertIn('insufficient', result.reason)

    def test_sell_checks_base_asset_balance(self):
        result = validate_spot_order(side='sell', amount='0.01', price='50000',
                                     available_balance='0.009')
        self.assertFalse(result.accepted)

    def test_rejects_quantity_step_mismatch(self):
        result = validate_spot_order(side='buy', amount='0.0015', price='50000',
                                     available_balance='100', amount_step='0.001')
        self.assertFalse(result.accepted)
        self.assertIn('step size', result.reason)

    def test_rejects_below_minimum_notional(self):
        result = validate_spot_order(side='buy', amount='0.0001', price='1000',
                                     available_balance='10', min_notional='5')
        self.assertFalse(result.accepted)

    def test_rejects_non_finite_values(self):
        with self.assertRaises(ValueError):
            validate_spot_order(side='buy', amount='NaN', price='100', available_balance='100')


if __name__ == '__main__':
    unittest.main()
