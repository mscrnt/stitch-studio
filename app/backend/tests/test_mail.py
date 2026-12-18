"""Outgoing mail, proven addresses and the links in messages: the rules, the upgrade, restarts and backups."""
import hashlib
import json
import unittest

from test_admission import BACK_UP, BEFORE as NINE, RELEASED
from test_projects import BACKEND, NEWEST, StorageCase

RELEASED = {**RELEASED, "v0009_admission": "4d7057c9eb8dfb6c570b238336b8b68ececea8b601495fe003538c5a42fd2a4c"}
# A real database of the version before this one, with people who have an address and one who waits.
BEFORE = NINE.replace("[:8]", "[:9]").replace("7, 8]", "7, 8, 9]").removesuffix("conn.commit()\nconn.close()\n") + """conn.execute("UPDATE users SET email='Same@Example.com'")
conn.execute("INSERT INTO users (id, username, password_hash, created_date, admission, email) VALUES ('waits', 'waits', 'x', '2026-01-04', 'pending', 'not an address')")
conn.execute("UPDATE access_policy SET registration_mode='open'")
conn.execute("INSERT INTO app_settings (key, value) VALUES ('mail_enabled', 'true'), ('mail_host', 'mail.test'), ('mail_from', 'stitch@example.com'), ('mail_tls', 'true')")
conn.commit()
conn.close()
"""
MAIL = """
import smtp_fixture, os, tempfile
from pathlib import Path
made = smtp_fixture.certificates(Path(tempfile.mkdtemp()))
os.environ['SSL_CERT_FILE'] = str(made['ca'])
server = smtp_fixture.Server(made['right'])
def configure(owner, **more):
    answer = owner.put('/api/admin/mail', json={'revision': owner.get('/api/admin/mail').json()['revision'], 'mail_enabled': 'true', 'mail_host': 'localhost', 'mail_port': server.port,
        'mail_username': smtp_fixture.USER, 'mail_password': smtp_fixture.PASSWORD, 'mail_from': 'stitch@example.com', 'mail_origin': 'https://stitch.example.com', **more})
    assert answer.status_code == 200, answer.text
def link(number=-1):
    return server.messages[number]['text'].split('mail_link=')[1].split()[0]
def post(path, client=None, **body):
    return (client or TestClient(app)).post(path, json=body)
def opened(owner):
    policy = owner.get('/api/admin/access').json()
    policy.pop('effective')
    assert owner.put('/api/admin/access', json={**policy, 'registration_mode': 'open'}).status_code == 200
"""


class MailTests(StorageCase):
    def test_mail_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "mail_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_proves_no_address(self):
        self.run_step(BEFORE)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            for _ in range(2):
                self.fail_to_start(failure, "v0010_mail")
                self.assertEqual((self.everything(), self.library_files()), (before, files), failure)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "community_entries", "community_versions", "users"}:
            self.assert_kept(after, before[1], table)
        self.assertEqual(after["users"], before[1]["users"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][9]["report_json"]), {"addresses_not_proven": 4})
        self.assertEqual((after["mail_identities"], after["mail_grants"]), ([], []))
        [snapshot] = (self.data / "backups").glob("before-v0010-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.start("""
            for token, name in (('kept', 'owner'), ('hers', 'guest')):   # nobody was signed out, and nobody has to prove anything
                client = TestClient(app, headers={'X-Session-Token': token})
                assert client.get('/api/auth/me').json()['id'] == name
                assert client.get('/api/auth/email').json() == {'entered': 'Same@Example.com', 'verified': '', 'waiting': None, 'available': False}
            # Open registration was on and has no address for its links, so it says so and lets nobody in.
            assert TestClient(app).get('/api/access').json() == {'registration_mode': 'open', 'community': False, 'social': False, 'open_signup': False, 'recovery': False}
            answer = TestClient(app).post('/api/access/enroll', json={'email': 'kim@example.com'})
            assert (answer.status_code, answer.json()['detail']['code']) == (409, 'mail_unavailable'), answer.text
            shown = TestClient(app, headers={'X-Session-Token': 'kept'}).get('/api/admin/mail').json()
            assert (shown['problem'], shown['links_problem'], shown['mail_security'], shown['revision']) == ('', 'origin_missing', 'starttls', 0), shown
        """)

    def test_links_work_after_a_restart(self):
        links = json.loads(self.start(MAIL + """
            owner = setup()
            configure(owner)
            opened(owner)
            assert owner.put('/api/auth/email', json={'password': PASSWORD, 'email': 'owner@example.com'}).status_code == 200
            assert post('/api/auth/email/confirm', owner, link=link()).status_code == 200
            assert post('/api/access/enroll', email='kim@example.com').status_code == 202
            joining = link()
            assert post('/api/auth/forgot-password', email='owner@example.com').json()['code'] == 'requested'
            server.wait_for(3)
            from app.mail import post as office
            office._waiting.join()
            print(json.dumps([joining, link()]))
        """.replace("\n            ", "\n")).splitlines()[-1])
        self.start(f"""
            assert TestClient(app).post('/api/access/enroll/complete', json={{'link': {links[0]!r}, 'username': 'kim', 'password': PASSWORD}}).status_code == 201
            assert TestClient(app).post('/api/auth/recovery/complete', json={{'link': {links[1]!r}, 'password': 'another-disposable-password'}}).status_code == 200
            assert TestClient(app).post('/api/auth/login', json={{'username': 'owner', 'password': PASSWORD}}).status_code == 401
            sign_in(TestClient(app), 'kim')
        """)

    # ── backups ──
    def restored(self):
        target = self.root / "restored"
        result = self.python("-m", "app.cli", "restore-backup", str(self.root / "one.zip"), "--into", str(target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Outgoing mail is off", result.stdout)
        self.data.rename(self.root / "old")
        target.rename(self.data)

    SENT = MAIL + """
owner = setup()
configure(owner)
opened(owner)
assert owner.put('/api/auth/email', json={'password': PASSWORD, 'email': 'owner@example.com'}).status_code == 200
assert post('/api/auth/email/confirm', owner, link=link()).status_code == 200
assert post('/api/access/enroll', email='kim@example.com').status_code == 202
joining = link()
assert owner.put('/api/auth/email', json={'password': PASSWORD, 'email': 'next@example.com'}).status_code == 200
changing = link()
post('/api/auth/forgot-password', email='owner@example.com')
server.wait_for(4)
from app.mail import post as office
office._waiting.join()
print(json.dumps([joining, changing, link()]))
"""

    def test_a_backup_has_no_working_links_and_no_password(self):
        links = json.loads(self.start(self.SENT).splitlines()[-1])
        before = self.dump()
        self.assertEqual(len(before["mail_grants"]), 3)
        self.run_step(BACK_UP)
        self.assertEqual(self.dump()["mail_grants"], before["mail_grants"], "making a backup ends nothing here")
        archive = (self.root / "one.zip").read_bytes()   # nothing in it is compressed
        for secret in (*(link.partition(".")[2] for link in links), *(row["token_sha256"] for row in before["mail_grants"]), "an-invented-mail-password", "kim@example.com"):
            self.assertNotIn(secret.encode(), archive)
        # Also one that was made by something else, with the links and the mail still switched on.
        self.restored()
        after = self.dump()
        self.assertEqual((after["mail_grants"], after["mail_identities"]), ([], before["mail_identities"]))
        self.assertEqual({row["key"]: row["value"] for row in after["app_settings"] if row["key"] in ("mail_enabled", "mail_password", "mail_origin")},
                         {"mail_enabled": "false", "mail_origin": "https://stitch.example.com"})
        self.start(f"""
            from app.auth import attempts
            joining, changing, resetting = {links!r}
            assert TestClient(app).get('/api/access').json()['open_signup'] is False
            owner = sign_in(TestClient(app))
            for answer in (TestClient(app).post('/api/access/enroll/complete', json={{'link': joining, 'username': 'kim', 'password': PASSWORD}}),
                           owner.post('/api/auth/email/confirm', json={{'link': changing}}),
                           TestClient(app).post('/api/auth/recovery/complete', json={{'link': resetting, 'password': 'another-disposable-password'}})):
                assert (answer.status_code, answer.json()['detail']['code']) == (403, 'link_invalid'), answer.text
            shown = owner.get('/api/admin/mail').json()
            assert (shown['problem'], shown['mail_password_set']) == ('off', False)
            assert owner.get('/api/auth/email').json()['verified'] == 'owner@example.com'
        """)

    def test_a_backup_with_working_links_is_refused(self):
        self.start(self.SENT)
        result = self.python("-c", "from app.backups import archive\nreal = archive.forget_sign_ins\narchive.forget_sign_ins = lambda conn: conn.execute('DELETE FROM sessions')\n" + BACK_UP)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("still has working links", result.stderr)

    def test_a_backup_from_the_version_before(self):
        self.run_step(BEFORE + BACK_UP)
        self.restored()
        self.assertNotIn("mail_grants", self.dump())
        self.start("""
            owner = sign_in(TestClient(app))
            assert owner.get('/api/auth/email').json()['verified'] == ''
            assert TestClient(app).get('/api/access').json()['open_signup'] is False
        """)


if __name__ == "__main__":
    unittest.main()
