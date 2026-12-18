"""Profiles, posts and follows: the rules, the upgrade from version 11 with shares and copies, a restart and a backup."""
import json
import unittest

from test_admission import BACK_UP
from test_projects import BACKEND, NEWEST, StorageCase
from test_sharing import SHARED
from test_stitch_foundation import PRELUDE

# A database of version 11 with real shares and a copy, made by the app of that version.
ELEVEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:11]
upgrade.available = lambda: earlier
from app.social import media
media.expire = lambda: None   # there is nothing social to clean up in version 11
from app.moderation import retention
retention.expire = lambda: None   # nor any report
""" + PRELUDE + """
from app.core.database import database
with database(write=True) as conn:   # the sharing of today asks about blocks; version 11 had none, and this is gone below
    conn.execute('CREATE TABLE blocks (blocker_id TEXT, blocked_id TEXT)')
    conn.execute('CREATE TABLE share_endings (share_id TEXT, cause TEXT, at TEXT)')
""" + SHARED + """
with database(write=True) as conn:
    conn.execute('DROP TABLE blocks')
    conn.execute('DROP TABLE share_endings')
with database() as conn:
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 12))
"""
# Ana and Ben take part; Ana posts a picture for followers and one in Public, Ben follows and comments. Prints the ids.
SOCIAL = """
import io
from PIL import Image
owner = sign_in(TestClient(app))
ana, ben = (sign_in(TestClient(app), name) for name in ('ana', 'ben'))
ids = {}
for client, name in ((ana, 'Ana'), (ben, 'Ben')):
    made = client.put('/api/social/me', json={'version': 0, 'name': name, 'bio': '', 'visibility': 'members'})
    assert made.status_code == 200, made.text
    ids[name] = made.json()['profile']['id']
assert ben.put(f"/api/social/people/{ids['Ana']}/follow", json={'following': True}).json() == {'following': 'pending'}
request = ana.get('/api/social/follows').json()['requests'][0]['request']
assert ana.post(f'/api/social/follows/{request}', json={'decision': 'approve'}).status_code == 200
buffer = io.BytesIO()
Image.new('RGB', (40, 30), 'olive').save(buffer, 'PNG')
upload = ana.post('/api/social/uploads', data={'op_id': 'op-upload-0001'}, files={'file': ('p.png', buffer.getvalue(), 'image/png')}).json()
post = ana.post('/api/social/posts', json={'op_id': 'op-post-0001', 'audience': 'followers', 'body': 'Invented', 'pictures': [{'upload': upload['id']}]})
assert post.status_code == 200, post.text
ids['post'], ids['media'] = post.json()['id'], post.json()['media'][0]['id']
assert ben.post(f"/api/social/posts/{ids['post']}/comments", json={'op_id': 'op-comment-0001', 'body': 'Nice'}).status_code == 200
waiting = ana.post('/api/social/uploads', data={'op_id': 'op-upload-0002'}, files={'file': ('p.png', buffer.getvalue(), 'image/png')})
assert waiting.status_code == 200, waiting.text
print(json.dumps(ids))
"""
# What Ben finds, signed in anew; and the same post and comment again from a retry.
READ = """
ids = json.loads(os.environ['IDS'])
ana, ben = (sign_in(TestClient(app), name) for name in ('ana', 'ben'))
seen = ben.get(f"/api/social/posts/{ids['post']}").json()
assert (seen['author']['name'], [item['body'] for item in seen['thread']]) == ('Ana', ['Nice']), seen
assert ben.get(f"/api/social/media/{ids['media']}/full").status_code == 200
again = ana.post('/api/social/posts', json={'op_id': 'op-post-0001', 'audience': 'followers', 'body': 'Invented', 'pictures': [{'upload': 'gone'}]})
assert again.status_code == 409, again.text
"""


class SocialTests(StorageCase):
    def test_social_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "social_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_the_upgrade_makes_nobody_take_part(self):
        self.run_step(ELEVEN)
        before = self.dump()
        self.start()
        after = self.dump()
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][11]["report_json"]), {"profiles": 0, "posts": 0, "follows": 0, "shares_kept": 2})
        for table in ("shares", "share_names", "share_requests", "pattern_copies", "users", "recipes", "inventory_items"):
            self.assertEqual(after[table], before[table], table)
        for table in ("social_profiles", "social_posts", "social_follows", "social_likes", "social_comments", "social_media", "social_uploads"):
            self.assertEqual(after[table], [], table)

    def test_posts_outlast_a_restart_and_a_restore(self):
        self.start("owner = setup()\nfor name in ('ana', 'ben'):\n    assert owner.post('/api/admin/users', json={'username': name, 'password': PASSWORD}).status_code == 200\n")
        ids = self.start(SOCIAL).strip().splitlines()[-1]
        self.start(READ.replace("os.environ['IDS']", repr(ids)))
        before = self.dump()
        self.assertEqual(len(before["social_uploads"]), 1)
        self.run_step(BACK_UP)
        target = self.root / "restored"
        result = self.python("-m", "app.cli", "restore-backup", str(self.root / "one.zip"), "--into", str(target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data.rename(self.root / "old")
        target.rename(self.data)
        after = self.dump()
        for table in ("social_profiles", "social_posts", "social_media", "social_follows", "social_comments"):
            self.assertEqual(after[table], before[table], table)
        self.assertEqual((after["social_uploads"], after["sessions"]), ([], []))   # a picture waiting for a post is not part of a backup
        self.start(READ.replace("os.environ['IDS']", repr(ids)))


if __name__ == "__main__":
    unittest.main()
