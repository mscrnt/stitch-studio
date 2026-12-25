"""Blocking, reports and their review: the rules, the upgrade from version 12 with posts and shares, and a backup."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

from test_admission import BACK_UP
from test_mail import RELEASED
from test_projects import BACKEND, NEWEST, StorageCase
from test_sharing import SHARED
from test_social import SOCIAL, assert_profiles_upgraded
from test_stitch_foundation import PRELUDE

RELEASED = {**RELEASED,
            "v0010_mail": "0d9cb7871ec4ac3422657260baf2226f8a5dfb6ce32db939db074b255ef4d3fb",
            "v0011_sharing": "c89430d327a3923435ec5d6ada9ee832d242a11f4dde5a9bcd2e7ce7a7714dc1",
            "v0012_social": "981a51c33f2855d9653ba3ab86e92937677e5e6ce75213d3cd88b521f698cb79"}

# A database of version 12 with shares, a copy, profiles, a post with a picture and a comment, made by the app.
# Today's rules ask about blocks and hidden things, which version 12 did not have: they are there empty while it is made, and gone after.
TWELVE = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:12]
upgrade.available = lambda: earlier
from app.moderation import retention
retention.expire = lambda: None
""" + PRELUDE + """
from app.core.database import database
LATER = {'blocks': '(blocker_id TEXT, blocked_id TEXT)', 'share_endings': '(share_id TEXT, cause TEXT, at TEXT)',
         'social_holds': '(kind TEXT, subject_id TEXT, lifted_at TEXT)', 'report_media': '(sha256 TEXT)'}
with database(write=True) as conn:
    for table, columns in LATER.items():
        conn.execute(f'CREATE TABLE {table} {columns}')
    released = conn.execute("SELECT sql FROM sqlite_master WHERE name='social_profiles'").fetchone()[0]
    conn.execute('ALTER TABLE social_profiles ADD COLUMN gravatar INTEGER NOT NULL DEFAULT 0')   # v0047, ST-172: off for all
    conn.execute("ALTER TABLE social_profiles ADD COLUMN avatar_style TEXT NOT NULL DEFAULT 'identicon'")   # v0048, ST-183
""" + SHARED + SOCIAL + """
with database(write=True) as conn:
    for table in LATER:
        conn.execute(f'DROP TABLE {table}')
    conn.execute('ALTER TABLE social_profiles DROP COLUMN avatar_style')
    conn.execute('ALTER TABLE social_profiles DROP COLUMN gravatar')
    assert conn.execute("SELECT sql FROM sqlite_master WHERE name='social_profiles'").fetchone()[0] == released   # version 12's own table again
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 13))
"""
# Ben reports Ana's post and her profile; the administrator hides the post, and the profile report stays open.
REPORT = """
ids = json.loads(IDS)
owner, ben = sign_in(TestClient(app)), sign_in(TestClient(app), 'ben')
made = {}
for kind, subject in (('post', ids['post']), ('profile', ids['Ana'])):
    answer = ben.post('/api/reports', json={'op_id': f'op-report-{kind}', 'kind': kind, 'subject': subject, 'reason': f'Invented {kind} reason'})
    assert answer.status_code == 200, answer.text
    made[kind] = answer.json()['report']['id']
seen = owner.get(f"/api/admin/reports/{made['post']}").json()
decided = owner.post(f"/api/admin/reports/{made['post']}/decision", json={'report_version': seen['version'], 'subject_version': seen['subject_version'],
                                                                         'action': 'hide', 'reason': 'Invented decision'})
assert decided.status_code == 200, decided.text
assert ben.get(f"/api/social/posts/{ids['post']}").status_code == 404
print(json.dumps(made))
"""
# After the restore: the open report is whole; the hidden post stays hidden, whatever became of its report.
AFTER = """
made, ids = json.loads(MADE), json.loads(IDS)
owner, ben = sign_in(TestClient(app)), sign_in(TestClient(app), 'ben')
assert owner.get(f"/api/admin/reports/{made['profile']}").json()['evidence']['name'] == 'Ana'
assert owner.get(f"/api/admin/reports/{made['post']}").status_code == EXPECTED, 'decided report'
assert ben.get(f"/api/social/posts/{ids['post']}").status_code == 404
assert [item['kind'] for item in owner.get('/api/admin/holds').json()['holds']] == ['post']
"""


class ModerationTests(StorageCase):
    def test_moderation_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "moderation_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_blocks_nobody_and_hides_nothing(self):
        self.run_step(TWELVE)
        before = self.dump()
        self.start()
        after = self.dump()
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][12]["report_json"]), {"blocks": 0, "reports": 0, "holds": 0, "shares_kept": 2, "posts_kept": 1})
        for table in ("shares", "share_names", "pattern_copies", "users", "recipes", "social_posts", "social_media",
                      "social_follows", "social_comments"):
            self.assertEqual(after[table], before[table], table)
        self.assertEqual(len(before["social_profiles"]), 2)   # Ana's and Ben's, kept; the others are given theirs
        self.assertEqual(len(assert_profiles_upgraded(self, after, before)), len(after["users"]) - 2)
        for table in ("blocks", "share_endings", "reports", "report_media", "social_holds"):
            self.assertEqual(after[table], [], table)

    def test_a_restore_keeps_reports_and_holds_but_not_evidence_past_its_time(self):
        self.start("owner = setup()\nfor name in ('ana', 'ben'):\n    assert owner.post('/api/admin/users', json={'username': name, 'password': PASSWORD}).status_code == 200\n")
        ids = self.start(SOCIAL).strip().splitlines()[-1]
        made = self.start(REPORT.replace("IDS", repr(ids))).strip().splitlines()[-1]
        before = self.dump()
        self.assertEqual(len(before["report_media"]), 1)
        self.run_step(BACK_UP)
        target = self.root / "restored"
        result = self.python("-m", "app.cli", "restore-backup", str(self.root / "one.zip"), "--into", str(target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data.rename(self.root / "old")
        target.rename(self.data)
        after = self.dump()
        for table in ("reports", "report_media", "social_holds"):
            self.assertEqual(after[table], before[table], table)
        self.start(AFTER.replace("MADE", repr(made)).replace("IDS", repr(ids)).replace("EXPECTED", "200"))
        # The restored copy is older than the time it keeps a decided report: it is forgotten when the app starts.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE reports SET purge_after='2000-01-01T00:00:00+00:00' WHERE state='closed'")
        self.start(AFTER.replace("MADE", repr(made)).replace("IDS", repr(ids)).replace("EXPECTED", "404"))
        gone = {row["id"]: row for row in self.dump()["reports"]}[json.loads(made)["post"]]
        self.assertEqual((gone["reason"], gone["evidence_json"], gone["note"], gone["reporter_id"], gone["outcome"]), (None, None, None, None, "hidden"))
        self.assertEqual([row["report_id"] for row in self.dump()["report_media"]], [])


if __name__ == "__main__":
    unittest.main()
