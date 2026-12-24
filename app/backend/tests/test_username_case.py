"""ST-170: a username signs in whatever its case. The scenarios, and the upgrade to schema 46 that gives every account its key."""
import hashlib
import json
import unittest

from test_projects import BACKEND, StorageCase
from test_stitch_foundation import PRELUDE

UPGRADES = BACKEND / "app/db/versions"
# A library of schema 45 with accounts of every kind: the owner, members whose names are not plain ASCII (one of them
# typed with a separate accent), one that is turned off, and their sign-ins. All invented.
AT_45 = "from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:45]\n" + PRELUDE + """
earlier_accounts.account('Owner', is_admin=True)
owner=sign_in(TestClient(app),'Owner')
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier pattern','format':'plain'}).json()
made=owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier pattern'})
assert made.status_code==200,made.text
from app.auth import passwords
from app.core.database import database
with database(write=True) as conn:
    assert conn.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]==45
    for uid,name,off in (('m-1','Straße',None),('m-2','Zoe\\u0308',None),('m-3','ΣΟΦΊΑ',None),('m-4','Odile','2026-02-01')):
        conn.execute('INSERT INTO users (id, username, password_hash, is_admin, created_date, disabled_at) VALUES (?,?,?,0,?,?)',
                     (uid,name,passwords.make_hash(PASSWORD),'2026-12-01',off))
    conn.execute("INSERT INTO sessions (token, user_id, created_date, expires_at, is_challenge) VALUES ('t-1','m-1','2026-12-01','2099-01-01T00:00:00',0)")
"""


class UsernameCaseTests(StorageCase):
    def test_username_case_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "username_case_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def pinned(self):
        for name, digest in (("v0045_ravelry_library_imports", "f2627be5ee6a870df0f1b2e56ca8d8350f75e801cf2c7121358eab2eb6a918c9"),):
            source = UPGRADES / name
            self.assertEqual(hashlib.sha256(source.with_suffix(".sql").read_bytes() + b"\0" + source.with_suffix(".py").read_bytes()).hexdigest(), digest, name)

    def test_v45_upgrade_gives_every_account_its_key_and_keeps_everything_else(self):
        self.pinned()
        seeded = self.python("-c", AT_45)
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0046_username_keys")
            self.assertEqual((self.everything(), self.library_files()), (before, files))
        signed = json.loads(self.start("""
            from fastapi.testclient import TestClient
            answers = {}
            for name in ('OWNER', 'owner', 'STRASSE', 'strasse', 'zoë', 'ZOË', 'σοφία', 'odile', 'Odile'):
                answer = TestClient(app).post('/api/auth/login', json={'username': name, 'password': PASSWORD})
                answers[name] = [answer.status_code, (answer.json().get('user') or {}).get('username') or answer.json()['detail']['code']]
            print(json.dumps(answers))
        """).splitlines()[-1])
        self.assertEqual(signed, {"OWNER": [200, "Owner"], "owner": [200, "Owner"], "STRASSE": [200, "Straße"], "strasse": [200, "Straße"],
                                  "zoë": [200, "Zoë"], "ZOË": [200, "Zoë"], "σοφία": [200, "ΣΟΦΊΑ"],
                                  "odile": [403, "account_disabled"], "Odile": [403, "account_disabled"]})
        after = self.upgraded(before[1])   # checks every key against the app's own fold, then sets it aside
        for table, rows in before[1].items():
            if table not in ("schema_migrations", "sessions", "user_action_log"):   # the sign-ins above add sessions and their log
                self.assertEqual(after[table], [{**row, **self.ADDED.get(table, {})} for row in rows] if table == "social_profiles" else rows, table)   # v0047 adds the Gravatar choice, off
        self.assertEqual([row for row in after["sessions"] if row["token"] in {old["token"] for old in before[1]["sessions"]}], before[1]["sessions"])
        self.assertEqual(after["user_action_log"][:len(before[1]["user_action_log"])], before[1]["user_action_log"])
        self.assertEqual(after["schema_migrations"][:45], before[1]["schema_migrations"])
        self.assertEqual((after["schema_migrations"][45]["name"], json.loads(after["schema_migrations"][45]["report_json"])),
                         ("v0046_username_keys", {"users": 5, "keys": 5}))
        self.assertEqual(self.library_files(), files)
        self.pinned()

    def test_v45_upgrade_refuses_accounts_that_share_a_name_in_another_case_and_changes_nothing(self):
        """Which of them keeps the sign-in is for an administrator: nothing is merged, renamed or chosen, and the message
        names nobody."""
        seeded = self.python("-c", AT_45 + """
with database(write=True) as conn:
    for uid,name in (('c-1','Kim'),('c-2','KIM'),('c-3','kim'),('c-4','STRASSE')):
        conn.execute('INSERT INTO users (id, username, password_hash, is_admin, created_date) VALUES (?,?,?,0,?)',(uid,name,'x','2026-12-02'))
""")
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)
        before, files = self.everything(), self.library_files()
        for _ in range(2):   # and again: it is not half done the second time
            refused = self.python("-c", PRELUDE)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("5 accounts sign in with the same username as another account in a different case (2 such names)", refused.stderr)
            for name in ("Kim", "KIM", "kim", "STRASSE", "Straße", "strasse"):
                self.assertNotIn(name, refused.stderr.replace("Stitch Studio", ""), name)
            self.assertEqual((self.everything(), self.library_files()), (before, files))


if __name__ == "__main__":
    unittest.main()
