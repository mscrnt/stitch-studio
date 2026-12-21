"""Accounts and sign-ins, the upgrade that made room for them, and the recovery command on the server."""
import json
import os
import subprocess
import sys
import unittest

from test_projects import BACKEND, NEWEST, StorageCase
from test_products import PREVIOUS

# A real database of the version before this one.
EARLIER = PREVIOUS.replace("upgrade.available()[:2]", "upgrade.available()[:4]").replace(
    "schema_migrations')] == [1, 2]", "schema_migrations')] == [1, 2, 3, 4]").replace("conn.commit()\nconn.close()", """
for token, user, until in (('kept', 'owner', '2099-01-01T00:00:00'), ('endless', 'guest', ''), ('over', 'guest', '2020-01-01T00:00:00')):
    conn.execute("INSERT INTO sessions (token, user_id, created_date, expires_at) VALUES (?,?,'2026-01-01',?)", (token, user, until))
conn.execute("UPDATE users SET totp_secret='ABANDONED', totp_enabled=0 WHERE id='guest'")
conn.execute("UPDATE users SET totp_secret='JBSWY3DPEHPK3PXP', totp_enabled=1 WHERE id='owner'")
conn.commit()
conn.close()""")


class HouseholdTests(StorageCase):
    def test_v36_upgrade_adds_only_empty_preview_grants_and_keeps_sign_ins(self):
        import hashlib
        from test_projects import PRELUDE
        previous=BACKEND/'app/db/versions/v0036_authored_patterns'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes()+b'\0'+previous.with_suffix('.py').read_bytes()).hexdigest(),
                         '678f080046830c30625833039e7c35074f13bbfe061b5dca2223366b23becba4')
        seeded=self.python('-c','from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:36]\n'+PRELUDE+"""
owner=setup()
staged=owner.post('/api/import/text',json={'text':'My earlier private pattern.','title':'Earlier pattern','format':'plain'}).json()
assert owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier pattern'}).status_code==200
""")
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        self.assertTrue(before[1]['sessions'])
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0037_admin_preview')
            self.assertEqual((self.everything(),self.library_files()),(before,files))
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        self.assertEqual(after['admin_previews'],[])
        self.assertEqual(after['schema_migrations'][:36],before[1]['schema_migrations'])
        self.assertEqual(self.library_files(),files)

    def test_read_only_admin_preview(self):
        result=self.python(str(BACKEND/'tests/admin_preview_scenarios.py'))
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('Ran 0 tests',result.stderr)
    def test_household_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "household_scenarios.py"), STITCH_AI_ENABLED='true')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_the_upgrade_signs_nobody_out_and_keeps_every_record(self):
        self.run_step(EARLIER)
        before, files = self.everything(), self.library_files()
        self.fail_to_start("migration", "v0005_household")
        self.assertEqual(self.everything(), before)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"users", "sessions", "schema_migrations", "sqlite_sequence", "pattern_search"}:   # the last is built again at a start
            self.assert_kept(after, before[1], table)
        new = {"disabled_at": None, "temporary_until": None, "totp_pending": None, "admission": "active"}
        self.assertEqual(after["users"], [{**row, **new, "totp_secret": row["totp_secret"] if row["totp_enabled"] else None} for row in before[1]["users"]])
        self.assertEqual({row["token"] for row in after["sessions"]} - {"over"}, {"kept"})
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(after["schema_migrations"][:4], before[1]["schema_migrations"])
        [snapshot] = (self.data / "backups").glob("before-v0005-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.start()
        self.assertEqual((self.dump(), self.library_files()), (after, files))
        self.start("assert TestClient(app).get('/api/auth/me', headers={'X-Session-Token': 'kept'}).json()['id'] == 'owner'")

    def test_the_first_account_is_made_once(self):
        self.start("""
            from concurrent.futures import ThreadPoolExecutor
            for wrong, code in (('elevenchars', 'password_too_short'), ('a' * 73, 'password_too_long')):
                answer = TestClient(app).post('/api/setup/admin', json={'username': 'owner', 'password': wrong})
                assert (answer.status_code, answer.json()['detail']['code']) == (400, code), answer.text
            def ask(number):
                return TestClient(app).post('/api/setup/admin', json={'username': f'owner{number}', 'password': PASSWORD})
            with ThreadPoolExecutor(6) as pool:
                answers = list(pool.map(ask, range(6)))
            assert sorted(answer.status_code for answer in answers) == [200] + [409] * 5, [answer.text for answer in answers]
        """)
        self.assertEqual([row["is_admin"] for row in self.dump()["users"]], [1])

    def command(self, *arguments, password=None, **more):
        env = {**os.environ, "KNITTING_DATA_DIR": str(self.data), "KNITTING_LOG_DIR": str(self.data / "logs")}
        return subprocess.run([sys.executable, "-m", "app.cli", *arguments], cwd=BACKEND, env=env, input=password, capture_output=True, text=True, timeout=60, **more)

    def test_recovery_on_the_server(self):
        facts = json.loads(self.start("""
            import pyotp
            owner = setup()
            secret = owner.get('/api/auth/2fa/setup').json()['secret']
            assert owner.post('/api/auth/2fa/verify', json={'code': pyotp.TOTP(secret).now()}).status_code == 200
            print(json.dumps({'token': owner.cookies['knitting_session'], 'secret': secret}))
        """).splitlines()[-1])
        before = self.everything()
        for arguments, password, text in ((("reset-password", "owner"), None, "needs a terminal"), (("reset-password", "nobody", "--password-stdin"), "long-enough-password\n", "was not found"),
                                          (("reset-password", "owner", "--password-stdin"), "short\n", "at least 12"), (("reset-password", "owner", "--password-stdin"), "", "at least 12"),
                                          (("reset-password", "owner", "--password-stdin"), "x" * 73, "too long"), (("reset-password", "owner", "--password", "long-enough-password"), None, "unrecognized")):
            result = self.command(*arguments, password=password if password is not None else "")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(text, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.everything(), before)

        result = self.command("reset-password", "owner", "--password-stdin", password="recovered password 1\nand more\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("recovered", result.stdout + result.stderr)
        [user] = self.dump()["users"]
        self.assertEqual((user["totp_enabled"], user["totp_secret"], self.dump()["sessions"]), (1, facts["secret"], []))   # the second factor stays
        self.start(f"""
            assert TestClient(app).get('/api/auth/me', headers={{'X-Session-Token': {facts['token']!r}}}).status_code == 401
            answer = TestClient(app).post('/api/auth/login', json={{'username': 'owner', 'password': 'recovered password 1'}})
            assert answer.json()['needs_2fa'], answer.text
            from app.core.database import database
            with database(write=True) as conn:
                conn.execute("UPDATE users SET disabled_at='2026-01-01', temporary_until='2020-01-01'")
        """)
        result = self.command("reset-password", "owner", "--password-stdin", password="recovered password 2\n")
        self.assertIn("--enable", result.stderr)
        result = self.command("reset-password", "owner", "--password-stdin", "--enable", "--reset-two-factor", password="recovered password 2\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.start("""
            answer = TestClient(app).post('/api/auth/login', json={'username': 'owner', 'password': 'recovered password 2'}).json()
            assert answer['user']['is_admin'] and not answer['user']['must_change_password'] and not answer['user']['two_factor'], answer
        """)
        recorded = [json.loads(row["metadata_json"]) for row in self.dump()["user_action_log"] if row["action"] == "password_updated"]
        self.assertEqual(recorded, [{"method": "container_cli"}, {"method": "container_cli", "enabled": True, "two_factor_reset": True}])


if __name__ == "__main__":
    unittest.main()
