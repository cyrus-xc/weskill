"""Linux directory change hints, not message events or a transaction log.

Watches are nonrecursive. Consumers must reconcile committed state after a hint,
and rebuild their coverage after overflow or an invalidated directory watch.
No access/open notifications are requested, so reading files does not wake us.
"""
import ctypes
from dataclasses import dataclass
import math
import os
from pathlib import Path
import select
import struct


IN_MODIFY = 0x00000002
IN_ATTRIB = 0x00000004
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_UNMOUNT = 0x00002000
IN_Q_OVERFLOW = 0x00004000
IN_IGNORED = 0x00008000
IN_ONLYDIR = 0x01000000
IN_ISDIR = 0x40000000

_MASK = (IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM |
         IN_MOVED_TO | IN_CREATE | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF)
_HEADER = struct.Struct('=iIII')


@dataclass(frozen=True)
class FileNotification:
    path: Path | None
    directory: Path | None
    mask: int
    cookie: int

    @property
    def overflow(self):
        return bool(self.mask & IN_Q_OVERFLOW)

    @property
    def invalidated(self):
        return bool(self.mask & (IN_DELETE_SELF | IN_MOVE_SELF | IN_UNMOUNT | IN_IGNORED))


class DirectoryNotifications:
    """Own one inotify fd; use from one thread and close before discarding.

    ``read(None)`` blocks until a batch arrives; ``read(0)`` drains one ready
    batch without waiting. A finite timeout returns an empty list on expiry.
    Overflow has no path. Rename cookies are exposed unchanged for correlation.
    """

    def __init__(self, paths=()):
        self._fd = -1
        self._directories = {}
        self._libc = ctypes.CDLL(None, use_errno=True)
        self._libc.inotify_init1.argtypes = [ctypes.c_int]
        self._libc.inotify_init1.restype = ctypes.c_int
        self._libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self._libc.inotify_add_watch.restype = ctypes.c_int
        self._fd = self._libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
        if self._fd < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        try:
            for path in paths:
                self.add(path)
        except BaseException:
            self.close()
            raise

    def fileno(self):
        if self._fd < 0:
            raise ValueError('Directory notifications are closed')
        return self._fd

    def add(self, path):
        directory = Path(path).resolve(strict=True)
        wd = self._libc.inotify_add_watch(self.fileno(), os.fsencode(directory), _MASK | IN_ONLYDIR)
        if wd < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), str(directory))
        self._directories[wd] = directory
        return wd

    def read(self, timeout=None):
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError('Timeout must be finite and nonnegative, or None')
        fd = self.fileno()
        if not select.select([fd], [], [], timeout)[0]:
            return []
        try:
            data = os.read(fd, 65536)
        except BlockingIOError:
            return []
        return self._decode(data)

    def _decode(self, data):
        events = []
        offset = 0
        while offset < len(data):
            wd, mask, cookie, length = _HEADER.unpack_from(data, offset)
            offset += _HEADER.size
            name = os.fsdecode(data[offset:offset + length].split(b'\0', 1)[0])
            offset += length
            directory = self._directories.get(wd)
            path = directory / name if directory is not None and name else directory
            events.append(FileNotification(path, directory, mask, cookie))
            if mask & IN_IGNORED:
                self._directories.pop(wd, None)
        return events

    def close(self):
        if self._fd >= 0:
            fd, self._fd = self._fd, -1
            os.close(fd)
        self._directories.clear()

    def __enter__(self):
        self.fileno()
        return self

    def __exit__(self, *_):
        self.close()
