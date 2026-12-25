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
import app as _package   # tests/ is not always on the path of a script that runs this
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(_package.__file__)), 'tests'))
import earlier_accounts   # a database of a schema before v0046, while a test fills it: see there
earlier_accounts.readers()
def sign_in(client, username='owner', path='/api/auth/login'):
    if path == '/api/auth/login' and earlier_accounts.earlier():
        return earlier_accounts.signed_in(client, username)
    response = client.post(path, json={'username': username, 'password': PASSWORD})
    assert response.status_code == 200, response.text
    client.headers['X-CSRF-Token'] = client.cookies['knitting_csrf']
    return client
def setup():
    if earlier_accounts.earlier():
        earlier_accounts.account('owner', is_admin=True)
        return earlier_accounts.signed_in(TestClient(app), 'owner')
    return sign_in(TestClient(app), path='/api/setup/admin')
def add_member(owner, username, **more):
    if earlier_accounts.earlier():
        return earlier_accounts.account(username, more.get('is_admin', False))
    answer = owner.post('/api/admin/users', json={'username': username, 'password': PASSWORD, **more})
    assert answer.status_code == 200, answer.text
"""

PUBLIC = {
    ("GET", "/api/setup/status"), ("POST", "/api/setup/admin"), ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"), ("POST", "/api/auth/forgot-password"), ("POST", "/api/auth/2fa/challenge"),
    ("GET", "/api/health"), ("GET", "/api/version"), ("GET", "/api/branding"), ("GET", "/api/branding/icon/{size}.png"),
    ("GET", "/api/branding/manifest.webmanifest"),
    ("GET", "/api/access"), ("POST", "/api/access/invitation"), ("POST", "/api/access/register"),
    ("POST", "/api/access/enroll"), ("POST", "/api/access/enroll/check"), ("POST", "/api/access/enroll/complete"),
    ("POST", "/api/auth/recovery/check"), ("POST", "/api/auth/recovery/complete"),   # each needs a link that went to a mailbox
    ("GET", "/api/public/community"), ("GET", "/api/public/community/entries/{entry_id:path}"),   # they refuse until an administrator opens them
    ("GET", "/api/public/community/files/{position}/{entry_id:path}"), ("GET", "/api/public/community/native/{entry_id:path}"),
    ("GET", "/api/public/community/covers/{entry_id:path}"),   # ST-179: a card's picture, refused the same way
    ('GET', '/api/public/community/charts/{chart_position}/{entry_id:path}'),
    ('GET', '/api/public/community/chart-previews/{chart_position}/{entry_id:path}'),
    ("POST", "/api/public/community/page"),   # ST-167: the same list a page at a time, and refused the same way
    ("GET", "/api/public/social/timeline"), ("GET", "/api/public/social/trending"), ("GET", "/api/public/social/posts/{post_id}"), ("GET", "/api/public/social/people/{public_id}"),
    ("GET", "/api/public/social/people/{public_id}/avatar"), ("GET", "/api/public/social/media/{media_id}/{side}"),   # likewise, and only what is Public
    ('GET','/api/public/social/posts/{post_id}/patterns/{attachment_id}/files/{asset_id}'),
    ("GET", "/api/integrations/ravelry/callback"),   # the browser comes back from Ravelry: it only sends to /#ravelry=..., and
    # connects only for the signed-in, active member whose own one-time state it was (ravelry_connection_scenarios.py)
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
            assert get('/admin-preview.html')[:2] == ('<html>app</html>','no-store'), 'preview bypasses cached SPA navigation'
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
            config = owner.get('/api/import-ai/settings')
            assert config.status_code == 200, config.text
            assert config.json()['can_manage_server'] is True
            connection = owner.post('/api/import-ai/connections', json={
                'operation_id': 'owner-off-configuration-1234', 'scope': 'server', 'api_key': 'invented-owner-setup-key',
                'config': {'name': 'Setup before enabling', 'provider': 'openai_compatible', 'base_url': 'https://api.example.test/v1',
                           'model': 'invented-model', 'billing': 'hosted', 'currency': 'USD', 'input_rate': '0.1', 'output_rate': '0.2',
                           'rate_date': '2026-12-20', 'output_limit': 4096, 'enabled': False,
                           'monthly_limit': '10', 'member_limit': '5', 'job_limit': '1'}})
            assert connection.status_code == 200, connection.text
            assert owner.get('/api/import-ai/usage').status_code == 200
            assert owner.post('/api/recipes/x/import-ai/preview', json={}).status_code == 404
            owner.post('/api/admin/users', json={'username': 'member', 'password': PASSWORD})
            member = sign_in(TestClient(app), 'member')
            personal = member.get('/api/import-ai/settings')
            assert personal.status_code == 200, personal.text
            assert personal.json()['can_manage_server'] is False
            personal_body = {'operation_id': 'member-off-configuration-1234', 'scope': 'personal',
                             'config': {k: v for k, v in connection.json()['config'].items()
                                        if k not in ('monthly_limit', 'member_limit', 'job_limit')}}
            personal_body['config']['enabled'] = False
            personal_saved = member.post('/api/import-ai/connections', json=personal_body)
            assert personal_saved.status_code == 200, personal_saved.text
            server_refused = member.post('/api/import-ai/connections', json={**personal_body, 'scope': 'server',
                                          'config': {**personal_body['config'], 'monthly_limit': '10', 'member_limit': '5', 'job_limit': '1'}})
            assert server_refused.status_code == 403, server_refused.text
            assert member.get('/api/admin/import-ai/usage').status_code == 403
            assert member.post('/api/recipes/x/import-ai/preview', json={}).status_code == 404
            assert TestClient(app).get('/api/import-ai/settings').status_code == 404
            assert owner.post('/api/recipes/x/text-version/generate', json={}).status_code == 404
            assert owner.get('/api/releases').status_code == 404
            opened = owner.get('/api/admin/server-settings')
            assert opened.status_code == 200, opened.text
            settings = opened.json()
            assert settings['ai_enabled'] is False
            saved = owner.put('/api/admin/server-settings', json={'revision': settings['revision'], 'ai_enabled': True})
            assert saved.status_code == 200, saved.text
            assert owner.get('/api/branding').json()['features'] == {'ai': True}
            assert owner.get('/api/admin/ai').status_code == 200
            assert attempts == [], attempts  # enabling assistance never contacts a provider
        """)

    def test_saved_ai_availability_overrides_the_deployment_default(self):
        self.step("""
            owner = setup()
            assert owner.get('/api/branding').json()['features'] == {'ai': True}
            assert owner.get('/api/admin/ai').json()['ai_enabled'] == 'false'
            saved = owner.put('/api/admin/server-settings', json={'revision': 0, 'ai_enabled': False})
            assert saved.status_code == 200, saved.text
            assert owner.get('/api/admin/ai').status_code == 404
        """, STITCH_AI_ENABLED=" true ")
        self.step("""
            owner = sign_in(TestClient(app))
            assert owner.get('/api/branding').json()['features'] == {'ai': False}
            assert owner.get('/api/admin/ai').status_code == 404
        """, STITCH_AI_ENABLED="true")

    def test_server_choices_are_atomic_private_and_kept_after_restart(self):
        self.step("""
            import time
            owner = setup()
            owner.post('/api/admin/users', json={'username': 'member', 'password': PASSWORD})
            member = sign_in(TestClient(app), 'member')
            assert member.get('/api/admin/server-settings').status_code == 403
            assert member.put('/api/admin/server-settings', json={'revision': 0, 'timezone': 'UTC'}).status_code == 403
            value = {'revision': 0, 'timezone': 'Asia/Tokyo', 'allowed_origins': 'https://craft.example.test', 'trusted_proxies': '192.0.2.1'}
            result = owner.put('/api/admin/server-settings', json=value)
            assert result.status_code == 200, result.text
            from app.core import runtime
            assert time.strftime('%z') == '+0900'
            assert str(runtime.networks()[0]) == '192.0.2.1/32'
            assert owner.get('/api/health', headers={'Origin': 'https://craft.example.test'}).headers['Access-Control-Allow-Origin'] == 'https://craft.example.test'
            assert 'Access-Control-Allow-Origin' not in owner.get('/api/health', headers={'Origin': 'https://another.example.test'}).headers
            current = result.json()
            assert owner.put('/api/admin/server-settings', json={'revision': 0, 'timezone': 'UTC'}).status_code == 409
            for change in ({'timezone': 'Not/AZone', 'ai_enabled': True}, {'trusted_proxies': '*'}, {'allowed_origins': '*'}, {'ai_enabled': 'yes'}):
                bad = owner.put('/api/admin/server-settings', json={'revision': current['revision'], **change})
                assert bad.status_code == 400, bad.text
            kept = owner.get('/api/admin/server-settings').json()
            assert all(kept[key] == current[key] for key in ('revision', 'timezone', 'ai_enabled', 'allowed_origins', 'trusted_proxies'))
        """)
        self.step("""
            import time
            owner = sign_in(TestClient(app))
            value = owner.get('/api/admin/server-settings').json()
            assert value['timezone'] == 'Asia/Tokyo' and time.strftime('%z') == '+0900'
            assert value['allowed_origins'] == 'https://craft.example.test'
        """)

    def test_health_reports_an_unusable_database(self):
        self.step("""
            from app.core import paths
            client = TestClient(app)
            assert client.get('/api/health').status_code == 200
            paths.DATA_DIR.chmod(0o500)
            answer = client.get('/api/health')
            assert (answer.status_code, answer.json()) == (503, {'detail': 'Storage unavailable'}), answer.text
            paths.DATA_DIR.chmod(0o755)
            assert client.get('/api/health').status_code == 200
            paths.DB_PATH.write_bytes(b'not a database' * 512)
            assert client.get('/api/health').status_code == 503
        """)

    def test_the_server_says_which_version_it_is_and_nothing_else(self):
        self.step("""
            from pathlib import Path
            from app.core import identity
            anonymous = TestClient(app)
            answer = anonymous.get('/api/version')
            said = answer.json()
            assert answer.status_code == 200 and answer.headers['cache-control'] == 'no-store'
            assert set(said) == {'product', 'version', 'revision', 'source', 'api'} and said == {'product': 'stitch-studio', **identity.IDENTITY, 'api': 1}, said
            assert app.version == said['version']
            # The package identity can name a verified commit; environment
            # variables cannot replace the identity baked into that package.
            assert said['version'] != '9.9.9' and said['revision'] != 'b' * 40, said

            folder = Path(os.environ['KNITTING_DATA_DIR'])
            commit, nothing = 'a' * 40, {'version': 'unknown', 'revision': None, 'source': 'unknown'}
            def read(text):
                (folder / 'identity.json').write_text(text if isinstance(text, str) else json.dumps(text), 'utf-8')
                return identity.read(folder / 'identity.json')
            good = {'version': '0.1.0-dev.1', 'revision': commit, 'source': 'commit'}
            assert read(good) == good
            assert read({**good, 'revision': None, 'source': 'modified'}) == {**good, 'revision': None, 'source': 'modified'}
            for text in ('', 'null', '[]', '{}', '"0.1.0"', '{"version": "0.1.0"}', chr(0)):
                assert read(text) == nothing, text
            for wrong in ('1', 'v0.1.0', '0.1.0-dev', '0.1.0 ', '0.1.0\\n', 1, None, ['0.1.0']):
                assert read({**good, 'version': wrong})['version'] == 'unknown', wrong
            # A commit is never half true.
            for wrong in ({'revision': commit[:12]}, {'revision': None}, {'source': 'unknown'}, {'source': 'modified'}, {'revision': commit.upper()}, {'revision': [commit]}, {'source': 'trust me'}):
                found = read({**good, **wrong})
                assert found['revision'] is None and found['source'] in ('unknown', 'modified'), (wrong, found)
            assert identity.read(folder / 'nothing-here.json') == nothing
            # A checkout has the file VERSION, and no source that anybody has looked at.
            (folder / 'app/backend').mkdir(parents=True)
            (folder / 'VERSION').write_bytes(b'0.2.0' + bytes([10]))
            assert identity.read(folder / 'app/backend/identity.json') == {'version': '0.2.0', 'revision': None, 'source': 'unknown'}
        """, STITCH_VERSION="9.9.9", PRODUCT_VERSION="9.9.9", SOURCE_REVISION="b" * 40)

    def test_no_private_answer_may_be_kept_by_a_shared_cache(self):
        self.step("""
            import io
            from PIL import Image
            owner = setup()
            picture = io.BytesIO()
            Image.new('RGB', (40, 30), 'red').save(picture, 'JPEG')
            made = owner.post('/api/recipes', data={'title': 'Photos'}, files=[('files', ('a.jpg', picture.getvalue(), 'image/jpeg'))]).json()['id']
            name = owner.get(f'/api/recipes/{made}').json()['images'][0]
            for path in (f'/api/recipes/{made}/images/{name}', f'/api/recipes/{made}/thumbnail', '/api/recipes', f'/api/recipes/{made}/export?format=original'):
                answer = owner.get(path)
                stated = answer.headers.get('cache-control', '')
                assert answer.status_code == 200 and ('private' in stated or 'no-store' in stated), (path, answer.status_code, stated)
        """)

    def test_one_server_per_data_folder_and_a_worker_setting_is_ignored(self):
        env = {**os.environ, "KNITTING_DATA_DIR": str(self.root / "data"), "KNITTING_LOG_DIR": str(self.root / "data/logs"), "WEB_CONCURRENCY": "4"}
        (self.root / "data/logs").mkdir(parents=True, exist_ok=True)
        script = textwrap.dedent("""
            import serve
            configured = []
            class Recorded(serve.Server):
                started = True
                def __init__(self, config):
                    configured.append(config)
                def run(self):
                    print(configured[0].workers, configured[0].proxy_headers, flush=True)
                    input()
            serve.Server = Recorded
            serve.main()
        """)
        first = subprocess.Popen([sys.executable, "-c", script], cwd=BACKEND, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(first.stdout.readline().split(), ["1", "False"])
            second = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, env=env, input="\n", capture_output=True, text=True, timeout=60)
            self.assertEqual((second.returncode, second.stdout), (1, ""))
            self.assertIn("Another Stitch Studio is using", second.stderr)
        finally:
            _, said = first.communicate("\n", timeout=60)
        self.assertEqual(first.returncode, 0, said)
        self.assertIn("WEB_CONCURRENCY is ignored", said)
        # It is free again as soon as the first one has ended.
        third = subprocess.run([sys.executable, "-c", script], cwd=BACKEND, env=env, input="\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(third.returncode, 0, third.stderr)

    def test_no_start_without_a_lock_on_the_data_folder(self):
        self.step("""
            import errno, fcntl, os, serve
            from unittest import mock
            def open_files():
                return len(os.listdir('/proc/self/fd'))
            def refused(words):
                try:
                    serve.main()
                except SystemExit as stop:
                    assert all(word in str(stop) for word in (*words, 'Nothing was changed')), stop
                else:
                    raise AssertionError('it went on')
            before = open_files(), sorted(os.listdir(serve.DATA_ROOT))
            with mock.patch.object(serve, 'Server', side_effect=AssertionError('a server without a lock')):
                for number in (errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOLCK, errno.EBADF, errno.EINVAL, errno.EIO, errno.EINTR):
                    with mock.patch.object(fcntl, 'flock', side_effect=OSError(number, os.strerror(number))):
                        refused(('cannot be locked', os.strerror(number), 'network share'))
                with mock.patch.object(fcntl, 'flock', side_effect=BlockingIOError(errno.EAGAIN, 'busy')):
                    refused(('Another Stitch Studio is using',))
                with mock.patch.object(serve, 'DATA_ROOT', serve.DATA_ROOT / 'missing'):
                    refused(('cannot be locked', 'No such file'))
            assert (open_files(), sorted(os.listdir(serve.DATA_ROOT))) == before
            held = serve.claim_data()   # after all these refusals it can still be had, once
            refused(('Another Stitch Studio is using',))
            os.close(held)
            os.close(serve.claim_data())
            assert open_files() == before[0]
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
            log_file.write_text(f'INFO:     10.9.8.7:5 - "GET /f?%74oken={token} HTTP/1.1" 200 OK\\n')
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
            assert viewer.status_code == 200 and '10.9.8.7:5 - ' in viewer.text, viewer.text
            assert token not in viewer.text and 'dummy-' not in viewer.text
            print('{}')
        """, PDF=tiny_pdf().decode("latin-1"))

    def test_the_log_in_the_app_names_nothing_that_is_somebodys(self):
        """A real server writes its real log about a member: addresses, an error with a message of several lines, and lines of older versions."""
        self.step("""
            import http.client, io, threading, time
            from unittest import mock
            from PIL import Image
            import serve, uvicorn
            from app.recipes import files
            owner = setup()
            made = owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD})
            assert made.status_code == 200, made.text
            ana = sign_in(TestClient(app), username='ana')
            picture = io.BytesIO()
            Image.new('RGB', (60, 80), 'red').save(picture, 'PNG')
            made = ana.post('/api/recipes', data={'title': 'Zyxomma blanket', 'tags': 'zyxomma'}, files=[('files', (name, picture.getvalue() + name.encode(), 'image/png')) for name in ('Zyxomma für Oma.png', 'zyxomma-broken.png')])
            assert made.status_code == 200, made.text
            recipe, token = made.json()['id'], ana.cookies['knitting_session']
            log_file = serve.LOG_DIR / 'uvicorn.log'
            log_file.write_bytes('\\r\\n'.join((
                'INFO:     Started server process [7]', f'INFO:     172.17.0.1:5 - "GET /api/recipes/{recipe}/images/zyxomma%20front.png?token={token} HTTP/1.1" 200 OK',
                'INFO:     172.17.0.1:5 - "GET /api/an-address-of-then/zyxomma HTTP/1.1" 404 Not Found', 'INFO:     172.17.0.1:5 - "PUT /api/tags/zyxomma%2Fwool HTTP/1.1" 200 OK',
                f"Thumbnail generation failed: cannot identify image file '/data/recipes/{recipe}/zyxomma.png'", 'PDF converted: 2 pages → /data/recipes/zyxomma/pdf-pages', 'WARNING: zyxomma',
                f'INFO:     172.17.0.1:5 - "GET /api/%72ecipes/{recipe} HTTP/1.1" 200 OK', 'AUTH_FAIL ip=172.17.0.1 user=token=zyxomma reason=bad_password',
                'Traceback (most recent call last):', '  File "/app/backend/app/recipes/files.py", line 7, in of_then', '    open("zyxomma.png")', 'OSError: zyxomma',
                '2026-12-01 10:00:00,000 ERROR zyxomma happened', '  zyxomma', '', 'KeyError: zyxomma', '')).encode() + b'\\xff zyxomma\\n')

            def broken(path):
                if 'broken' not in path:
                    return files_response(path)
                try:
                    open('/nowhere/zyxomma.png')
                except OSError as error:
                    raise ValueError('zyxomma.png is broken\\nGrandma: zyxomma for her birthday\\n  File "/data/recipes/zyxomma.py", line 3, in zyxomma\\n    zyxomma\\nzyxomma.Zyxomma: zyxomma') from error

            files_response = files.FileResponse
            server = uvicorn.Server(uvicorn.Config('main:app', host='127.0.0.1', port=0, log_config=serve.log_config()))
            thread = threading.Thread(target=server.run)
            with mock.patch.object(files, 'FileResponse', broken):
                thread.start()
                deadline = time.monotonic() + 30
                while not server.started and time.monotonic() < deadline:
                    time.sleep(0.05)
                port = server.servers[0].sockets[0].getsockname()[1]
                def get(path, method='GET'):
                    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
                    connection.request(method, path, headers={'X-Session-Token': token})
                    response = connection.getresponse()
                    response.read()
                    return response.status
                answers = [get(path) for path in (
                    f'/api/recipes/{recipe}/images/zyxomma%20f%C3%BCr%20oma.png', f'/api/recipes/{recipe}/images/zyxomma%2520f%25C3%25BCr.png', f'/api/recipes/{recipe}/images/zyxomma%2Foma.png?token={token}&zyxomma',
                    f'/api/recipes/{recipe}/images/zyxomma-broken.png', '/api/recipes?search=zyxomma', f'/api/recipes/{recipe}/zyxomma', '/api/zyxomma', '/zyxomma/zyxomma.png', '/api/inventory?search=%7A%79xomma%0A')]
                server.should_exit = True
                thread.join(30)
            assert answers == [200, 404, 404, 500, 200, 404, 404, 404, 200], answers
            written = log_file.read_text('utf-8', errors='replace')
            assert written.lower().count('zyxomma') > 20 and 'Grandma' in written and 'für' not in written, 'the file itself has all of it, for whoever runs the server'
            for source in ('uvicorn', 'all'):
                viewer = owner.get('/api/admin/logs', params={'lines': 1000, 'source': source})
                assert viewer.status_code == 200, viewer.text
                for name in ('zyxomma', 'yxomma', 'Grandma', 'für', 'f%C3', recipe, token, '/data/', '/nowhere'):
                    assert name.lower() not in viewer.text.lower(), (name, viewer.text)
            # What helps to find a fault is still there.
            said = '\\n'.join(viewer.json()['lines'])
            for useful in ('Started server process [7]', '172.17.0.1:5 - "GET /api/recipes/{recipe_id}/images/{filename}?... HTTP/1.1" 200', '"GET /api/... HTTP/1.1" 404', '"GET /api/recipes/{recipe_id}/images/{filename} HTTP/1.1" 500',
                           '172.17.0.1:5 - "GET /api/recipes/{recipe_id} HTTP/1.1" 200', 'AUTH_FAIL ip=172.17.0.1 user=token=[REDACTED] reason=bad_password', 'files.py", line 7, in of_then', 'OSError: (not shown here',
                           '"GET /api/recipes?... HTTP/1.1" 200', '"GET /... HTTP/1.1" 404', 'ERROR Exception in ASGI application', 'Traceback (most recent call last):', '/app/recipes/files.py", line ', ', in get_image',
                           'FileNotFoundError: (not shown here', 'The above exception was the direct cause of the following exception:', 'ValueError: (not shown here', '2026-12-01 10:00:00,000 ERROR (not shown here',
                           'WARNING: (not shown here', 'lines not shown here', 'Application shutdown complete.'):
                assert useful in said, (useful, said)
            assert ana.get('/api/admin/logs').status_code == 403
            print('{}')
        """)


if __name__ == "__main__":
    unittest.main()
