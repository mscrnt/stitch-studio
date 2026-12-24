"""A member's own Ravelry authorization (ST-152): the protocol and the requests in app/ravelry/oauth.py.

The API, callback, refresh, copy and account cases run in their own process with a fresh data folder
(ravelry_connection_scenarios.py). Ravelry itself is never asked: the opener answers with invented replies."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlsplit

from app.ravelry import client, oauth

PRIVATE = 'private'   # every value that must not cross contains this word


def challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()


class Answer(io.BytesIO):
    headers = {'Content-Type': 'application/json'}


def refusal(status, body=b'', headers=None):
    return HTTPError(oauth.TOKEN, status, 'refused', headers or {}, io.BytesIO(body))


class Opener:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def open(self, request, timeout=None):
        self.asked.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Answer(answer if isinstance(answer, bytes) else json.dumps(answer).encode())


class Protocol(unittest.TestCase):
    def test_the_authorization_address(self):
        callback = oauth.callback('https://stitch.example.test')
        self.assertEqual(callback, 'https://stitch.example.test/api/integrations/ravelry/callback')
        address, verifier = oauth.begin('invented-client', callback, 'invented-state-' + 'x' * 20)
        parts = urlsplit(address)
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ('https', 'auth.ravelry.com', '/oauth2/auth'))
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        self.assertEqual(query, {'response_type': 'code', 'client_id': 'invented-client', 'redirect_uri': callback,
                                 'scope': 'offline_access', 'state': 'invented-state-' + 'x' * 20,
                                 'code_challenge': challenge(verifier), 'code_challenge_method': 'S256'})
        self.assertEqual(len(verifier), 64)
        self.assertNotEqual(oauth.begin('invented-client', callback, 'another-state-' + 'y' * 20)[1], verifier)

    def test_the_code_exchange_sends_the_client_in_the_header_only(self):
        opener = Opener({'access_token': 'a1', 'token_type': 'Bearer', 'expires_in': 3600, 'refresh_token': 'r1', 'scope': 'offline_access'})
        with mock.patch.object(oauth, 'build_opener', return_value=opener) as built:
            tokens = oauth.exchange('invented:client', 'se/cret', 'the-code', 'v' * 64, 'https://stitch.example.test/cb')
        self.assertIsInstance(built.call_args.args[0], client.NoRedirect)
        self.assertEqual(tokens, {'access_token': 'a1', 'refresh_token': 'r1', 'expires_in': 3600, 'scope': 'offline_access'})
        request = opener.asked[0]
        self.assertEqual((request.full_url, request.get_method()), (oauth.TOKEN, 'POST'))
        user, _, secret = base64.b64decode(request.get_header('Authorization').removeprefix('Basic ')).decode().partition(':')
        self.assertEqual((unquote(user), unquote(secret)), ('invented:client', 'se/cret'))   # form-encoded, RFC 6749 2.3.1
        body = {key: values[0] for key, values in parse_qs(request.data.decode()).items()}
        self.assertEqual(body, {'grant_type': 'authorization_code', 'code': 'the-code', 'code_verifier': 'v' * 64,
                                'redirect_uri': 'https://stitch.example.test/cb'})

    def test_a_refresh_with_and_without_a_new_refresh_token(self):
        for answer, renewal in (({'access_token': 'a2', 'token_type': 'bearer', 'refresh_token': 'r2'}, 'r2'),
                                ({'access_token': 'a2', 'token_type': 'Bearer'}, None)):
            opener = Opener(answer)
            with mock.patch.object(oauth, 'build_opener', return_value=opener):
                tokens = oauth.refresh('invented-client', 'secret', 'r1')
            self.assertEqual((tokens['access_token'], tokens['refresh_token']), ('a2', renewal))
            self.assertEqual(parse_qs(opener.asked[0].data.decode()), {'grant_type': ['refresh_token'], 'refresh_token': ['r1']})

    def test_which_answers_end_an_authorization_and_which_do_not(self):
        error = lambda code: json.dumps({'error': code, 'error_description': PRIVATE}).encode()
        cases = [
            (refusal(400, error('invalid_grant')), 'ravelry_authorization_refused', True),
            (refusal(401, error('invalid_client')), 'ravelry_authorization_refused', True),
            (refusal(400, error('unauthorized_client')), 'ravelry_authorization_refused', True),
            (refusal(400, error('temporarily_unavailable')), 'ravelry_unavailable', False),
            (refusal(400, error('invalid_scope')), 'ravelry_authorization_refused', True),
            (refusal(400, error('invalid_request')), 'ravelry_response_invalid', False),   # our request, not the grant
            (refusal(400, error('something_new')), 'ravelry_response_invalid', False),   # not an OAuth error oauthlib knows
            # A refusal that says nothing readable is no invalid_grant: the connection stays as it was.
            (refusal(401), 'ravelry_response_invalid', False),
            (refusal(400), 'ravelry_response_invalid', False),
            (refusal(400, b'x' * (oauth.MOST_TOKEN + 1)), 'ravelry_response_invalid', False),
            (refusal(400, b'<html>Bad request</html>'), 'ravelry_response_invalid', False),
            (refusal(400, json.dumps({'access_token': 'a', 'token_type': 'Bearer'}).encode()), 'ravelry_response_invalid', False),
            (refusal(400, json.dumps({'error': {'code': 'invalid_grant'}}).encode()), 'ravelry_response_invalid', False),
            (refusal(400, json.dumps({'error': ['invalid_grant']}).encode()), 'ravelry_response_invalid', False),
            (refusal(400, json.dumps({'error': 'invalid_grant\n'}).encode()), 'ravelry_response_invalid', False),
            (refusal(403), 'ravelry_unavailable', False),
            (refusal(429, headers={'Retry-After': '30'}), 'ravelry_rate_limited', False),
            (refusal(503), 'ravelry_unavailable', False),
            (refusal(404), 'ravelry_unavailable', False),
            (OSError('network'), 'ravelry_unavailable', False),
            ({'token_type': 'Bearer'}, 'ravelry_response_invalid', False),   # no access token: broken, not a refusal
            ({'access_token': 'a', 'token_type': 'mac'}, 'ravelry_response_invalid', False),
            ({'access_token': 'a'}, 'ravelry_response_invalid', False),
            ({'access_token': 'a\nb', 'token_type': 'Bearer'}, 'ravelry_response_invalid', False),
            ({'access_token': 'a', 'token_type': 'Bearer', 'refresh_token': 7}, 'ravelry_response_invalid', False),
            (b'[' * 300 + b']' * 300, 'ravelry_response_invalid', False),
            (b'x' * (oauth.MOST_TOKEN + 1), 'ravelry_response_invalid', False),
            (b'not json', 'ravelry_response_invalid', False),
            # Shapes oauthlib would trust or fail on: each is a broken answer, never a fresh token or a 500.
            *[({'access_token': 'a', 'token_type': 'Bearer', 'expires_in': seconds}, 'ravelry_response_invalid', False)
              for seconds in (None, 0, -5, True, False, 'soon', '', '-5', '1.5', 1.5, 10 ** 12, '9' * 40, [], {}, [3600], {'s': 3600})],
            *[({'access_token': 'a', 'token_type': 'Bearer', 'scope': scope}, 'ravelry_response_invalid', False)
              for scope in ({'offline_access': True}, ['offline_access'], 7, True, 'x' * 513, 'offline\naccess')],
            *[({'access_token': value, 'token_type': 'Bearer'}, 'ravelry_response_invalid', False)
              for value in ({}, [], 7, '', 'a' * 4097, 'é')],
            ({'access_token': 'a', 'token_type': {'bearer': 1}}, 'ravelry_response_invalid', False),
            ({'access_token': 'a', 'token_type': 'Bearer', 'refresh_token': ''}, 'ravelry_response_invalid', False),
            ({'access_token': 'a', 'token_type': 'Bearer', 'refresh_token': ['r']}, 'ravelry_response_invalid', False),
            ([{'access_token': 'a', 'token_type': 'Bearer'}], 'ravelry_response_invalid', False),
            ('a string', 'ravelry_response_invalid', False),
        ]
        for answer, code, finished in cases:
            with self.subTest(answer=str(answer)[:60]), mock.patch.object(oauth, 'build_opener', return_value=Opener(answer)):
                with self.assertRaises(oauth.Failed) as raised:
                    oauth.refresh('invented-client', 'secret', 'r1')
                self.assertEqual((raised.exception.code, raised.exception.finished), (code, finished))
                self.assertNotIn(PRIVATE, str(raised.exception))
        with mock.patch.object(oauth, 'build_opener', return_value=Opener(refusal(429, headers={'Retry-After': '30'}))), \
                self.assertRaises(oauth.Failed) as raised:
            oauth.refresh('invented-client', 'secret', 'r1')
        self.assertEqual(raised.exception.retry_after, 30)

    def test_only_the_id_and_username_of_the_identity_cross(self):
        whole = {'user': {'id': 4242, 'username': 'invented_ravelry', 'email': PRIVATE, 'about_me': PRIVATE,
                          'photo_url': f'https://example.test/{PRIVATE}.jpg', 'location': PRIVATE, 'unknown': PRIVATE}}
        opener = Opener(whole)
        with mock.patch.object(oauth, 'build_opener', return_value=opener):
            self.assertEqual(oauth.identity('the-access'), {'id': 4242, 'username': 'invented_ravelry'})
        self.assertEqual((opener.asked[0].full_url, opener.asked[0].get_header('Authorization')),
                         ('https://api.ravelry.com/current_user.json', 'Bearer the-access'))
        for answer, code, finished in (({'user': {'id': '4242', 'username': 'x'}}, 'ravelry_response_invalid', False),
                                       ({'user': {'id': 1, 'username': ' x'}}, 'ravelry_response_invalid', False),
                                       ({'user': {'id': 1, 'username': 'x' * 129}}, 'ravelry_response_invalid', False),
                                       ({'users': []}, 'ravelry_response_invalid', False),
                                       (b'x' * (oauth.MOST_IDENTITY + 1), 'ravelry_response_invalid', False),
                                       (refusal(401), 'ravelry_authorization_refused', True),
                                       (refusal(403), 'ravelry_authorization_refused', True),
                                       (refusal(500), 'ravelry_unavailable', False)):
            with self.subTest(answer=str(answer)[:60]), mock.patch.object(oauth, 'build_opener', return_value=Opener(answer)):
                with self.assertRaises(oauth.Failed) as raised:
                    oauth.identity('the-access')
                self.assertEqual((raised.exception.code, raised.exception.finished), (code, finished))

    def test_only_ravelry_is_ever_asked(self):
        for url in ('https://example.test/oauth2/token', 'http://auth.ravelry.com/oauth2/token', 'https://auth.ravelry.com.example.test/x'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                oauth._ask(url, None, 'Bearer x', 10)

    def test_how_long_an_access_token_is_used(self):
        # Only a lifetime Ravelry did not give at all is the documented hour; a given one is used, at most an hour.
        # None here is the checked answer's mark for a lifetime Ravelry left out; an explicit null from Ravelry never
        # gets this far (see the protocol table).
        self.assertEqual(oauth.lifetime({}, 'normal'), 3600)
        for given, seconds in ((None, 3600), (3600, 3600), (120, 120), ('120', 120), (1, 1), (7200, 3600), (10 ** 9, 3600)):
            with self.subTest(given=given):
                self.assertEqual(oauth.lifetime({'expires_in': given}, 'normal'), seconds)
        # One that is no duration never makes a token good for an hour: it is a broken answer.
        for given in (0, -5, True, False, 'soon', '', '1.5', 1.5, 10 ** 9 + 1, '9' * 40, [], {}):
            with self.subTest(given=given), self.assertRaises(oauth.Failed) as raised:
                oauth.lifetime({'expires_in': given}, 'normal')
            self.assertEqual((raised.exception.code, raised.exception.finished), ('ravelry_response_invalid', False))
        # Another purpose states its own lifetime; it never borrows the ordinary hour. ST-169: a library-pdf token, which
        # Ravelry says ends sooner without saying when, is used for a quarter of an hour unless Ravelry says, and never
        # for more than the ordinary hour.
        self.assertEqual(oauth.lifetime({}, 'library-pdf'), 900)
        for given, seconds in ((None, 900), (120, 120), (1800, 1800), (7200, 3600)):
            with self.subTest(pdf=given):
                self.assertEqual(oauth.lifetime({'expires_in': given}, 'library-pdf'), seconds)
        with self.assertRaises(KeyError):
            oauth.lifetime({}, 'patternstore-pdf')

    def test_an_omitted_and_a_given_lifetime_from_the_token_endpoint(self):
        for answer, expected in (({'access_token': 'a', 'token_type': 'Bearer'}, None),
                                 ({'access_token': 'a', 'token_type': 'Bearer', 'expires_in': 120}, 120),
                                 ({'access_token': 'a', 'token_type': 'Bearer', 'expires_in': '120'}, 120)):
            with self.subTest(answer=answer), mock.patch.object(oauth, 'build_opener', return_value=Opener(answer)):
                tokens = oauth.refresh('invented-client', 'secret', 'r1')
                self.assertEqual(tokens['expires_in'], expected)
                self.assertEqual(oauth.lifetime(tokens, 'normal'), 3600 if expected is None else expected)


class Headers(unittest.TestCase):
    def test_only_no_referrer_is_kept_and_nothing_weakens_the_ordinary_policy(self):
        from starlette.responses import Response
        from app.core.foundation import _apply_security_headers
        for asked, kept in ((None, 'strict-origin-when-cross-origin'), ('no-referrer', 'no-referrer'),
                            ('unsafe-url', 'strict-origin-when-cross-origin'), ('origin', 'strict-origin-when-cross-origin'),
                            ('no-referrer-when-downgrade', 'strict-origin-when-cross-origin'),
                            ('no-referrer, unsafe-url', 'strict-origin-when-cross-origin')):
            with self.subTest(asked=asked):
                response = Response('x', headers={'Referrer-Policy': asked} if asked else {})
                self.assertEqual(_apply_security_headers(response).headers['referrer-policy'], kept)


class Schema(unittest.TestCase):
    def test_the_purposes_a_connection_can_have(self):
        """Only 'normal' is written now; 'library-pdf' is allowed so that the PDF slice needs no table rebuild."""
        conn = sqlite3.connect(':memory:')
        conn.execute('CREATE TABLE users (id TEXT PRIMARY KEY)')
        conn.execute("INSERT INTO users VALUES ('u')")
        conn.executescript((Path(__file__).parents[1] / 'app/db/versions/v0042_ravelry_connections.sql').read_text(encoding='utf-8'))
        link = ('INSERT INTO ravelry_connections (user_id,purpose,connection_id,generation,status,ravelry_user_id,'
                "ravelry_username,connected_at) VALUES ('u',?,?,1,'reconnect',1,'a','x')")
        wait = ('INSERT INTO ravelry_oauth_pending (state_sha256,user_id,session_sha256,purpose,generation,redirect_uri,'
                "verifier,created_at,expires_at) VALUES (?,'u',?,?,1,'r','v','x','y')")
        for number, purpose in enumerate(('normal', 'library-pdf')):
            conn.execute(link, (purpose, str(number)))
        for purpose in ('connect', 'Normal', 'library_pdf', ''):
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(link, (purpose, 'other'))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(wait, ('a' * 64, 'b' * 64, purpose))
        for purpose in ('normal', 'library-pdf'):
            conn.execute(wait, ('c' * 64, 'd' * 64, purpose))
            conn.execute('DELETE FROM ravelry_oauth_pending')


class Integration(unittest.TestCase):
    def scenarios(self, module, least, name):
        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            env = {key: value for key, value in os.environ.items() if not key.startswith(('KNITTING_', 'STITCH_', 'TRUSTED_', 'ALLOWED_'))}
            env.update(PYTHONPATH=os.pathsep.join([str(backend), str(backend / 'tests')]),
                       KNITTING_DATA_DIR=str(Path(temporary) / 'data'), KNITTING_LOG_DIR=str(Path(temporary) / 'logs'))
            done = subprocess.run([sys.executable, str(backend / 'tests' / module)], env=env,
                                  capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-8000:])
            ran = re.search(r'Ran (\d+) tests', done.stderr)
            self.assertTrue(ran and int(ran.group(1)) >= least, done.stderr[-2000:])   # each scenario of the module ran
            print(f'{name} scenarios: {ran.group(1)} ran', file=sys.stderr)

    def test_connection_scenarios(self):
        self.scenarios('ravelry_connection_scenarios.py', 14, 'connection')

    def test_content_scenarios(self):
        # oauth-content-next.md: discovery and search with a member's own connection, and the read-only app for the rest.
        self.scenarios('ravelry_content_scenarios.py', 26, 'content')

    def test_library_scenarios(self):
        # ST-169: a member's own library PDFs, the separate PDF permission and importing one privately.
        self.scenarios('ravelry_library_scenarios.py', 18, 'library')


if __name__ == '__main__':
    unittest.main()
