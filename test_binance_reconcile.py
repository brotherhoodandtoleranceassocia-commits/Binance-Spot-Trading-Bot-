import os
import tempfile
import unittest

from binance_reconcile import ingest_my_trades
from trade_ledger import LedgerError, connect, realized_pnl_utc_day


class BinanceReconcileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        self.con = connect(self.tmp.name)

    def tearDown(self):
        self.con.close()
        os.unlink(self.tmp.name)

    def test_ingests_buy_and_sell_with_cursor(self):
        rows = [
            {"id": 10, "orderId": 100, "isBuyer": True, "qty": "1",
             "quoteQty": "100", "commission": "1", "commissionAsset": "USDT", "time": 1000},
            {"id": 11, "orderId": 101, "isBuyer": False, "qty": "1",
             "quoteQty": "120", "commission": "1", "commissionAsset": "USDT", "time": 2000},
        ]
        result = ingest_my_trades(self.con, symbol="BTCUSDT", base_asset="BTC",
                                  quote_asset="USDT", trades=rows)
        self.assertEqual(result["inserted"], 2)
        self.assertEqual(result["next_from_id"], 12)
        self.assertFalse(result["page_may_be_incomplete"])
        self.assertAlmostEqual(realized_pnl_utc_day(
            self.con, symbol="BTCUSDT", quote_asset="USDT",
            day_start_ms=0, day_end_ms=3000), 18.0)

    def test_replay_is_idempotent(self):
        row = {"id": 10, "orderId": 100, "isBuyer": True, "qty": "1",
               "quoteQty": "100", "commission": "1", "commissionAsset": "USDT", "time": 1000}
        first = ingest_my_trades(self.con, symbol="BTCUSDT", base_asset="BTC",
                                 quote_asset="USDT", trades=[row])
        second = ingest_my_trades(self.con, symbol="BTCUSDT", base_asset="BTC",
                                  quote_asset="USDT", trades=[row])
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(second["duplicates"], 1)
        self.assertEqual(second["inserted"], 0)

    def test_non_quote_fee_blocks_reconciliation(self):
        row = {"id": 10, "orderId": 100, "isBuyer": True, "qty": "1",
               "quoteQty": "100", "commission": "0.001", "commissionAsset": "BNB", "time": 1000}
        with self.assertRaises(LedgerError):
            ingest_my_trades(self.con, symbol="BTCUSDT", base_asset="BTC",
                             quote_asset="USDT", trades=[row])

    def test_malformed_rows_rejected(self):
        with self.assertRaises(LedgerError):
            ingest_my_trades(self.con, symbol="BTCUSDT", base_asset="BTC",
                             quote_asset="USDT", trades=[{"id": "bad"}])


if __name__ == "__main__":
    unittest.main()
