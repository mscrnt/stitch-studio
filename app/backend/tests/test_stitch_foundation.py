"""Stitch Studio foundation checks: access control, privacy defaults, persistence.

Each step runs in a fresh process against disposable storage, so a second step
using the same directory is a real backend restart.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

BACKEND = Path(__file__).resolve().parents[1]

PRELUDE = """
import hashlib, json, os, sys
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from app.main import app
PASSWORD = 'a-disposable-password'
def sign_in(client, username='owner', path='/api/auth/login'):
    response = client.post(path, json={'username': username, 'password': PASSWORD})
    assert response.status_code == 200, response.text
    client.headers['X-CSRF-Token'] = client.cookies['knitting_csrf']
    return client
def setup():
    return sign_in(TestClient(app), path='/api/setup/admin')
"""

PUBLIC = {
    ("GET", "/api/setup/status"), ("POST", "/api/setup/admin"), ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"), ("POST", "/api/auth/forgot-password"), ("POST", "/api/auth/2fa/challenge"),
    ("GET", "/api/health"), ("GET", "/api/branding"), ("GET", "/api/branding/icon/{size}.png"),
    ("GET", "/api/branding/manifest.webmanifest"),
}


def tiny_pdf(*pages):
    """A small PDF written from scratch, one page per text, with correct cross-reference offsets."""
    pages = pages or ("Round 1: 6 sc in magic ring",)
    kids = b" ".join(b"%d 0 R" % (4 + 2 * index) for index in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(pages)),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for index, text in enumerate(pages):
        stream = f"BT /F1 18 Tf 40 340 Td ({text}) Tj ET".encode("ascii")
        objects += [
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Contents %d 0 R"
            b" /Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * index),
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        ]
    body, offsets = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        offsets.append(len(body))
        body += b"%d 0 obj\n%s\nendobj\n" % (number, content)
    start = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)


class FoundationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def step(self, script, **extra):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("KNITTING_", "STITCH_", "ALLOWED_", "TRUSTED_"))}
        env.update(KNITTING_DATA_DIR=str(self.root / "data"), KNITTING_LOG_DIR=str(self.root / "data/logs"),
                   KNITTING_STATIC_DIR=str(self.root / "static"), **extra)
        result = subprocess.run([sys.executable, "-c", PRELUDE + textwrap.dedent(script)], cwd=BACKEND, env=env,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1]) if result.stdout.strip() else None

    def test_every_private_route_rejects_anonymous_requests(self):
        answers = self.step("""
            import re
            setup()
            anonymous = TestClient(app)
            answers = []
            for route in app.routes:
                if isinstance(route, APIRoute):
                    for method in sorted(route.methods):
                        status = anonymous.request(method, re.sub(r'\\{[^}]+\\}', 'x', route.path)).status_code
                        answers.append([method, route.path, status])
            print(json.dumps(answers))
        """, STITCH_AI_ENABLED="true")
        self.assertGreater(len(answers), 100)
        seen = {(method, path) for method, path, _ in answers}
        self.assertEqual(PUBLIC - seen, set(), "stale entry in the public allowlist")
        unprotected = [answer for answer in answers if (answer[0], answer[1]) not in PUBLIC and answer[2] != 401]
        self.assertEqual(unprotected, [])

    def test_setup_login_logout_and_csrf(self):
        self.step("""
            visitor = TestClient(app)
            assert visitor.get('/api/setup/status').json() == {'setup_required': True}
            # No default account exists.
            assert visitor.post('/api/auth/login', json={'username': 'admin', 'password': 'admin'}).status_code == 401
            assert visitor.post('/api/setup/admin', json={'username': 'owner', 'password': 'short'}).status_code == 400
            owner = setup()
            assert visitor.post('/api/setup/admin', json={'username': 'x', 'password': PASSWORD}).status_code == 409
            assert owner.post('/api/tags', json={'name': 'gift'}, headers={'X-CSRF-Token': 'wrong'}).status_code == 403
            assert owner.post('/api/tags', json={'name': 'gift'}).status_code == 200
            assert owner.post('/api/admin/users', json={'username': 'guest', 'password': PASSWORD}).status_code == 200
            guest = sign_in(TestClient(app), 'guest')
            assert guest.get('/api/auth/me').json()['is_admin'] is False
            assert guest.get('/api/admin/users').status_code == 403
            # Logout must end the session on the server, not only clear the browser cookie.
            token = owner.cookies['knitting_session']
            assert owner.post('/api/auth/logout').status_code == 200
            assert TestClient(app).get('/api/auth/me', headers={'X-Session-Token': token}).status_code == 401
        """)

    def test_app_files_can_be_kept_offline_and_answers_cannot(self):
        static = self.root / "static"
        (static / "assets").mkdir(parents=True)
        for name, text in {"index.html": "<html>app</html>", "sw.js": "1", "assets/index-abc12345.js": "2", "icon.png": "3"}.items():
            (static / name).write_text(text, encoding="utf-8")
        self.step("""
            owner = setup()
            def get(path, status=200):
                response = owner.get(path)
                assert response.status_code == status, (path, response.status_code)
                return response.text, response.headers.get('cache-control'), response.headers['content-security-policy']
            page = get('/')
            assert page == get('/index.html') == get('/projects/anything'), 'every page address is the app'
            assert page[:2] == ('<html>app</html>', 'no-cache')
            assert get('/sw.js')[:2] == ('1', 'no-cache')
            # The worker may fetch the files of this app and nothing else.
            rules = get('/sw.js')[2]
            assert "default-src 'none'" in rules and "connect-src 'self'" in rules and 'http' not in rules, rules
            assert get('/assets/index-abc12345.js')[1] == 'public, max-age=31536000, immutable'
            assert get('/icon.png')[1] == 'no-cache'
            # A missing file is missing. Answering with the page would break an installed copy.
            for path in ('/assets/index-old00000.js', '/assets/', '/gone.js', '/deep/gone.webmanifest'):
                assert 'html' not in get(path, 404)[0], path
            assert get('/api/nothing', 404)[0] != page[0]
            for path in ('/api/auth/me', '/api/projects', '/api/recipes'):
                assert get(path)[1] == 'no-store', path
            manifest = owner.get('/api/branding/manifest.webmanifest').json()
            assert (manifest['id'], manifest['start_url'], manifest['scope'], manifest['display']) == ('/', '/', '/', 'standalone')
        """)

    def test_original_pdf_project_and_counter_survive_a_restart(self):
        pdf = self.root / "pattern.pdf"
        pdf.write_bytes(tiny_pdf())
        expected = hashlib.sha256(pdf.read_bytes()).hexdigest()
        tools = {"row": 7, "rounds": 2}
        saved = self.step("""
            owner = setup()
            with open(os.environ['FIXTURE'], 'rb') as handle:
                response = owner.post('/api/recipes', data={'title': 'Tiny ball'},
                                      files=[('files', ('tiny.pdf', handle, 'application/pdf'))])
            assert response.status_code == 200, response.text
            pattern = response.json()['id']
            assert owner.post(f'/api/recipes/{pattern}/start', json={}).status_code == 200
            response = owner.put(f'/api/recipes/{pattern}/knitting-tools', json={'data': json.loads(os.environ['TOOLS'])})
            assert response.status_code == 200, response.text
            print(json.dumps({'id': pattern, 'session': owner.cookies['knitting_session']}))
        """, FIXTURE=str(pdf), TOOLS=json.dumps(tools))
        after = self.step("""
            client = TestClient(app, headers={'X-Session-Token': os.environ['SESSION']})
            pattern = os.environ['PATTERN']
            print(json.dumps({
                'patterns': [item['id'] for item in client.get('/api/recipes').json()['recipes']],
                'status': client.get(f'/api/recipes/{pattern}').json()['project_status'],
                'tools': client.get(f'/api/recipes/{pattern}/knitting-tools').json()['data'],
                'sha256': hashlib.sha256(client.get(f'/api/recipes/{pattern}/pdf').content).hexdigest(),
                'anonymous': TestClient(app).get(f'/api/recipes/{pattern}/pdf').status_code,
            }))
        """, SESSION=saved["session"], PATTERN=saved["id"])
        self.assertEqual(after, {"patterns": [saved["id"]], "status": "active", "tools": tools,
                                 "sha256": expected, "anonymous": 401})
        stored = self.root / "data/recipes" / saved["id"] / "recipe.pdf"
        self.assertEqual(hashlib.sha256(stored.read_bytes()).hexdigest(), expected)

    def test_startup_makes_no_outbound_connection_and_ai_is_off(self):
        self.step("""
            import asyncio, socket
            attempts = []
            def refuse(*args, **kwargs):
                attempts.append(args)
                raise OSError('network disabled for this test')
            socket.getaddrinfo = refuse
            owner = setup()
            with TestClient(app) as running:   # runs the startup hooks
                assert running.get('/api/health').status_code == 200
                running.portal.call(asyncio.sleep, 0.5)
            assert attempts == [], attempts
            assert owner.get('/api/branding').json()['features'] == {'ai': False}
            assert owner.get('/api/admin/ai').status_code == 404
            assert owner.put('/api/admin/ai', json={'ai_enabled': 'true'}).status_code == 404
            assert owner.post('/api/recipes/x/text-version/generate', json={}).status_code == 404
            assert owner.get('/api/releases').status_code == 404
        """)

    def test_ai_settings_return_only_with_the_deployment_switch(self):
        self.step("""
            owner = setup()
            assert owner.get('/api/branding').json()['features'] == {'ai': True}
            assert owner.get('/api/admin/ai').json()['ai_enabled'] == 'false'
        """, STITCH_AI_ENABLED="true")

    def test_health_reports_an_unusable_database(self):
        self.step("""
            from app.core import paths
            client = TestClient(app)
            assert client.get('/api/health').status_code == 200
            paths.DB_PATH.write_bytes(b'not a database' * 512)
            assert client.get('/api/health').status_code == 503
        """)

    def test_access_log_drops_health_probes_and_redacts_tokens(self):
        self.step("""
            import logging, serve
            def record(path, status=200):
                return logging.LogRecord('uvicorn.access', 20, '', 0, '%s - "%s %s HTTP/%s" %d',
                                         ('127.0.0.1', 'GET', path, '1.1', status), None)
            keep = serve.AccessFilter().filter
            assert not keep(record('/api/health'))
            assert keep(record('/api/health', 503))
            entry = record('/api/recipes/a/pdf?token=secret-value&page=1')
            assert keep(entry)
            assert 'secret-value' not in entry.getMessage() and 'page=1' in entry.getMessage()
        """)

    def test_credential_redaction_matches_decoded_names_and_keeps_context(self):
        self.step("""
            from app.core.redaction import redact_credentials as redact
            hidden = '[REDACTED]'
            for text, expected in {
                '/f?token=dummy&page=1': f'/f?token={hidden}&page=1',
                '/f?page=1&%74oken=dummy': f'/f?page=1&%74oken={hidden}',
                '/f?%54%4F%4b%45%6E=dummy&page=1': f'/f?%54%4F%4b%45%6E={hidden}&page=1',
                '/f?ToKeN=dummy': f'/f?ToKeN={hidden}',
                '/f?challenge%5Ftoken=dummy': f'/f?challenge%5Ftoken={hidden}',
                '/f?token=dummy&a=b&toke%6e=dummy&token=dummy': f'/f?token={hidden}&a=b&toke%6e={hidden}&token={hidden}',
                '/f?%2574oken=dummy': f'/f?%2574oken={hidden}',
                '/f?next=%2Fg%3Ftoken%3Ddummy&page=1': f'/f?next=%2Fg%3Ftoken%3D{hidden}&page=1',
                '/f?token=dum%26my;dummy=dummy&page=1': f'/f?token={hidden}&page=1',
            }.items():
                assert redact(text) == expected, (text, redact(text))
            for text in ('/f?token=&page=1', '/f?%74oken=&page=1', '/f?tokens=3&page=1', '/f?search=token', '/tokens/a%20b'):
                assert redact(text) == text, (text, redact(text))
        """)

    def test_emitted_logs_hide_credentials_that_still_authenticate(self):
        """A real server and real log file: the request keeps its token, the log does not."""
        self.step("""
            import http.client, threading, time
            import serve, uvicorn
            owner = setup()
            pdf = owner.post('/api/recipes', data={'title': 'Log check'}, files=[('files', ('p.pdf', os.environ['PDF'].encode('latin-1'), 'application/pdf'))])
            assert pdf.status_code == 200, pdf.text
            path = f"/api/recipes/{pdf.json()['id']}/pdf"
            token = owner.cookies['knitting_session']
            log_file = serve.LOG_DIR / 'uvicorn.log'
            log_file.write_text(f'old entry "GET /f?%74oken={token} HTTP/1.1" 200\\n')
            server = uvicorn.Server(uvicorn.Config('main:app', host='127.0.0.1', port=0, log_config=serve.log_config()))
            thread = threading.Thread(target=server.run)
            thread.start()
            deadline = time.monotonic() + 30
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.05)
            port = server.servers[0].sockets[0].getsockname()[1]
            def get(query):
                connection = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
                connection.request('GET', path + query)
                response = connection.getresponse()
                response.read()
                return response.status
            answers = {query: get(query.replace('VALUE', token)) for query in (
                '?token=VALUE&page=1', '?page=2&%74oken=VALUE', '?%74%6F%6b%65%6E=VALUE&page=3',
                '?token=dummy-first&page=4&toke%6E=VALUE',    # the last duplicate is the one used
                '?token=dummy-wrong&page=5', '?%74oken=dummy-wrong&page=6', '?TOKEN=VALUE&page=7', '?token=&page=8')}
            server.should_exit = True
            thread.join(30)
            assert list(answers.values()) == [200, 200, 200, 200, 401, 401, 401, 401], answers
            emitted = log_file.read_text().split('\\n', 1)[1]
            assert token not in emitted and 'dummy-' not in emitted, 'credential in the access log'
            assert all(f'page={number}' in emitted for number in range(1, 9)), emitted
            assert emitted.count('[REDACTED]') == 8, emitted
            # The admin log viewer also cleans lines written before this filter existed.
            viewer = owner.get('/api/admin/logs', params={'lines': 500})
            assert viewer.status_code == 200 and 'old entry' in viewer.text, viewer.text
            assert token not in viewer.text and 'dummy-' not in viewer.text
            print('{}')
        """, PDF=tiny_pdf().decode("latin-1"))


if __name__ == "__main__":
    unittest.main()
