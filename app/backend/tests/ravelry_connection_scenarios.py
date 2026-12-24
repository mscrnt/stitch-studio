"""Members' own Ravelry accounts through the API (ST-152), run by test_ravelry_connections.py in a fresh process.

Ravelry is never asked. `Ravelry` below stands in for both of its addresses: it gives codes the way the consent page
would, checks the client in the Authorization header, the PKCE verifier against the challenge of the authorization
address and the exact redirect URI, and answers the token and current_user requests that the server makes."""
import base64
import hashlib
import io
import json
import logging
import secrets as random
import sqlite3
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app.backups import archive
from app.core.database import database
from app.core.paths import DATA_ROOT
from app.main import app
from app.ravelry import connections, oauth, secrets
from project_scenarios import Household

SETUP = '/api/admin/integrations/ravelry/accounts'
CONNECTION = '/api/integrations/ravelry/connection'
ORIGIN = 'https://stitch.example.test'
CLIENT, SECRET = 'invented-client', 'invented-client-secret'
PRIVATE = 'zz-never-crosses-zz'   # every value that must stay on Ravelry carries it


def s256(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()


class Answer(io.BytesIO):
    headers = {'Content-Type': 'application/json'}


class Ravelry:
    """Both Ravelry addresses, invented. `refresh` and `identity` choose how they answer; `during` runs inside the next
    token request, to change something while the server waits for Ravelry. `broken` (status, body) answers every token
    request that passes the client and code checks instead; `expires` is the expires_in given (None: left out)."""

    def __init__(self, client=(CLIENT, SECRET)):
        self.client, self.codes, self.refreshes, self.access, self.asked = client, {}, {}, {}, []
        self.refresh, self.identity, self.during, self.broken, self.expires = 'rotate', 200, None, None, 3600
        self.who = {'id': 4242, 'username': 'invented_ravelry_ana'}

    def approve(self, address, who=None):
        """What Ravelry's consent page does when the member allows it: a code for the browser to bring back."""
        parts = urlsplit(address)
        assert (parts.scheme, parts.netloc, parts.path) == ('https', 'auth.ravelry.com', '/oauth2/auth'), address
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        code = 'code-' + random.token_hex(8)
        self.codes[code] = dict(query, who=who or self.who)
        return code, query['state']

    def open(self, request, timeout=None):
        self.asked.append(request)
        if request.full_url == oauth.TOKEN:
            return self.token(request)
        if request.full_url == oauth.IDENTITY:
            return self.whom(request)
        raise AssertionError('not Ravelry: ' + request.full_url)

    def refused(self, status, code=None, **headers):
        body = json.dumps({'error': code, 'error_description': PRIVATE}).encode() if code else b''
        raise HTTPError(oauth.TOKEN, status, 'refused', headers, io.BytesIO(body))

    def token(self, request):
        if self.during:
            action, self.during = self.during, None
            action()
        if request.get_header('Authorization') != 'Basic ' + base64.b64encode(f'{self.client[0]}:{self.client[1]}'.encode()).decode():
            self.refused(401, 'invalid_client')
        body = {key: values[0] for key, values in parse_qs(request.data.decode()).items()}
        assert 'client_secret' not in body and 'client_id' not in body, body
        if body['grant_type'] == 'authorization_code':
            issued = self.codes.pop(body['code'], None)
            if not issued or s256(body['code_verifier']) != issued['code_challenge'] or body['redirect_uri'] != issued['redirect_uri']:
                self.refused(400, 'invalid_grant')
            return self.answered() or self.tokens(issued['who'])
        assert body['grant_type'] == 'refresh_token', body
        if self.broken:
            return self.answered()
        if isinstance(self.refresh, int):
            self.refused(self.refresh, **({'Retry-After': '30'} if self.refresh == 429 else {}))
        if self.refresh == 'invalid_grant' or body['refresh_token'] not in self.refreshes:
            self.refused(400, 'invalid_grant')
        if self.refresh == 'omit':
            return self.tokens(self.refreshes[body['refresh_token']], renewal=False)
        return self.tokens(self.refreshes.pop(body['refresh_token']))

    def answered(self):
        if not self.broken:
            return None
        status, body = self.broken
        if status != 200:
            raise HTTPError(oauth.TOKEN, status, 'refused', {}, io.BytesIO(body))
        return Answer(body)

    def tokens(self, who, renewal=True):
        access = 'access-' + random.token_hex(8)
        self.access[access] = who
        answer = {'access_token': access, 'token_type': 'Bearer', 'scope': 'offline_access'}
        if self.expires is not None:
            answer['expires_in'] = self.expires
        if renewal:
            answer['refresh_token'] = 'refresh-' + random.token_hex(8)
            self.refreshes[answer['refresh_token']] = who
        return Answer(json.dumps(answer).encode())

    def whom(self, request):
        if self.identity != 200:
            raise HTTPError(oauth.IDENTITY, self.identity, 'refused', {}, io.BytesIO(b''))
        who = self.access.get(request.get_header('Authorization').removeprefix('Bearer '))
        if who is None:
            raise HTTPError(oauth.IDENTITY, 401, 'refused', {}, io.BytesIO(b''))
        return Answer(json.dumps({'user': {**who, 'email': f'{PRIVATE}@example.test', 'about_me': PRIVATE,
                                           'photo_url': f'https://example.test/{PRIVATE}.jpg', 'location': PRIVATE}}).encode())

    def token_requests(self):
        return [request for request in self.asked if request.full_url == oauth.TOKEN]

    def everything(self):
        """Every code, token and secret this Ravelry handed out or was given."""
        return [*self.codes, *self.refreshes, *self.access, self.client[1]]


class Helpers(Household):
    """A household, the invented Ravelry and the steps of connecting; no scenarios of its own (also for
    ravelry_content_scenarios.py)."""

    def setUp(self):
        with database(write=True) as conn:
            conn.execute('DELETE FROM ravelry_connections')
            conn.execute('DELETE FROM ravelry_oauth_pending')
            conn.execute("UPDATE ravelry_oauth_settings SET client_id='',client_secret='',origin='',version=version+1,generation=generation+1")
            conn.execute('UPDATE users SET disabled_at=NULL')
        self.ravelry = Ravelry()
        patch = mock.patch.object(oauth, 'build_opener', lambda *handlers: self.ravelry)
        patch.start()
        self.addCleanup(patch.stop)
        self.answers = []   # every answer the members and the administrator were given, to look for what must not be there

    # helpers
    def keep(self, response):
        self.answers.append(response.text + json.dumps(dict(response.headers)))
        return response

    def setup(self, client_id=CLIENT, secret=SECRET, origin=ORIGIN, **more):
        current = self.ok(self.admin.get(SETUP))
        return self.keep(self.admin.put(SETUP, json={'version': current['version'], 'client_id': client_id,
                                                      'client_secret': secret, 'origin': origin, **more}))

    def ready(self, **more):
        return self.ok(self.setup(**more))

    def start(self, who=None):
        return self.ok(self.keep((who or self.ana).post('/api/integrations/ravelry/connect')))['address']

    def back(self, who=None, **params):
        response = self.keep((who or self.ana).get(oauth.CALLBACK_PATH, params=params, follow_redirects=False))
        self.assertEqual(response.status_code, 303, response.text)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        # Through the real security middleware: no Referer carries this address on to the page or anything it loads.
        self.assertEqual(response.headers['referrer-policy'], 'no-referrer')
        location = response.headers['location']
        self.assertTrue(location.startswith('/#ravelry='), location)
        self.assertIn(location.removeprefix('/#ravelry='), connections.OUTCOMES)
        return location.removeprefix('/#ravelry=')

    def connect(self, who=None, as_=None):
        code, state = self.ravelry.approve(self.start(who), as_)
        return self.back(who, code=code, state=state)

    def status(self, who=None):
        return self.ok(self.keep((who or self.ana).get(CONNECTION)))

    def row(self, user=None):
        with database() as conn:
            found = conn.execute('SELECT * FROM ravelry_connections WHERE user_id=?', (user or self.ana_user['id'],)).fetchone()
            return dict(found) if found else None

    def tokens(self, row):
        owner = (row['user_id'], 'normal', row['generation'])
        return (secrets.open_for(b'member tokens', row['access_token'], *owner) if row['access_token'] else '',
                secrets.open_for(b'member tokens', row['refresh_token'], *owner) if row['refresh_token'] else '')

    def expire(self):
        with database(write=True) as conn:
            conn.execute('UPDATE ravelry_connections SET expires_at=0')

    def pending(self):
        with database() as conn:
            return conn.execute('SELECT COUNT(*) FROM ravelry_oauth_pending').fetchone()[0]

    def dump(self):
        with database() as conn:
            return '\n'.join(conn.iterdump())

    def nothing_leaked(self):
        shown = '\n'.join(self.answers)
        stored = self.dump()
        for value in self.ravelry.everything():
            self.assertNotIn(value, shown)
            self.assertNotIn(value, stored)
        self.assertNotIn(PRIVATE, shown + stored)


class Scenarios(Helpers):
    # the operator's client
    def test_only_an_administrator_sets_up_the_client_and_its_secret_never_comes_back(self):
        for response in (self.ana.get(SETUP), self.ben.put(SETUP, json={})):
            self.assertEqual(response.status_code, 403, response.text)
        empty = self.ok(self.admin.get(SETUP))
        self.assertEqual((empty['ready'], empty['secret_set'], empty['callback']), (False, False, ''))
        self.assertFalse(self.status()['available'])
        self.refused(self.ana.post('/api/integrations/ravelry/connect'), 409, 'ravelry_setup_missing')
        for origin, code in (('http://stitch.example.test', 'ravelry_origin_needs_https'), ('http://localhost:8080', 'ravelry_origin_needs_https'),
                             ('https://stitch.example.test/app', 'ravelry_origin_invalid'),
                             ('stitch.example.test', 'ravelry_origin_invalid')):
            self.refused(self.setup(origin=origin), 400, code)
        self.refused(self.setup(client_id=''), 400, 'ravelry_setup_invalid')
        shown = self.ready()
        self.assertEqual((shown['ready'], shown['secret_set'], shown['secret_readable'], shown['client_id'], shown['origin'], shown['callback']),
                         (True, True, True, CLIENT, ORIGIN, ORIGIN + '/api/integrations/ravelry/callback'))
        self.assertNotIn('client_secret', shown)
        self.assertTrue(self.status()['available'])
        self.assertNotIn(SECRET, self.dump())   # sealed
        stale = shown['version']
        self.ready()
        self.refused(self.admin.put(SETUP, json={'version': stale, 'client_id': CLIENT, 'client_secret': '', 'origin': ORIGIN}),
                     409, 'ravelry_setup_changed')
        # A member's connection lives through the same secret entered again and through a save without one, and goes with
        # anything else: another secret, another client, another address, removal.
        self.assertEqual(self.connect(), 'connected')
        for change, kept in (({}, True), ({'secret': ''}, True), ({'secret': 'another-secret'}, False), ({'client_id': 'another'}, False),
                             ({'origin': 'https://other.example.test'}, False), ({'remove': True}, False)):
            with self.subTest(change=change):
                self.ravelry.client = (CLIENT, SECRET)
                self.ready()
                self.assertEqual(self.connect(), 'connected')
                with database() as conn:
                    before = conn.execute('SELECT generation FROM ravelry_oauth_settings').fetchone()[0]
                self.start()   # an authorization on its way, too
                self.ready(**change)
                with database() as conn:
                    after = conn.execute('SELECT generation FROM ravelry_oauth_settings').fetchone()[0]
                self.assertEqual((self.row() is not None, after == before), (kept, kept))
                self.assertEqual(self.pending(), 1 if kept else 0)
        removed = self.ok(self.admin.get(SETUP))
        self.assertEqual((removed['ready'], removed['client_id'], removed['secret_set'], removed['origin']), (False, '', False, ''))
        self.assertFalse(self.status()['available'])
        with database() as conn:   # the read-only search settings are not touched by any of this
            self.assertEqual(tuple(conn.execute('SELECT enabled, username, credentials FROM ravelry_settings').fetchone()), (0, '', ''))

    def test_the_suggested_address_is_the_https_mail_address_and_is_never_used_unsaved(self):
        with database(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('mail_origin', 'https://mail.example.test')")
        try:
            shown = self.ok(self.admin.get(SETUP))
            self.assertEqual((shown['suggested_origin'], shown['origin'], shown['callback']), ('https://mail.example.test', '', ''))
            self.ready(origin='')
            self.assertFalse(self.status()['available'])
        finally:
            with database(write=True) as conn:
                conn.execute("DELETE FROM app_settings WHERE key='mail_origin'")

    # a member connects
    def test_connect_status_check_and_disconnect(self):
        self.ready()
        self.assertEqual(self.status(), {'available': True, 'connected': False, 'reconnect': False, 'ravelry_username': '',
                                         'connected_at': '', 'read_only': False, 'pdf': {'connected': False, 'reconnect': False}})
        address = self.start()
        self.assertEqual(self.pending(), 1)
        code, state = self.ravelry.approve(address)
        self.assertEqual(self.ravelry.codes[code]['scope'], 'offline_access')
        self.assertEqual(self.ravelry.codes[code]['redirect_uri'], ORIGIN + '/api/integrations/ravelry/callback')
        self.assertEqual(self.back(code=code, state=state), 'connected')
        self.assertEqual(self.pending(), 0)
        shown = self.status()
        self.assertEqual((shown['connected'], shown['reconnect'], shown['ravelry_username']), (True, False, 'invented_ravelry_ana'))
        self.assertEqual(self.status(self.ben)['connected'], False)   # one member's connection is nobody else's
        row = self.row()
        self.assertEqual((row['ravelry_user_id'], row['status'], row['scope'], row['version']), (4242, 'connected', 'offline_access', 1))
        access, renewal = self.tokens(row)
        self.assertIn(access, self.ravelry.access)
        self.assertIn(renewal, self.ravelry.refreshes)
        # Checking asks Ravelry with the token it has while that is good, and refreshes one that is about to end.
        asked = len(self.ravelry.token_requests())
        self.assertTrue(self.ok(self.keep(self.ana.post(CONNECTION + '/check')))['connected'])
        self.assertEqual(len(self.ravelry.token_requests()), asked)
        self.expire()
        self.ravelry.who['username'] = 'invented_ravelry_renamed'
        self.assertEqual(self.ok(self.keep(self.ana.post(CONNECTION + '/check')))['ravelry_username'], 'invented_ravelry_renamed')
        self.assertEqual(len(self.ravelry.token_requests()), asked + 1)
        fresh = self.tokens(self.row())
        self.assertNotIn(renewal, self.ravelry.refreshes)   # rotated: the new one is kept, the old one is gone
        self.assertEqual((fresh[1] in self.ravelry.refreshes, fresh[0] != access), (True, True))
        self.assertEqual(self.ok(self.keep(self.ana.delete(CONNECTION)))['connected'], False)
        self.assertIsNone(self.row())
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_not_connected')
        self.nothing_leaked()

    def test_connecting_again_replaces_the_connection(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        first = self.row()
        self.assertEqual(self.connect(as_={'id': 5151, 'username': 'invented_other_ravelry'}), 'connected')
        second = self.row()
        self.assertNotEqual(second['connection_id'], first['connection_id'])
        self.assertEqual((second['ravelry_user_id'], self.status()['ravelry_username']), (5151, 'invented_other_ravelry'))
        # A new Connect replaces the one still on its way: the earlier state is no good any more.
        code, state = self.ravelry.approve(self.start())
        self.start()
        self.assertEqual(self.back(code=code, state=state), 'expired')
        self.assertEqual(self.row()['connection_id'], second['connection_id'])

    # what a callback may not do
    def test_denied_unknown_replayed_parallel_and_late_callbacks(self):
        self.ready()
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.back(error='access_denied', state=state), 'cancelled')
        self.assertEqual(self.back(code=code, state=state), 'expired')   # the state was used up by the refusal
        self.assertEqual(self.back(code=code, state='x' * 43), 'expired')
        self.assertEqual(self.back(code=code), 'expired')
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.back(state=state), 'failed')   # no code
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.back(error='server_error', state=state), 'failed')
        self.assertEqual(len(self.ravelry.token_requests()), 0)
        # Replayed: the second asks Ravelry nothing.
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.back(code=code, state=state), 'connected')
        self.assertEqual(self.back(code=code, state=state), 'expired')
        self.assertEqual(len(self.ravelry.token_requests()), 1)
        # Twice at once: one exchange, one connection.
        self.ana.delete(CONNECTION)
        code, state = self.ravelry.approve(self.start())
        with ThreadPoolExecutor(2) as pool:
            outcomes = sorted(pool.map(lambda _: self.back(code=code, state=state), range(2)))
        self.assertEqual(outcomes, ['connected', 'expired'])
        self.assertEqual(len(self.ravelry.token_requests()), 2)
        # Ten minutes later it is too late.
        code, state = self.ravelry.approve(self.start())
        with database(write=True) as conn:
            conn.execute("UPDATE ravelry_oauth_pending SET expires_at='2000-01-01T00:00:00'")
        self.assertEqual(self.back(code=code, state=state), 'expired')
        self.assertEqual(len(self.ravelry.token_requests()), 2)
        # A code that Ravelry does not accept, or a Ravelry that cannot be reached.
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.back(code='not-' + code, state=state), 'failed')
        code, state = self.ravelry.approve(self.start())
        self.ravelry.during = lambda: (_ for _ in ()).throw(OSError('network'))
        self.assertEqual(self.back(code=code, state=state), 'unavailable')
        self.nothing_leaked()

    def test_a_callback_belongs_to_the_sign_in_that_asked(self):
        self.ready()
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.back(self.ben, code=code, state=state), 'other_session')   # another member's browser
        self.assertIsNone(self.row(self.ben_id()))
        self.assertIsNone(self.row())
        code, state = self.ravelry.approve(self.start())
        nobody = TestClient(app)
        self.assertEqual(self.back(nobody, code=code, state=state), 'other_session')
        # The same person signed in again elsewhere: another sign-in.
        code, state = self.ravelry.approve(self.start())
        again = self.sign_in('/api/auth/login', 'ana')
        self.assertEqual(self.back(again, code=code, state=state), 'other_session')
        # Signed out in between.
        code, state = self.ravelry.approve(self.start())
        self.assertEqual(self.ana.post('/api/auth/logout').status_code, 200)
        self.assertEqual(self.back(code=code, state=state), 'other_session')
        type(self).ana = self.sign_in('/api/auth/login', 'ana')
        # Turned off in between: the sign-in ends, and so does this.
        code, state = self.ravelry.approve(self.start())
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-12-23' WHERE id=?", (self.ana_user['id'],))
        self.assertEqual(self.back(code=code, state=state), 'other_session')
        with database(write=True) as conn:
            conn.execute('UPDATE users SET disabled_at=NULL WHERE id=?', (self.ana_user['id'],))
        self.assertIsNone(self.row())
        self.assertEqual(len(self.ravelry.token_requests()), 0)
        # A request that brings a stored sign-in token other than the cookie's is not this browser's sign-in.
        with database() as conn:
            name = self.ana.cookies['knitting_session']
            other = conn.execute('SELECT token FROM sessions WHERE user_id=? AND token<>?', (self.ana_user['id'], name)).fetchone()
        if other:
            self.refused(self.ana.post('/api/integrations/ravelry/connect', headers={'X-Session-Token': other[0]}), 409, 'ravelry_needs_browser')

    def ben_id(self):
        return self.ok(self.ben.get('/api/auth/me'))['id']

    def test_changes_while_ravelry_answers_are_never_undone(self):
        self.ready()
        # The client is replaced while the code is exchanged: the answer is dropped.
        code, state = self.ravelry.approve(self.start())
        self.ravelry.during = lambda: self.ready(secret='replaced-secret')
        self.assertEqual(self.back(code=code, state=state), 'setup_changed')
        self.assertIsNone(self.row())
        self.ready()
        # The member disconnects while it is exchanged.
        code, state = self.ravelry.approve(self.start())
        self.ravelry.during = lambda: self.ok(self.ana.delete(CONNECTION))
        self.assertEqual(self.back(code=code, state=state), 'expired')
        self.assertIsNone(self.row())
        # Disconnected while a refresh is on its way: nothing comes back.
        self.assertEqual(self.connect(), 'connected')
        self.expire()
        self.ravelry.during = lambda: self.ok(self.ana.delete(CONNECTION))
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_connection_changed')
        self.assertIsNone(self.row())
        # Connected again while a refresh of the earlier connection is on its way: the new one stays as it is.
        self.assertEqual(self.connect(), 'connected')
        self.expire()
        replaced = {}

        def again():
            code_, state_ = self.ravelry.approve(self.start())
            replaced['outcome'] = self.back(code=code_, state=state_)
            replaced['row'] = self.row()
        self.ravelry.during = again
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_connection_changed')
        self.assertEqual(replaced['outcome'], 'connected')
        self.assertEqual(self.row(), replaced['row'])
        # The client is replaced while a refresh is on its way.
        self.expire()
        self.ravelry.during = lambda: self.ready(secret='replaced-secret')
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_connection_changed')
        self.assertIsNone(self.row())

    # refreshing
    def test_refresh_rotation_omission_and_what_ends_a_connection(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        # No new refresh token: the old one stays.
        self.expire()
        renewal = self.tokens(self.row())[1]
        self.ravelry.refresh = 'omit'
        self.ok(self.ana.post(CONNECTION + '/check'))
        self.assertEqual(self.tokens(self.row())[1], renewal)
        self.assertGreater(self.row()['expires_at'], time.time() + 3000)
        # Temporary troubles keep the connection as it was.
        # 409 with Ravelry's code, as the read-only search answers: 502, 503 and 504 mean that this server is unreachable.
        for trouble, status, code in ((429, 429, 'ravelry_rate_limited'), (500, 409, 'ravelry_unavailable'), (503, 409, 'ravelry_unavailable'),
                                      (504, 409, 'ravelry_unavailable')):
            with self.subTest(trouble=trouble):
                self.expire()
                before = self.row()
                self.ravelry.refresh = trouble
                refused = self.refused(self.ana.post(CONNECTION + '/check'), status, code)
                if trouble == 429:
                    self.assertEqual(refused['retry_after'], 30)
                self.assertEqual(self.row(), before)
                self.assertTrue(self.status()['connected'])
        # Ravelry refuses the refresh token: the member connects again, and nothing is retried or replaced.
        self.ravelry.refresh = 'invalid_grant'
        asked = len(self.ravelry.token_requests())
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_reconnect')
        self.assertEqual(len(self.ravelry.token_requests()), asked + 1)
        row = self.row()
        self.assertEqual((row['status'], row['access_token'], row['refresh_token']), ('reconnect', '', ''))
        shown = self.status()
        self.assertEqual((shown['connected'], shown['reconnect']), (False, True))
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_reconnect')
        self.assertEqual(len(self.ravelry.token_requests()), asked + 1)
        self.ravelry.refresh = 'rotate'
        self.assertEqual(self.connect(), 'connected')
        # A token Ravelry no longer accepts for current_user: connect again.
        self.ravelry.identity = 401
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_reconnect')
        self.assertTrue(self.status()['reconnect'])
        self.ravelry.identity = 200
        # Another Ravelry account behind the same connection is never taken for it.
        self.assertEqual(self.connect(), 'connected')
        token = self.tokens(self.row())[0]
        self.ravelry.access[token] = {'id': 9999, 'username': 'invented_someone_else'}
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_reconnect')
        self.nothing_leaked()

    def test_broken_token_answers_change_nothing_and_only_a_refusal_ends_it(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        # Every other answer keeps the ordinary referrer policy.
        self.assertEqual(self.ana.get(CONNECTION).headers['referrer-policy'], 'strict-origin-when-cross-origin')
        given = lambda **fields: (200, json.dumps({'access_token': 'access-broken-zz', 'token_type': 'Bearer',
                                                    'refresh_token': 'refresh-broken-zz', **fields}).encode())
        broken = [*[given(expires_in=seconds) for seconds in (None, 0, -5, True, 'soon', 1.5, 10 ** 12, [3600])],
                  given(scope={'offline_access': True}), given(scope=['offline_access']), given(token_type={'x': 1}),
                  (200, b'not json'), (200, b'[]'), (400, b''), (401, b''), (400, b'<html>no</html>'),
                  (400, b'x' * (oauth.MOST_TOKEN + 1)), (400, json.dumps({'error': {'code': 'invalid_grant'}}).encode()),
                  (400, json.dumps({'access_token': 'access-broken-zz', 'token_type': 'Bearer'}).encode())]
        for status, body in broken:
            with self.subTest(status=status, body=body[:50]):
                self.expire()
                before = self.row()
                self.ravelry.broken = (status, body)
                self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_response_invalid')
                self.assertEqual(self.row(), before)   # the same sealed tokens, version, expiry and scope
                self.assertTrue(self.status()['connected'])
        # Ravelry's own refusal, readable: the member connects again.
        self.ravelry.broken = (400, json.dumps({'error': 'invalid_grant'}).encode())
        self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_reconnect')
        self.assertTrue(self.status()['reconnect'])
        # A broken answer to the first exchange connects nothing, and the earlier connection is not revived.
        for status, body in (given(expires_in=None), given(expires_in=0), given(expires_in='soon'), given(scope=['offline_access']), (400, b''), (200, b'{}')):
            with self.subTest(exchange=body[:50]):
                self.ravelry.broken = (status, body)
                self.assertEqual(self.connect(), 'unavailable')
                self.assertEqual((self.row()['status'], self.row()['access_token']), ('reconnect', ''))
        self.ok(self.keep(self.ana.delete(CONNECTION)))
        self.ravelry.broken = (200, given(expires_in=0)[1])
        self.assertEqual(self.connect(), 'unavailable')
        self.assertIsNone(self.row())
        # Only a lifetime that Ravelry left out is the documented hour; a given one is used as given.
        self.ravelry.broken = None
        for expires, seconds in ((120, 120), (None, 3600), (7200, 3600)):
            with self.subTest(expires=expires):
                self.ravelry.expires = expires
                started = time.time()
                self.assertEqual(self.connect(), 'connected')
                self.assertTrue(started + seconds - 5 <= self.row()['expires_at'] <= time.time() + seconds + 1, (self.row()['expires_at'] - started, seconds))
        self.ravelry.expires = 3600
        self.nothing_leaked()

    def test_a_lost_key_means_connecting_again(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        key = DATA_ROOT / '.ravelry.key'
        kept = key.read_bytes()
        key.unlink()
        try:
            self.assertFalse(self.status()['available'])
            self.assertFalse(self.ok(self.admin.get(SETUP))['ready'])
            self.refused(self.ana.post(CONNECTION + '/check'), 409, 'ravelry_reconnect')
            self.assertEqual(self.row()['status'], 'reconnect')
            self.refused(self.ana.post('/api/integrations/ravelry/connect'), 409, 'ravelry_setup_missing')
        finally:
            key.write_bytes(kept)

    # who else may see or do anything with it
    def test_an_administrators_preview_sees_whether_not_whose_and_does_nothing(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        shown = self.ok(preview.get(CONNECTION))
        self.assertEqual((shown['connected'], shown['ravelry_username'], shown['connected_at'], shown['read_only']), (True, '', '', True))
        before = self.dump()
        for method, path in (('POST', '/api/integrations/ravelry/connect'), ('POST', CONNECTION + '/check'), ('DELETE', CONNECTION),
                             ('GET', oauth.CALLBACK_PATH + '?state=' + 'x' * 43 + '&code=c'), ('GET', SETUP)):
            with self.subTest(path=path):
                self.refused(preview.request(method, path), 403, 'preview_read_only')
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.ravelry.asked[-1].full_url, oauth.IDENTITY)   # nothing was asked of Ravelry for the preview
        self.ok(preview.post('/api/auth/end-preview'))

    def test_copies_of_the_data_keep_no_connection_and_no_secret(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.start()
        copy = sqlite3.connect(':memory:')
        with database() as conn:
            conn.backup(copy)
            generation = conn.execute('SELECT generation FROM ravelry_oauth_settings').fetchone()[0]
        archive.forget_sign_ins(copy)   # what a backup and a restore both do (capture._clean, restore)
        self.assertEqual([copy.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ('ravelry_connections', 'ravelry_oauth_pending')], [0, 0])
        self.assertEqual(tuple(copy.execute('SELECT client_id, client_secret, origin, generation FROM ravelry_oauth_settings').fetchone()),
                         (CLIENT, '', ORIGIN, generation + 1))
        archive.forget_sign_ins(copy)   # twice: nothing more to forget, nothing changes
        self.assertEqual(copy.execute('SELECT generation FROM ravelry_oauth_settings').fetchone()[0], generation + 1)
        copy.close()
        self.assertTrue(self.status()['connected'])   # the live installation is as it was

    def test_a_deleted_account_takes_its_connection_with_it(self):
        made = self.ok(self.admin.post('/api/admin/users', json={'username': 'cara', 'password': 'a-disposable-password'}))
        cara = self.sign_in('/api/auth/login', 'cara')
        self.ready()
        self.assertEqual(self.connect(cara, as_={'id': 777, 'username': 'invented_cara'}), 'connected')
        self.start(cara)
        self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={'active': False}))
        self.assertIsNotNone(self.row(made['id']))   # turned off: kept, but nothing can use it
        self.ok(self.admin.delete(f"/api/admin/users/{made['id']}"))
        with database() as conn:
            self.assertEqual([conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id=?', (made['id'],)).fetchone()[0]
                              for table in ('ravelry_connections', 'ravelry_oauth_pending')], [0, 0])

    def test_the_callback_query_is_never_written_to_the_access_log(self):
        import serve
        record = logging.LogRecord('uvicorn.access', logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                   ('127.0.0.1:5', 'GET', oauth.CALLBACK_PATH + '?code=the-code&state=the-state', '1.1', 303), None)
        self.assertTrue(serve.AccessFilter().filter(record))
        self.assertEqual(record.args[2], oauth.CALLBACK_PATH + '?[REDACTED]')
        self.assertEqual(serve.RAVELRY_CALLBACK, oauth.CALLBACK_PATH)


if __name__ == '__main__':
    unittest.main()
