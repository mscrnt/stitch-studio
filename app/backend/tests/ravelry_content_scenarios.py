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
        self.seed_pages = 1        # ST-167: pages of each seeded craft search
        self.seed_failing = set()  # ST-167: crafts whose seeded search Ravelry refuses (503)
        self.seed_empty = set()    # ST-167: pages of the seeded searches that hold no rows at all
        self.offsets = {}          # ST-167: Ravelry username -> what its favourites' and friends' numbers are moved by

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
            page, moved = int(query['page']), self.offsets.get(parts.path.split('/')[2], 0)
            body = friends_page(*(dict(activity(page * 100 + n + moved), title=f'{parts.path.split("/")[2]} hat {n} for {whom}') for n in (1, 2)),
                                page=page, pages=2)
            body['activities'][0]['photo'] = {'id': page * 1000 + 1 + moved, 'copyright_holder': 'Invented friend',   # ST-167: Activity (list) photo
                                              'small2_url': f'https://images4-d.ravelrycache.com/uploads/invented/a{page}.jpg'}
        elif parts.path.endswith('/favorites/list.json'):
            if self.favorites != 200:
                raise HTTPError(request.full_url, self.favorites, 'refused', {'Retry-After': '40'} if self.favorites == 429 else {},
                                io.BytesIO(PRIVATE.encode()))
            assert query['types'] == 'pattern' and query['page_size'] == '24' and set(query) == {'types', 'page', 'page_size'}, query
            page, owner = int(query['page']), parts.path.split('/')[2]
            moved = self.offsets.get(owner, 0)
            body = {'favorites': [{'id': page * 100 + n + moved, 'type': 'pattern', 'created_at': f'2026/12/0{n} 10:00:00 -0500',
                                   'comment': PRIVATE, 'tag_list': PRIVATE,
                                   'favorited': dict(full(page * 10 + n + moved, None), name=f'{owner} favourite {page * 10 + n} for {whom}',
                                                     first_photo={'id': page * 1000 + n + moved, 'aspect_ratio': 1.0,   # ST-167
                                                                  'medium_url': f'https://images4-f.ravelrycache.com/uploads/invented/f{page}{n}.jpg'})}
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
            if query['craft'] in self.seed_failing:
                raise HTTPError(request.full_url, 503, 'unavailable', {}, io.BytesIO(PRIVATE.encode()))
            page = int(query['page'])
            first = (101 if query['craft'] == 'crochet' else 201) + (page - 1) * 10
            body = seeded(query['craft'], first, count=0 if page in self.seed_empty else 2)
            body['paginator'].update(page=page, page_count=self.seed_pages)
            for n, row in enumerate(body['patterns']):
                row['name'] = f"{row['name']} for {whom}"
                # ST-167: Pattern (list) first_photo, as documented: the first on a reviewed host, the other not.
                row['first_photo'] = {'id': row['id'] * 10, 'aspect_ratio': 0.5 if n == 0 else 1.5, 'copyright_holder': f'Invented photographer {row["id"]}',
                                      'medium2_url': f'https://images4-{"a" if n == 0 else "b"}.ravelrycache.com/uploads/invented/{row["id"]}.jpg'}
                if n == 1:
                    row['first_photo']['medium2_url'] = f'https://images.example.test/{PRIVATE}.jpg'
        else:
            kind = parts.path.split('/')[1]
            body = {kind: [{'id': 7, 'name': f"{query.get('query', '')} for {whom}", 'permalink': 'found', 'free': True,
                            'pattern_author': {'name': 'Invented designer', 'notes': PRIVATE}, 'notes': PRIVATE,
                            'first_photo': {'url': f'https://example.test/{PRIVATE}.jpg', 'id': 77, 'aspect_ratio': 1.2,   # ST-167: padded
                                            'medium2_url': 'https://images4-a.ravelrycache.com/uploads/invented/searched.jpg',
                                            'caption_html': PRIVATE, 'copyright_holder': 'Invented searched photographer'},
                            'yarn_company_name': 'Invented mill'}],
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
        # ST-167: the one documented photo, as a cover without its address; an activity without one has none.
        self.assertEqual(set(first['activities'][0]), {'id', 'kind', 'at', 'title', 'friend', 'cover'})
        self.assertEqual(set(first['activities'][1]), {'id', 'kind', 'at', 'title', 'friend'})
        self.assertEqual(first['activities'][0]['cover'], {'id': 1001, 'credit': 'Invented friend', 'ratio': None, 'from': 'friends', 'page': 1})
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
        troubled = self.ok(self.ana.get(FRIENDS, params={'page': 2}))
        self.assertRegex(troubled.pop('connection'), r'^account:[0-9a-f]{20}$')   # ST-167 R1: whose trouble it was
        self.assertEqual(troubled, {'enabled': True, 'activities': [], 'unavailable': 'ravelry_unavailable'})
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
        self.assertEqual(set(first['items'][0]), {'id', 'name', 'url', 'credit', 'free', 'saved', 'cover'})   # ST-167
        self.assertEqual(first['items'][0]['cover'], {'id': 1001, 'credit': '', 'ratio': 1.0, 'from': 'favorites', 'page': 1})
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
            self.assertRegex(refused.pop('connection'), r'^account:[0-9a-f]{20}$')   # ST-167 R1: whose trouble it was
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

    def test_st167_the_seeded_list_goes_on_a_page_at_a_time(self):
        """ST-167: each seed has its own page in the cursor; a seed that met trouble keeps its page and is asked again,
        a page whose rows all project out still leads on, and a page where nothing came gives no cursor at all."""
        self.ready()
        self.app_search(True)
        self.ravelry.seed_pages = 3
        self.assertEqual(self.connect(), 'connected')
        mine = lambda: len(self.ravelry.asked_by('invented_ravelry_ana'))
        before = mine()
        first = self.discover()
        self.assertEqual((first['next'], mine() - before), ('2.2', 3), 'two seeded searches and one request for their days')
        self.assertEqual(self.discover()['next'], '2.2')
        self.assertEqual(mine() - before, 3, 'kept and fresh: Ravelry is not asked again')
        second = self.ok(self.keep(self.ana.get(DISCOVER, params={'after': '2.2'})))
        self.assertEqual((sorted(item['id'] for item in second['items']), second['next']), ([111, 112, 211, 212], '3.3'))
        self.assertFalse({item['id'] for item in first['items']} & {item['id'] for item in second['items']})
        # A seed in trouble keeps its page; the other goes on.
        self.ravelry.seed_failing = {'crochet'}
        partial = self.ok(self.keep(self.ana.get(DISCOVER, params={'after': '3.3'})))
        self.assertEqual(([item['id'] for item in partial['items'] if item['id'] < 200], partial['next']), ([], '3.0'))
        # Nothing came: no cursor, and Ravelry's break is passed on.
        self.ravelry.seed_failing = set()
        self.ravelry.api, self.ravelry.retry_after = 429, 30
        failed = self.ok(self.keep(self.ana.get(DISCOVER, params={'after': '3.0'})))
        self.assertNotIn('next', failed)
        self.assertEqual((failed['items'], failed['unavailable'], failed['retry_after']), ([], 'ravelry_rate_limited', 30))
        asked = mine()
        self.assertNotIn('next', self.ok(self.ana.get(DISCOVER, params={'after': '3.0'})))
        self.assertEqual(mine(), asked, 'nobody asks again while Ravelry wants a break')
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_waits')
        self.ravelry.api, self.ravelry.retry_after = 200, None
        last = self.ok(self.keep(self.ana.get(DISCOVER, params={'after': '3.0'})))
        self.assertEqual(([item['id'] for item in last['items']], last['next']), ([121, 122], None), 'the list ends')
        # A page with no rows still leads on.
        self.ravelry.seed_empty = {2}
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        empty = self.ok(self.keep(self.ana.get(DISCOVER, params={'after': '2.2'})))
        self.assertEqual((empty['items'], empty['next']), ([], '3.3'))
        for after in ('x', '0.0', '1001.1', '1.2.3', '2', '\u0662.1', ' 1.1'):
            with self.subTest(after=after):
                self.refused(self.ana.get(DISCOVER, params={'after': after}), 400, 'invalid_request')
        # The read-only app pages the same way, with its own cache.
        general = self.ok(self.keep(self.ben.get(DISCOVER, params={'after': '2.2'})))
        self.assertEqual(general['next'], '3.3')
        self.nothing_leaked()

    def test_st167_each_page_names_the_source_it_came_through(self):
        """ST-167: every page of a list names its source as a digest, also a page that met trouble of the moment, so a
        browser never adds a page of a new source to the list of the old one: the same over the pages and while tokens
        are renewed, another once the member connects anew or the read-only app's settings change. It is only said,
        never used to choose a connection, and holds no connection number, token or secret."""
        member, app_source = r'^account:[0-9a-f]{20}$', r'^app:[0-9a-f]{20}$'
        self.ready()
        self.app_search(True)
        app_first = self.discover(self.ben)['connection']
        self.assertRegex(app_first, app_source)
        self.assertEqual(self.ok(self.keep(self.ben.get(DISCOVER + '?after=2.2')))['connection'], app_first)
        self.app_search(True, ttl=30)   # the administrator's new settings: another source
        self.assertNotEqual(self.discover(self.ben)['connection'], app_first)
        self.assertEqual(self.connect(), 'connected')
        first = self.discover()['connection']
        self.assertRegex(first, member)
        self.assertEqual(self.ok(self.keep(self.ana.get(DISCOVER + '?after=2.2')))['connection'], first)
        self.ravelry.patterns = {}
        self.assertEqual(self.ok(self.keep(self.ana.get(FRIENDS)))['connection'], first)
        self.assertEqual(self.ok(self.keep(self.ana.get(FAVORITES)))['connection'], first)
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        before = self.tokens(self.row())[0]
        self.expire()
        self.assertEqual(self.discover()['connection'], first, 'a renewed token is the same source')
        self.assertNotEqual(self.tokens(self.row())[0], before)
        # Trouble of the moment under the same source says so too: the browser keeps its cards and asks again.
        self.ravelry.api, self.ravelry.retry_after = 429, 42
        for path, rows in ((DISCOVER + '?after=3.3', 'items'), (FRIENDS + '?page=2', 'activities'), (FAVORITES + '?page=2', 'items')):
            with self.subTest(path=path):
                troubled = self.ok(self.keep(self.ana.get(path)))
                self.assertEqual((troubled[rows], troubled['unavailable'], troubled['connection']), ([], 'ravelry_rate_limited', first))
                self.assertTrue(0 < troubled['retry_after'] <= 42, troubled)   # Ravelry's own break, as it runs down
                self.assertNotIn('next', troubled)
        # Connected anew, then page 2 meets trouble: it is the new source's trouble, and says so.
        self.ravelry.api, self.ravelry.retry_after = 200, None
        old_id = self.row()['connection_id']
        self.ok(self.ana.delete('/api/integrations/ravelry/connection'))
        self.assertEqual(self.connect(), 'connected')
        self.ravelry.api = 503
        for path, rows in ((DISCOVER + '?after=2.2', 'items'), (FRIENDS + '?page=2', 'activities'), (FAVORITES + '?page=2', 'items')):
            with self.subTest(path=path, after='replacement'):
                troubled = self.ok(self.keep(self.ana.get(path)))
                self.assertEqual((troubled[rows], troubled['unavailable']), ([], 'ravelry_unavailable'))
                self.assertRegex(troubled['connection'], member)
                self.assertNotEqual(troubled['connection'], first, 'the new source: the browser clears the old list first')
        again = troubled['connection']
        self.ravelry.api = 200
        recovered = self.ok(self.keep(self.ana.get(DISCOVER + '?after=2.2')))
        self.assertEqual((recovered['connection'], 'next' in recovered, recovered['unavailable']), (again, True, ''), 'recovered under the new source')
        self.assertNotEqual(self.discover(self.ben)['connection'], again)
        everything = '\n'.join(self.answers)
        self.assertNotIn(old_id, everything)
        self.assertNotIn(self.row()['connection_id'], everything)
        self.nothing_leaked()

    def test_st167_a_connection_that_ends_while_ravelry_fails_ends_the_list(self):
        """ST-167: Ravelry fails a later page while the member disconnects, connects anew or has to connect again: the
        answer says so (ravelry_connection_changed, ravelry_reconnect), with no source, so the browser clears its list;
        never trouble of the moment, which it would wait out with the old cards. A member turned off meanwhile stays a
        refusal, and trouble under the same live connection still names it and keeps Ravelry's break."""
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.ravelry.patterns = {}
        first = {path: self.ok(self.keep(self.ana.get(path))) for path in (FRIENDS, FAVORITES)}
        source = first[FRIENDS]['connection']
        self.assertRegex(source, r'^account:[0-9a-f]{20}$')

        def disconnect():
            self.ok(self.ana.delete('/api/integrations/ravelry/connection'))

        def replace():
            disconnect()
            self.assertEqual(self.connect(), 'connected')

        def to_connect_again():
            with database(write=True) as conn:
                conn.execute("UPDATE ravelry_connections SET status='reconnect',access_token='',refresh_token='',version=version+1 "
                             "WHERE user_id=?", (self.ana_user['id'],))   # as when its tokens can no longer be renewed

        for path, rows in ((FRIENDS + '?page=2', 'activities'), (FAVORITES + '?page=2', 'items')):
            for during, code in ((disconnect, 'ravelry_connection_changed'), (replace, 'ravelry_connection_changed'),
                                 (to_connect_again, 'ravelry_reconnect')):
                with self.subTest(path=path, during=during.__name__):
                    if self.row() is None or self.row()['status'] != 'connected':
                        if self.row() is not None:
                            disconnect()
                        self.assertEqual(self.connect(), 'connected')
                    self.ravelry.api, self.ravelry.api_during = 503, during
                    asked = len(self.ravelry.asked)
                    ended = self.ok(self.keep(self.ana.get(path)))
                    self.assertGreater(len(self.ravelry.asked), asked, 'Ravelry was asked, and failed while the connection ended')
                    self.assertIsNone(self.ravelry.api_during)
                    self.assertEqual(ended, {'enabled': True, rows: [], 'unavailable': code}, 'no source and no break: the list ends')
                    self.ravelry.api = 200
        # Turned off while Ravelry fails: a refusal of the account, never Ravelry's trouble.
        if self.row() is None or self.row()['status'] != 'connected':
            if self.row() is not None:
                disconnect()
            self.assertEqual(self.connect(), 'connected')
        live = self.ok(self.keep(self.ana.get(FRIENDS)))['connection']

        def turn_off():
            with database(write=True) as conn:
                conn.execute("UPDATE users SET disabled_at='2026-12-23' WHERE id=?", (self.ana_user['id'],))
        for path in (FRIENDS + '?page=2', FAVORITES + '?page=2'):
            with self.subTest(path=path, during='turn_off'):
                self.ravelry.api, self.ravelry.api_during = 503, turn_off
                self.refused(self.keep(self.ana.get(path)), 403, 'account_not_active')
                with database(write=True) as conn:
                    conn.execute('UPDATE users SET disabled_at=NULL WHERE id=?', (self.ana_user['id'],))
        # The same live connection meeting trouble of the moment: its source and Ravelry's break, as before.
        self.ravelry.api, self.ravelry.retry_after = 429, 42
        for path, rows in ((FRIENDS + '?page=2', 'activities'), (FAVORITES + '?page=2', 'items')):
            with self.subTest(path=path, during='nothing'):
                troubled = self.ok(self.keep(self.ana.get(path)))
                self.assertEqual((troubled[rows], troubled['unavailable'], troubled['connection']), ([], 'ravelry_rate_limited', live))
                self.assertTrue(0 < troubled['retry_after'] <= 42, troubled)
        self.ravelry.api, self.ravelry.retry_after = 200, None
        self.nothing_leaked()

    def test_st167_a_cover_in_one_members_list_is_never_fetched_for_another(self):
        """ST-167: two members with their own Ravelry accounts: a favourite's or a friend's activity's cover that is in
        Ana's list only is refused for Ben, and nothing is downloaded for it; each gets their own."""
        from PIL import Image
        picture = io.BytesIO()
        Image.new('RGB', (40, 50), (20, 120, 60)).save(picture, 'JPEG')
        downloads = []
        patch = mock.patch.object(pictures, '_download', lambda host, target: downloads.append(target) or picture.getvalue())
        patch.start()
        self.addCleanup(patch.stop)
        self.ready()
        self.ravelry.offsets = {'invented_ravelry_ben': 50}   # Ben's Ravelry favourites and friends are others
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(self.connect(self.ben, as_={'id': 5151, 'username': 'invented_ravelry_ben'}), 'connected')
        self.ravelry.patterns = {}
        cover = lambda source, row: f"/api/integrations/ravelry/covers/{source}/1/{row['id']}/{row['cover']['id']}"
        for path, rows, source in ((FAVORITES, 'items', 'favorites'), (FRIENDS, 'activities', 'friends')):
            with self.subTest(source=source):
                hers = [row for row in self.ok(self.keep(self.ana.get(path)))[rows] if row.get('cover')]
                his = [row for row in self.ok(self.keep(self.ben.get(path)))[rows] if row.get('cover')]
                self.assertTrue(hers and his)
                self.assertFalse({(row['id'], row['cover']['id']) for row in hers} & {(row['id'], row['cover']['id']) for row in his})
                before = len(downloads)
                self.refused(self.ben.get(cover(source, hers[0])), 404, 'ravelry_photo_missing')
                self.refused(self.ana.get(cover(source, his[0])), 404, 'ravelry_photo_missing')
                self.assertEqual(len(downloads), before, 'nothing downloaded for a cover that is not in their own list')
                self.assertEqual(self.ben.get(cover(source, his[0])).status_code, 200)
                self.assertEqual(self.ana.get(cover(source, hers[0])).status_code, 200)
        self.nothing_leaked()

    def test_st167_covers_still_being_worked_on_hold_their_place(self):
        """ST-167: a cover holds its place on the server until its own work ends, also when its browser stopped
        waiting; one more is refused as busy at once, before anything is asked of Ravelry, and nothing waits in line."""
        import threading
        from PIL import Image
        from app.ravelry import service
        picture = io.BytesIO()
        Image.new('RGB', (40, 50), (20, 120, 60)).save(picture, 'JPEG')
        started, go, downloads = threading.Semaphore(0), threading.Event(), []

        def download(host, target):
            downloads.append(target)
            started.release()
            self.assertTrue(go.wait(20))
            return picture.getvalue()
        patch = mock.patch.object(pictures, '_download', download)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(go.set)
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        found = self.discover()
        mine = [(item['cover']['from'], item['id'], item['cover']['id']) for item in found['items'] if item.get('cover')]
        self.assertGreaterEqual(len(mine), 2)
        path = lambda one: f'/api/integrations/ravelry/covers/{one[0]}/1/{one[1]}/{one[2]}'
        answers = []
        slow = [threading.Thread(target=lambda one=one: answers.append(self.ana.get(path(one)).status_code)) for one in mine[:2]]
        for thread in slow:
            thread.start()
        for _ in slow:
            self.assertTrue(started.acquire(timeout=20), 'both covers are on their way')
        asked = len(self.ravelry.asked)
        self.refused(self.ana.get(path(mine[0])), 429, 'ravelry_busy')
        self.assertEqual((len(self.ravelry.asked), len(downloads)), (asked, 2), 'nothing asked of Ravelry for the one refused')
        self.assertEqual(service._covering, {self.ana_user['id']: 2})
        go.set()
        for thread in slow:
            thread.join(20)
        self.assertEqual(answers, [200, 200])
        self.assertEqual(service._covering, {}, 'each place is given back when its work ends')
        self.assertEqual(self.ana.get(path(mine[0])).status_code, 200)
        with mock.patch.object(service, 'COVERS_ALL', 0):   # everybody's places taken: refused before anything else
            self.refused(self.ana.get(path(mine[0])), 429, 'ravelry_busy')
        self.nothing_leaked()

    def test_st167_covers_only_through_ones_own_connection(self):
        """ST-167: a card's one cover comes from the list the member's own connection gave, through the ST-165 photo
        service: never for the read-only app or a preview, never the address, and only while that connection holds."""
        from PIL import Image
        picture = io.BytesIO()
        Image.new('RGB', (40, 50), (20, 120, 60)).save(picture, 'JPEG')
        downloads, during = [], []

        def download(host, target):
            downloads.append((host, target))
            if during:
                during.pop()()
            return picture.getvalue()
        patch = mock.patch.object(pictures, '_download', download)
        patch.start()
        self.addCleanup(patch.stop)
        cover = lambda source, page, item, photo: f'/api/integrations/ravelry/covers/{source}/{page}/{item}/{photo}'
        self.ready()
        self.app_search(True)
        general = self.discover(self.ben)
        self.assertFalse(any('cover' in item for item in general['items']), 'the read-only app shows no pictures')
        self.refused(self.ben.get(cover('crochet', 1, 101, 1010)), 409, 'ravelry_not_connected')
        self.assertEqual(self.connect(), 'connected')
        # A search of words never carries a cover, also with her own token: nothing of its photo crosses or is kept.
        for kind in ('patterns', 'yarns'):
            searched = self.ok(self.search(kind=kind))
            self.assertEqual(searched['items'][0]['name'], 'hat for invented_ravelry_ana')
            self.assertNotIn('cover', searched['items'][0])
            self.assertNotIn('ravelrycache', json.dumps(searched))
            self.assertNotIn('Invented searched photographer', json.dumps(searched))
            self.assertTrue(searched['items'][0]['url'].startswith('https://www.ravelry.com/'), 'the safe link stays')
        found = self.discover()
        covers = {item['id']: item.get('cover') for item in found['items']}
        self.assertEqual(covers[101], {'id': 1010, 'credit': 'Invented photographer 101', 'ratio': 0.8, 'from': 'crochet', 'page': 1})
        self.assertEqual(covers[201], {'id': 2010, 'credit': 'Invented photographer 201', 'ratio': 0.8, 'from': 'knitting', 'page': 1})
        self.assertIsNone(covers[102], 'a photo on a host that is not reviewed is left out')
        self.assertNotIn('ravelrycache', json.dumps(found), 'the address stays on the server')
        with database() as conn:
            self.assertNotIn('ravelrycache', '\n'.join(conn.iterdump()), 'sealed in her own cache only')
        shown = self.ana.get(cover('crochet', 1, 101, 1010))
        self.assertEqual(shown.status_code, 200, shown.text)
        self.assertEqual((shown.headers['content-type'], shown.headers['cache-control'], shown.headers['x-content-type-options']),
                         ('image/jpeg', 'private, no-store', 'nosniff'))
        self.assertEqual(downloads, [('images4-a.ravelrycache.com', '/uploads/invented/101.jpg')])
        for source, page, item, photo, status, code in (
                ('crochet', 1, 101, 2010, 404, 'ravelry_photo_missing'), ('knitting', 1, 101, 1010, 404, 'ravelry_photo_missing'),
                ('crochet', 2, 101, 1010, 404, 'ravelry_photo_missing'), ('crochet', 1, 102, 1020, 404, 'ravelry_photo_missing'),
                ('yarns', 1, 101, 1010, 400, 'invalid_request'), ('crochet', 0, 101, 1010, 400, 'invalid_request'),
                ('crochet', 1001, 101, 1010, 400, 'invalid_request'), ('crochet', 1, 'x', 1010, 400, 'invalid_request')):
            with self.subTest(source=source, page=page, item=item, photo=photo):
                self.refused(self.ana.get(cover(source, page, item, photo)), status, code)
        self.assertEqual(len(downloads), 1)
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        self.assertFalse(any('cover' in item for item in self.ok(preview.get(DISCOVER))['items']), 'a preview never acts with her connection')
        self.refused(preview.get(cover('crochet', 1, 101, 1010)), 409, 'ravelry_not_connected')
        self.ok(preview.post('/api/auth/end-preview'))
        # Out of date at once: the list is asked again, with its ETag, before every cover: one request each, no more.
        self.ravelry.cache_control = 'private, max-age=0'
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_member_cache')
        self.discover()
        asked = len(self.ravelry.asked_by('invented_ravelry_ana'))
        for _ in range(2):
            self.assertEqual(self.ana.get(cover('crochet', 1, 101, 1010)).status_code, 200)
        self.assertEqual(len(self.ravelry.asked_by('invented_ravelry_ana')), asked + 2)
        self.ravelry.cache_control = 'private, max-age=600'
        # Her favourites and her friends' activity carry covers the same way, each from its own list and page.
        self.ravelry.patterns = {}
        favourites = self.ok(self.keep(self.ana.get(FAVORITES)))
        self.assertNotIn('ravelrycache', json.dumps(favourites))
        friends = self.ok(self.keep(self.ana.get(FRIENDS)))
        self.assertNotIn('ravelrycache', json.dumps(friends))
        for listed, source in ((favourites['items'], 'favorites'), (friends['activities'], 'friends')):
            with self.subTest(source=source):
                held = [row for row in listed if row.get('cover')]
                self.assertTrue(held, 'a documented photo on a reviewed host becomes a cover')
                self.assertEqual((held[0]['cover']['from'], held[0]['cover']['page']), (source, 1))
                self.assertEqual(self.ana.get(cover(source, 1, held[0]['id'], held[0]['cover']['id'])).status_code, 200)
                self.refused(self.ben.get(cover(source, 1, held[0]['id'], held[0]['cover']['id'])), 409, 'ravelry_not_connected')
        # The connection ends while the cover comes: nothing of it is given.
        during.append(lambda: self.ok(self.ana.delete('/api/integrations/ravelry/connection')))
        self.refused(self.ana.get(cover('crochet', 1, 101, 1010)), 409, 'ravelry_connection_changed')
        self.refused(self.ana.get(cover('crochet', 1, 101, 1010)), 409, 'ravelry_not_connected')
        # One to make again shows nothing and downloads nothing.
        self.assertEqual(self.connect(), 'connected')
        self.discover()
        self.ravelry.refresh = 'invalid_grant'
        self.expire()
        before = len(downloads)
        self.refused(self.ana.get(cover('crochet', 1, 101, 1010)), 409, 'ravelry_reconnect')
        self.assertEqual(len(downloads), before)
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
