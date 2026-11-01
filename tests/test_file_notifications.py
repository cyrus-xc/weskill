import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from weskill.file_notifications import (
    DirectoryNotifications, IN_CREATE, IN_MODIFY, IN_MOVED_FROM, IN_MOVED_TO,
    IN_DELETE, IN_IGNORED, IN_Q_OVERFLOW,
)


class FileNotificationTests(unittest.TestCase):
    def test_real_wal_create_write_rename_delete_and_read_does_not_wake(self):
        with TemporaryDirectory() as directory, DirectoryNotifications([directory]) as watch:
            path = Path(directory) / 'message_0.db-wal'
            path.write_bytes(b'committed snapshot fixture')
            events = watch.read(1)
            self.assertTrue(any(e.path == path and e.mask & IN_CREATE for e in events))
            self.assertTrue(any(e.path == path and e.mask & IN_MODIFY for e in events))
            path.read_bytes()
            self.assertEqual(watch.read(0.01), [])
            renamed = path.with_name('message_1.db-wal')
            path.rename(renamed)
            events = watch.read(1)
            moved_from = next(e for e in events if e.mask & IN_MOVED_FROM)
            moved_to = next(e for e in events if e.mask & IN_MOVED_TO)
            self.assertEqual((moved_from.path, moved_to.path), (path, renamed))
            self.assertEqual(moved_from.cookie, moved_to.cookie)
            self.assertNotEqual(moved_from.cookie, 0)
            renamed.unlink()
            self.assertTrue(any(e.path == renamed and e.mask & IN_DELETE for e in watch.read(1)))

    def test_directory_removal_reports_invalidation_and_watch_loss(self):
        with TemporaryDirectory() as directory:
            watched = Path(directory) / 'messages'
            watched.mkdir()
            with DirectoryNotifications([watched]) as watch:
                watched.rmdir()
                events = watch.read(1)
                self.assertTrue(any(e.path == watched and e.invalidated for e in events))
                self.assertTrue(any(e.mask & IN_IGNORED for e in events))

    def test_overflow_is_explicit_and_does_not_fabricate_a_path(self):
        # Kernel overflow is expensive/nondeterministic to provoke; feed its ABI record.
        with DirectoryNotifications() as watch:
            event, = watch._decode(struct.pack('=iIII', -1, IN_Q_OVERFLOW, 0, 0))
            self.assertTrue(event.overflow)
            self.assertIsNone(event.path)
            self.assertIsNone(event.directory)

    def test_timeout_and_context_close_release_fd(self):
        with DirectoryNotifications() as watch:
            fd = watch.fileno()
            self.assertEqual(watch.read(0.01), [])
            self.assertFalse(os.get_inheritable(fd))
        with self.assertRaises(OSError):
            os.fstat(fd)
        watch.close()
        with self.assertRaises(ValueError):
            watch.read(0)

    def test_failed_directory_registration_closes_fd(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / 'not-a-directory'
            file.touch()
            before = set(os.listdir('/proc/self/fd'))
            with self.assertRaises(NotADirectoryError):
                DirectoryNotifications([file])
            self.assertEqual(set(os.listdir('/proc/self/fd')), before)


if __name__ == '__main__':
    unittest.main()
