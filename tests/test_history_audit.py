import unittest

from history_audit import (
    HistoryAuditError, audit_symbol_trade_pages, fetch_symbol_trade_history,
)


def trade(trade_id, symbol="BTCUSDT"):
    return {"id": trade_id, "symbol": symbol, "orderId": 77}


class SymbolHistoryAuditTests(unittest.TestCase):
    def test_accepts_full_page_then_terminal_empty_page_and_reports_unknown_start(self):
        result = audit_symbol_trade_pages(
            [
                {"from_id": 10, "trades": [trade(10), trade(13)]},
                {"from_id": 14, "trades": []},
            ],
            symbol="BTCUSDT", requested_from_id=10, page_limit=2,
        )
        self.assertTrue(result["pagination_exhausted"])
        self.assertFalse(result["start_coverage_verified"])
        self.assertFalse(result["symbol_history_complete"])
        self.assertFalse(result["account_history_complete"])
        self.assertFalse(result["order_execution_ready"])
        self.assertFalse(result["writes_performed"])

    def test_accepts_gaps_in_trade_ids_and_validates_next_inclusive_cursor(self):
        result = audit_symbol_trade_pages(
            [
                {"from_id": 1, "trades": [trade(10), trade(13)]},
                {"from_id": 14, "trades": [trade(20)]},
            ],
            symbol="BTCUSDT", requested_from_id=1, page_limit=2,
            known_oldest_trade_id=8,
        )
        self.assertEqual(result["trade_count"], 3)
        self.assertTrue(result["start_coverage_verified"])
        self.assertTrue(result["symbol_history_complete"])

    def test_rejects_wrong_next_cursor(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [
                    {"from_id": 10, "trades": [trade(10), trade(13)]},
                    {"from_id": 13, "trades": [trade(20)]},
                ],
                symbol="BTCUSDT", requested_from_id=10, page_limit=2,
            )

    def test_rejects_duplicate_and_non_increasing_ids(self):
        cases = [
            [{"from_id": 1, "trades": [trade(1), trade(1)]}],
            [{"from_id": 1, "trades": [trade(2), trade(1)]}],
            [
                {"from_id": 1, "trades": [trade(1), trade(2)]},
                {"from_id": 3, "trades": [trade(2)]},
            ],
        ]
        for pages in cases:
            with self.subTest(pages=pages), self.assertRaises(HistoryAuditError):
                audit_symbol_trade_pages(
                    pages, symbol="BTCUSDT", requested_from_id=1, page_limit=2,
                )

    def test_rejects_wrong_symbol_and_cursor_before_requested(self):
        for rows in ([trade(1, "ETHUSDT")], [trade(9)]):
            with self.subTest(rows=rows), self.assertRaises(HistoryAuditError):
                audit_symbol_trade_pages(
                    [{"from_id": 10, "trades": rows}],
                    symbol="BTCUSDT", requested_from_id=10, page_limit=10,
                )

    def test_requires_a_terminal_page_after_a_full_page(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [{"from_id": 1, "trades": [trade(1), trade(2)]}],
                symbol="BTCUSDT", requested_from_id=1, page_limit=2,
            )

    def test_empty_first_page_is_not_evidence_of_full_history(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [{"from_id": 1, "trades": []}],
                symbol="BTCUSDT", requested_from_id=1, page_limit=2,
            )

    def test_rejects_page_limit_and_start_after_known_oldest(self):
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [{"from_id": 10, "trades": [trade(10)]}],
                symbol="BTCUSDT", requested_from_id=10, page_limit=1001,
            )
        with self.assertRaises(HistoryAuditError):
            audit_symbol_trade_pages(
                [{"from_id": 10, "trades": [trade(10)]}],
                symbol="BTCUSDT", requested_from_id=10,
                known_oldest_trade_id=5,
            )


if __name__ == "__main__":
    unittest.main()


class ReadOnlyHistoryFetcherTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetches_multiple_pages_using_inclusive_next_cursor(self):
        calls = []
        async def fetch(symbol, from_id, limit):
            calls.append((symbol, from_id, limit))
            if from_id == 0:
                return [trade(10), trade(13)]
            return [trade(20)]

        result = await fetch_symbol_trade_history(
            fetch, symbol="btcusdt", from_id=0, page_limit=2,
        )
        self.assertEqual(calls, [("BTCUSDT", 0, 2), ("BTCUSDT", 14, 2)])
        self.assertTrue(result["pagination_exhausted"])
        self.assertFalse(result["lifetime_coverage_proven"])
        self.assertFalse(result["account_history_complete"])
        self.assertFalse(result["writes_performed"])

    async def test_exact_full_page_fetches_terminal_empty_page(self):
        calls = []
        async def fetch(symbol, from_id, limit):
            calls.append(from_id)
            return [trade(4), trade(9)] if from_id == 0 else []

        result = await fetch_symbol_trade_history(
            fetch, symbol="BTCUSDT", page_limit=2,
        )
        self.assertEqual(calls, [0, 10])
        self.assertTrue(result["pagination_exhausted"])

    async def test_stops_on_short_page(self):
        calls = []
        async def fetch(symbol, from_id, limit):
            calls.append(from_id)
            return [trade(2)]

        result = await fetch_symbol_trade_history(fetch, symbol="BTCUSDT")
        self.assertEqual(calls, [0])
        self.assertEqual(result["trade_count"], 1)

    async def test_rejects_bad_response_and_page_limit_exhaustion(self):
        async def malformed(symbol, from_id, limit):
            return {"error": "bad"}
        with self.assertRaises(HistoryAuditError):
            await fetch_symbol_trade_history(malformed, symbol="BTCUSDT")

        async def always_full(symbol, from_id, limit):
            return [trade(from_id), trade(from_id + 1)]
        with self.assertRaises(HistoryAuditError):
            await fetch_symbol_trade_history(
                always_full, symbol="BTCUSDT", page_limit=2, max_pages=1,
            )

    async def test_never_accepts_wrong_symbol(self):
        async def wrong_symbol(symbol, from_id, limit):
            return [trade(1, "ETHUSDT")]
        with self.assertRaises(HistoryAuditError):
            await fetch_symbol_trade_history(wrong_symbol, symbol="BTCUSDT")
