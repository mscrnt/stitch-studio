"""Ravelry discovery and search with a member's own connection (oauth-content-next.md), through the API.

Run by test_ravelry_connections.py in a fresh process. Ravelry is never asked: `Provider` is the invented Ravelry of
ravelry_connection_scenarios.py, which also answers the API's pattern and yarn searches and pattern details. Each
answer names whose credential asked for it, so a test can see that a member's answers came with their own token, the
read-only app's with the app's, and that neither was ever used in place of the other."""
import base64
import io
import json
import time
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app.backups import archive
from app.core.database import database
from app.main import app
from app.ravelry import client, connections, oauth, pictures, secrets
from ravelry_connection_scenarios import CONNECTION, PRIVATE, Answer, Helpers, Ravelry
from test_ravelry import activity, friends_page, full, seeded

APP_USER, APP_PASSWORD = 'invented-app-user', 'invented-app-password'
DISCOVER, SEARCH, STATUS = '/api/integrations/ravelry/discover', '/api/integrations/ravelry/search', '/api/integrations/ravelry'
FRIENDS = '/api/integrations/ravelry/friends'   # ST-164
PATTERN = '/api/integrations/ravelry/patterns/'   # ST-165: one pattern's details, on opening
FAVORITES = '/api/integrations/ravelry/favorites'   # the member's own Ravelry favourites, for My Library
DAYS = {101: '2024-05-01', 102: '2023-02-14', 201: '2025-07-09', 202: '2022-01-01'}


class Provider(Ravelry):
    """`api` answers the API: 200 or an HTTP status for every API request; `refuse_once` turns down the next request
    with this token with a 401 (a token Ravelry no longer takes, however long it was meant to last); `during` runs
    inside the next API request, to change something while the server waits."""

    def __init__(self):
        super().__init__()
        self.api, self.refuse_once, self.api_during, self.retry_after = 200, None, None, None
        self.friends = 200   # ST-164: the friends' activity alone answers this, as Ravelry may refuse that list only
        self.searches = []   # (who asked: the Ravelry username or 'app', path)
        self.patterns = {}   # ST-165: what /patterns.json answers for one pattern in place of `full`; None: not listed
        self.cache_control = 'private, max-age=600'
        self.favorites = 200   # what favorites/list.json answers: 200 or an HTTP status
        self.favorites_yarn_page = None   # ST-166: a page of the favourites that holds only a yarn

    def open(self, request, timeout=None):
        if request.full_url.startswith(client.API + '/') and request.full_url not in (oauth.TOKEN, oauth.IDENTITY):
            self.asked.append(request)
            return self.answer(request)
        return super().open(request, timeout)

    def asker(self, request):
        given = request.get_header('Authorization') or ''
        if given.startswith('Bearer '):
            token = given.removeprefix('Bearer ')
            known = self.access.get(token)
            return known['username'] if known else None, token
        if given == 'Basic ' + base64.b64encode(f'{APP_USER}:{APP_PASSWORD}'.encode()).decode():
            return 'app', ''
        return None, ''

    def answer(self, request):
        if self.api_during:
            action, self.api_during = self.api_during, None
            action()
        parts = urlsplit(request.full_url)
        whom, token = self.asker(request)
        self.searches.append((whom, parts.path))
        headers = {'Content-Type': 'application/json', 'Cache-Control': self.cache_control, 'ETag': f'"{whom}-{parts.path}"'}
        if whom is None or (token and token == self.refuse_once):
            if token == self.refuse_once:
                self.refuse_once = None
            raise HTTPError(request.full_url, 401, 'refused', {}, io.BytesIO(b''))
        if self.api != 200:
            extra = {'Retry-After': str(self.retry_after)} if self.retry_after else {}
            raise HTTPError(request.full_url, self.api, 'refused', extra, io.BytesIO(PRIVATE.encode()))
        if request.get_header('If-none-match') == headers['ETag']:
            raise HTTPError(request.full_url, 304, 'not modified', headers, io.BytesIO(b''))
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        if parts.path.endswith('/friends/activity.json'):
            if self.friends != 200:
                raise HTTPError(request.full_url, self.friends, 'refused', {'Retry-After': '40'} if self.friends == 429 else {},
                                io.BytesIO(PRIVATE.encode()))
            page = int(query['page'])
            body = friends_page(*(dict(activity(page * 100 + n), title=f'{parts.path.split("/")[2]} hat {n} for {whom}') for n in (1, 2)),
                                page=page, pages=2)
        elif parts.path.endswith('/favorites/list.json'):
            if self.favorites != 200:
                raise HTTPError(request.full_url, self.favorites, 'refused', {'Retry-After': '40'} if self.favorites == 429 else {},
                                io.BytesIO(PRIVATE.encode()))
            assert query['types'] == 'pattern' and query['page_size'] == '24' and set(query) == {'types', 'page', 'page_size'}, query
            page, owner = int(query['page']), parts.path.split('/')[2]
            body = {'favorites': [{'id': page * 100 + n, 'type': 'pattern', 'created_at': f'2026/12/0{n} 10:00:00 -0500',
                                   'comment': PRIVATE, 'tag_list': PRIVATE,
                                   'favorited': dict(full(page * 10 + n, None), name=f'{owner} favourite {page * 10 + n} for {whom}')}
                                  for n in (1, 2) if page != self.favorites_yarn_page]
                    + [{'id': page * 100 + 9, 'type': 'yarn', 'favorited': {'id': 5, 'name': PRIVATE}}],
                    'paginator': {'page': page, 'page_count': 2, 'results': 4}}
        elif parts.path == '/patterns.json':
            ids = [int(one) for one in query['ids'].split()]
            body = {'patterns': {str(one): full(one, DAYS.get(one)) for one in ids}}
            if len(ids) == 1 and ids[0] in self.patterns:
                row = self.patterns[ids[0]]
                body = {'patterns': {} if row is None else {str(ids[0]): dict(row, name=f"{row['name']} for {whom}")}}
        elif query.get('craft') in client.CRAFTS:
            first = 101 if query['craft'] == 'crochet' else 201
            body = seeded(query['craft'], first, count=2)
            for row in body['patterns']:
                row['name'] = f"{row['name']} for {whom}"
        else:
            kind = parts.path.split('/')[1]
            body = {kind: [{'id': 7, 'name': f"{query.get('query', '')} for {whom}", 'permalink': 'found', 'free': True,
                            'pattern_author': {'name': 'Invented designer', 'notes': PRIVATE}, 'notes': PRIVATE,
                            'first_photo': {'url': f'https://example.test/{PRIVATE}.jpg'}, 'yarn_company_name': 'Invented mill'}],
                    'paginator': {'page': 1, 'page_count': 1, 'results': 1, 'secret': PRIVATE}}
        answer = Answer(json.dumps(body).encode())
        answer.headers = headers
        return answer

    def asked_by(self, whom):
        return [path for asker, path in self.searches if asker == whom]


class Content(Helpers):
    def setUp(self):
        super().setUp()
        self.ravelry = Provider()   # in place of the connection scenarios' own: the same, and the API besides
        for module in (oauth, client):
            patch = mock.patch.object(module, 'build_opener', lambda *handlers: self.ravelry)
            patch.start()
            self.addCleanup(patch.stop)
        self.app_search(False)
        with database(write=True) as conn:
            for table in ('ravelry_metadata_cache', 'ravelry_member_cache', 'ravelry_member_waits'):
                conn.execute(f'DELETE FROM {table}')

    # helpers
    def app_search(self, on, ttl=15):
        """The read-only app credentials: set up and switched on, or removed."""
        current = self.ok(self.admin.get('/api/admin/integrations/ravelry'))
        body = {'version': current['version'], 'enabled': True, 'username': APP_USER, 'password': APP_PASSWORD, 'ttl_minutes': ttl} if on \
            else {'version': current['version'], 'remove': True}
        self.ok(self.admin.put('/api/admin/integrations/ravelry', json=body))

    def discover(self, who=None):
        return self.ok(self.keep((who or self.ana).get(DISCOVER)))

    def search(self, words='hat', who=None, kind='patterns'):
        return self.keep((who or self.ana).post(SEARCH, json={'kind': kind, 'query': words, 'page': 1}))

    def kept(self):
        with database() as conn:
            return conn.execute('SELECT COUNT(*) FROM ravelry_member_cache').fetchone()[0]

    def names(self, answer):
        return sorted(item['name'] for item in answer['items'])

    # scenarios
    def test_a_connected_member_sees_ravelry_with_no_read_only_app_at_all(self):
        self.assertEqual(self.ok(self.ana.get(STATUS)), {'enabled': False, 'source': '', 'reconnect': False})
        self.assertEqual(self.discover(), {'enabled': False, 'items': [], 'cached': False, 'unavailable': ''})
        self.refused(self.search(), 409, 'ravelry_not_connected')
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(self.ok(self.ana.get(STATUS)), {'enabled': True, 'source': 'account', 'reconnect': False})
        found = self.discover()
        self.assertEqual((found['enabled'], found['unavailable'], len(found['items'])), (True, '', 4))
        self.assertTrue(all(item['name'].endswith('for invented_ravelry_ana') for item in found['items']), found)
        # The same projection as the read-only app's: days, crafts and prices from the details, nothing private.
        self.assertEqual([item['published'] for item in found['items']], ['2025-07-09', '2024-05-01', '2023-02-14', '2022-01-01'])
        self.assertEqual({item['craft'] for item in found['items']}, {'crochet'})
        searched = self.ok(self.search('cowl'))
        self.assertEqual([item['name'] for item in searched['items']], ['cowl for invented_ravelry_ana'])
        self.assertEqual(set(searched['items'][0]), {'id', 'name', 'url', 'credit', 'free'})
        self.assertEqual(self.ravelry.asked_by('app'), [])   # the read-only app was never used
        # Ben, who has not connected, has nothing: the server has no read-only app to use for him.
        self.assertEqual(self.discover(self.ben)['enabled'], False)
        self.refused(self.search(who=self.ben), 409, 'ravelry_not_connected')
        self.nothing_leaked()

    def test_members_without_a_connection_use_the_read_only_app_and_never_somebody_elses(self):
        self.app_search(True)
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(self.ok(self.ben.get(STATUS)), {'enabled': True, 'source': 'app', 'reconnect': False})
        for_ben = self.discover(self.ben)
        self.assertTrue(for_ben['items'] and all(item['name'].endswith('for app') for item in for_ben['items']), for_ben)
        for_ana = self.discover()
        self.assertTrue(for_ana['items'] and all(item['name'].endswith('for invented_ravelry_ana') for item in for_ana['items']), for_ana)
        self.assertEqual([item['name'] for item in self.ok(self.search('hat', self.ben))['items']], ['hat for app'])
        self.assertEqual([item['name'] for item in self.ok(self.search('hat'))['items']], ['hat for invented_ravelry_ana'])
        # Disconnected, Ana uses the read-only app like everybody else, and what her connection was answered is gone.
        self.assertGreater(self.kept(), 0)
        self.ok(self.ana.delete('/api/integrations/ravelry/connection'))
        self.assertEqual(self.kept(), 0)
        self.assertEqual(self.ok(self.ana.get(STATUS))['source'], 'app')
        self.assertTrue(all(item['name'].endswith('for app') for item in self.discover()['items']))
        self.nothing_leaked()

    def test_a_connection_to_connect_again_never_falls_back_to_the_read_only_app(self):
        self.app_search(True)
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.discover()
        self.ravelry.refresh = 'invalid_grant'
        self.expire()
        ended = self.discover()
        self.assertEqual((ended['enabled'], ended['items'], ended['unavailable']), (True, [], 'ravelry_reconnect'))
        self.assertEqual(self.kept(), 0)   # what the ended connection was answered went with it
        self.assertEqual(self.ok(self.ana.get(STATUS)), {'enabled': True, 'source': 'account', 'reconnect': True})
        self.assertEqual(self.discover()['unavailable'], 'ravelry_reconnect')
        self.refused(self.search(), 409, 'ravelry_reconnect')
        app_asked = len(self.ravelry.asked_by('app'))
        self.discover()
        self.assertEqual(len(self.ravelry.asked_by('app')), app_asked)   # nothing was asked with the app for Ana
        self.ravelry.refresh = 'rotate'
        self.assertEqual(self.connect(), 'connected')
        self.assertTrue(all(item['name'].endswith('for invented_ravelry_ana') for item in self.discover()['items']))

    def test_each_connection_keeps_its_own_answers_and_nobody_reads_another(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(self.connect(self.ben, as_={'id': 5151, 'username': 'invented_ravelry_ben'}), 'connected')
        first = self.discover()
        asked = len(self.ravelry.searches)
        self.assertTrue(self.discover()['cached'])   # Ana's own answers again, from her own cache
        self.assertEqual(len(self.ravelry.searches), asked)
        for_ben = self.discover(self.ben)   # the same seeded searches, but Ben's own: asked with his token, not read from Ana's
        self.assertFalse(for_ben['cached'])
        self.assertTrue(all(item['name'].endswith('for invented_ravelry_ben') for item in for_ben['items']), for_ben)
        self.assertNotEqual(self.names(first), self.names(for_ben))
        with database() as conn:
            rows = conn.execute('SELECT c.user_id, m.key, m.payload FROM ravelry_member_cache m JOIN ravelry_connections c USING(connection_id)').fetchall()
            self.assertEqual({row[0] for row in rows}, {self.ana_user['id'], self.ben_id()})
            keys = {}
            for user_id, key, _payload in rows:
                keys.setdefault(user_id, set()).add(key)
            self.assertFalse(keys[self.ana_user['id']] & keys[self.ben_id()])   # the same search, under another name
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ravelry_metadata_cache').fetchone()[0], 0)
            self.assertFalse(any(b'invented_ravelry' in row[2] for row in rows))   # sealed, not readable
        # A kept answer moved to another connection does not open there.
        with database(write=True) as conn:
            ben_connection = conn.execute('SELECT connection_id FROM ravelry_connections WHERE user_id=?', (self.ben_id(),)).fetchone()[0]
            conn.execute('DELETE FROM ravelry_member_cache WHERE connection_id=?', (ben_connection,))
            conn.execute('UPDATE ravelry_member_cache SET connection_id=?', (ben_connection,))
        moved = self.discover(self.ben)
        self.assertFalse(moved['cached'])
        self.assertTrue(all(item['name'].endswith('for invented_ravelry_ben') for item in moved['items']))
        self.nothing_leaked()

    def ben_id(self):
        return self.ben.get('/api/auth/me').json()['id']

    def test_a_token_ravelry_turns_down_is_renewed_once_and_then_the_member_connects_again(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        token = self.tokens(self.row())[0]
        self.ravelry.refuse_once = token
        self.assertEqual([item['name'] for item in self.ok(self.search('hat'))['items']], ['hat for invented_ravelry_ana'])
        self.assertNotEqual(self.tokens(self.row())[0], token)   # renewed once, though it was not meant to end yet
        self.assertEqual(len([r for r in self.ravelry.token_requests() if b'refresh_token' in r.data]), 1)
        self.assertTrue(self.status()['connected'])
        # Turned down again after the renewal: Ravelry no longer takes this authorization.
        with mock.patch.object(self.ravelry, 'asker', lambda request: (None, '')):
            self.refused(self.search('scarf'), 409, 'ravelry_reconnect')
        self.assertTrue(self.status()['reconnect'])
        self.assertEqual(self.tokens(self.row()), ('', ''))
        self.nothing_leaked()

    def test_a_token_that_ran_out_is_refreshed_before_ravelry_is_asked(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.expire()
        before = self.tokens(self.row())[0]
        self.assertTrue(self.discover()['items'])
        self.assertNotEqual(self.tokens(self.row())[0], before)
        used = {r.get_header('Authorization') for r in self.ravelry.asked if r.full_url.startswith(client.API) and r.full_url != oauth.IDENTITY}
        self.assertEqual(used, {'Bearer ' + self.tokens(self.row())[0]})   # only the refreshed token was ever sent
        self.assertTrue(self.status()['connected'])

    def test_ravelry_trouble_with_a_search_does_not_end_the_connection(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        for status, code in ((403, 'ravelry_unavailable'), (404, 'ravelry_unavailable'), (500, 'ravelry_unavailable'), (503, 'ravelry_unavailable')):
            with self.subTest(status=status):
                self.ravelry.api = status
                self.refused(self.search(f'hat {status}'), 409, code)
                self.assertTrue(self.status()['connected'])
        self.assertEqual(self.discover()['unavailable'], 'ravelry_unavailable')
        self.ravelry.api, self.ravelry.retry_after = 429, 30
        detail = self.refused(self.search('wait'), 429, 'ravelry_rate_limited')
        self.assertEqual(detail['retry_after'], 30)
        self.ravelry.api = 200
        asked = len(self.ravelry.searches)
        self.refused(self.search('still waiting'), 429, 'ravelry_rate_limited')   # this connection waits, without asking
        self.assertEqual(len(self.ravelry.searches), asked)
        # The wait was this connection's: Ben, with the read-only app, is not held up by it.
        self.app_search(True)
        self.assertEqual([item['name'] for item in self.ok(self.search('hat', self.ben))['items']], ['hat for app'])
        self.assertTrue(self.status()['connected'])
        self.nothing_leaked()

    def test_a_late_answer_is_refused_when_the_connection_ended_and_not_kept_when_only_settings_changed(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        # The same connection, only the search settings changed while Ravelry answered: given, and not kept.
        self.ravelry.api_during = lambda: self.ok(self.admin.delete('/api/admin/integrations/ravelry/cache'))
        self.assertEqual(self.names(self.ok(self.search('cleared'))), ['cleared for invented_ravelry_ana'])
        self.assertEqual(self.kept(), 0)
        self.ravelry.api_during = lambda: self.app_search(True, ttl=30)
        self.assertEqual(self.names(self.ok(self.search('longer'))), ['longer for invented_ravelry_ana'])
        self.assertEqual(self.kept(), 0)
        self.ok(self.search('kept'))
        self.assertEqual(self.kept(), 1)

        # The connection ended, went or was replaced meanwhile: nothing of that answer is given, nothing is kept.
        def ended_by_ravelry():
            with database(write=True) as conn:
                conn.execute("UPDATE ravelry_connections SET status='reconnect',access_token='',refresh_token=''")

        def turned_off():
            with database(write=True) as conn:
                conn.execute("UPDATE users SET disabled_at='2026-12-23' WHERE id=?", (self.ana_user['id'],))

        cases = (('disconnected', lambda: self.ok(self.ana.delete(CONNECTION)), 409, 'ravelry_connection_changed'),
                 ('connected again', lambda: (self.ok(self.ana.delete(CONNECTION)), self.connect()), 409, 'ravelry_connection_changed'),
                 ('set up anew', lambda: self.ready(client_id='another-invented-client'), 409, 'ravelry_connection_changed'),
                 ('ended by Ravelry', ended_by_ravelry, 409, 'ravelry_reconnect'),
                 ('account turned off', turned_off, 403, 'account_not_active'))
        for name, change, status, code in cases:
            with self.subTest(name):
                self.ready()
                if self.status()['connected'] is not True:
                    self.assertEqual(self.connect(), 'connected')
                self.ravelry.api_during = change
                response = self.search(f'late {name}')
                self.refused(response, status, code)
                self.assertNotIn('for invented_ravelry_ana', response.text)
                self.assertEqual(self.kept(), 0)
                with database(write=True) as conn:
                    conn.execute('UPDATE users SET disabled_at=NULL')
        self.nothing_leaked()

    def test_a_kept_answer_or_a_wait_never_outlives_the_connection(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.ok(self.search('hat'))
        self.assertEqual(self.kept(), 1)
        real = connections.fresh

        def then_ended(user, refused=''):   # the request had a good connection; it ends before the kept entry is read
            answer = real(user, refused)
            with database(write=True) as conn:
                conn.execute("UPDATE ravelry_connections SET status='reconnect',access_token='',refresh_token=''")   # an entry left behind, as in a race
            return answer

        asked = len(self.ravelry.searches)
        with mock.patch.object(connections, 'fresh', then_ended):
            self.refused(self.search('hat'), 409, 'ravelry_reconnect')
        self.assertEqual(len(self.ravelry.searches), asked)   # not asked, and the kept page not given
        self.assertEqual(self.connect(), 'connected')
        with database(write=True) as conn:
            conn.execute('INSERT INTO ravelry_member_waits SELECT connection_id, ? FROM ravelry_connections', (time.time() + 600,))
        with mock.patch.object(connections, 'fresh', then_ended):
            self.refused(self.search('wait'), 409, 'ravelry_reconnect')   # the connection, not its old wait, says what holds
        self.nothing_leaked()

    def test_a_discovered_list_comes_from_one_connection_only(self):
        self.ready()
        real = connections.fresh
        for name in ('between two searches', 'while Ravelry answered'):
            with self.subTest(name):
                self.assertEqual(self.connect(), 'connected')
                with database(write=True) as conn:
                    conn.execute('DELETE FROM ravelry_member_cache')
                calls = []

                def switch():
                    self.ok(self.ana.delete(CONNECTION))
                    self.assertEqual(self.connect(), 'connected')

                def counted(user, refused=''):
                    calls.append(1)
                    if name == 'between two searches' and len(calls) == 2:
                        switch()   # the first page came from the old connection; the second would come from the new one
                    return real(user, refused)

                if name == 'while Ravelry answered':
                    self.ravelry.api_during = lambda: setattr(self.ravelry, 'api_during', switch)   # during the second search
                with mock.patch.object(connections, 'fresh', counted):
                    found = self.discover()
                self.assertEqual((found['items'], found['unavailable']), ([], 'ravelry_connection_changed'))
                self.assertEqual(self.kept(), 0)   # the old connection's entries went with it; none of the new one's were kept
        mixed = self.discover()   # asked again afterwards: one connection, all of it
        self.assertTrue(mixed['items'])
        self.assertTrue(all(item['name'].endswith('for invented_ravelry_ana') for item in mixed['items']))
        self.nothing_leaked()

    def test_a_key_that_cannot_seal_or_name_an_entry_is_a_lost_key(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.ok(self.search('hat'))
        self.assertEqual(self.kept(), 1)
        real = secrets._key

        def without(purpose):
            def key(asked):
                if asked == purpose:
                    raise secrets.Missing()
                return real(asked)
            return mock.patch.object(secrets, '_key', key)

        sealing = without(b'member cache')
        self.ravelry.api_during = sealing.start   # the key goes while Ravelry answers, after the tokens opened
        try:
            response = self.search('sealed')
        finally:
            sealing.stop()
        self.refused(response, 409, 'ravelry_reconnect')
        self.assertNotIn('for invented_ravelry_ana', response.text)
        self.assertEqual(self.kept(), 0)
        self.assertTrue(self.status()['reconnect'])
        self.assertEqual(self.tokens(self.row()), ('', ''))
        self.assertEqual(self.connect(), 'connected')
        asked = len(self.ravelry.searches)
        with without(b'member cache names'):
            self.refused(self.search('named'), 409, 'ravelry_reconnect')
        self.assertEqual(len(self.ravelry.searches), asked)   # refused before Ravelry was asked
        self.nothing_leaked()

    def test_the_operators_ttl_and_clearing_hold_for_members_too(self):
        self.app_search(True, ttl=0)   # keep nothing
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.ok(self.search('hat'))
        self.ok(self.search('hat'))
        self.assertEqual(self.kept(), 0)
        self.assertEqual(self.ravelry.asked_by('invented_ravelry_ana').count('/patterns/search.json'), 2)
        self.app_search(True, ttl=15)
        self.assertFalse(self.ok(self.search('hat'))['cached'])
        self.assertTrue(self.ok(self.search('hat'))['cached'])
        self.assertEqual(self.kept(), 1)
        with database(write=True) as conn:
            conn.execute('UPDATE ravelry_member_cache SET expires_at=0')
        self.assertTrue(self.ok(self.search('hat'))['cached'])   # out of date: asked again with its ETag, and 304 kept it
        self.assertEqual(self.ravelry.asked_by('invented_ravelry_ana').count('/patterns/search.json'), 4)
        self.ok(self.admin.delete('/api/admin/integrations/ravelry/cache'))
        self.assertEqual(self.kept(), 0)

    def test_an_expired_answer_is_never_given_because_ravelry_failed(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.ok(self.search('hat'))
        with database(write=True) as conn:
            conn.execute('UPDATE ravelry_member_cache SET expires_at=0')
        self.ravelry.api = 503
        self.refused(self.search('hat'), 409, 'ravelry_unavailable')

    def test_an_administrators_preview_never_uses_the_members_connection(self):
        self.app_search(True)
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        mine = len(self.ravelry.asked_by('invented_ravelry_ana'))
        shown = self.ok(preview.get(DISCOVER))
        self.assertTrue(all(item['name'].endswith('for app') for item in shown['items']), shown)
        self.assertEqual(self.ok(preview.get(STATUS))['source'], 'app')
        self.assertEqual(len(self.ravelry.asked_by('invented_ravelry_ana')), mine)
        self.ok(preview.post('/api/auth/end-preview'))

    def test_friends_activity_is_the_members_own_through_their_own_connection(self):
        """ST-164: Following shows what one's own Ravelry friends did, asked with one's own token under the username
        Ravelry verified for this connection, kept for it alone and gone with it. Nobody else's, never the app's."""
        self.app_search(True)
        self.ready()
        nothing = {'enabled': False, 'activities': [], 'unavailable': ''}
        self.assertEqual(self.ok(self.ben.get(FRIENDS)), nothing, 'not connected: the read-only app has no friends')
        self.assertEqual(self.connect(), 'connected')
        first = self.ok(self.ana.get(FRIENDS))
        self.assertEqual((first['page'], first['pages'], first['cached'], first['unavailable']), (1, 2, False, ''))
        self.assertEqual([item['title'] for item in first['activities']],
                         ['invented_ravelry_ana hat 1 for invented_ravelry_ana', 'invented_ravelry_ana hat 2 for invented_ravelry_ana'])
        self.assertEqual(set(first['activities'][0]), {'id', 'kind', 'at', 'title', 'friend'})
        self.assertNotIn(PRIVATE, json.dumps(first))
        self.assertEqual(self.ravelry.asked_by('invented_ravelry_ana')[-1], '/people/invented_ravelry_ana/friends/activity.json')
        self.assertTrue(self.ok(self.ana.get(FRIENDS))['cached'], 'kept for this connection')
        second = self.ok(self.ana.get(FRIENDS, params={'page': 2}))
        self.assertEqual(([item['id'] for item in second['activities']], second['page']), ([201, 202], 2))
        # ST-165: trouble of the moment on a later page carries no page, so that page stays the one to ask again, with
        # Ravelry's own break when it gave one; the same page answers once Ravelry does.
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        self.ravelry.friends = 503
        self.assertEqual(self.ok(self.ana.get(FRIENDS, params={'page': 2})), {'enabled': True, 'activities': [], 'unavailable': 'ravelry_unavailable'})
        self.ravelry.friends = 429
        limited = self.ok(self.ana.get(FRIENDS, params={'page': 2}))
        self.assertEqual((limited['activities'], limited['unavailable'], 'page' in limited), ([], 'ravelry_rate_limited', False))
        self.assertEqual(limited['retry_after'], 40)
        self.ravelry.friends = 200
        asked = len(self.ravelry.asked_by('invented_ravelry_ana'))
        waiting = self.ok(self.ana.get(FRIENDS, params={'page': 2}))
        self.assertEqual(waiting['unavailable'], 'ravelry_rate_limited')
        self.assertTrue(0 < waiting['retry_after'] <= 40, 'the break Ravelry asked for, never shortened')
        self.assertEqual(len(self.ravelry.asked_by('invented_ravelry_ana')), asked, 'nothing is asked during the break')
        self.assertTrue(self.ok(self.ana.get(STATUS))['enabled'], 'the connection stays')
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_waits')   # the break is over
        again = self.ok(self.ana.get(FRIENDS, params={'page': 2}))
        self.assertEqual(([item['id'] for item in again['activities']], again['page'], again['unavailable']), ([201, 202], 2, ''))
        self.assertNotIn('retry_after', again)
        for page in ('0', '1001', 'x', '-1', '1.5', '١'):
            self.refused(self.ana.get(FRIENDS, params={'page': page}), 400, 'invalid_request')
        self.assertEqual(self.connect(self.ben, as_={'id': 5151, 'username': 'invented_ravelry_ben'}), 'connected')
        for_ben = self.ok(self.ben.get(FRIENDS))
        self.assertFalse(for_ben['cached'], "Ben's own, not read from Ana's")
        self.assertTrue(all(item['title'].startswith('invented_ravelry_ben hat') and item['title'].endswith('for invented_ravelry_ben')
                            for item in for_ben['activities']), for_ben)
        self.assertEqual(self.ravelry.asked_by('app'), [], 'the read-only app never asked about anybody')
        # Ravelry turning this list down ends nothing: the connection stays, and the rest of Ravelry still works.
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        for status in (403, 404):
            self.ravelry.friends = status
            refused = self.ok(self.ana.get(FRIENDS))
            self.assertEqual((refused['enabled'], refused['activities'], refused['unavailable']), (True, [], 'ravelry_unavailable'))
            self.assertEqual(self.ok(self.ana.get(STATUS)), {'enabled': True, 'source': 'account', 'reconnect': False})
        self.ravelry.friends = 200
        self.assertTrue(self.discover()['items'])
        # An administrator's preview of Ana never uses her connection.
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        asked = len(self.ravelry.searches)
        self.assertEqual(self.ok(preview.get(FRIENDS)), nothing)
        self.assertEqual(len(self.ravelry.searches), asked)
        self.ok(preview.post('/api/auth/end-preview'))
        # Ended or gone: nothing of it is given or kept.
        self.ok(self.ana.get(FRIENDS))
        self.ravelry.refresh = 'invalid_grant'
        self.expire()
        self.assertEqual(self.ok(self.ana.get(FRIENDS)), {'enabled': True, 'activities': [], 'unavailable': 'ravelry_reconnect'})
        self.ok(self.ben.delete('/api/integrations/ravelry/connection'))
        self.assertEqual(self.ok(self.ben.get(FRIENDS)), nothing)
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ravelry_member_cache').fetchone()[0], 0)
        self.nothing_leaked()

    def test_favorites_are_the_members_own_through_their_own_connection(self):
        """The patterns a member saved as favourites on Ravelry, for My Library: asked with their own token under the
        username Ravelry verified, kept for that connection alone and gone with it. Never anybody else's, never the app's,
        never a preview's; the member's own comment and tags on a favourite stay on Ravelry."""
        self.app_search(True)
        self.ready()
        nothing = {'enabled': False, 'items': [], 'unavailable': ''}
        self.assertEqual(self.ok(self.ben.get(FAVORITES)), nothing, 'not connected: the read-only app has no favourites')
        self.assertEqual(self.connect(), 'connected')
        first = self.ok(self.ana.get(FAVORITES))
        self.assertEqual((first['page'], first['pages'], first['total'], first['cached'], first['unavailable']), (1, 2, 4, False, ''))
        self.assertEqual([item['name'] for item in first['items']],
                         ['invented_ravelry_ana favourite 11 for invented_ravelry_ana', 'invented_ravelry_ana favourite 12 for invented_ravelry_ana'],
                         'only the patterns, newest saved first as Ravelry gives them; the yarn is left out')
        self.assertEqual(set(first['items'][0]), {'id', 'name', 'url', 'credit', 'free', 'saved'})
        self.assertEqual(first['items'][0]['saved'], '2026-12-01T15:00:00+00:00', 'when it was saved, not when it was published')
        self.assertEqual(first['items'][0]['url'], 'https://www.ravelry.com/patterns/library/invented-scarf')
        self.assertNotIn(PRIVATE, json.dumps(first))
        self.assertNotIn('private', json.dumps(first))
        self.assertEqual(self.ravelry.asked_by('invented_ravelry_ana')[-1], '/people/invented_ravelry_ana/favorites/list.json')
        self.assertTrue(self.ok(self.ana.get(FAVORITES))['cached'], 'kept for this connection')
        second = self.ok(self.ana.get(FAVORITES, params={'page': 2}))
        self.assertEqual(([item['id'] for item in second['items']], second['page']), ([21, 22], 2))
        for page in ('0', '1001', 'x', '-1', '1.5', '\u0661'):
            self.refused(self.ana.get(FAVORITES, params={'page': page}), 400, 'invalid_request')
        named = self.ok(self.ana.get(FAVORITES, params={'username': 'invented_ravelry_ben'}))   # a browser cannot name somebody else
        self.assertTrue(all(item['name'].endswith('for invented_ravelry_ana') for item in named['items']), named)
        self.assertEqual(self.connect(self.ben, as_={'id': 5151, 'username': 'invented_ravelry_ben'}), 'connected')
        for_ben = self.ok(self.ben.get(FAVORITES))
        self.assertFalse(for_ben['cached'], "Ben's own, not read from Ana's")
        self.assertTrue(all(item['name'].startswith('invented_ravelry_ben favourite') and item['name'].endswith('for invented_ravelry_ben')
                            for item in for_ben['items']), for_ben)
        self.assertEqual(self.ravelry.asked_by('app'), [], 'the read-only app never asked about anybody')
        # Ravelry turning this list down ends nothing; trouble of the moment carries no page, and Ravelry's own break.
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        for status in (403, 404, 503):
            self.ravelry.favorites = status
            refused = self.ok(self.ana.get(FAVORITES, params={'page': 2}))
            self.assertEqual(refused, {'enabled': True, 'items': [], 'unavailable': 'ravelry_unavailable'})
            self.assertEqual(self.ok(self.ana.get(STATUS)), {'enabled': True, 'source': 'account', 'reconnect': False})
        self.ravelry.favorites = 429
        limited = self.ok(self.ana.get(FAVORITES))
        self.assertEqual((limited['unavailable'], limited['retry_after'], 'page' in limited), ('ravelry_rate_limited', 40, False))
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_waits')
        self.ravelry.favorites = 200
        # ST-166: a page whose every entry is left out is still that page, with the way on to the next.
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        self.ravelry.favorites_yarn_page = 1
        empty = self.ok(self.ana.get(FAVORITES))
        self.assertEqual((empty['items'], empty['page'], empty['pages'], empty['total'], empty['unavailable']), ([], 1, 2, 4, ''))
        self.ravelry.favorites_yarn_page = None
        # ST-166: the connection changing while Ravelry answers keeps nothing of the old one's answer.
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        def switch():
            self.ok(self.ana.delete('/api/integrations/ravelry/connection'))
            self.assertEqual(self.connect(), 'connected')
        self.ravelry.api_during = switch
        changed = self.ok(self.ana.get(FAVORITES, params={'page': 2}))
        self.assertEqual((changed['items'], changed['unavailable']), ([], 'ravelry_connection_changed'))
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ravelry_member_cache').fetchone()[0], 0, 'nothing of it kept')
        again = self.ok(self.ana.get(FAVORITES, params={'page': 2}))
        self.assertEqual(([item['id'] for item in again['items']], again['unavailable']), ([21, 22], ''))
        # An administrator's preview of Ana never uses her connection.
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        asked = len(self.ravelry.searches)
        self.assertEqual(self.ok(preview.get(FAVORITES)), nothing)
        self.assertEqual(len(self.ravelry.searches), asked)
        self.ok(preview.post('/api/auth/end-preview'))
        # A connection to make again is said; one that ended leaves nothing kept.
        self.ok(self.ana.get(FAVORITES))
        self.ravelry.refresh = 'invalid_grant'
        self.expire()
        self.assertEqual(self.ok(self.ana.get(FAVORITES)), {'enabled': True, 'items': [], 'unavailable': 'ravelry_reconnect'})
        self.ok(self.ben.delete('/api/integrations/ravelry/connection'))
        self.assertEqual(self.ok(self.ben.get(FAVORITES)), nothing)
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ravelry_member_cache').fetchone()[0], 0)
        self.nothing_leaked()

    def test_st165_a_patterns_details_on_opening(self):
        """ST-165: one pattern's details when somebody opens them. A member with their own connection asks with it and
        gets the description too, kept for that connection alone; anybody else gets the facts through the read-only
        app, or nothing when it is not set up. Never somebody else's connection, never the app for a reconnect."""
        invented = dict(full(41, '2024-05-01', 'knitting'), gauge='22', row_gauge='30', gauge_divisor=4, yardage=250,
                        notes_html='<p>Invented notes</p><script>bad()</script><p>Second <a href="https://example.test/x">part</a></p>',
                        photos=[{'id': 9, 'medium_url': 'https://images.example.test/photo.jpg'}])
        self.ravelry.patterns = {41: invented, 404: None, 77: dict(full(78, None), gauge='22')}
        self.ready()
        self.refused(self.ben.get(PATTERN + '41'), 409, 'ravelry_not_connected')
        self.assertEqual(self.ravelry.searches, [], 'nothing is asked without a way to ask')
        self.app_search(True)
        app_answer = self.ok(self.keep(self.ben.get(PATTERN + '41')))
        self.assertEqual((app_answer['source'], app_answer['pattern']['name'], app_answer['pattern']['gauge']), ('app', 'Invented scarf for app', '22'))
        self.assertNotIn('description', app_answer['pattern'], 'the read-only app never brings a description')
        self.assertNotIn('example.test', json.dumps(app_answer))
        self.assertEqual(self.ravelry.asked_by('app'), ['/patterns.json'])
        self.assertEqual(self.connect(), 'connected')
        mine = self.ok(self.keep(self.ana.get(PATTERN + '41')))
        self.assertEqual((mine['source'], mine['cached'], mine['pattern']['name']), ('account', False, 'Invented scarf for invented_ravelry_ana'))
        self.assertEqual(mine['pattern']['description'], ['Invented notes', 'Second part'])
        self.assertNotIn('example.test', json.dumps(mine), 'no photo or link address reaches the browser')
        self.assertEqual(self.ravelry.asked_by('invented_ravelry_ana'), ['/patterns.json'], 'with her own token, once')
        self.assertTrue(self.ok(self.ana.get(PATTERN + '41'))['cached'], 'kept for her connection')
        self.assertFalse(self.ok(self.ben.get(PATTERN + '41')).get('description'), "Ben still gets the app's facts, never Ana's")
        with database() as conn:
            shared = conn.execute('SELECT COUNT(*) FROM ravelry_metadata_cache').fetchone()[0]
        self.assertEqual(shared, 1, "only the app's facts are in the shared cache")
        for number in ('0', 'x', '-1', '1.5', '\u0661', '12345678901', '9007199254740992'):
            with self.subTest(number=number):
                self.refused(self.ana.get(PATTERN + number), 400, 'invalid_request')
        self.refused(self.ana.get(PATTERN + '404'), 404, 'ravelry_pattern_missing')
        self.refused(self.ana.get(PATTERN + '77'), 409, 'ravelry_response_invalid')   # another pattern is never taken for it
        self.assertEqual(self.ok(self.ana.get(STATUS))['source'], 'account', 'trouble with one pattern ends nothing')
        # An administrator's preview of Ana never uses her connection: it gets the app's facts.
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        asked = len(self.ravelry.asked_by('invented_ravelry_ana'))
        self.assertEqual(self.ok(preview.get(PATTERN + '41'))['source'], 'app')
        self.assertEqual(len(self.ravelry.asked_by('invented_ravelry_ana')), asked)
        self.ok(preview.post('/api/auth/end-preview'))
        # A connection that ends while Ravelry answers gets nothing, and nothing of it is kept.
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        self.ravelry.api_during = lambda: self.ok(self.ana.delete('/api/integrations/ravelry/connection'))
        self.refused(self.ana.get(PATTERN + '41'), 409, 'ravelry_connection_changed')
        self.assertEqual(self.kept(), 0)
        # A connection to make again is said, and never answered by the read-only app in its place.
        self.assertEqual(self.connect(), 'connected')
        self.ravelry.refresh = 'invalid_grant'
        self.expire()
        app_asked = len(self.ravelry.asked_by('app'))
        self.refused(self.ana.get(PATTERN + '41'), 409, 'ravelry_reconnect')
        self.assertEqual(len(self.ravelry.asked_by('app')), app_asked)
        self.nothing_leaked()

    def test_st165_a_patterns_photos_only_with_ones_own_live_connection(self):
        """ST-165: a pattern's photos, for a member with their own live connection only. The photo must be in that
        pattern's details as their connection gives them now, asked again when out of date; nobody else's view and no
        copied address count, and a connection that changes while the photo comes gets nothing of it."""
        from PIL import Image
        picture = io.BytesIO()
        exif = Image.Exif()
        exif[0x010F] = 'Invented camera'   # Make
        Image.new('RGB', (40, 30), (200, 80, 40)).save(picture, 'JPEG', exif=exif.tobytes())
        invented = dict(full(41, '2024-05-01', 'knitting'), gauge='22', photos=[
            {'id': 9, 'medium2_url': 'https://images4-a.ravelrycache.com/uploads/invented/9.jpg', 'copyright_holder': 'Invented photographer'},
            {'id': 10, 'medium_url': 'http://images4-b.ravelrycache.com/uploads/invented/10.jpg'},   # http is never made https
            {'id': 11, 'medium_url': 'https://images.example.test/11.jpg'},                          # not a reviewed host
            {'id': 12, 'small2_url': 'https://images4-f.ravelrycache.com/uploads/invented/12.jpg', 'copyright_holder': {'odd': PRIVATE}}])
        other = dict(full(77, None), photos=[{'id': 55, 'medium_url': 'https://images4-a.ravelrycache.com/uploads/invented/55.jpg'}])
        self.ravelry.patterns = {41: invented, 77: other}
        downloads, during = [], []

        def download(host, target):
            downloads.append((host, target))
            if during:
                during.pop()()
            return picture.getvalue()
        patch = mock.patch.object(pictures, '_download', download)
        patch.start()
        self.addCleanup(patch.stop)
        photo = lambda pattern, number: f'{PATTERN}{pattern}/photos/{number}'
        self.ready()
        self.app_search(True)
        self.refused(self.ben.get(photo(41, 9)), 409, 'ravelry_not_connected')   # the read-only app shows no photos
        self.assertEqual(self.connect(), 'connected')
        details = self.ok(self.ana.get(PATTERN + '41'))
        self.assertEqual(details['pattern']['photos'], [{'id': 9, 'credit': 'Invented photographer'}, {'id': 12, 'credit': ''}])
        self.assertNotIn('ravelrycache', json.dumps(details), 'the address stays on the server')
        self.assertNotIn('photos', self.ok(self.ben.get(PATTERN + '41'))['pattern'], "the app's facts carry no photos")
        shown = self.ana.get(photo(41, 9))
        self.assertEqual(shown.status_code, 200, shown.text)
        self.assertEqual((shown.headers['content-type'], shown.headers['cache-control'], shown.headers['x-content-type-options']),
                         ('image/jpeg', 'private, no-store', 'nosniff'))
        with Image.open(io.BytesIO(shown.content)) as seen:
            self.assertEqual((seen.format, seen.size, dict(seen.getexif())), ('JPEG', (40, 30), {}), 'written anew, its camera left out')
        self.assertEqual(downloads, [('images4-a.ravelrycache.com', '/uploads/invented/9.jpg')])
        # Only a photo of this very pattern, as this member's connection gives it now: no other, no copied number.
        self.refused(self.ben.get(photo(41, 9)), 409, 'ravelry_not_connected')
        for pattern, number in ((41, 10), (41, 11), (41, 55), (77, 9), (41, 999)):
            with self.subTest(pattern=pattern, number=number):
                self.refused(self.ana.get(photo(pattern, number)), 404, 'ravelry_photo_missing')
        for number in ('0', 'x', '1.5', '9007199254740992'):
            self.refused(self.ana.get(photo(41, number)), 400, 'invalid_request')
        self.assertEqual(len(downloads), 1)
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        self.refused(preview.get(photo(41, 9)), 409, 'ravelry_not_connected')   # a preview never acts with her connection
        self.ok(preview.post('/api/auth/end-preview'))
        # Out of date at once, or not to be kept: the details are asked again, with the ETag, before every photo.
        for directive in ('private, max-age=0', 'no-cache', 'no-store'):
            with self.subTest(directive=directive):
                self.ravelry.cache_control = directive
                with database(write=True) as conn:
                    conn.execute('DELETE FROM ravelry_member_cache')
                asked = len(self.ravelry.asked_by('invented_ravelry_ana'))
                for _ in range(2):
                    self.assertEqual(self.ana.get(photo(41, 9)).status_code, 200)
                self.assertEqual(len(self.ravelry.asked_by('invented_ravelry_ana')), asked + 2)
                if directive == 'no-store':
                    self.assertEqual(self.kept(), 0, 'nothing of a no-store answer is kept')
        # A photo the pattern no longer shows is not shown, though it was a moment ago.
        self.ravelry.patterns[41] = dict(invented, photos=[])
        self.refused(self.ana.get(photo(41, 9)), 404, 'ravelry_photo_missing')
        self.ravelry.patterns[41] = invented
        # The connection ends while the photo comes: nothing of it is given.
        during.append(lambda: self.ok(self.ana.delete('/api/integrations/ravelry/connection')))
        self.refused(self.ana.get(photo(41, 9)), 409, 'ravelry_connection_changed')
        # A connection made anew does not inherit the older one's answers; one to make again shows nothing.
        self.ravelry.cache_control = 'private, max-age=600'
        self.assertEqual(self.connect(), 'connected')
        asked = len(self.ravelry.asked_by('invented_ravelry_ana'))
        self.assertEqual(self.ana.get(photo(41, 9)).status_code, 200)
        self.assertEqual(len(self.ravelry.asked_by('invented_ravelry_ana')), asked + 1, 'asked anew for the new connection')
        self.ravelry.refresh = 'invalid_grant'
        self.expire()
        before = len(downloads)
        self.refused(self.ana.get(photo(41, 9)), 409, 'ravelry_reconnect')
        self.assertEqual(len(downloads), before)
        # What the image host sends is a picture only when its bytes say so.
        self.assertEqual(self.connect(), 'connected')
        with mock.patch.object(pictures, '_download', lambda host, target: b'<svg xmlns="http://www.w3.org/2000/svg"><script>bad()</script></svg>'):
            self.refused(self.ana.get(photo(41, 9)), 409, 'ravelry_response_invalid')
        self.nothing_leaked()

    def test_a_copy_of_the_data_keeps_no_members_answers(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.ok(self.search('hat'))
        self.assertEqual(self.kept(), 1)
        import sqlite3
        from app.core.paths import DB_PATH
        copy = sqlite3.connect(':memory:')
        with sqlite3.connect(DB_PATH) as source:
            source.backup(copy)
        archive.forget_sign_ins(copy)
        self.assertEqual([copy.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                          for table in ('ravelry_member_cache', 'ravelry_member_waits', 'ravelry_connections')], [0, 0, 0])
        copy.close()
        self.assertEqual(self.kept(), 1)   # the live installation is as it was

    def test_bounds_of_one_connection_and_of_everybody(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        with mock.patch('app.ravelry.member.MOST_ENTRIES', 3):
            for n in range(5):
                self.ok(self.search(f'hat {n}'))
            self.assertEqual(self.kept(), 3)
        with mock.patch('app.ravelry.member.MOST_ALL_ENTRIES', 2):
            self.ok(self.search('one more'))
            self.assertEqual(self.kept(), 2)


if __name__ == '__main__':
    unittest.main()
