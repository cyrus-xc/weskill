from contextlib import contextmanager
import hashlib
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import zstandard
from weskill.local_history import LocalHistoryReader, decode_content, read_history
from weskill.service_client import ServiceBackend
from weskill.backend import ExperimentalBackend
from weskill.local_keys import AccountKeys

CARD='<msg><appmsg><type>5</type><title>测试分享</title><url>https://www.xiaohongshu.com/test</url></appmsg></msg>'


class LocalHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.account = Path(self.tmp.name) / 'wxid_fixture_abcd'
        directory = self.account / 'db_storage/message'
        directory.mkdir(parents=True)
        self.connections = {}
        self.chat = 'fixture-contact'
        self.table = 'Msg_' + hashlib.md5(self.chat.encode()).hexdigest()
        for i in range(2):
            path = directory / ('message_' + str(i) + '.db');path.touch()
            c = sqlite3.connect(':memory:');c.row_factory = sqlite3.Row
            c.execute('create table Name2Id(user_name text,is_session integer)')
            c.executemany('insert into Name2Id values (?,0)', [('wxid_fixture',), (self.chat,)])
            c.execute('create table "' + self.table + '"(local_id integer, server_id integer,local_type integer,sort_seq integer,real_sender_id integer,create_time integer,message_content,compress_content)')
            self.connections[path] = c;self.addCleanup(c.close)
        class Keys:
            def resolve(inner):return self.account
        self.reader = LocalHistoryReader(Keys())
        @contextmanager
        def open_fixture(path, keys):yield self.connections[path]
        self.patch = patch('weskill.local_history.open_database', side_effect=open_fixture)
        self.patch.start();self.addCleanup(self.patch.stop)

    def insert(self, shard, local, server, when, content, kind=1, sender=2):
        c = next(c for p, c in self.connections.items() if p.name == 'message_' + str(shard) + '.db')
        c.execute('insert into "' + self.table + '" values (?,?,?,?,?,?,?,?)', (local, server, kind, local, sender, when, content, ''))

    def test_limit_all_and_cross_shard_order_and_deduplication(self):
        for i in range(30):self.insert(i % 2, i, i + 1, 100 + i, str(i))
        self.insert(1, 100, 1, 100, '0')
        for limit, expected in [(20,20),(2,2),(500,30),(2**80,30),(0,30),(None,30)]:
            messages = self.reader.read([self.chat],limit)['result']['sessions'][0]['messages']
            self.assertEqual(len(messages), expected)
            self.assertEqual(messages[-1]['content'], '29')
        self.assertEqual(self.reader.read(['missing'])['result']['sessions'][0]['local_table_found'], False)

    def test_zstd_share_ids_and_direction(self):
        compressed = zstandard.ZstdCompressor().compress(CARD.encode())
        self.insert(0,1,-1,100,compressed,(57 << 32) | 49,1)
        message = self.reader.read([self.chat])['result']['sessions'][0]['messages'][0]
        self.assertEqual(message['svr_id'], '18446744073709551615')
        self.assertEqual(message['direction'],'out')
        self.assertEqual(message['message_subtype'],57)
        self.assertEqual(message['share']['title'],'测试分享')
        self.assertNotIn('raw_xml',message)
        self.assertEqual(self.reader.read([self.chat],include_xml=True)['result']['sessions'][0]['messages'][0]['raw_xml'],CARD)

    def test_undecodable_body_is_explicit_not_empty_success(self):
        self.insert(0,1,1,100,b'\xff')
        message = self.reader.read([self.chat])['result']['sessions'][0]['messages'][0]
        self.assertFalse(message['content_available'])
        self.assertIsNone(message['content'])

    def test_history_never_starts_service_or_submits_native_queries(self):
        service = ServiceBackend(None,Path(self.tmp.name)/'unused.so',Path(self.tmp.name)/'state')
        with patch('weskill.local_history._reader',self.reader), patch.object(service,'_call',side_effect=AssertionError('Native service used')):
            self.assertEqual(service.get_messages([self.chat])['status'],'client_success')
        native = ExperimentalBackend(123,Path(self.tmp.name)/'unused.so',Path(self.tmp.name)/'native')
        with patch('weskill.local_history._reader',self.reader), patch.object(native,'_run',side_effect=AssertionError('Native history submitted')):
            self.assertEqual(native.get_messages([self.chat])['source'],'local_database')

    def test_snapshot_error_never_becomes_success(self):
        with patch('weskill.local_history._reader',self.reader), patch.object(self.reader,'read',side_effect=PermissionError('denied')):
            result = read_history([self.chat])
        self.assertEqual(result['status'],'unavailable')
        self.assertIsNone(result['result'])
        self.assertFalse(result['native_fallback'])

    def test_input_semantics(self):
        for args in [([],20,False),(['a'],-1,False),(['a'],True,False),(['a'],20,1)]:
            with self.assertRaises(ValueError):read_history(*args)

    def test_password_is_not_reacquired_for_unchanged_process_and_account(self):
        keys=AccountKeys(root=self.account.parent,pid=123)
        keys.token=(123,'start');keys.account_dir=self.account;keys.password=b'fixture'
        with patch('weskill.local_keys.process_identity',return_value=keys.token),patch('weskill.local_keys.active_account',return_value=self.account),patch('weskill.local_keys.read_password',side_effect=AssertionError('Repeated memory read')):
            self.assertEqual(keys.resolve(),self.account)
