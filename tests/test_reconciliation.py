import unittest
from reconciliation import reconcile_account

class FakeExchange:
    def load_markets(self):
        return {"BTC/USDT": {"base": "BTC", "quote": "USDT"}}
    def fetch_balance(self):
        return {"free": {"BTC": 0.1, "USDT": 500}, "used": {"BTC": 0.02, "USDT": 20}}
    def fetch_open_orders(self, symbol):
        self.symbol = symbol
        return [{"id": "abc", "side": "buy", "type": "limit", "status": "open",
                 "amount": 0.01, "filled": 0.002, "remaining": 0.008, "price": 60000}]

class ReconciliationTests(unittest.TestCase):
    def test_reads_balances_and_open_orders(self):
        exchange = FakeExchange()
        snapshot = reconcile_account(exchange, "BTC/USDT")
        self.assertEqual(snapshot.base_free, 0.1)
        self.assertEqual(snapshot.base_used, 0.02)
        self.assertEqual(snapshot.quote_free, 500)
        self.assertEqual(snapshot.open_orders[0]["remaining"], 0.008)
        self.assertEqual(exchange.symbol, "BTC/USDT")

    def test_rejects_unknown_market(self):
        with self.assertRaises(ValueError):
            reconcile_account(FakeExchange(), "NOPE/USDT")

if __name__ == "__main__":
    unittest.main()
