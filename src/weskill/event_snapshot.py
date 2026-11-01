"""Business records from an already authenticated, committed RAM snapshot.

These are stored states, not a reconstruction of every intermediate operation.
Friend request type codes remain raw until controlled samples establish meaning.
"""
import base64
import hashlib
import json
from pathlib import PurePosixPath
import re
import sqlite3

from .local_history import normalize_message
from .local_keys import LocalDataError


MESSAGE_COLUMNS = {
    'local_id', 'server_id', 'local_type', 'sort_seq', 'real_sender_id',
    'create_time', 'message_content', 'compress_content', 'status',
    'upload_status', 'download_status', 'server_seq', 'origin_source',
}
FRIEND_COLUMNS = {
    'user_name_', 'type_', 'timestamp_', 'encrypt_user_name_', 'content_',
    'is_sender_', 'ticket_', 'scene_', 'fmessage_detail_buf_', 'remark_',
    'label_ids_',
}


def _rows(connection, query):
    cursor = connection.execute(query)
    names = [item[0] for item in cursor.description]
    for row in cursor:
        yield dict(zip(names, row))


def _require(connection, table, columns):
    actual = {r[1] for r in connection.execute('PRAGMA table_info("' + table + '")')}
    if not columns <= actual:
        raise LocalDataError('Unsupported snapshot schema: ' + table +
                             ' missing ' + ', '.join(sorted(columns - actual)))


def _row_hash(row):
    # Include SQLite value types and all columns, including opaque fields, without
    # returning their contents. A changed packed field must not disappear silently.
    typed = []
    for key, value in sorted(row.items()):
        if isinstance(value, bytes):
            value = ['blob', base64.b64encode(value).decode('ascii')]
        else:
            value = [type(value).__name__, value]
        typed.append([key, value])
    encoded = json.dumps(typed, ensure_ascii=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def read_records(connection, relative_path, own_id):
    """Return complete shard state keyed by table/local row identity.

    The caller scopes keys by account and database. Server ID assignment updates
    the same record. Missing schemas/mappings fail the whole snapshot so they
    cannot accidentally become deletion events. No target queries are executed.
    """
    path = PurePosixPath(relative_path).as_posix()
    try:
        if re.fullmatch(r'message/message_[0-9]+\.db', path):
            return _message_records(connection, own_id)
        if path == 'general/general.db':
            return _friend_records(connection)
    except sqlite3.Error as error:
        raise LocalDataError('Snapshot query failed: ' + str(error)) from error
    raise LocalDataError('Unsupported event database: ' + path)


def _message_records(connection, own_id):
    _require(connection, 'Name2Id', {'user_name'})
    senders = {}
    table_to_chat = {}
    for row in _rows(connection, 'SELECT rowid,user_name FROM Name2Id'):
        name = row['user_name']
        # The client retains empty/null Name2Id slots. They map no chat table;
        # table coverage is checked separately below rather than dropping rows.
        if name is None or name == '':
            continue
        if not isinstance(name, str):
            raise LocalDataError('Invalid Name2Id user_name in snapshot')
        senders[row['rowid']] = name
        table_to_chat['Msg_' + hashlib.md5(name.encode()).hexdigest()] = name
    tables = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        if row[0].startswith('Msg_')]
    records = {}
    for table in tables:
        if not re.fullmatch(r'Msg_[0-9a-f]{32}', table) or table not in table_to_chat:
            raise LocalDataError('Unmapped message table: ' + table)
        _require(connection, table, MESSAGE_COLUMNS)
        chat_id = table_to_chat[table]
        for row in _rows(connection, 'SELECT * FROM "' + table + '"'):
            try:
                message = normalize_message(row, senders, own_id, chat_id)
            except (TypeError, ValueError, OverflowError) as error:
                raise LocalDataError('Invalid message fields in ' + table) from error
            message.pop('raw_xml', None)
            message.update(kind='message', chat_id=chat_id, row_hash=_row_hash(row))
            for column in ('status', 'upload_status', 'download_status',
                           'server_seq', 'origin_source'):
                message[column] = row[column]
            key = table + ':' + str(row['local_id'])
            if key in records:
                raise LocalDataError('Duplicate message row identity in ' + table)
            records[key] = message
    return records


def _friend_records(connection):
    _require(connection, 'FMessageTable', FRIEND_COLUMNS)
    records = {}
    # WeChat declares the protobuf detail buffer TEXT but stores arbitrary bytes.
    columns = []
    for info in connection.execute('PRAGMA table_info(FMessageTable)'):
        name = '"' + info[1].replace('"', '""') + '"'
        columns.append('CAST(' + name + ' AS BLOB) AS ' + name if info[1] == 'fmessage_detail_buf_' else name)
    for row in _rows(connection, 'SELECT rowid AS detector_rowid,' + ','.join(columns) + ' FROM FMessageTable'):
        row_id = row.pop('detector_rowid')
        record = {'kind': 'friend_request_record', 'row_id': row_id,
                  'chat_id': row['user_name_'], 'row_hash': _row_hash(row),
                  'source': 'local_database'}
        for column in ('type', 'timestamp', 'content', 'is_sender', 'scene',
                       'remark', 'label_ids'):
            record[column] = row[column + '_']
        records['FMessageTable:' + str(row_id)] = record
    return records
