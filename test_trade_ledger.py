import os
import tempfile
import unittest

from trade_ledger import LedgerError, connect, record_fill, realized_pnl_utc_day


class TradeLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        self.con = connect(self.tmp.name)

    def tearDown(self):
        self.con.close()
        os.unlink(self.tmp.name)

    def fill(self, trade_id, side, qty, quote, fee=0, fee_asset="USDT", ts=1000):
        return record_fill(self.con, symbol="BTCUSDT", trade_id=trade_id,
            order_id="o-" + trade_id, side=side, qty=qty, quote_qty=quote,
            commission=fee, commission_asset=fee_asset, quote_asset="USDT",
            fill_time_ms=ts)

    def test_fifo_profit_and_quote_fees(self):
        self.fill("1", "BUY", 1, 100, 1)
        result = self.fill("2", "SELL", 1, 120, 1, ts=2000)
        self.assertAlmostEqual(result["realized_pnl"], 18.0)
        self.assertAlmostEqual(realized_pnl_utc_day(
            self.con, symbol="BTCUSDT", quote_asset="USDT",
            day_start_ms=0, day_end_ms=3000), 18.0)

    def test_fifo_consumes_oldest_lot_first(self):
        self.fill("1", "BUY", 1, 100)
        self.fill("2", "BUY", 1, 150)
        result = self.fill("3", "SELL", 1, 130)
        self.assertAlmostEqual(result["realized_pnl"], 30.0)

    def test_duplicate_trade_is_idempotent(self):
        self.fill("1", "BUY", 1, 100)
        self.assertFalse(self.fill("1", "BUY", 1, 100)["inserted"])
        count = self.con.execute("SELECT COUNT(*) FROM trade_fills").fetchone()[0]
        self.assertEqual(count, 1)

    def test_unsupported_fee_asset_fails_closed(self):
        with self.assertRaises(LedgerError):
            self.fill("1", "BUY", 1, 100, 0.001, "BNB")
        count = self.con.execute("SELECT COUNT(*) FROM trade_fills").fetchone()[0]
        self.assertEqual(count, 0)

    def test_sell_without_inventory_rolls_back(self):
        with self.assertRaises(LedgerError):
            self.fill("1", "SELL", 1, 100)
        count = self.con.execute("SELECT COUNT(*) FROM trade_fills").fetchone()[0]
        self.assertEqual(count, 0)

    def test_non_finite_values_rejected(self):
        with self.assertRaises(LedgerError):
            self.fill("1", "BUY", float("nan"), 100)


if __name__ == "__main__":
    unittest.main()
