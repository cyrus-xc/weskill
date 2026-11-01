import tempfile
import unittest
from pathlib import Path

from weskill.event_store import EventStore
from weskill.message_detector import source_name


class EventStoreTests(unittest.TestCase):
    def test_restart_updates_deletes_and_replay(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'events.db'
            store = EventStore(path)
            old = {'a': {'kind': 'message', 'chat_id': 'x', 'content': 'old'}}
            self.assertEqual(store.apply('u', 's', old, baseline=True), [])
            self.assertEqual(store.apply('u', 's', old), [])
            store.close()
            store = EventStore(path)
            new = {'a': {'kind': 'message', 'chat_id': 'x', 'content': 'edit'},
                   'b': {'kind': 'message', 'chat_id': 'x', 'content': 'new'}}
            self.assertEqual([e['operation'] for e in store.apply('u', 's', new, baseline=True)], ['update', 'insert'])
            deleted = store.apply('u', 's', {})
            self.assertEqual(len(deleted), 2)
            self.assertNotIn('content', deleted[0]['record'])
            self.assertEqual([e['sequence'] for e in store.after(1)], [2, 3, 4])
            self.assertEqual(store.apply('other', 's', old, baseline=True), [])
            store.close()

    def test_bad_record_rolls_back_state_and_events(self):
        store = EventStore(':memory:')
        with self.assertRaises(TypeError):
            store.apply('a', 's', {'ok': {'kind': 'message'}, 'bad': {'x': object()}})
        self.assertEqual(store.sources('a'), set())
        self.assertEqual(store.after(), [])
        self.assertEqual(store.db.execute('SELECT count(*) FROM records').fetchone()[0], 0)
        store.close()

    def test_dirty_source_filter(self):
        root = Path('/storage')
        self.assertEqual(source_name(root / 'message/message_2.db-wal', root), 'message/message_2.db')
        self.assertIsNone(source_name(root / 'message/message_fts.db', root))
        self.assertIsNone(source_name(Path('/else/message/message_0.db'), root))


if __name__ == '__main__':
    unittest.main()
