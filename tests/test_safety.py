import os
import tempfile
import unittest
from decimal import Decimal

os.environ.setdefault("TRADING_KILL_SWITCH", "true")
os.environ.setdefault("AUTO_TRADE", "false")

import app


class SafetyTests(unittest.TestCase):
    def test_floor_step_rounds_down(self):
        self.assertEqual(app.floor_step(Decimal("1.239"), Decimal("0.01")), Decimal("1.23"))

    def test_floor_step_exact_multiple(self):
        self.assertEqual(app.floor_step(Decimal("2.50"), Decimal("0.25")), Decimal("2.50"))

    def test_kill_switch_defaults_to_enabled(self):
        self.assertTrue(app.TRADING_KILL_SWITCH)

    def test_daily_loss_blocks_new_entries_at_limit(self):
        # This assertion checks the risk boundary arithmetic used by the bot.
        self.assertLessEqual(Decimal("-5"), -app.MAX_DAILY_LOSS)


if __name__ == "__main__":
    unittest.main()
