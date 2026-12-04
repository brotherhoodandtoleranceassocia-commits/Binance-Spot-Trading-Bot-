import tempfile
import unittest
from pathlib import Path
from risk import Position
from state import StateStore

class StateStoreTests(unittest.TestCase):
    def test_open_position_survives_store_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.sqlite3")
            first = StateStore(path)
            expected = Position(amount=0.25, entry_price=40000)
            first.save_position(expected)
            second = StateStore(path)
            self.assertEqual(second.load_position(), expected)

    def test_close_is_durable_and_updates_daily_pnl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.sqlite3")
            store = StateStore(path)
            position = Position(amount=2, entry_price=100)
            store.save_position(position)
            pnl, daily = store.close_position(position, 95, "stop_loss")
            self.assertEqual(pnl, -10)
            self.assertEqual(daily, -10)
            self.assertIsNone(StateStore(path).load_position())
            self.assertEqual(StateStore(path).get_daily_pnl(), -10)

    def test_refuses_close_when_persisted_position_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(str(Path(tmp) / "state.sqlite3"))
            with self.assertRaises(RuntimeError):
                store.close_position(Position(amount=1, entry_price=10), 9, "test")

if __name__ == "__main__":
    unittest.main()
