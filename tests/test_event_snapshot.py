import hashlib
import sqlite3
import unittest

from weskill.event_snapshot import read_records
from weskill.local_keys import LocalDataError


class EventSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.chat = 'sample@chatroom'
        self.table = 'Msg_' + hashlib.md5(self.chat.encode()).hexdigest()
        self.db.execute('CREATE TABLE Name2Id(user_name TEXT PRIMARY KEY)')
        self.db.executemany('INSERT INTO Name2Id VALUES (?)',
                            [(self.chat,), ('sender',), ('own',)])
        self.db.execute('CREATE TABLE "' + self.table + '"('
                        'local_id INTEGER PRIMARY KEY,server_id INTEGER,'
                        'local_type INTEGER,sort_seq INTEGER,real_sender_id INTEGER,'
                        'create_time INTEGER,message_content,compress_content,'
                        'status INTEGER,upload_status INTEGER,download_status INTEGER,'
                        'server_seq INTEGER,origin_source INTEGER,packed_info_data BLOB)')

    def insert(self, local_id=1, server_id=0, sender=2):
        self.db.execute('INSERT INTO "' + self.table + '" VALUES '
                        '(?,?,1,?, ?,100,?,NULL,0,0,0,0,0,?)',
                        (local_id, server_id, local_id, sender,
                         'sender:\nhello', b'opaque-private'))

    def read(self):
        return read_records(self.db, 'message/message_0.db', 'own')

    def test_all_rows_same_timestamp_and_group_mapping(self):
        self.insert()
        self.insert(2, 123)
        records = self.read()
        self.assertEqual(len(records), 2)
        record = records[self.table + ':1']
        self.assertEqual(record['chat_id'], self.chat)
        self.assertEqual(record['content'], 'hello')
        self.assertEqual(record['direction'], 'in')
        self.assertNotIn('packed_info_data', record)

    def test_server_assignment_and_opaque_change_keep_row_identity(self):
        self.insert()
        first = self.read()
        self.db.execute('UPDATE "' + self.table + '" SET server_id=789')
        assigned = self.read()
        self.assertEqual(first.keys(), assigned.keys())
        key = next(iter(first))
        self.assertNotEqual(first[key]['row_hash'], assigned[key]['row_hash'])
        self.assertEqual(assigned[key]['svr_id'], '789')
        self.db.execute('UPDATE "' + self.table + '" SET packed_info_data=?', (b'changed',))
        self.assertNotEqual(assigned[key]['row_hash'], self.read()[key]['row_hash'])

    def test_content_update_and_outgoing(self):
        self.insert(sender=3)
        first = self.read()
        self.db.execute('UPDATE "' + self.table + '" SET message_content=?', ('new',))
        record = next(iter(self.read().values()))
        self.assertEqual(record['direction'], 'out')
        self.assertEqual(record['content'], 'new')
        self.assertNotEqual(record['row_hash'], next(iter(first.values()))['row_hash'])

    def test_unmapped_table_and_missing_schema_are_errors(self):
        self.db.execute('DELETE FROM Name2Id WHERE user_name=?', (self.chat,))
        with self.assertRaisesRegex(LocalDataError, 'Unmapped'):
            self.read()
        self.db.execute('DROP TABLE Name2Id')
        with self.assertRaisesRegex(LocalDataError, 'schema'):
            self.read()

    def test_reserved_empty_name_slots_do_not_hide_unmapped_tables(self):
        self.db.executemany('INSERT INTO Name2Id VALUES (?)', [(None,), ('',)])
        self.insert()
        self.assertEqual(len(self.read()), 1)
        self.db.execute('DELETE FROM Name2Id WHERE user_name=?', (self.chat,))
        with self.assertRaisesRegex(LocalDataError, 'Unmapped'):
            self.read()

    def test_non_string_name_slot_fails(self):
        self.db.execute('INSERT INTO Name2Id VALUES (?)', (b'not-text',))
        with self.assertRaisesRegex(LocalDataError, 'Invalid Name2Id'):
            self.read()

    def test_only_selected_database_paths(self):
        for path in ('message/biz_message_0.db', 'message/message_fts.db',
                     '../message/message_0.db', 'contact/contact.db'):
            with self.subTest(path=path), self.assertRaises(LocalDataError):
                read_records(self.db, path, 'own')

    def test_friend_raw_types_and_private_fields(self):
        self.db.execute('CREATE TABLE FMessageTable(user_name_ TEXT,type_ INTEGER,'
                        'timestamp_ INTEGER,encrypt_user_name_ TEXT,content_ TEXT,'
                        'is_sender_ INTEGER,ticket_ TEXT,scene_ INTEGER,'
                        'fmessage_detail_buf_ TEXT,remark_ TEXT,label_ids_ TEXT)')
        self.db.execute('INSERT INTO FMessageTable VALUES '
                        "('new-person',987,100,'encrypted','hello',7,'ticket',42,'details','','')")
        result = read_records(self.db, 'general/general.db', 'own')
        record = result['FMessageTable:1']
        self.assertEqual(record['kind'], 'friend_request_record')
        self.assertEqual(record['type'], 987)
        self.assertEqual(record['is_sender'], 7)
        self.assertNotIn('status', record)
        self.assertNotIn('ticket_', record)
        self.assertNotIn('encrypted', repr(record))
        self.assertNotIn('details', repr(record))
        self.db.execute("UPDATE FMessageTable SET ticket_='new-ticket'")
        after = read_records(self.db, 'general/general.db', 'own')
        self.assertNotEqual(record['row_hash'], after['FMessageTable:1']['row_hash'])
        self.db.execute("UPDATE FMessageTable SET fmessage_detail_buf_=CAST(x'ff0080' AS TEXT)")
        binary = read_records(self.db, 'general/general.db', 'own')
        self.assertNotEqual(after['FMessageTable:1']['row_hash'], binary['FMessageTable:1']['row_hash'])

    def test_missing_friend_table_is_not_successful_empty(self):
        with self.assertRaisesRegex(LocalDataError, 'schema'):
            read_records(self.db, 'general/general.db', 'own')


if __name__ == '__main__':
    unittest.main()
