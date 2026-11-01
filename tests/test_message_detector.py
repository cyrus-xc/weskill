from contextlib import contextmanager
import os
from pathlib import Path
import select
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from weskill import message_detector as detector
from weskill.event_store import EventStore


class MessageDetectorTests(unittest.TestCase):
    def test_real_file_wakeup_baseline_diff_replay_and_clean_exit(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            account = root / 'wxid_fixture_suffix'
            storage = account / 'db_storage'
            (storage / 'message').mkdir(parents=True)
            (storage / 'general').mkdir()
            (storage / 'message/message_0.db').touch()
            (storage / 'general/general.db').touch()
            wal = storage / 'message/message_0.db-wal'
            state = root / 'detector'
            opened = []
            reports = []
            old = {'kind': 'message', 'chat_id': 'fixture@chatroom',
                   'local_id': 1, 'svr_id': '11', 'content': 'historical'}
            new = {'kind': 'message', 'chat_id': 'fixture@chatroom',
                   'local_id': 2, 'svr_id': '12', 'content': 'new fixture'}

            class FakeKeys:
                token = (os.getpid(), 'fixture')

                def __init__(self, root=None):
                    pass

                def resolve(self):
                    return account

            @contextmanager
            def fake_database(path, keys):
                opened.append(path.relative_to(storage).as_posix())
                yield path

            def fake_records(connection, source, own_id):
                self.assertEqual(own_id, 'wxid_fixture')
                if source == 'general/general.db':
                    return {}
                return {'1': old, **({'2': new} if wal.exists() else {})}

            def capture_report(kind, **fields):
                reports.append((kind, fields))
                if kind == 'ready':
                    # Real inotify write after the baseline, before the select.
                    wal.write_bytes(b'committed fixture')
                elif kind == 'snapshot' and fields['events'] == 1:
                    # A second filesystem wakeup with identical business state
                    # must not duplicate the durable event.
                    wal.write_bytes(b'checkpoint fixture')

            before_fds = set(os.listdir('/proc/self/fd'))
            with patch.object(detector, 'AccountKeys', FakeKeys), \
                    patch.object(detector, 'open_database', fake_database), \
                    patch.object(detector, 'read_records', fake_records), \
                    patch.object(detector, 'report', capture_report):
                detector.run(state, duration=0.45)
            self.assertEqual(set(os.listdir('/proc/self/fd')), before_fds)
            self.assertEqual(reports[-1], ('stopped', {'reason': 'duration_elapsed'}))
            self.assertEqual(opened.count('general/general.db'), 1)
            self.assertEqual(opened.count('message/message_0.db'), 3)
            store = EventStore(state / 'events.sqlite3')
            try:
                events = store.after()
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]['operation'], 'insert')
                self.assertEqual(events[0]['record'], new)
                self.assertEqual(events[0]['semantics'], 'committed_snapshot_difference')
                self.assertEqual(store.after(events[0]['sequence']), [])
            finally:
                store.close()

    def test_current_process_pidfd_is_waitable_and_not_exited(self):
        fd = detector.process_fd(os.getpid())
        try:
            self.assertEqual(select.select([fd], [], [], 0)[0], [])
        finally:
            os.close(fd)
        with self.assertRaises(OSError):
            os.fstat(fd)


if __name__ == '__main__':
    unittest.main()
