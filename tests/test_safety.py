import os
import asyncio
import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, patch

os.environ.setdefault("TRADING_KILL_SWITCH", "true")
os.environ.setdefault("AUTO_TRADE", "false")

import app
from reconciliation import ReconciliationError


class SafetyTests(unittest.TestCase):
    def test_realized_pnl_subtracts_quote_commission(self):
        self.assertEqual(app.net_realized_pnl("12.50", "0.75"), Decimal("11.75"))

    def test_manual_sell_uses_base_quantity(self):
        self.assertEqual(app.manual_order_params("SELL", Decimal("0.0123")), {"quantity": "0.0123"})

    def test_manual_buy_uses_quote_amount(self):
        self.assertEqual(app.manual_order_params("BUY", Decimal("20")), {"quoteOrderQty": "20"})

    def test_floor_step_rounds_down(self):
        self.assertEqual(app.floor_step(Decimal("1.239"), Decimal("0.01")), Decimal("1.23"))

    def test_floor_step_exact_multiple(self):
        self.assertEqual(app.floor_step(Decimal("2.50"), Decimal("0.25")), Decimal("2.50"))

    def test_floor_step_rejects_zero_step(self):
        with self.assertRaises(ValueError):
            app.floor_step(Decimal("1"), Decimal("0"))

    def test_buy_size_meets_market_minimums(self):
        self.assertTrue(app.buy_size_is_valid("15", "60000", "0.00001", "0.0001", "5"))

    def test_buy_size_rejects_quote_minimum(self):
        self.assertFalse(app.buy_size_is_valid("4.99", "60000", "0.00001", "0.00001", "5"))

    def test_buy_size_rejects_quantity_minimum(self):
        self.assertFalse(app.buy_size_is_valid("5", "60000", "0.001", "0.001", "5"))

    def test_kill_switch_defaults_to_enabled(self):
        self.assertTrue(app.TRADING_KILL_SWITCH)

    def test_daily_loss_limit_below_boundary_does_not_block(self):
        self.assertFalse(app.daily_loss_limit_reached(Decimal("-4.99"), Decimal("5")))

    def test_daily_loss_limit_at_boundary_blocks(self):
        self.assertTrue(app.daily_loss_limit_reached(Decimal("-5"), Decimal("5")))

    def test_daily_loss_limit_above_boundary_blocks(self):
        self.assertTrue(app.daily_loss_limit_reached(Decimal("-5.01"), Decimal("5")))

    def test_fresh_candle_is_accepted(self):
        self.assertTrue(app.candle_is_fresh(1_000_000, 1_300_000, 600))

    def test_stale_candle_is_rejected(self):
        self.assertFalse(app.candle_is_fresh(1_000_000, 1_700_001, 600))

    def test_future_candle_is_rejected(self):
        self.assertFalse(app.candle_is_fresh(1_000_001, 1_000_000, 600))


class MarketFilterTests(unittest.IsolatedAsyncioTestCase):
    async def test_zero_market_lot_step_falls_back_to_lot_size(self):
        async def fake_exchange(method, path, params=None, signed=False):
            self.assertEqual(path, "/api/v3/exchangeInfo")
            return {"symbols": [{"filters": [
                {"filterType": "MARKET_LOT_SIZE", "minQty": "0", "stepSize": "0"},
                {"filterType": "LOT_SIZE", "minQty": "0.00001", "stepSize": "0.00001"},
                {"filterType": "NOTIONAL", "minNotional": "5"},
            ]}]}

        with patch.object(app, "exchange", side_effect=fake_exchange):
            step, min_qty, min_notional = await app.symbol_filters()

        self.assertEqual(step, Decimal("0.00001"))
        self.assertEqual(min_qty, Decimal("0.00001"))
        self.assertEqual(min_notional, Decimal("5"))
        self.assertTrue(app.buy_size_is_valid("15", "60000", step, min_qty, min_notional))


class CommissionConversionTests(unittest.IsolatedAsyncioTestCase):
    async def test_third_asset_commission_without_fill_time_valuation_fails_closed(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "ETH", "quoteAsset": "BTC"}]}
            raise AssertionError("current ticker prices must never value historical fees")

        with patch.object(app, "exchange", side_effect=fake_exchange) as exchange_mock:
            with self.assertRaises(app.HTTPException) as raised:
                await app.commissions_in_quote(
                    [{"commission": "2", "commissionAsset": "BNB"}], "ETHBTC", "0.05"
                )
        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("fill-time valuation", raised.exception.detail)
        self.assertEqual(exchange_mock.await_count, 1)

    async def test_base_asset_buy_fee_is_separated_from_quote_cost(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "ETH", "quoteAsset": "BTC"}]}
            raise AssertionError("unexpected ticker request")

        with patch.object(app, "exchange", side_effect=fake_exchange):
            result = await app.commission_breakdown(
                [{"commission": "0.01", "commissionAsset": "ETH", "price": "0.05"}],
                "ETHBTC", "0.05"
            )
        self.assertEqual(result["base_fee_qty"], Decimal("0.01"))
        self.assertEqual(result["base_fee_value"], Decimal("0.0005"))
        self.assertEqual(result["total_quote"], Decimal("0.0005"))

    async def test_quote_asset_buy_fee_is_added_to_cost(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "ETH", "quoteAsset": "BTC"}]}
            raise AssertionError("unexpected ticker request")

        with patch.object(app, "exchange", side_effect=fake_exchange):
            result = await app.commission_breakdown(
                [{"commission": "0.0002", "commissionAsset": "BTC"}],
                "ETHBTC", "0.05"
            )
        self.assertEqual(result["total_quote"], Decimal("0.0002"))
        self.assertEqual(result["base_fee_qty"], Decimal("0"))

    async def test_unpriced_commission_fails_closed(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "ETH", "quoteAsset": "BTC"}]}
            raise RuntimeError("ticker unavailable")

        with patch.object(app, "exchange", side_effect=fake_exchange):
            with self.assertRaises(Exception):
                await app.commissions_in_quote(
                    [{"commission": "2", "commissionAsset": "UNKNOWN"}], "ETHBTC", "0.05"
                )

    async def test_sell_base_asset_fee_consumes_remaining_inventory(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "ETH", "quoteAsset": "BTC"}]}
            raise AssertionError("unexpected ticker request")

        with patch.object(app, "exchange", side_effect=fake_exchange):
            result = await app.commission_breakdown(
                [{"commission": "0.02", "commissionAsset": "ETH", "price": "0.05"}],
                "ETHBTC", "0.05"
            )
        stored = Decimal("1.0")
        executed = Decimal("0.4")
        remaining = stored - executed - result["base_fee_qty"]
        self.assertEqual(remaining, Decimal("0.58"))
        self.assertEqual(result["total_quote"], Decimal("0.001"))


class ExchangeReconciliationTests(unittest.IsolatedAsyncioTestCase):
    async def test_unresolved_local_intent_blocks_before_exchange_access(self):
        unresolved = [{"client_order_id": "pending", "status": "FILLED",
                       "accounting_status": "PENDING"}]
        with patch.object(app, "db") as db_mock:
            db_mock.return_value.__enter__.return_value = object()
            with patch.object(app, "list_unresolved_order_intents", return_value=unresolved), \
                 patch.object(app, "exchange", new_callable=AsyncMock) as exchange_mock:
                result = await app.verify_exchange_state()
        self.assertFalse(result["ok"])
        self.assertEqual(result["unresolved_count"], 1)
        exchange_mock.assert_not_awaited()

    async def test_open_exchange_order_blocks_execution(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "BTC", "quoteAsset": "USDT"}]}
            if path == "/api/v3/openOrders":
                return [{"orderId": 123, "status": "NEW"}]
            raise AssertionError("account must not be queried when open orders exist")

        with patch.object(app, "exchange", side_effect=fake_exchange):
            result = await app.verify_exchange_state()
        self.assertFalse(result["ok"])
        self.assertIn("open exchange orders", result["reason"])

    async def test_tracked_position_requires_sufficient_free_balance(self):
        async def fake_exchange(method, path, params=None, signed=False):
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{"baseAsset": "BTC", "quoteAsset": "USDT"}]}
            if path == "/api/v3/openOrders":
                return []
            if path == "/api/v3/account":
                return {"balances": [{"asset": "BTC", "free": "0.1", "locked": "0"}]}
            raise AssertionError("unexpected exchange call")

        with patch.object(app, "get_position", return_value={"qty": "0.2"}):
            with patch.object(app, "exchange", side_effect=fake_exchange):
                result = await app.verify_exchange_state()
        self.assertFalse(result["ok"])
        self.assertIn("below the tracked position", result["reason"])

    async def test_exchange_verification_failure_blocks_execution(self):
        with patch.object(app, "exchange", side_effect=RuntimeError("offline")):
            result = await app.verify_exchange_state()
        self.assertFalse(result["ok"])

    async def test_exchange_verification_logs_exception_type_not_signed_url(self):
        sensitive_error = "request failed: https://testnet.binance.vision/api/v3/account?signature=private-value"
        with patch.object(app, "exchange", side_effect=RuntimeError(sensitive_error)), \
             patch.object(app, "log") as log_mock:
            result = await app.verify_exchange_state()
        self.assertFalse(result["ok"])
        log_mock.assert_called_once_with("exchange_reconciliation_failed", "RuntimeError")
        self.assertNotIn("private-value", str(log_mock.call_args))


class AccountSnapshotEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_account_snapshot_endpoint_is_read_only_and_never_claims_complete(self):
        class Cursor:
            def fetchall(self):
                return []

        class Connection:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def execute(self, *args):
                return Cursor()

        async def fake_exchange(method, path, params=None, signed=False):
            self.assertEqual(method, "GET")
            self.assertTrue(signed or path == "/api/v3/exchangeInfo")
            if path == "/api/v3/exchangeInfo":
                return {"symbols": [{
                    "symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT"
                }]}
            if path == "/api/v3/account":
                return {"canTrade": True, "permissions": ["SPOT"], "balances": []}
            if path == "/api/v3/openOrders":
                return []
            raise AssertionError("unexpected exchange endpoint")

        with patch.object(app, "require_admin"), \
             patch.object(app, "db", return_value=Connection()), \
             patch.object(app, "list_unresolved_order_intents", return_value=[]), \
             patch.object(app, "exchange", side_effect=fake_exchange) as exchange_mock:
            report = await app.account_reconciliation("test-admin")

        self.assertTrue(report["snapshot_only"])
        self.assertFalse(report["complete"])
        self.assertFalse(report["order_execution_ready"])
        self.assertEqual(report["open_order_count"], 0)
        self.assertTrue(all(call.args[0] == "GET" for call in exchange_mock.await_args_list))
        self.assertTrue(any(route.path == "/reconciliation/account" for route in app.app.routes))


    async def test_symbol_history_endpoint_uses_signed_get_only_and_never_claims_account_complete(self):
        calls = []
        async def fake_exchange(method, path, params=None, signed=False):
            calls.append((method, path, params, signed))
            self.assertEqual(method, "GET")
            self.assertEqual(path, "/api/v3/myTrades")
            self.assertTrue(signed)
            return [{"id": 101, "symbol": "BTCUSDT"}]

        with patch.object(app, "require_admin"), \
             patch.object(app, "API_KEY", "test-key"), \
             patch.object(app, "API_SECRET", "test-secret"), \
             patch.object(app, "exchange", side_effect=fake_exchange):
            report = await app.symbol_history_reconciliation("BTCUSDT", "test-admin")

        self.assertEqual(calls[0][2], {"symbol": "BTCUSDT", "fromId": 0, "limit": 1000})
        self.assertTrue(report["pagination_exhausted"])
        self.assertFalse(report["lifetime_coverage_proven"])
        self.assertFalse(report["account_history_complete"])
        self.assertFalse(report["order_execution_ready"])
        self.assertFalse(report["writes_performed"])
        self.assertTrue(any(route.path == "/reconciliation/history/{symbol}" for route in app.app.routes))

    async def test_symbol_history_endpoint_rejects_invalid_symbol_before_exchange(self):
        with patch.object(app, "require_admin"), \
             patch.object(app, "API_KEY", "test-key"), \
             patch.object(app, "API_SECRET", "test-secret"), \
             patch.object(app, "exchange", new_callable=AsyncMock) as exchange_mock:
            with self.assertRaises(app.HTTPException) as raised:
                await app.symbol_history_reconciliation("../BTC", "test-admin")
        self.assertEqual(raised.exception.status_code, 400)
        exchange_mock.assert_not_awaited()


class ExecutionGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_buy_is_blocked_before_any_exchange_request(self):
        with patch.object(app, "FULL_EXCHANGE_RECONCILIATION_IMPLEMENTED", False), \
             patch.object(app, "TRADING_KILL_SWITCH", False), \
             patch.object(app, "exchange", new_callable=AsyncMock) as exchange_mock:
            result = await app.place_buy(Decimal("60000"), "test")
        self.assertIn("blocked", result)
        self.assertIn("full exchange reconciliation", result["blocked"])
        exchange_mock.assert_not_awaited()

    async def test_sell_is_blocked_before_any_exchange_request(self):
        with patch.object(app, "FULL_EXCHANGE_RECONCILIATION_IMPLEMENTED", False), \
             patch.object(app, "TRADING_KILL_SWITCH", False), \
             patch.object(app, "get_position", return_value={"qty": "0.01", "entry_price": "60000"}), \
             patch.object(app, "exchange", new_callable=AsyncMock) as exchange_mock:
            result = await app.close_position(Decimal("60000"), "test")
        self.assertIn("blocked", result)
        self.assertIn("full exchange reconciliation", result["blocked"])
        exchange_mock.assert_not_awaited()
    async def test_manual_orders_are_disabled_pending_fill_reconciliation(self):
        request = app.OrderRequest(side="BUY", quote_order_qty=Decimal("10"))
        with patch.object(app, "require_admin", return_value=None):
            with self.assertRaises(app.HTTPException) as raised:
                await app.market_order(request, "test-admin")
        self.assertEqual(raised.exception.status_code, 423)
        self.assertIn("full fill reconciliation", raised.exception.detail)

    async def test_place_buy_is_blocked_by_kill_switch(self):
        old = app.TRADING_KILL_SWITCH
        app.TRADING_KILL_SWITCH = True
        try:
            result = await app.place_buy(Decimal("60000"), "test")
            self.assertIn("blocked", result)
        finally:
            app.TRADING_KILL_SWITCH = old

    async def test_close_position_is_blocked_by_kill_switch(self):
        old = app.TRADING_KILL_SWITCH
        app.TRADING_KILL_SWITCH = True
        try:
            result = await app.close_position(Decimal("60000"), "test")
            self.assertIn("blocked", result)
        finally:
            app.TRADING_KILL_SWITCH = old


class OrderFillStatusTests(unittest.TestCase):
    def test_fully_filled_order_is_accepted(self):
        self.assertTrue(app.order_is_fully_filled({
            "status": "FILLED", "executedQty": "0.01", "cummulativeQuoteQty": "600"
        }))

    def test_partially_filled_order_is_not_treated_as_complete(self):
        self.assertFalse(app.order_is_fully_filled({
            "status": "PARTIALLY_FILLED", "executedQty": "0.005",
            "cummulativeQuoteQty": "300"
        }))

    def test_zero_fill_is_rejected(self):
        self.assertFalse(app.order_is_fully_filled({
            "status": "FILLED", "executedQty": "0", "cummulativeQuoteQty": "0"
        }))

    def test_malformed_fill_amount_is_rejected(self):
        self.assertFalse(app.order_is_fully_filled({
            "status": "FILLED", "executedQty": "invalid", "cummulativeQuoteQty": "10"
        }))




class SensitiveReadRouteAuthTests(unittest.TestCase):
    def test_sensitive_read_routes_require_admin_header(self):
        protected_paths = {
            "/health/database", "/status", "/readiness",
            "/strategy/preview", "/risk",
        }
        routes = {route.path: route for route in app.app.routes if hasattr(route, "dependant")}
        for path in protected_paths:
            with self.subTest(path=path):
                self.assertIn(path, routes)
                header_names = {
                    parameter.name for parameter in routes[path].dependant.header_params
                }
                self.assertIn("x_admin_token", header_names)


class ReadinessReportTests(unittest.TestCase):
    def test_readiness_never_claims_order_execution_ready(self):
        report = app.readiness_report(database_probe_ok=True)
        self.assertFalse(report["ready"])
        self.assertFalse(report["order_execution_ready"])
        self.assertFalse(report["full_exchange_reconciliation_implemented"])
        self.assertTrue(any("full Binance" in item for item in report["blockers"]))

    def test_database_probe_failure_is_reported_as_blocker(self):
        with patch.object(app, "DATABASE_URL", ""), patch.object(app, "DB", "bot.db"):
            report = app.readiness_report(database_probe_ok=False)
        self.assertEqual(report["database_probe"], "not_verified")
        self.assertTrue(any("durable database storage" in item for item in report["blockers"]))


class UnresolvedOrderRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_exchange_order_is_kept_unresolved(self):
        intent = {
            "client_order_id": "bot-unknown-1", "symbol": "BTCUSDT",
            "side": "BUY", "status": "UNKNOWN",
        }
        async def missing_order(*args, **kwargs):
            raise app.HTTPException(400, '{"code":-2013,"msg":"Order does not exist."}')
        with patch.object(app, "exchange", side_effect=missing_order), \
             patch.object(app, "log"):
            result = await app.recover_one_order_intent(intent)
        self.assertFalse(result["resolved"])
        self.assertEqual(result["status"], "UNKNOWN")

    async def test_filled_order_is_not_resolved_before_fills_are_reconciled(self):
        intent = {
            "client_order_id": "bot-recovery-test", "symbol": "BTCUSDT",
            "side": "BUY", "status": "UNKNOWN",
        }
        order = {
            "clientOrderId": "bot-recovery-test", "symbol": "BTCUSDT",
            "side": "BUY", "orderId": 77, "status": "FILLED",
            "executedQty": "0.01", "cummulativeQuoteQty": "500",
        }
        class DummyConnection:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
        fill_result = {
            "trades": [{"id": 1001}], "base_asset": "BTC", "quote_asset": "USDT",
        }
        with patch.object(app, "exchange", new_callable=AsyncMock, return_value=order), \
             patch.object(app, "reconcile_order_fills", new_callable=AsyncMock, return_value=fill_result) as fills, \
             patch.object(app, "book_reconciled_order", return_value={"already_booked": False}) as book, \
             patch.object(app, "insert_exchange_fills") as insert_fills, \
             patch.object(app, "db", return_value=DummyConnection()), \
             patch.object(app, "update_order_intent") as update:
            result = await app.recover_one_order_intent(intent)
        fills.assert_awaited_once_with(order, "bot-recovery-test", "BUY", allow_partial=True, persist=False)
        update.assert_called_once()
        self.assertEqual(update.call_args.args[2], "FILLED")
        self.assertFalse(update.call_args.kwargs["commit"])
        insert_fills.assert_called_once()
        self.assertFalse(insert_fills.call_args.kwargs["commit"])
        book.assert_called_once()
        self.assertEqual(book.call_args.kwargs["expected_fill_ids"], [1001])
        self.assertEqual(result["status"], "FILLED")
        self.assertTrue(result["fills_reconciled"])
        self.assertTrue(result["resolved"])
        self.assertTrue(result["local_accounting_reconciled"])

    async def test_partially_filled_order_stays_unresolved_after_current_fills_match(self):
        intent = {
            "client_order_id": "bot-partial-recovery", "symbol": "BTCUSDT",
            "side": "BUY", "status": "UNKNOWN",
        }
        order = {
            "clientOrderId": "bot-partial-recovery", "symbol": "BTCUSDT",
            "side": "BUY", "orderId": 78, "status": "PARTIALLY_FILLED",
            "executedQty": "0.005", "cummulativeQuoteQty": "250",
        }
        class DummyConnection:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
        fill_result = {
            "trades": [{"id": 1002}], "base_asset": "BTC", "quote_asset": "USDT",
        }
        with patch.object(app, "exchange", new_callable=AsyncMock, return_value=order) as exchange_mock:
            with patch.object(app, "reconcile_order_fills", new_callable=AsyncMock, return_value=fill_result) as fills:
                with patch.object(app, "db", return_value=DummyConnection()):
                    with patch.object(app, "insert_exchange_fills") as insert_fills:
                        with patch.object(app, "update_order_intent") as update:
                            with patch.object(app, "log"):
                                result = await app.recover_one_order_intent(intent)
        insert_fills.assert_called_once()
        self.assertFalse(insert_fills.call_args.kwargs["commit"])
        fills.assert_awaited_once_with(order, "bot-partial-recovery", "BUY", allow_partial=True, persist=False)
        update.assert_called_once()
        self.assertEqual(update.call_args.args[2], "PARTIALLY_FILLED")
        self.assertEqual(result["status"], "PARTIALLY_FILLED")
        self.assertTrue(result["fills_reconciled"])
        self.assertFalse(result["resolved"])
        self.assertFalse(result["local_accounting_reconciled"])
        exchange_mock.assert_awaited_once()

if __name__ == "__main__":
    unittest.main()


class ApiDocumentationHardeningTests(unittest.TestCase):
    def test_interactive_docs_and_openapi_are_disabled(self):
        self.assertIsNone(app.app.docs_url)
        self.assertIsNone(app.app.redoc_url)
        self.assertIsNone(app.app.openapi_url)
        paths = {route.path for route in app.app.routes}
        self.assertNotIn("/docs", paths)
        self.assertNotIn("/redoc", paths)
        self.assertNotIn("/openapi.json", paths)

    def test_root_redirects_to_health_when_docs_are_disabled(self):
        import asyncio
        response = asyncio.run(app.home())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["location"], "/dashboard")


class ExchangeErrorRedactionTests(unittest.IsolatedAsyncioTestCase):
    async def test_exchange_error_body_is_not_logged_or_returned(self):
        sensitive = "signed-request-fragment-and-private-account-detail"

        class FakeResponse:
            status_code = 401
            is_error = True
            text = sensitive

            def json(self):
                return {"code": -2015, "msg": sensitive}

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def request(self, *args, **kwargs):
                return FakeResponse()

        with patch.object(app.httpx, "AsyncClient", return_value=FakeClient()):
            with patch.object(app, "log") as log_mock:
                with self.assertRaises(app.HTTPException) as raised:
                    await app.exchange("GET", "/api/v3/account", signed=False)

        self.assertEqual(raised.exception.status_code, 401)
        self.assertNotIn(sensitive, str(raised.exception.detail))
        log_mock.assert_called_once_with(
            "exchange_error", {"status_code": 401, "binance_code": -2015}
        )
        self.assertNotIn(sensitive, str(log_mock.call_args))


class PublicApiSurfaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_docs_and_openapi_are_not_exposed_over_http(self):
        transport = app.httpx.ASGITransport(app=app.app)
        async with app.httpx.AsyncClient(
            transport=transport, base_url="http://test", follow_redirects=False
        ) as client:
            for path in ("/docs", "/redoc", "/openapi.json"):
                with self.subTest(path=path):
                    response = await client.get(path)
                    self.assertEqual(response.status_code, 404)

    async def test_sensitive_read_endpoints_reject_requests_without_admin_token(self):
        transport = app.httpx.ASGITransport(app=app.app)
        async with app.httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            for path in (
                "/health/database", "/status", "/readiness",
                "/strategy/preview", "/risk", "/account",
                "/reconciliation/account", "/orders/unresolved",
            ):
                with self.subTest(path=path):
                    response = await client.get(path)
                    self.assertEqual(response.status_code, 401)

    async def test_health_is_public_and_root_redirects_to_health(self):
        transport = app.httpx.ASGITransport(app=app.app)
        async with app.httpx.AsyncClient(
            transport=transport, base_url="http://test", follow_redirects=False
        ) as client:
            health = await client.get("/health")
            root = await client.get("/")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["ok"])
        self.assertEqual(root.status_code, 302)
        self.assertEqual(root.headers.get("location"), "/dashboard")


class StartupOrderRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_startup_attempts_read_only_recovery_before_trading_loop(self):
        class Connection:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        pending = [{"client_order_id": "pending-1", "status": "UNKNOWN"}]
        snapshots = [pending, []]

        def unresolved_snapshot(*args, **kwargs):
            return snapshots.pop(0)

        async def fake_loop():
            await asyncio.sleep(3600)

        with patch.object(app, "db", return_value=Connection()), \
             patch.object(app, "mark_interrupted_submissions_unknown", return_value=0), \
             patch.object(app, "log"), \
             patch.object(app, "list_unresolved_order_intents", side_effect=unresolved_snapshot), \
             patch.object(app, "API_KEY", "test-key"), \
             patch.object(app, "API_SECRET", "test-secret"), \
             patch.object(app, "recover_unresolved_order_intents", new_callable=AsyncMock,
                          return_value=[{"resolved": True}]) as recover, \
             patch.object(app, "trading_loop", side_effect=fake_loop):
            async with app.lifespan(app.app):
                recover.assert_awaited_once_with()
                self.assertEqual(app.app.state.startup_recovery_attempted, 1)
                self.assertEqual(app.app.state.startup_recovery_resolved, 1)
                self.assertEqual(app.app.state.unresolved_order_intents, 0)

    async def test_startup_does_not_attempt_exchange_recovery_without_credentials(self):
        class Connection:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        pending = [{"client_order_id": "pending-2", "status": "UNKNOWN"}]
        snapshots = [pending, pending]

        def unresolved_snapshot(*args, **kwargs):
            return snapshots.pop(0)

        async def fake_loop():
            await asyncio.sleep(3600)

        with patch.object(app, "db", return_value=Connection()), \
             patch.object(app, "mark_interrupted_submissions_unknown", return_value=0), \
             patch.object(app, "log"), \
             patch.object(app, "list_unresolved_order_intents", side_effect=unresolved_snapshot), \
             patch.object(app, "API_KEY", ""), \
             patch.object(app, "API_SECRET", ""), \
             patch.object(app, "recover_unresolved_order_intents", new_callable=AsyncMock) as recover, \
             patch.object(app, "trading_loop", side_effect=fake_loop):
            async with app.lifespan(app.app):
                recover.assert_not_awaited()
                self.assertEqual(app.app.state.startup_recovery_attempted, 0)
                self.assertEqual(app.app.state.unresolved_order_intents, 1)


class RecoveredOrderConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.intent = {
            "client_order_id": "recover-consistency-1",
            "symbol": "BTCUSDT",
            "side": "BUY",
        }

    def make_order(self, status, executed, quote):
        return {
            "clientOrderId": self.intent["client_order_id"],
            "symbol": "BTCUSDT",
            "side": "BUY",
            "orderId": 9901,
            "status": status,
            "executedQty": executed,
            "cummulativeQuoteQty": quote,
        }

    def test_rejected_order_with_execution_is_rejected_as_inconsistent(self):
        with self.assertRaises(ReconciliationError):
            app.validate_recovered_order(
                self.make_order("REJECTED", "0.001", "60"), self.intent
            )

    def test_partially_filled_order_without_execution_is_rejected(self):
        with self.assertRaises(app.ReconciliationError):
            app.validate_recovered_order(
                self.make_order("PARTIALLY_FILLED", "0", "0"), self.intent
            )

    def test_valid_canceled_order_with_partial_execution_requires_fill_reconciliation(self):
        result = app.validate_recovered_order(
            self.make_order("CANCELED", "0.001", "60"), self.intent
        )
        self.assertTrue(result["requires_fill_reconciliation"])
        self.assertFalse(result["terminal_without_fills"])
