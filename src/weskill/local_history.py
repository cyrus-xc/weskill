"""On-demand local history. No native calls, network requests or background polling."""
from io import BytesIO
import hashlib
import os
import sqlite3
import threading

import zstandard
from .local_database import open_database
from .local_keys import AccountKeys, LocalDataError
from .message_content import parse_share_xml


def decode_content(value):
    if value is None:
        return ''
    if isinstance(value, str):
        return value
    if not isinstance(value, bytes):
        raise LocalDataError('Unsupported local message content storage')
    if value.startswith(b'\x28\xb5\x2f\xfd'):
        with zstandard.ZstdDecompressor().stream_reader(BytesIO(value)) as stream:
            value = stream.read()
    return value.decode('utf-8')


def normalize_message(row, senders, own_id, chat_id):
    sender = senders.get(row['real_sender_id'])
    local_type = row['local_type']
    message = {
        'local_id': row['local_id'],
        'svr_id': str(row['server_id'] & ((1 << 64) - 1)),
        'message_type': local_type & 0xffffffff,
        'message_subtype': local_type >> 32,
        'create_time': row['create_time'],
        'sort_seq': row['sort_seq'],
        'sender_id': sender,
        'direction': 'unknown' if sender is None else ('out' if sender == own_id else 'in'),
        'source': 'local_database',
    }
    try:
        text = decode_content(row['message_content'] or row['compress_content'])
        if chat_id.endswith('@chatroom') and sender and text.startswith(sender + ':\n'):
            text = text[len(sender) + 2:]
        message['content'] = text
        message['content_available'] = True
        if text.lstrip().startswith('<'):
            message['raw_xml'] = text
            if message['message_type'] == 49:
                card = parse_share_xml(text)
                if card:
                    message['share'] = card
                    message['content'] = card.get('title') or card.get('description') or text
    except (UnicodeError, zstandard.ZstdError, LocalDataError):
        message.update(content=None, content_available=False,
                       content_error='Local message body could not be decoded')
    return message


class LocalHistoryReader:
    def __init__(self, keys=None):
        self.keys = keys or AccountKeys(root=os.environ.get('WESKILL_DATA_ROOT'))
        self.lock = threading.RLock()

    def read(self, chat_ids, limit=20, include_xml=False):
        with self.lock:
            account = self.keys.resolve()
            own_id = account.name.rsplit('_', 1)[0]
            storage = account / 'db_storage'
            # Table names are derived from caller-supplied IDs, never SQL input.
            table_to_chat = {'Msg_' + hashlib.md5(c.encode()).hexdigest(): c for c in chat_ids}
            found = {c: [] for c in chat_ids}
            locations = {c: [] for c in chat_ids}
            for path in sorted((storage / 'message').glob('message_*.db')):
                if not path.stem.removeprefix('message_').isdigit():
                    continue
                with open_database(path, self.keys) as connection:
                    tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    selected = tables & table_to_chat.keys()
                    if not selected:
                        continue
                    senders = {r['rowid']: r['user_name'] for r in connection.execute('SELECT rowid,user_name FROM Name2Id')}
                    for table in sorted(selected):
                        chat_id = table_to_chat[table]
                        sql = ('SELECT local_id,server_id,local_type,sort_seq,real_sender_id,create_time,'
                               'message_content,compress_content FROM "' + table + '" '
                               'ORDER BY create_time DESC,sort_seq DESC,local_id DESC')
                        args = ()
                        if limit and limit < 2**63:
                            sql += ' LIMIT ?'
                            args = (limit,)
                        for row in connection.execute(sql, args):
                            message = normalize_message(row, senders, own_id, chat_id)
                            if not include_xml:
                                message.pop('raw_xml', None)
                            message['database'] = path.name
                            found[chat_id].append(message)
                        locations[chat_id].append(path.name)
            sessions = []
            for chat_id in chat_ids:
                # Duplicated rows can coexist in shards. A server ID is the stable
                # identity once assigned; local IDs are scoped to their database.
                unique = {}
                for message in found[chat_id]:
                    key = ('server', message['svr_id']) if message['svr_id'] != '0' else ('local', message['database'], message['local_id'])
                    unique[key] = message
                messages = sorted(unique.values(), key=lambda m: (m['create_time'], m['sort_seq'], m['local_id']))
                if limit:
                    messages = messages[-limit:]
                sessions.append({'chat_id': chat_id, 'messages': messages,
                                 'local_table_found': bool(locations[chat_id]),
                                 'databases': locations[chat_id]})
            return {'status': 'client_success', 'source': 'local_database',
                    'result': {'success': True, 'sessions': sessions}, 'errors': [],
                    'native_fallback': False}


_reader = None
_reader_lock = threading.Lock()


def read_history(chat_ids, limit=20, include_xml=False):
    if (not isinstance(chat_ids, list) or not chat_ids or
            any(not isinstance(x, str) or not x.strip() or '\0' in x for x in chat_ids)):
        raise ValueError('Expected nonempty contact/group IDs')
    if (limit is not None and (type(limit) is not int or limit < 0)) or type(include_xml) is not bool:
        raise ValueError('Expected a nonnegative limit or null and boolean include_xml')
    global _reader
    try:
        with _reader_lock:
            if _reader is None:
                _reader = LocalHistoryReader()
        return _reader.read(chat_ids, limit, include_xml)
    except (OSError, ValueError, sqlite3.Error, LocalDataError) as error:
        # Never return a successful empty history when authentication/snapshot failed.
        return {'status': 'unavailable', 'source': 'local_database', 'result': None,
                'errors': [str(error)], 'native_fallback': False}
