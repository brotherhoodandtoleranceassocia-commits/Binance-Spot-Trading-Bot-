import tempfile
import unittest
from pathlib import Path
from order_journal import OrderJournal


class OrderJournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.journal = OrderJournal(str(Path(self.tmp.name) / 'orders.sqlite3'))
        self.journal.create_intent(client_order_id='bot-btc-001', symbol='BTC/USDT',
                                   side='buy', order_type='market', quantity='0.001')

    def tearDown(self):
        self.tmp.cleanup()

    def test_intent_is_durable_and_unique(self):
        record = self.journal.get('bot-btc-001')
        self.assertEqual(record.status, 'intent')
        with self.assertRaises(Exception):
            self.journal.create_intent(client_order_id='bot-btc-001', symbol='BTC/USDT',
                                       side='buy', order_type='market', quantity='0.001')

    def test_unknown_outcome_blocks_assumption_of_failure(self):
        self.journal.transition('bot-btc-001', 'submitting')
        self.journal.transition('bot-btc-001', 'unknown')
        self.assertTrue(self.journal.has_unknown_outcome())
        with self.assertRaisesRegex(ValueError, 'invalid order transition'):
            self.journal.transition('bot-btc-001', 'submitting')

    def test_resolve_unknown_only_to_exchange_observed_state(self):
        self.journal.transition('bot-btc-001', 'submitting')
        self.journal.transition('bot-btc-001', 'unknown')
        record = self.journal.transition('bot-btc-001', 'partially_filled',
                                         exchange_order_id='12345', filled_quantity='0.0004', exchange_confirmed=True)
        self.assertEqual(record.status, 'partially_filled')
        self.assertEqual(record.exchange_order_id, '12345')

    def test_terminal_order_cannot_be_reopened(self):
        self.journal.transition('bot-btc-001', 'rejected')
        with self.assertRaisesRegex(ValueError, 'invalid order transition'):
            self.journal.transition('bot-btc-001', 'submitted')

    def test_partial_fill_can_finish(self):
        self.journal.transition('bot-btc-001', 'submitting')
        self.journal.transition('bot-btc-001', 'submitted', exchange_order_id='987')
        record = self.journal.transition('bot-btc-001', 'partially_filled', filled_quantity='0.0005')
        record = self.journal.transition('bot-btc-001', 'filled', filled_quantity='0.001', average_price='50000')
        self.assertEqual(record.status, 'filled')
        self.assertEqual(record.filled_quantity, '0.001')


if __name__ == '__main__':
    unittest.main()
