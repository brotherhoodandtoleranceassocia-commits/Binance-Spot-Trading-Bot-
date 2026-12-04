import ast
import unittest
from pathlib import Path

import app


class SafetyTests(unittest.TestCase):
    def test_ema_tracks_rising_series(self):
        self.assertGreater(app.ema([1, 2, 3, 4, 5], 3), 3)

    def test_floor_step_never_rounds_up(self):
        self.assertEqual(str(app.floor_step("0.1234567", __import__("decimal").Decimal("0.001"))), "0.123")

    def test_kill_switch_defaults_to_enabled(self):
        source = Path("app.py").read_text()
        tree = ast.parse(source)
        found = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "TRADING_KILL_SWITCH":
                        call = node.value
                        self.assertIsInstance(call, ast.Call)
                        self.assertEqual(ast.literal_eval(call.args[1]), "true")
                        found = True
        self.assertTrue(found, "kill switch must default to enabled")

    def test_render_keeps_kill_switch_enabled(self):
        config = Path("render.yaml").read_text()
        self.assertIn('key: TRADING_KILL_SWITCH\n        value: "true"', config)


if __name__ == "__main__":
    unittest.main()
