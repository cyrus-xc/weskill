"""Read the recorded Linux client's account password without executing target code.

Offsets are for the exact researched binary. Passwords live only in this process;
this module never changes ptrace settings, writes /proc, or installs hooks.
"""
from pathlib import Path
import hashlib
import os
import struct

from elftools.elf.elffile import ELFFile
from .targets import target_for_digest
from .identity import discover_client_pid


class LocalDataError(RuntimeError):
    """A local read could not establish valid data; never fall back to native calls."""


def process_identity(pid):
    proc = Path('/proc') / str(pid)
    try:
        if os.readlink(proc / 'exe') != '/opt/wechat/wechat':
            raise LocalDataError('Expected the installed WeChat main process')
        start = proc.joinpath('stat').read_text().rsplit(')', 1)[1].split()[19]
    except OSError as error:
        raise LocalDataError('WeChat process is unavailable; start/login first') from error
    return pid, start


def active_account(pid, root):
    """Open file paths identify the active account without reading client memory."""
    accounts = set()
    for fd in (Path('/proc') / str(pid) / 'fd').iterdir():
        try:
            path = Path(os.readlink(fd))
            relative = path.relative_to(root)
            if len(relative.parts) >= 3 and relative.parts[1] == 'db_storage':
                accounts.add(root / relative.parts[0])
        except (OSError, ValueError):
            continue
    if len(accounts) > 1:
        raise LocalDataError('Multiple account database directories are open')
    return next(iter(accounts), None)


def read_password(pid):
    token = process_identity(pid)
    exe = Path('/proc') / str(pid) / 'exe'
    # Offsets on another build can point at unrelated private memory. Reject it.
    with exe.open('rb') as stream:
        target = target_for_digest(hashlib.file_digest(stream, 'sha256').hexdigest())
        if target is None:
            raise LocalDataError('Local password acquisition is unsupported on this client build')
        stream.seek(0)
        elf = ELFFile(stream)
        if elf['e_machine'] != target['machine']:
            raise LocalDataError('Local password layout does not match client architecture')
        mask = bytearray()
        for va, length in target['mask_chunks']:
            for segment in elf.iter_segments():
                if (segment['p_type'] == 'PT_LOAD' and segment['p_vaddr'] <= va
                        and va + length <= segment['p_vaddr'] + segment['p_filesz']):
                    stream.seek(segment['p_offset'] + va - segment['p_vaddr'])
                    mask.extend(stream.read(length))
                    break
        if len(mask) != 32:
            raise LocalDataError('Password mask layout is unavailable')
    regions = []
    base = None
    for line in (Path('/proc') / str(pid) / 'maps').read_text().splitlines():
        fields = line.split()
        low, high = (int(x, 16) for x in fields[0].split('-'))
        regions.append((low, high, fields[1]))
        if len(fields) > 5 and fields[-1] == '/opt/wechat/wechat' and int(fields[2], 16) == 0:
            base = low
    if base is None:
        raise LocalDataError('Client load address is unavailable')
    try:
        fd = os.open(Path('/proc') / str(pid) / 'mem', os.O_RDONLY)
    except PermissionError as error:
        raise LocalDataError('Read-only process memory access denied; no permission settings were changed') from error
    try:
        def read(address, length):
            if not any(lo <= address and address + length <= hi and 'r' in perm
                       for lo, hi, perm in regions):
                raise LocalDataError('Account field is outside readable mappings')
            data = os.pread(fd, length, address)
            if len(data) != length:
                raise LocalDataError('Incomplete account field read')
            return data

        def pointer(address):
            return struct.unpack('<Q', read(address, 8))[0]

        service = pointer(base + target['app'])
        if pointer(service) != base + target['app_vtable']:
            raise LocalDataError('Unexpected account service layout')
        account = pointer(service + 0x68)
        if pointer(account) != base + target['account_vtable']:
            raise LocalDataError('Unexpected account object layout')
        field = account + 0x258
        header = read(field, 24)
        length = struct.unpack_from('<Q', header, 8)[0] if header[0] & 1 else header[0] >> 1
        if length != 32:
            raise LocalDataError('Logged-in account password is not ready')
        address = struct.unpack_from('<Q', header, 16)[0] if header[0] & 1 else field + 1
        masked = read(address, length)
        if header != read(field, 24) or token != process_identity(pid):
            raise LocalDataError('Account changed during password read')
        return bytes(value ^ mask[i % 32] for i, value in enumerate(masked))
    finally:
        os.close(fd)


class AccountKeys:
    """Keep one active account's password and salt-derived keys in RAM."""
    def __init__(self, root=None, pid=None):
        self.root = Path(root or Path.home() / 'Documents/xwechat_files').resolve()
        self.pid = pid
        self.token = None
        self.account_dir = None
        self.password = None
        self.derived = {}

    def resolve(self):
        from .local_database import derive_keys, page_valid
        pid = self.pid or discover_client_pid()
        token = process_identity(pid)
        observed = active_account(pid, self.root)
        if self.token == token and (observed is None or observed == self.account_dir):
            return self.account_dir
        self.password = None
        self.derived.clear()
        self.token = None
        password = read_password(pid)
        candidates = [observed] if observed else sorted(self.root.glob('wxid_*'))
        matches = []
        for directory in candidates:
            path = directory / 'db_storage/contact/contact.db'
            if not path.is_file():
                continue
            with path.open('rb') as stream:
                page = stream.read(4096)
            if len(page) == 4096:
                keys = derive_keys(password, page[:16])
                if page_valid(page, 1, keys[1]):
                    matches.append(directory)
                    self.derived[page[:16]] = keys
        if len(matches) != 1:
            self.derived.clear()
            raise LocalDataError('Password did not identify exactly one local account database')
        self.token, self.account_dir, self.password = token, matches[0], password
        return self.account_dir

    def for_salt(self, salt):
        from .local_database import derive_keys
        if salt not in self.derived:
            self.derived[salt] = derive_keys(self.password, salt)
        return self.derived[salt]
