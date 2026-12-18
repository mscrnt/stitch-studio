"""Remixes and reviewed Community publication: the rules, the released upgrades as they were, and a backup kept and forgotten in time.

The upgrade from version 13 is checked on a database made by the version-13 image itself, outside this file (see the ST-112 evidence)."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

from test_admission import BACK_UP
from test_moderation import RELEASED
from test_projects import BACKEND, StorageCase

RELEASED = {**RELEASED, "v0013_moderation": "bbaefad9e86a1d5822fe0cb688e8b047b0a13254979691ec212ce78634c5f233"}

# Ana sends a PDF pattern, which is published, and a text one, which is rejected.
PUBLISHED = """
owner = setup()
assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
ana = sign_in(TestClient(app), 'ana')
pdf = os.environ['PDF'].encode('latin-1')
made = {}
def send(recipe):
    body = {'recipe': recipe, 'basis': 'own_work', 'credit': 'Ana Invented', 'summary': 'Invented', 'craft': 'crochet', 'language': 'en',
            'terms_name': 'Invented terms', 'terms': 'Invented terms text', 'others_may': {'remix': True, 'publish': False}}
    seen = ana.post('/api/publishing/preview', json=body)
    assert seen.status_code == 200, seen.text
    sent = ana.post('/api/publishing/submissions', json={**body, 'op_id': f'op-send-{recipe}', 'expect': seen.json()['expect'], 'confirm': True})
    assert sent.status_code == 200, sent.text
    return sent.json()['submission']['id']
def decide(submission, action, feedback=''):
    seen = owner.get(f'/api/admin/submissions/{submission}').json()
    answer = owner.post(f'/api/admin/submissions/{submission}/decision', json={'version': seen['version'], 'round': seen['round'], 'action': action, 'feedback': feedback})
    assert answer.status_code == 200, answer.text
    return answer.json()
ball = ana.post('/api/recipes', data={'title': 'Invented ball'}, files=[('files', ('ball.pdf', pdf, 'application/pdf'))]).json()['id']
lace = ana.post('/api/recipes', data={'title': 'Invented lace'}, files=[('files', ('lace.md', b'# Invented\\n\\nRound 1', 'text/markdown'))]).json()['id']
made['published'] = send(ball)
made['entry'] = decide(made['published'], 'approve')['entry_id']
made['rejected'] = send(lace)
decide(made['rejected'], 'reject', 'Invented distinctive feedback')
print(json.dumps(made))
"""
# After the restore: the entry and its file are offered, and Ana finds both of hers.
AFTER = """
made = json.loads(MADE)
ana = sign_in(TestClient(app), 'ana')
assert ana.get(f"/api/community/files/0/{made['entry']}").status_code == 200
mine = {row['id']: row for row in ana.get('/api/publishing/submissions').json()['submissions']}
assert sorted(mine) == sorted([made['published'], made['rejected']]), mine
assert ana.get(f"/api/publishing/submissions/{made['rejected']}").json()['purged'] is PURGED
"""


class PublishingTests(StorageCase):
    def test_publishing_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "publishing_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_a_restore_keeps_what_was_published_and_forgets_closed_work_in_time(self):
        made = self.start(PUBLISHED).strip().splitlines()[-1]
        before = self.dump()
        self.assertEqual((len(before["submission_media"]), len(before["community_version_media"])), (1, 1))
        self.run_step(BACK_UP)
        target = self.root / "restored"
        result = self.python("-m", "app.cli", "restore-backup", str(self.root / "one.zip"), "--into", str(target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data.rename(self.root / "old")
        target.rename(self.data)
        after = self.dump()
        for table in ("community_submissions", "submission_rounds", "submission_media", "community_version_media", "community_version_rights"):
            self.assertEqual(after[table], before[table], table)
        self.start(AFTER.replace("MADE", repr(made)).replace("PURGED", "False"))
        # The restored copy is older than the time a rejected submission is kept: it is forgotten when the app starts.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE community_submissions SET purge_after='2000-01-01T00:00:00+00:00' WHERE closed_at IS NOT NULL")
        self.start(AFTER.replace("MADE", repr(made)).replace("PURGED", "True"))
        rounds = {row["submission_id"]: row for row in self.dump()["submission_rounds"]}
        rejected = rounds[json.loads(made)["rejected"]]
        self.assertEqual((rejected["snapshot_json"], rejected["feedback"], rejected["outcome"]), (None, None, "rejected"))
        # Forgetting the published submission leaves the Community version and its file.
        self.assertEqual(len(self.dump()["community_version_media"]), 1)


if __name__ == "__main__":
    unittest.main()
