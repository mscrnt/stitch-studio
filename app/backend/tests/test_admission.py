"""Who may become a member and what guests see: the rules, the upgrade, restarts, the first setup, and backups."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

from test_privacy import BEFORE as SHARED, RELEASED
from test_projects import BACKEND, NEWEST, StorageCase

RELEASED = {**RELEASED, "v0008_owners": "f12b31bbf9b490d327ac13445ae9be47fdcbc1e7b5a5d25393791c17b40672d3"}
# A real database of the version before this one, with people who are signed in and one who was turned off.
BEFORE = SHARED + """
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:8]
upgrade.available = lambda: earlier
upgrade.start(foundation.init_db)
conn = foundation.get_db()
assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == [1, 2, 3, 4, 5, 6, 7, 8]
conn.execute("INSERT INTO users (id, username, password_hash, created_date, disabled_at) VALUES ('off', 'off', 'x', '2026-01-03', '2026-02-01')")
conn.commit()
conn.close()
"""
# Makes one backup of the library as it is, and says where it is.
BACK_UP = """
import tempfile
from pathlib import Path
from app.backups import capture
from app.core.paths import DATA_ROOT
work = Path(tempfile.mkdtemp(dir=DATA_ROOT))
capture.take({'id': 'disposable', 'kind': 'manual'}, work, DATA_ROOT.parent / 'one.zip')
"""


class AdmissionTests(StorageCase):
    def test_admission_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "admission_scenarios.py"), STITCH_AI_ENABLED='true')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    # ── the upgrade ──
    def test_the_upgrade_keeps_everybody_and_opens_nothing(self):
        self.run_step(BEFORE)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            for _ in range(2):
                self.fail_to_start(failure, "v0009_admission")
                self.assertEqual((self.everything(), self.library_files()), (before, files), failure)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "community_entries", "community_versions", "users"}:
            self.assert_kept(after, before[1], table)
        self.assertEqual(after["users"], [{**row, "admission": "active"} for row in before[1]["users"]])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][8]["report_json"]), {"members": 3, "registration_mode": "invite_only"})
        self.assertEqual(after["access_policy"], [{"id": 1, "allow_guest_browsing": 0, "community_visible_to_guests": 0, "registration_mode": "invite_only", "revision": 1, "updated_at": ""}])
        self.assertEqual(after["invitations"], [])
        [snapshot] = (self.data / "backups").glob("before-v0009-*.db")
        self.assertEqual(self.everything(snapshot), before)
        for _ in range(2):
            self.start()
            self.assertEqual((self.dump(), self.library_files()), (after, files))
        self.start("""
            for token, name in (('kept', 'owner'), ('hers', 'guest')):   # nobody was signed out
                answer = TestClient(app, headers={'X-Session-Token': token}).get('/api/auth/me')
                assert answer.status_code == 200 and answer.json()['id'] == name, answer.text
            assert TestClient(app).get('/api/public/community').status_code == 403
        """)

    # ── a new server ──
    def test_the_first_account_is_made_by_the_setup_and_not_by_registering(self):
        self.start("""
            from concurrent.futures import ThreadPoolExecutor
            from app.core.database import database
            with database(write=True) as conn:   # even a server that was opened by mistake
                conn.execute("UPDATE access_policy SET registration_mode='open', allow_guest_browsing=1, community_visible_to_guests=1")
            def ask(number):
                path, name = (('/api/access/register', f'member-{number}'), ('/api/setup/admin', 'owner'))[number == 3]
                return path, TestClient(app).post(path, json={'username': name, 'password': PASSWORD})
            early = ask(0)[1]
            assert (early.status_code, early.json()['detail']['code']) == (409, 'setup_first'), early.text
            assert TestClient(app).get('/api/setup/status').json() == {'setup_required': True}
            with ThreadPoolExecutor(6) as pool:
                answers = list(pool.map(ask, range(1, 7)))
            assert [answer.status_code for path, answer in answers if 'setup' in path] == [200], [answer.text for _, answer in answers]
            assert {answer.status_code for path, answer in answers if 'setup' not in path} <= {200, 409}
            with database() as conn:
                assert [tuple(row) for row in conn.execute("SELECT username FROM users WHERE is_admin=1")] == [('owner',)]
            assert TestClient(app).post('/api/access/register', json={'username': 'later', 'password': PASSWORD}).json()['detail']['code'] == 'email_proof_needed'
        """)

    def test_everything_is_the_same_after_a_restart(self):
        code = json.loads(self.start("""
            owner = setup()
            wanted = {'revision': 1, 'allow_guest_browsing': True, 'community_visible_to_guests': True, 'registration_mode': 'approval_required'}
            assert owner.put('/api/admin/access', json=wanted).status_code == 200
            assert TestClient(app).post('/api/access/register', json={'username': 'kim', 'password': PASSWORD}).status_code == 202
            print(json.dumps(owner.post('/api/admin/invitations', json={'days': 1}).json()['invitation']))
        """).splitlines()[-1])
        before = self.dump()
        self.start(f"""
            assert TestClient(app).get('/api/access').json() == {{'registration_mode': 'approval_required', 'community': True, 'social': True, 'open_signup': False, 'recovery': False}}
            assert TestClient(app).post('/api/auth/login', json={{'username': 'kim', 'password': PASSWORD}}).json()['detail']['code'] == 'account_pending'
            assert TestClient(app).get('/api/public/community').status_code == 200
        """)
        self.assertEqual({key: value for key, value in self.dump().items() if key != "sessions"}, {key: value for key, value in before.items() if key != "sessions"})
        self.start(f"assert TestClient(app).post('/api/access/register', json={{'username': 'lou', 'password': PASSWORD, 'invitation': {code!r}}}).status_code == 200")

    # ── backups ──
    def restored(self):
        """The backup of BACK_UP, in place of the library that it was made from."""
        target = self.root / "restored"
        result = self.python("-m", "app.cli", "restore-backup", str(self.root / "one.zip"), "--into", str(target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("links in messages from before no longer work", result.stdout)
        self.data.rename(self.root / "old")
        target.rename(self.data)

    def test_a_backup_brings_back_decisions_and_no_way_in(self):
        codes = json.loads(self.start("""
            owner = setup()
            def invite(**more):
                return owner.post('/api/admin/invitations', json={'days': 30, **more}).json()
            def join(name, **more):
                return TestClient(app).post('/api/access/register', json={'username': name, 'password': PASSWORD, **more}).status_code
            wanted = {'revision': 1, 'allow_guest_browsing': True, 'community_visible_to_guests': False, 'registration_mode': 'approval_required'}
            assert owner.put('/api/admin/access', json=wanted).status_code == 200
            used, waiting, withdrawn = invite(), invite(username='max'), invite()
            assert [join('ana', invitation=used['invitation']), join('kim'), join('lou')] == [200, 202, 202]
            ids = {item['username']: item['id'] for item in owner.get('/api/admin/users').json()}
            assert owner.put(f"/api/admin/users/{ids['lou']}/admission", json={'decision': 'rejected', 'seen': 'pending'}).status_code == 200
            assert owner.delete(f"/api/admin/invitations/{withdrawn['id']}").status_code == 200
            print(json.dumps([item['invitation'] for item in (used, waiting, withdrawn)]))
        """).splitlines()[-1])
        self.run_step(BACK_UP)
        # After the backup the waiting invitation is used. The old backup must not make it good again.
        self.start(f"assert TestClient(app).post('/api/access/register', json={{'username': 'max', 'password': PASSWORD, 'invitation': {codes[1]!r}}}).status_code == 200")
        before = self.dump()
        archive = (self.root / "one.zip").read_bytes()   # nothing in it is compressed
        for code in codes:
            self.assertNotIn(code.encode(), archive)
            self.assertNotIn(hashlib.sha256(code.encode()).hexdigest().encode(), archive)
        self.restored()
        after = self.dump()
        self.assertEqual({row["username"]: row["admission"] for row in after["users"]}, {"owner": "active", "ana": "active", "kim": "pending", "lou": "rejected"})
        self.assertEqual({key: after["access_policy"][0][key] for key in ("allow_guest_browsing", "community_visible_to_guests", "registration_mode")},
                         {"allow_guest_browsing": 1, "community_visible_to_guests": 0, "registration_mode": "approval_required"})
        self.assertEqual(sorted((row["closed_as"], row["grant_sha256"]) for row in after["invitations"]), [("restored", None), ("used", None), ("withdrawn", None)])
        kept = {"policy_changed", "account_registered", "account_declined", "invitation_created", "invitation_withdrawn"}
        history = lambda dump: sorted(row["id"] for row in dump["user_action_log"] if row["action"] in kept and "max" not in (row["username"],))
        self.assertEqual(history(after), history(before))
        self.start(f"""
            from app.auth import attempts
            for code in {codes!r}:
                for path, more in (('/api/access/register', {{'username': 'max', 'password': PASSWORD}}), ('/api/access/invitation', {{}})):
                    answer = TestClient(app).post(path, json={{'invitation': code, **more}})
                    assert (answer.status_code, answer.json()['detail']['code']) == (403, 'invitation_invalid'), answer.text
            owner = sign_in(TestClient(app))
            people = {{item['username']: item for item in owner.get('/api/admin/users').json()}}
            assert {{item['state'] for item in owner.get('/api/admin/invitations').json()['invitations']}} == {{'used', 'withdrawn', 'restored'}}
            assert TestClient(app).post('/api/auth/login', json={{'username': 'kim', 'password': PASSWORD}}).json()['detail']['code'] == 'account_pending'
            assert owner.put(f"/api/admin/users/{{people['kim']['id']}}/admission", json={{'decision': 'active', 'seen': 'pending'}}).status_code == 200
            sign_in(TestClient(app), 'kim')
        """)

    def test_a_backup_with_a_way_in_is_refused(self):
        """Made by something else than this app, or changed afterwards."""
        self.start("owner = setup(); assert owner.post('/api/admin/invitations', json={'days': 1}).status_code == 200")
        result = self.python("-c", "from app.backups import archive\nreal = archive.forget_sign_ins\narchive.forget_sign_ins = lambda conn: conn.execute('DELETE FROM sessions')\n" + BACK_UP)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("still has open invitations", result.stderr)

    def test_a_backup_from_the_version_before(self):
        self.run_step(BEFORE + BACK_UP)
        before = self.dump()
        self.restored()
        self.assertNotIn("invitations", self.dump())
        self.start("""
            assert TestClient(app).get('/api/access').json() == {'registration_mode': 'invite_only', 'community': False, 'social': False, 'open_signup': False, 'recovery': False}
            owner = sign_in(TestClient(app))
            assert {item['admission'] for item in owner.get('/api/admin/users').json()} == {'active'}
            assert owner.post('/api/admin/invitations', json={'days': 1}).status_code == 200
        """)
        self.assertEqual([row["id"] for row in self.dump()["users"]], [row["id"] for row in before["users"]])

    # ── the commands on the server ──
    def test_the_commands_let_nobody_in(self):
        self.start("""
            owner = setup()
            owner.put('/api/admin/access', json={'revision': 1, 'allow_guest_browsing': False, 'community_visible_to_guests': False, 'registration_mode': 'approval_required'})
            assert TestClient(app).post('/api/access/register', json={'username': 'kim', 'password': PASSWORD}).status_code == 202
        """)
        before = self.dump()
        result = self.python("-c", "import io, sys\nfrom app import cli\nsys.stdin = io.StringIO('another-disposable-password\\n')\nsys.exit(cli.main(['reset-password', 'kim', '--password-stdin', '--enable']))")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("never approved", result.stderr)
        result = self.python("-c", "import io, json, sys\nfrom app import cli\nsys.stdin = io.StringIO(json.dumps({'assign': {'kim': 'rest'}}))\nsys.exit(cli.main(['assign-ownership', '-', '--apply']))")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("was not approved", result.stderr)
        self.assertEqual(self.dump(), before)


if __name__ == "__main__":
    unittest.main()
