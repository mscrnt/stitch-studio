"""Ravelry discovery through the API, on an installation that the app made at schema 38 and then upgraded.

Ravelry itself is never asked: client.fetch, or the opener below it, answers with invented pages."""
import io
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from app.db import upgrade

# An actual schema 38 installation, made with the released upgrade bytes.
available = upgrade.available
upgrade.available = lambda: [item for item in available() if item.version <= 38]
from app.main import app   # noqa: E402
from app.core import foundation   # noqa: E402
from app.core.database import database   # noqa: E402
from app.core.paths import DATA_ROOT, DB_PATH   # noqa: E402
from app.ravelry import client, secrets, service   # noqa: E402
from project_scenarios import Household   # noqa: E402
from test_ravelry import PRIVATE, response   # noqa: E402

PASSWORD = 'invented-app-password'


def fingerprint(conn):
    return {row[0]: (conn.execute('SELECT sql FROM sqlite_master WHERE name=?', (row[0],)).fetchone()[0],
                     sorted(tuple(item) for item in conn.execute('SELECT * FROM "' + row[0] + '"')))
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('schema_migrations','sqlite_sequence')")}


class Scenarios(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()   # a household with records, made by the app at schema 38
        with database() as conn:
            before = fingerprint(conn)
            assert conn.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 38
        upgrade.available = available
        real_apply = upgrade.Upgrade.apply

        def interrupted(item, conn, snapshots):
            if item.version == 39:
                raise OSError('invented interruption')
            return real_apply(item, conn, snapshots)
        try:
            with mock.patch.object(upgrade.Upgrade, 'apply', interrupted):
                upgrade.start(foundation.init_db)
        except upgrade.UpgradeError:
            pass
        else:
            raise AssertionError('the interrupted upgrade was not noticed')
        with database() as conn:
            assert fingerprint(conn) == before, 'an interrupted upgrade left something behind'
            assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'ravelry_%'").fetchone()
            assert conn.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 38
        upgrade.start(foundation.init_db)
        with database() as conn:
            after = fingerprint(conn)
            assert {name: value for name, value in after.items() if name in before} == before, 'old records or tables changed'
            assert sorted(after.keys() - before.keys()) == ['ravelry_metadata_cache', 'ravelry_settings']
            assert conn.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] == 39
            assert tuple(conn.execute('SELECT enabled,username,credentials,ttl_seconds FROM ravelry_settings').fetchone()) == (0, '', '', 900)

    def setUp(self):
        with database(write=True) as conn:
            conn.execute("UPDATE ravelry_settings SET enabled=0,username='',credentials='',retry_until=0,ttl_seconds=900,version=version+1")
            conn.execute('DELETE FROM ravelry_metadata_cache')
            conn.execute('UPDATE users SET disabled_at=NULL')

    # helpers
    def settings(self):
        return self.ok(self.admin.get('/api/admin/integrations/ravelry'))

    def save(self, client_=None, **more):
        data = {'version': self.settings()['version'], 'enabled': True, 'username': 'invented-readonly', 'password': PASSWORD,
                'ttl_minutes': 15, **more}
        return (client_ or self.admin).put('/api/admin/integrations/ravelry', json=data)

    def configure(self, **more):
        return self.ok(self.save(**more))

    def search(self, who=None, **query):
        return (who or self.ana).post('/api/integrations/ravelry/search', json={'kind': 'patterns', 'query': 'scarf', 'page': 1, **query})

    def opened(self, row):
        """A kept page as only this installation can read it."""
        return json.loads(secrets.open_entry(row['payload'], row['key'], row['generation']))

    def dump(self):
        with database() as conn:
            return '\n'.join(conn.iterdump())

    def answer(self, kind='patterns', **headers):
        return 200, client.project(kind, response(kind)), headers or {'ETag': '"v1"', 'Cache-Control': 'max-age=60'}

    def stored(self):
        with database() as conn:
            return conn.execute('SELECT credentials FROM ravelry_settings').fetchone()[0]

    def kept(self):
        with database() as conn:
            return [dict(row) for row in conn.execute('SELECT * FROM ravelry_metadata_cache ORDER BY checked_at')]

    def expire(self):
        with database(write=True) as conn:
            conn.execute('UPDATE ravelry_metadata_cache SET expires_at=0')

    # who may do what, and what never leaves the server
    def test_permissions_and_what_is_never_shown(self):
        for response_ in (self.ana.get('/api/admin/integrations/ravelry'), self.ben.put('/api/admin/integrations/ravelry', json={}),
                          self.ana.post('/api/admin/integrations/ravelry/test'), self.ana.delete('/api/admin/integrations/ravelry/cache')):
            self.assertEqual(response_.status_code, 403)
        from fastapi.testclient import TestClient
        self.assertEqual(TestClient(app).get('/api/integrations/ravelry').status_code, 401)
        self.assertIn(TestClient(app).post('/api/integrations/ravelry/search', json={'kind': 'patterns', 'query': 'x', 'page': 1}).status_code, (401, 403))
        self.assertEqual(self.ana.get('/api/integrations/ravelry/search', params={'query': 'x'}).status_code, 405, 'never in an address')
        self.refused(self.search(), 409, 'ravelry_not_connected')
        self.assertEqual(self.ok(self.ana.get('/api/integrations/ravelry')), {'enabled': False})
        saved = self.configure()
        self.assertEqual(saved | {'version': 0}, {'version': 0, 'enabled': True, 'username': 'invented-readonly', 'credentials_set': True, 'ttl_minutes': 15})
        self.assertEqual(self.ok(self.ana.get('/api/integrations/ravelry')), {'enabled': True})
        with mock.patch.object(client, 'fetch', return_value=self.answer()):
            found = self.search()
            self.ok(found)
            self.assertEqual(found.headers['cache-control'], 'no-store', 'browsers and proxies keep nothing')
            self.ok(self.admin.post('/api/admin/integrations/ravelry/test'))
        self.assertEqual(self.admin.get('/api/admin/integrations/ravelry').headers['cache-control'], 'no-store')
        with database() as conn:
            stored = conn.execute('SELECT credentials FROM ravelry_settings').fetchone()[0]
            logged = json.dumps([list(row) for row in conn.execute("SELECT action,metadata_json FROM user_action_log WHERE action LIKE 'ravelry%'")])
        self.assertNotIn(PASSWORD, stored)
        self.assertTrue(stored.startswith('v1.'))
        self.assertEqual(secrets.open_secret(stored, 'invented-readonly'), PASSWORD)
        self.assertIn('ravelry_settings_changed', logged)
        for text in (json.dumps(saved), logged, *(path.read_text(errors='replace') for path in Path(os.environ['KNITTING_LOG_DIR']).rglob('*') if path.is_file())):
            self.assertNotIn(PASSWORD, text)
            self.assertNotIn(stored, text)
        self.refused(self.admin.put('/api/admin/integrations/ravelry', json={'version': 1, 'enabled': False, 'username': '', 'ttl_minutes': 15}),
                     409, 'ravelry_settings_changed')

    def test_settings_lifecycle(self):
        for bad in ({'username': 'has:colon'}, {'password': 'line\nbreak'}, {'username': ''}, {'ttl_minutes': 4}, {'ttl_minutes': 1441}, {'ttl_minutes': -1},
                    {'enabled': 'yes'}, {'password': 7}, {'remove': 'yes'}, {'extra': 1}):
            with self.subTest(bad):
                self.assertEqual(self.save(**bad).status_code, 400, bad)
        self.refused(self.save(password=''), 400, 'ravelry_credentials_missing')
        self.configure(enabled=False)
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            self.assertEqual(self.ok(self.admin.post('/api/admin/integrations/ravelry/test')), {'connected': True, 'revalidated': False})
            self.refused(self.search(), 409, 'ravelry_not_connected')   # tested, but not switched on for members yet
            self.assertEqual(fetch.call_count, 1)
        self.configure(password='')   # switched on with the saved password
        self.assertTrue(self.settings()['credentials_set'])
        renamed = self.ok(self.save(username='another-user', password='', enabled=False))
        self.assertFalse(renamed['credentials_set'], 'a saved password belongs to its username')
        self.refused(self.save(username='another-user', password=''), 400, 'ravelry_credentials_missing')
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()):
            self.ok(self.search())
        removed = self.ok(self.admin.put('/api/admin/integrations/ravelry', json={'version': self.settings()['version'], 'remove': True}))
        self.assertEqual((removed['enabled'], removed['username'], removed['credentials_set']), (False, '', False))
        self.assertEqual(self.kept(), [])
        self.refused(self.admin.post('/api/admin/integrations/ravelry/test'), 409, 'ravelry_not_connected')

    def test_the_key_file_of_the_installation(self):
        self.configure()
        key = DATA_ROOT / '.ravelry.key'
        self.assertTrue(key.is_file())
        key.unlink()   # moved to another server, or lost
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            self.refused(self.search(), 400, 'ravelry_credentials_missing')
            self.assertEqual(fetch.call_count, 0)
            key.write_bytes(b'not a key')
            self.configure()   # entering the password again is the way back
            self.ok(self.search())

    # the shared cache
    def test_only_projected_metadata_is_kept_and_answered(self):
        self.configure()

        class Answer(io.BytesIO):
            headers = {'ETag': '"v1"', 'Cache-Control': 'max-age=60'}
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.side_effect = lambda *a, **k: Answer(json.dumps(response()).encode())
            for who in (self.ana, self.ben, self.admin):
                self.assertNotIn(PRIVATE, self.search(who).text)
            self.assertEqual(opener.return_value.open.call_count, 1, 'one request for three members')
            [row] = self.kept()
            self.assertNotIn(PRIVATE, json.dumps(self.opened(row)))
            self.assertEqual(self.opened(row)['items'][0]['credit'], 'Invented designer')

    def test_what_is_kept_is_encrypted_and_names_no_search(self):
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()):
            self.ok(self.search(query='secret garden'))
        dump, [row] = self.dump(), self.kept()
        for plain in ('secret garden', 'Invented scarf', 'Invented designer', PASSWORD):
            self.assertNotIn(plain, dump)
            self.assertNotIn(plain.encode().hex(), dump.lower())   # blobs are dumped as hexadecimal
        self.assertIsInstance(row['payload'], bytes)
        self.assertEqual(self.opened(row)['items'][0]['name'], 'Invented scarf')
        with database(write=True) as conn:   # a page cannot be moved to another search or settings version
            conn.execute('UPDATE ravelry_metadata_cache SET generation=generation+1')
            conn.execute('UPDATE ravelry_settings SET version=version+1')
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            self.assertFalse(self.ok(self.search(query='secret garden'))['cached'])
            self.assertEqual(fetch.call_count, 1, 'an entry that does not open is asked for again')

    def test_an_operator_can_keep_nothing(self):
        self.assertEqual(self.configure(ttl_minutes=0)['ttl_minutes'], 0)
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            self.assertFalse(self.ok(self.search())['cached'])
            self.assertFalse(self.ok(self.search())['cached'])
            self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.kept(), [])

    def test_fresh_reuse_etags_expiry_and_upstream_rules(self):
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            first, second = self.ok(self.search()), self.ok(self.search(self.ben))
            self.assertEqual((first['cached'], second['cached'], fetch.call_count), (False, True, 1))
            self.assertEqual(self.kept()[0]['ttl_seconds'], 60, 'shorter than the operator limit of 15 minutes')
            self.expire()
            fetch.return_value = (304, None, {})
            self.assertTrue(self.ok(self.search())['cached'])
            self.assertEqual(fetch.call_args.args[-1], '"v1"', 'asked again with the quoted ETag')
            self.assertEqual((self.kept()[0]['ttl_seconds'], self.kept()[0]['etag']), (60, '"v1"'), 'a 304 without rules keeps the earlier ones')
            self.expire()
            fetch.side_effect = client.Unavailable()
            self.refused(self.search(), 409, 'ravelry_unavailable')   # never the expired page instead
            fetch.side_effect = None
            for headers, kept in (({'Cache-Control': 'no-store'}, False), ({'Cache-Control': 'private, max-age=60'}, False),
                                  ({'Vary': '*'}, False), ({'Cache-Control': 'no-cache', 'ETag': '"v2"'}, True)):
                with self.subTest(headers=headers):
                    fetch.return_value = self.answer(**headers)
                    calls = fetch.call_count
                    self.ok(self.search(query='rules'))
                    self.ok(self.search(query='rules'))
                    self.assertEqual(fetch.call_count - calls, 2, 'asked again every time')
                    self.assertEqual([row['etag'] for row in self.kept() if row['ttl_seconds'] == 0], ['"v2"'] if kept else [])
            with database(write=True) as conn:
                conn.execute('UPDATE ravelry_settings SET ttl_seconds=300')
            fetch.return_value = self.answer(**{'Cache-Control': 'max-age=99999'})
            self.ok(self.search(query='long'))
            self.assertEqual(next(row['ttl_seconds'] for row in self.kept() if row['ttl_seconds'] > 60), 300)

    def test_searches_are_checked_and_kept_apart(self):
        self.configure()
        with mock.patch.object(client, 'fetch', side_effect=lambda kind, *rest: self.answer(kind)) as fetch:
            for bad in ({'query': ''}, {'query': '   '}, {'query': 'x' * 201}, {'query': 'a\x00b'}, {'kind': 'people'}, {'page': 0}, {'page': 1001},
                        {'page': '2'}, {'query': 7}, {'kind': None}, {'extra': 1}):
                with self.subTest(bad):
                    self.assertIn(self.search(**bad).status_code, (400, 422))
            self.assertEqual(fetch.call_count, 0)
            self.ok(self.search(query='  red   scarf '))
            self.ok(self.search(query='red scarf'))
            self.ok(self.search(query='red scarf', page=2))
            yarns = self.ok(self.search(query='red scarf', kind='yarns'))
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual([call.args[:3] for call in fetch.call_args_list], [('patterns', 'red scarf', 1), ('patterns', 'red scarf', 2), ('yarns', 'red scarf', 1)])
            self.assertEqual(yarns['items'][0]['weight'], 'DK')

    def test_a_member_who_is_turned_off_gets_nothing_from_the_cache(self):
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            self.ok(self.search())
            with database(write=True) as conn:
                conn.execute('UPDATE users SET disabled_at=? WHERE id=?', ('2026-12-22', self.ana_user['id']))
            self.assertIn(self.search().status_code, (401, 403))
            self.assertEqual(fetch.call_count, 1)

    def test_settings_changes_and_late_answers(self):
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()) as fetch:
            self.ok(self.search())
            self.ok(self.admin.delete('/api/admin/integrations/ravelry/cache'))
            self.assertEqual(self.kept(), [])
            self.assertFalse(self.ok(self.search())['cached'])

            def while_asking(action):
                def answer(*args):
                    action()
                    return self.answer()
                return answer
            for what, action, status in (
                    ('cache cleared', lambda: self.ok(self.admin.delete('/api/admin/integrations/ravelry/cache')), 200),
                    ('limit changed', lambda: self.configure(password='', ttl_minutes=30), 200),
                    ('new password', lambda: self.configure(password='another-invented-password'), 409),
                    ('switched off', lambda: self.configure(password='', enabled=False), 409)):
                with self.subTest(what):
                    self.configure()
                    fetch.side_effect = while_asking(action)
                    late = self.search(query=what)
                    self.assertEqual(late.status_code, status, late.text)
                    if status == 409:
                        self.assertIn(late.json()['detail']['code'], ('ravelry_settings_changed', 'ravelry_not_connected'))
                    self.assertEqual(self.kept(), [], 'a late answer is never kept')
                    fetch.side_effect = None

    def test_ravelry_asks_us_to_wait(self):
        self.configure()
        with mock.patch.object(client, 'fetch', side_effect=client.Unavailable('ravelry_rate_limited', 42)) as fetch:
            first = self.search()
            self.refused(first, 429, 'ravelry_rate_limited')
            self.assertEqual(first.json()['detail']['retry_after'], 42)
            for who, query in ((self.ben, 'other'), (self.ana, 'scarf')):
                waited = self.search(who, query=query)
                self.refused(waited, 429, 'ravelry_rate_limited')
                self.assertTrue(1 <= waited.json()['detail']['retry_after'] <= 42)
            self.refused(self.admin.post('/api/admin/integrations/ravelry/test'), 429, 'ravelry_rate_limited')
            self.assertEqual(fetch.call_count, 1, 'nobody asks again while waiting')
            self.configure(password='', ttl_minutes=20)   # saving other settings does not end the wait
            self.refused(self.search(), 429, 'ravelry_rate_limited')
            stored = self.stored()
            self.configure(password=PASSWORD)   # nor does entering the same password again, as a password manager does
            self.assertEqual(self.stored(), stored, 'the same credentials, not sealed anew')
            self.refused(self.search(), 429, 'ravelry_rate_limited')
            self.assertEqual(fetch.call_count, 1)
            fetch.side_effect, fetch.return_value = None, self.answer()
            self.configure(password='new-invented-password')   # new credentials may ask at once
            self.ok(self.search())

    def test_one_request_for_the_same_search_at_once(self):
        self.configure()
        started = threading.Event()

        def slow(*args):
            started.set()
            time.sleep(0.3)
            return self.answer()
        with mock.patch.object(client, 'fetch', side_effect=slow) as fetch:
            with ThreadPoolExecutor(max_workers=3) as pool:
                replies = list(pool.map(self.search, [self.ana, self.ben, self.admin]))
            self.assertEqual([reply.status_code for reply in replies], [200, 200, 200])
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(sorted(reply.json()['cached'] for reply in replies), [False, True, True])

    def test_the_cache_stays_within_its_bounds(self):
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()):
            with mock.patch.object(service, 'MOST_ENTRIES', 2):
                for query in ('one', 'two', 'three'):
                    self.ok(self.search(query=query))
                self.assertEqual(len(self.kept()), 2)
                with database(write=True) as conn:   # the newest is expired: it goes first
                    conn.execute('UPDATE ravelry_metadata_cache SET expires_at=0 WHERE checked_at=(SELECT MAX(checked_at) FROM ravelry_metadata_cache)')
                fresh = [row['key'] for row in self.kept() if row['expires_at'] > 0]
                self.ok(self.search(query='four'))
                self.assertIn(fresh[0], [row['key'] for row in self.kept()])
            size = len(self.kept()[0]['payload'])
            with mock.patch.object(service, 'MOST_CACHE', size * 2):
                for query in ('five', 'six', 'seven'):
                    self.ok(self.search(query=query))
                self.assertLessEqual(sum(len(row['payload']) for row in self.kept()), size * 2)
            before = len(self.kept())
            with mock.patch.object(client, 'MOST_ITEM', 10):
                self.ok(self.search(query='too large to keep'))
                self.assertEqual(len(self.kept()), before)

    # copies
    def test_a_copy_of_the_data_has_no_credentials_or_cache(self):
        self.configure()
        with mock.patch.object(client, 'fetch', return_value=self.answer()):
            self.ok(self.search())
        from app.backups import archive
        self.assertIn('ravelry_credentials', archive.EXCLUDED)
        copy = sqlite3.connect(':memory:')
        live = sqlite3.connect(DB_PATH)
        live.backup(copy)
        live.close()
        version = copy.execute('SELECT version FROM ravelry_settings').fetchone()[0]
        archive.forget_sign_ins(copy)
        self.assertEqual(copy.execute('SELECT enabled,username,credentials,retry_until FROM ravelry_settings').fetchone(), (0, '', '', 0))
        self.assertGreater(copy.execute('SELECT version FROM ravelry_settings').fetchone()[0], version)
        self.assertEqual(copy.execute('SELECT COUNT(*) FROM ravelry_metadata_cache').fetchone()[0], 0)
        forgotten = tuple(copy.execute('SELECT * FROM ravelry_settings').fetchone())
        archive.forget_sign_ins(copy)   # nothing left to forget: the row stays exactly as it was
        self.assertEqual(tuple(copy.execute('SELECT * FROM ravelry_settings').fetchone()), forgotten)
        copy.close()


if __name__ == '__main__':
    unittest.main()
