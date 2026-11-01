"""Read-only SQLCipher4 database/WAL snapshots, decoded only in RAM."""
from contextlib import contextmanager
import hashlib
import hmac
from pathlib import Path
import sqlite3
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from .local_keys import LocalDataError

PAGE_SIZE = 4096
RESERVE = 80


def derive_keys(password, salt):
    key = hashlib.pbkdf2_hmac('sha512', password, salt, 256000, 32)
    mac_key = hashlib.pbkdf2_hmac('sha512', key, bytes(x ^ 0x3a for x in salt), 2, 32)
    return key, mac_key


def page_valid(page, number, mac_key):
    if len(page) != PAGE_SIZE:
        return False
    start = 16 if number == 1 else 0
    mac = hmac.new(mac_key, page[start:4032] + struct.pack('<I', number), hashlib.sha512).digest()
    return hmac.compare_digest(mac, page[4032:])


def _signature(path):
    try:
        s = path.stat()
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    except FileNotFoundError:
        return None


def read_snapshot(path):
    path = Path(path)
    wal = Path(str(path) + '-wal')
    before = _signature(path), _signature(wal)
    database = path.read_bytes()
    log = wal.read_bytes() if before[1] is not None else b''
    if before != (_signature(path), _signature(wal)):
        raise LocalDataError('Database/WAL changed during snapshot; request again after the write completes')
    if not database or len(database) % PAGE_SIZE:
        raise LocalDataError('Invalid encrypted database size')
    return database, log


def wal_checksum(data, order, s0=0, s1=0):
    for a, b in struct.iter_unpack(order + 'II', data):
        s0 = (s0 + a + s1) & 0xffffffff
        s1 = (s1 + b + s0) & 0xffffffff
    return s0, s1


def committed_wal(log):
    if not log:
        return {}, None, 0
    if len(log) < 32:
        raise LocalDataError('Incomplete WAL header')
    magic, version, size = struct.unpack_from('>III', log)
    if magic not in (0x377f0682, 0x377f0683) or size != PAGE_SIZE or version != 3007000:
        raise LocalDataError('Unsupported WAL format')
    order = '<' if magic == 0x377f0682 else '>'
    state = wal_checksum(log[:24], order)
    if state != struct.unpack_from('>II', log, 24):
        raise LocalDataError('WAL header checksum mismatch')
    pending, committed, database_size, commits = {}, {}, None, 0
    for offset in range(32, len(log) - 4119, 4120):
        header, page = log[offset:offset + 24], log[offset + 24:offset + 4120]
        number, size = struct.unpack_from('>II', header)
        if not number or header[8:16] != log[16:24]:
            break
        next_state = wal_checksum(header[:8] + page, order, *state)
        if next_state != struct.unpack_from('>II', header, 16):
            break
        state = next_state
        pending[number] = page
        if size:
            committed = dict(pending)
            database_size = size
            commits += 1
    return committed, database_size, commits


def decode_snapshot(database, log, key, mac_key):
    pages, count, commits = committed_wal(log)
    count = count if count is not None else len(database) // PAGE_SIZE
    # Reject malformed page counts before allocating an image from untrusted input.
    if count < 1 or count > len(database) // PAGE_SIZE + len(pages):
        raise LocalDataError('WAL commit page count exceeds available pages')
    image = bytearray(count * PAGE_SIZE)
    for number in range(1, count + 1):
        page = pages.get(number, database[(number - 1) * PAGE_SIZE:number * PAGE_SIZE])
        if not page_valid(page, number, mac_key):
            raise LocalDataError('Encrypted database page authentication failed')
        if number == 1 and page[:16] != database[:16]:
            raise LocalDataError('WAL and database salts differ')
        start = 16 if number == 1 else 0
        decryptor = Cipher(algorithms.AES(key), modes.CBC(page[4016:4032])).decryptor()
        body = decryptor.update(page[start:4016]) + decryptor.finalize()
        clear = (b'SQLite format 3\0' if number == 1 else b'') + body + bytes(RESERVE)
        image[(number - 1) * PAGE_SIZE:number * PAGE_SIZE] = clear
    if image[20] != RESERVE or image[16:18] != b'\x10\x00':
        raise LocalDataError('Decrypted SQLite header does not match the recorded format')
    # WAL is already merged. Normalize only the RAM image to standalone mode.
    image[18:20] = b'\x01\x01'
    return bytes(image), commits


@contextmanager
def open_database(path, keys):
    database, log = read_snapshot(path)
    key, mac_key = keys.for_salt(database[:16])
    image, _ = decode_snapshot(database, log, key, mac_key)
    connection = sqlite3.connect(':memory:')
    try:
        connection.deserialize(image)
        connection.execute('PRAGMA query_only=ON')
        connection.execute('PRAGMA trusted_schema=OFF')
        connection.row_factory = sqlite3.Row
        yield connection
    finally:
        connection.close()
