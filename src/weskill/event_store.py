"""Transactional snapshot differences and replayable, local event outbox."""
import hashlib
import json
import sqlite3
import time


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


class EventStore:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS sources (
              account TEXT, source TEXT, PRIMARY KEY(account,source));
            CREATE TABLE IF NOT EXISTS records (
              account TEXT, source TEXT, identity TEXT, digest TEXT, locator TEXT,
              PRIMARY KEY(account,source,identity));
            CREATE TABLE IF NOT EXISTS events (
              sequence INTEGER PRIMARY KEY AUTOINCREMENT, observed_at REAL, payload TEXT);
        ''')

    def apply(self, account, source, records, *, baseline=False):
        """Advance state and enqueue changes together, or roll both back.

        Initial startup baselines suppress historical records. New sources while
        running and resumed sources emit observed differences, not receipt times.
        """
        events = []
        with self.db:
            known = self.db.execute('SELECT 1 FROM sources WHERE account=? AND source=?',
                                    (account, source)).fetchone()
            old = {r[0]: (r[1], json.loads(r[2])) for r in self.db.execute(
                'SELECT identity,digest,locator FROM records WHERE account=? AND source=?',
                (account, source))}
            for identity, record in records.items():
                digest = hashlib.sha256(canonical(record).encode()).hexdigest()
                previous = old.pop(identity, None)
                if previous and previous[0] == digest:
                    continue
                locator = {k: record[k] for k in ('kind', 'chat_id', 'local_id', 'svr_id', 'user_name') if k in record}
                self.db.execute('INSERT OR REPLACE INTO records VALUES(?,?,?,?,?)',
                                (account, source, identity, digest, canonical(locator)))
                if known or not baseline:
                    events.append(dict(operation='update' if previous else 'insert',
                                       identity=identity, record=record))
            for identity, (_, locator) in old.items():
                self.db.execute('DELETE FROM records WHERE account=? AND source=? AND identity=?',
                                (account, source, identity))
                events.append(dict(operation='delete', identity=identity, record=locator))
            self.db.execute('INSERT OR IGNORE INTO sources VALUES(?,?)', (account, source))
            now = time.time()
            for event in events:
                event.update(account=account, source=source, observed_at=now,
                             semantics='committed_snapshot_difference')
                cursor = self.db.execute('INSERT INTO events(observed_at,payload) VALUES(?,?)',
                                         (now, canonical(event)))
                event['sequence'] = cursor.lastrowid
        return events

    def after(self, sequence=0, limit=100):
        return [dict(json.loads(payload), sequence=seq) for seq, payload in self.db.execute(
            'SELECT sequence,payload FROM events WHERE sequence>? ORDER BY sequence LIMIT ?',
            (sequence, limit))]

    def sources(self, account):
        return {row[0] for row in self.db.execute('SELECT source FROM sources WHERE account=?', (account,))}

    def close(self):
        self.db.close()
