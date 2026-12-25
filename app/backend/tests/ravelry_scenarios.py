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
from app.auth.identity import username_key   # noqa: E402
from app.core.paths import DATA_ROOT, DB_PATH   # noqa: E402
from app.ravelry import client, secrets, service   # noqa: E402
from project_scenarios import Household   # noqa: E402
from test_ravelry import PRIVATE, full, response, seeded   # noqa: E402

PASSWORD = 'invented-app-password'
# What the invented Ravelry says about the patterns of the seeded searches: real days, a day still to come, a day
# that is no date and none at all. Only the real days may date anything.
DAYS = {101: '2024-05-01', 102: '2023-02-14', 103: None, 201: '2025-07-09', 202: '2099-01-01', 203: 'whenever'}
DISCOVERED = ['id', 'name', 'url', 'credit', 'free', 'craft', 'published', 'price', 'currency', 'favorites']   # ST-164: favourites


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
            # Later upgrades add columns at the end of older tables on purpose: v0046 the key an account signs in with in
            # any case (the app's own fold), v0047 the Gravatar choice, off for everybody, v0048 the kind of random picture,
            # Gravatar's pattern for everybody. The definition must be the old one with exactly those columns, every row must
            # hold exactly their values, and without them every row stays as it was.
            # SQLite writes an added column after the last column of the definition, before a CHECK of the table's own.
            for name, last, added in (
                    ('users', "admission IN ('active', 'pending', 'rejected'))", [(', username_key TEXT', lambda row, names: username_key(row[names.index('username')]))]),
                    ('social_profiles', 'updated_at    TEXT NOT NULL', [
                        (', gravatar INTEGER NOT NULL DEFAULT 0 CHECK (gravatar IN (0, 1))', lambda row, names: 0),
                        (", avatar_style TEXT NOT NULL DEFAULT 'identicon'\n  CHECK (avatar_style IN ('letter', 'identicon', 'retro', 'monsterid', 'robohash', 'wavatar'))",
                         lambda row, names: 'identicon')])):
                names = [info[1] for info in conn.execute(f'PRAGMA table_info("{name}")')]
                old = len(names) - len(added)
                assert names[old:] == [column.split()[1] for column, _ in added], name
                sql, rows = after[name]
                assert before[name][0].count(last) == 1, name
                assert sql == before[name][0].replace(last, last + ''.join(column for column, _ in added)), name
                assert rows and all(row[old + at] == value(row, names) for at, (_, value) in enumerate(added) for row in rows), name
                after[name] = (before[name][0], sorted(row[:old] for row in rows))
            # v0044 widens user_preferences' start-page check: its definition changes on purpose, its rows do not.
            kept = lambda found: {name: (None if name == 'user_preferences' else sql, rows) for name, (sql, rows) in found.items()}
            assert {name: value for name, value in kept(after).items() if name in before} == kept(before), 'old records or tables changed'
            # Later migrations of their own may add tables of their own; these two are the ones discovery needs.
            assert {'ravelry_metadata_cache', 'ravelry_settings'} <= after.keys() - before.keys()
            assert conn.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0] >= 39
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

    def discover(self, who=None):
        return (who or self.ana).get('/api/integrations/ravelry/discover')

    def provider(self, asked):
        """Ravelry's own answers for the seeded discovery list: a search for each craft, which carries no dates, and
        then one lookup of the days those patterns were published."""
        class Answer(io.BytesIO):
            headers = {'ETag': '"v1"', 'Cache-Control': 'max-age=60'}

        def served(request, timeout=None):
            asked.append(request.full_url)
            if '/search.json' in request.full_url:
                craft = 'knitting' if 'craft=knitting' in request.full_url else 'crochet'
                return Answer(json.dumps(seeded(craft, 201 if craft == 'knitting' else 101)).encode())
            numbers = [int(one) for one in request.full_url.split('ids=')[1].split('+')]
            return Answer(json.dumps({'patterns': {str(one): full(one, DAYS[one], 'knitting' if one > 200 else 'crochet')
                                                   for one in numbers}}).encode())
        return served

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
        self.assertEqual(self.ok(self.ana.get('/api/integrations/ravelry')), {'enabled': False, 'source': '', 'reconnect': False})
        saved = self.configure()
        self.assertEqual(saved | {'version': 0}, {'version': 0, 'enabled': True, 'username': 'invented-readonly', 'credentials_set': True, 'ttl_minutes': 15})
        self.assertEqual(self.ok(self.ana.get('/api/integrations/ravelry')), {'enabled': True, 'source': 'app', 'reconnect': False})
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
            # Kept only to be asked again with the ETag, or not kept at all: asked again every time either way. The operator
            # is told why, by Ravelry's caching instructions alone.
            said = self.assertLogs('stitch.ravelry', 'WARNING')
            said.__enter__()
            for headers, kept in (({'Cache-Control': 'no-store'}, False), ({'Cache-Control': 'private, no-store', 'ETag': '"v4"'}, False),
                                  ({'Vary': '*'}, False), ({'Cache-Control': 'no-cache', 'ETag': '"v2"'}, True),
                                  ({'Cache-Control': 'max-age=0, private, must-revalidate', 'ETag': '"v3"'}, True)):
                with self.subTest(headers=headers):
                    fetch.return_value = self.answer(**headers)
                    calls = fetch.call_count
                    self.ok(self.search(query='rules'))
                    self.ok(self.search(query='rules'))
                    self.assertEqual(fetch.call_count - calls, 2, 'asked again every time')
                    self.assertEqual([row['etag'] for row in self.kept() if row['ttl_seconds'] == 0], [headers['ETag']] if kept else [])
            said.__exit__(None, None, None)
            told = '\n'.join(said.watcher.output)
            for words in ('no-store', 'Vary *', 'kept only to ask again', 'ETag yes', 'ETag no'):
                self.assertIn(words, told)
            for words in ('rules', 'scarf', PASSWORD, 'invented-readonly', 'v2', 'v3', 'api.ravelry.com'):
                self.assertNotIn(words, told)
            # A must-revalidate answer is reused only after Ravelry says it has not changed, and is never reused without asking.
            fetch.return_value = (304, None, {'Cache-Control': 'max-age=0, private, must-revalidate'})
            self.assertTrue(self.ok(self.search(query='rules'))['cached'])
            self.assertEqual(fetch.call_args.args[-1], '"v3"', 'asked with its ETag')
            self.assertEqual([(row['etag'], row['ttl_seconds']) for row in self.kept() if row['ttl_seconds'] == 0], [('"v3"', 0)])
            # private alone: the installation's own answer is kept for as long as Ravelry and the operator allow (ST-157).
            fetch.return_value = self.answer(**{'Cache-Control': 'private, max-age=60', 'ETag': '"v5"'})
            calls = fetch.call_count
            self.assertFalse(self.ok(self.search(query='own'))['cached'])
            self.assertTrue(self.ok(self.search(self.ben, query='own'))['cached'], 'the same metadata for every member')
            self.assertEqual(fetch.call_count - calls, 1, 'reused without asking again')
            self.assertIn(('"v5"', 60), [(row['etag'], row['ttl_seconds']) for row in self.kept()])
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

    # the seeded list that Home and Community show beside native content
    def test_one_seeded_list_serves_every_member_and_every_look(self):
        self.assertEqual(self.ok(self.discover()), {'enabled': False, 'items': [], 'cached': False, 'unavailable': ''},
                         'nothing is offered before an operator sets it up')
        self.configure()
        asked = []
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.side_effect = self.provider(asked)
            first = self.ok(self.discover())
            self.assertEqual(len(asked), 3, 'one search for each seed and one lookup of their days')
            self.assertEqual(sorted(address.split('?')[0] for address in asked),
                             ['https://api.ravelry.com/patterns.json', 'https://api.ravelry.com/patterns/search.json',
                              'https://api.ravelry.com/patterns/search.json'])
            later = [self.discover(who) for who in (self.ben, self.admin, self.ana)]
            for answer in later:
                self.assertNotIn(PRIVATE, answer.text)
                self.assertEqual(self.ok(answer)['items'], first['items'], 'everybody is shown the same list')
            self.assertEqual(len(asked), 3, 'nobody asks Ravelry again for the same list')
            self.assertEqual([self.ok(answer)['cached'] for answer in later], [True, True, True])
        self.assertNotIn(PRIVATE, json.dumps(first))
        self.assertTrue(first['enabled'])
        self.assertEqual([item['id'] for item in first['items']], [201, 101, 102, 103, 202, 203],
                         'the days first, newest before older, and what has no day after them')
        self.assertEqual([item['published'] for item in first['items']],
                         ['2025-07-09', '2024-05-01', '2023-02-14', None, None, None])
        self.assertEqual(first['items'][0], {'id': 201, 'name': 'Invented knitting 1', 'credit': 'Invented knitting designer',
                                             'url': 'https://www.ravelry.com/patterns/library/invented-knitting-1',
                                             'free': True, 'craft': 'knitting', 'published': '2025-07-09', 'price': None, 'currency': None,
                                             'favorites': 34})   # ST-164: Ravelry's favourites count, as the details give it
        # ST-158: the price a pattern is listed at, from the same details request; a free one has none.
        self.assertEqual({item['id']: (item['free'], item['price'], item['currency']) for item in first['items']},
                         {201: (True, None, None), 101: (True, None, None), 102: (False, '5.00', 'USD'), 103: (False, '5.00', 'USD'),
                          202: (False, '5.00', 'USD'), 203: (False, '5.00', 'USD')})
        for item in first['items']:
            self.assertEqual(sorted(item), sorted(DISCOVERED), 'only the listed metadata crosses')
        # Three kept pages, under names that say nothing, and no moment of our own in any of them.
        self.assertEqual(len(self.kept()), 3)
        dump, today = self.dump(), time.strftime('%Y-%m-%d')
        for plain in ('Invented knitting 1', 'Invented crochet designer', 'invented-knitting-1', PASSWORD):
            self.assertNotIn(plain, dump)
        self.assertNotIn(today, json.dumps(first), 'the moment we asked is never a publication date')

    def test_the_seeded_list_is_quiet_when_ravelry_cannot_answer(self):
        self.configure()
        with mock.patch.object(client, 'fetch', side_effect=client.Unavailable('ravelry_rate_limited', 42)) as fetch:
            quiet = self.ok(self.discover())
            # ST-167: nothing came, so no cursor (the page is asked again as it was) and Ravelry's own break is passed on.
            source = quiet.pop('connection')   # ST-167 R1: whose trouble it was, also when nothing came
            self.assertRegex(source, r'^app:[0-9a-f]{20}$')
            self.assertEqual(quiet, {'enabled': True, 'items': [], 'cached': False, 'unavailable': 'ravelry_rate_limited', 'retry_after': 42},
                             'the pages carry on with their own, without a refusal')
            # ST-175: the seeds' searches go together, so the second may already be on its way when the first hears of
            # the break; once it is known, nobody asks again.
            first = fetch.call_count
            self.assertIn(first, (1, 2), 'at most one search for each seed')
            self.ok(self.discover(self.ben))
            self.assertEqual(fetch.call_count, first, 'nobody asks again while Ravelry wants a break')
        with mock.patch.object(client, 'fetch', side_effect=client.Unavailable()):
            self.assertEqual(self.ok(self.discover())['unavailable'], 'ravelry_rate_limited', 'the wait still holds')

    def test_a_member_who_is_turned_off_is_refused_the_seeded_list(self):
        self.configure()
        asked = []
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.side_effect = self.provider(asked)
            self.ok(self.discover())
            with database(write=True) as conn:
                conn.execute('UPDATE users SET disabled_at=? WHERE id=?', ('2026-12-22', self.ana_user['id']))
            self.assertIn(self.discover().status_code, (401, 403), 'a refusal that is not about Ravelry stays one')
            self.assertEqual(len(asked), 3)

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
