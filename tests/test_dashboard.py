import os
import unittest

os.environ.setdefault("TRADING_MODE", "testnet")
os.environ.setdefault("AUTO_TRADE", "false")
os.environ.setdefault("TRADING_KILL_SWITCH", "true")
os.environ.setdefault("LIVE_TRADING_ENABLED", "false")

import app


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_dashboard_is_read_only_and_contains_no_order_controls(self):
        response = await app.dashboard()
        body = response.body.decode("utf-8")
        self.assertEqual(response.status_code, 200)
        self.assertIn("لوحة مراقبة للقراءة فقط", body)
        self.assertIn("/market", body)
        self.assertIn("'readiness'", body)
        self.assertNotIn("/orders/market", body)
        self.assertNotIn("localStorage", body)

    async def test_root_redirects_to_dashboard(self):
        response = await app.home()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["location"], "/dashboard")
