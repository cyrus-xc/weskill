"""Explicit opt-in file-driven WeChat committed-state detector.

Run with python -m weskill.message_detector. Does not start the native service,
install a Hook, query the UI, or poll idle databases. Output is a local outbox.
"""
import argparse
import ctypes
from contextlib import ExitStack
import fcntl
import json
import os
import platform
from pathlib import Path
import re
import select
import signal
import sqlite3
import sys
import time

from .event_snapshot import read_records
from .event_store import EventStore
from .file_notifications import DirectoryNotifications
from .local_database import open_database
from .local_keys import AccountKeys, LocalDataError


def source_name(path, storage):
    try:
        relative = path.relative_to(storage).as_posix()
    except ValueError:
        return None
    relative = re.sub(r'-(wal|shm)$', '', relative)
    if re.fullmatch(r'message/message_[0-9]+\.db', relative) or relative == 'general/general.db':
        # SHM writes alone are not commit evidence; re-reading is still harmless.
        return relative
    return None


def inventory(storage):
    return {source_name(p, storage) for p in (storage / 'message').glob('message_*.db')
            if source_name(p, storage)} | {'general/general.db'}


def report(kind, **fields):
    print(json.dumps(dict(kind=kind, **fields), ensure_ascii=False), file=sys.stderr, flush=True)


def process_fd(pid):
    if hasattr(os, 'pidfd_open'):
        return os.pidfd_open(pid)
    # Linux asm-generic and x86-64 headers both assign pidfd_open syscall 434.
    if platform.machine().lower() not in {'aarch64', 'arm64', 'x86_64', 'amd64'}:
        raise LocalDataError('This Python requires os.pidfd_open outside ARM64/x86-64')
    libc = ctypes.CDLL(None, use_errno=True)
    function = libc.syscall
    function.restype = ctypes.c_long
    fd = function(ctypes.c_long(434), ctypes.c_int(pid), ctypes.c_uint(0))
    if fd < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return fd


def reconcile(store, keys, account, source, baseline=False):
    storage = account / 'db_storage'
    start = time.monotonic()
    for attempt in range(4):
        try:
            if keys.resolve() != account:
                raise LocalDataError('Active account changed; restart detector to bind the new account')
            path = storage / source
            with open_database(path, keys) as connection:
                records = read_records(connection, source, account.name.rsplit('_', 1)[0])
            # A complete successful snapshot is required before state advances.
            events = store.apply(account.name, source, records, baseline=baseline)
            report('snapshot', source=source, records=len(records), events=len(events),
                   elapsed_ms=round((time.monotonic() - start) * 1000))
            return
        except (OSError, sqlite3.Error, LocalDataError) as error:
            if attempt == 3:
                raise LocalDataError(f'Unreconciled source {source}: {error}') from error
            time.sleep(0.1 * (attempt + 1))


def run(state_dir, duration=None, stream_after=None):
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(state_dir, 0o700)
    keys = AccountKeys(root=os.environ.get('WESKILL_DATA_ROOT'))
    account = keys.resolve()
    storage = account / 'db_storage'
    with ExitStack() as stack:
        lock = stack.enter_context((state_dir / 'detector.lock').open('a'))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store = EventStore(state_dir / 'events.sqlite3')
        stack.callback(store.close)
        cursor = stream_after
        def publish():
            nonlocal cursor
            if cursor is None:
                return
            while batch := store.after(cursor):
                for event in batch:
                    print(json.dumps(event, ensure_ascii=False), flush=True)
                    cursor = event['sequence']
        watch = stack.enter_context(DirectoryNotifications([storage, storage / 'message', storage / 'general']))
        pid_fd = process_fd(keys.token[0])
        stack.callback(os.close, pid_fd)
        sources = inventory(storage) | store.sources(account.name)
        # Watches precede the baseline; writes during it remain queued.
        for source in sorted(sources):
            reconcile(store, keys, account, source, baseline=True)
        publish()
        report('ready', sources=len(sources), mode='inotify_committed_snapshots',
               friend_request_semantics='raw_record_changes_unverified')
        deadline = time.monotonic() + duration if duration is not None else None
        while True:
            remaining = max(0, deadline - time.monotonic()) if deadline else None
            if remaining == 0:
                break
            ready, _, _ = select.select([watch.fileno(), pid_fd], [], [], remaining)
            if pid_fd in ready:
                raise LocalDataError('WeChat process exited; restart after login')
            if not ready:
                break
            batch = watch.read(0)
            # Bounded coalescing: continuous writes cannot postpone reconciliation.
            until = time.monotonic() + 0.15
            while time.monotonic() < until:
                batch.extend(watch.read(max(0, until - time.monotonic())))
            if any(e.invalidated for e in batch):
                raise LocalDataError('Watched directory invalidated; restart to rebuild watches and reconcile')
            if any(e.overflow for e in batch):
                report('gap', reason='inotify_overflow', recovery='full_snapshot_reconciliation')
                dirty = inventory(storage) | store.sources(account.name)
            else:
                dirty = {name for e in batch if e.path is not None
                         if (name := source_name(e.path, storage)) is not None}
            for source in sorted(dirty):
                reconcile(store, keys, account, source)
                publish()
        report('stopped', reason='duration_elapsed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True,
                        help='Private local directory for fingerprints and durable event outbox')
    parser.add_argument('--duration', type=float, help='Stop after this many ready seconds; default runs until interrupted')
    parser.add_argument('--read-after', type=int, help='Read existing outbox events after this sequence; do not attach or monitor')
    parser.add_argument('--limit', type=int, default=100)
    parser.add_argument('--stream-after', type=int, help='Stream committed outbox events after this sequence as JSON lines')
    args = parser.parse_args()
    if args.duration is not None and (not 0 < args.duration < float('inf')):
        parser.error('--duration must be finite and positive')
    if args.limit < 1 or (args.read_after is not None and args.read_after < 0):
        parser.error('limit must be positive and read-after nonnegative')
    if args.stream_after is not None and args.stream_after < 0:
        parser.error('stream-after must be nonnegative')
    if args.read_after is not None:
        path = args.state_dir.resolve() / 'events.sqlite3'
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            for sequence, payload in db.execute('SELECT sequence,payload FROM events WHERE sequence>? ORDER BY sequence LIMIT ?',
                                               (args.read_after, args.limit)):
                print(json.dumps(dict(json.loads(payload), sequence=sequence), ensure_ascii=False))
        return 0
    os.umask(0o077)
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        run(args.state_dir.resolve(), args.duration, args.stream_after)
    except KeyboardInterrupt:
        report('stopped', reason='interrupted')
    except (OSError, sqlite3.Error, LocalDataError) as error:
        report('error', error=str(error), state_advanced_for_failed_source=False)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
