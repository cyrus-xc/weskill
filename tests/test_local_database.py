import hashlib
import hmac
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from weskill.local_database import (decode_snapshot, derive_keys, open_database,
                                    wal_checksum, committed_wal)
from weskill.local_keys import LocalDataError


def empty_page(version=1):
    c = sqlite3.connect(':memory:')
    c.execute('PRAGMA page_size=4096')
    c.execute('PRAGMA user_version=1')
    raw = bytearray(c.serialize())
    c.close()
    raw[20] = 80
    raw[105:107] = struct.pack('>H', 4016)
    raw[60:64] = struct.pack('>I', version)
    return bytes(raw)


def encrypt_page(clear, salt, key, mac_key):
    iv = bytes(range(16))
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    page = salt + cipher.update(clear[16:4016]) + cipher.finalize() + iv
    return page + hmac.new(mac_key, page[16:] + struct.pack('<I', 1), hashlib.sha512).digest()


def make_wal(frames):
    salts = b'testsalt'
    header = struct.pack('>IIII', 0x377f0682, 3007000, 4096, 0) + salts
    state = wal_checksum(header, '<')
    log = header + struct.pack('>II', *state)
    for number, commit, page in frames:
        prefix = struct.pack('>II', number, commit)
        state = wal_checksum(prefix + page, '<', *state)
        log += prefix + salts + struct.pack('>II', *state) + page
    return log


class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.salt = bytes(range(16))
        cls.keys = derive_keys(b'fixture-password-only', cls.salt)
        cls.base = encrypt_page(empty_page(), cls.salt, *cls.keys)
        cls.new = encrypt_page(empty_page(7), cls.salt, *cls.keys)

    def test_decrypted_sqlite_and_source_files_are_read_only(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.db'
            path.write_bytes(self.base)
            class Keys:
                def for_salt(inner, salt):
                    self.assertEqual(salt, self.salt)
                    return self.keys
            with open_database(path, Keys()) as c:
                self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0], 'ok')
                with self.assertRaises(sqlite3.OperationalError):
                    c.execute('CREATE TABLE forbidden(id)')
            self.assertEqual(path.read_bytes(), self.base)
            self.assertEqual([p.name for p in Path(directory).iterdir()], ['fixture.db'])

    def test_last_committed_wal_wins_and_uncommitted_tail_is_ignored(self):
        log = make_wal([(1, 1, self.new), (1, 0, self.base)])
        image, commits = decode_snapshot(self.base, log, *self.keys)
        self.assertEqual(commits, 1)
        c = sqlite3.connect(':memory:');c.deserialize(image)
        self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], 7)
        c.close()
        broken = bytearray(log);broken[-1] ^= 1
        self.assertEqual(decode_snapshot(self.base, bytes(broken), *self.keys)[0], image)
        self.assertEqual(decode_snapshot(self.base, log[:-10], *self.keys)[0], image)

    def test_corrupt_database_is_rejected(self):
        page = bytearray(self.base);page[100] ^= 1
        with self.assertRaisesRegex(LocalDataError, 'authentication'):
            decode_snapshot(bytes(page), b'', *self.keys)

    def test_wrong_key_is_rejected(self):
        with self.assertRaises(LocalDataError):
            decode_snapshot(self.base, b'', *derive_keys(b'wrong', self.salt))

    def test_invalid_wal_header_is_not_silently_ignored(self):
        with self.assertRaises(LocalDataError):
            committed_wal(b'broken')
