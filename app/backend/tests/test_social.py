"""Profiles, posts and follows: the rules, the upgrade from version 11 with shares and copies, a restart and a backup."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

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
    version = (client.get('/api/social/me').json()['profile'] or {}).get('version', 0)   # none before schema 38
    made = client.put('/api/social/me', json={'version': version, 'name': name, 'bio': '', 'visibility': 'members'})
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
from app.core.database import database
with database(write=True) as conn:   # ST-172: Ana chose her Gravatar picture; a backup keeps the choice, never a picture
    conn.execute('UPDATE social_profiles SET gravatar=1 WHERE public_id=?', (ids['Ana'],))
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

# A database of version 37: Ana chose a name, Ben turned his profile off, Cara deleted hers, Dan deleted his and made one
# anew, and the owner and Eve never had one. Ben blocked Ana, and Ana's profile is hidden by a decision.
THIRTY_SEVEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:37]
upgrade.available = lambda: earlier
""" + PRELUDE + """
owner = setup()
for name in ('ana', 'ben', 'cara', 'dan', 'eve'):
    add_member(owner, name)
from app.core.database import database
at = '2026-11-01T00:00:00+00:00'
with database(write=True) as conn:
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 38))
    # Today's profile answers ask about the Gravatar choice (v0047), which version 37 did not have: off while it is made, and gone after.
    released = conn.execute("SELECT sql FROM sqlite_master WHERE name='social_profiles'").fetchone()[0]
    conn.execute('ALTER TABLE social_profiles ADD COLUMN gravatar INTEGER NOT NULL DEFAULT 0')
    conn.execute("ALTER TABLE social_profiles ADD COLUMN avatar_style TEXT NOT NULL DEFAULT 'identicon'")   # and v0048's kind of picture
    ids = dict(conn.execute('SELECT username, id FROM users').fetchall())
    for name, public, shown, visibility, state in (('ana', 'A' * 22, 'Ana Invented', 'public', 'on'), ('ben', 'B' * 22, 'Ben', 'members', 'off'),
                                                   ('dan', 'D' * 22, 'Dan Anew', 'private', 'on')):
        conn.execute("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, version, created_at, updated_at) "
                     "VALUES (?,?,?,'Invented bio',?,?,4,?,?)", (ids[name], public, shown, visibility, state, at, at))
# Ana's picture and a post with a picture: files that the upgrade must keep.
import io
from PIL import Image
def drawn(colour, size):
    buffer = io.BytesIO()
    Image.new('RGB', size, colour).save(buffer, 'PNG')
    return buffer.getvalue()
ana = sign_in(TestClient(app), 'ana')
assert ana.post('/api/social/me/avatar', files={'file': ('a.png', drawn('olive', (40, 40)), 'image/png')}).status_code == 200
upload = ana.post('/api/social/uploads', data={'op_id': 'op-upload-v37'}, files={'file': ('p.png', drawn('navy', (900, 700)), 'image/png')}).json()
made = ana.post('/api/social/posts', json={'op_id': 'op-post-v37', 'audience': 'followers', 'body': 'Invented', 'pictures': [{'upload': upload['id']}]})
assert made.status_code == 200, made.text
with database(write=True) as conn:
    for number, (name, action, when) in enumerate((('cara', 'social_profile_saved', '2026-10-01'), ('cara', 'social_profile_deleted', '2026-10-02'),
                               ('dan', 'social_profile_deleted', '2026-10-01'), ('dan', 'social_profile_saved', '2026-10-02'),
                               ('eve', 'social_profile_on', '2026-10-03'))):
        conn.execute("INSERT INTO user_action_log (id, user_id, username, action, metadata_json, created_at) VALUES (?,?,?,?,'{}',?)",
                     (f'invented-log-{number}', ids[name], name, action, when + 'T00:00:00'))
    conn.execute('INSERT INTO blocks (blocker_id, blocked_id, handle, label, created_at) VALUES (?,?,?,?,?)', (ids['ben'], ids['ana'], 'H' * 22, 'ana', at))
    conn.execute("INSERT INTO social_holds (id, kind, subject_id, subject_user_id, created_at) VALUES (?,'profile',?,?,?)", ('S' * 22, ids['ana'], ids['ana'], at))
    conn.execute('ALTER TABLE social_profiles DROP COLUMN gravatar')
    conn.execute('ALTER TABLE social_profiles DROP COLUMN avatar_style')
    assert conn.execute("SELECT sql FROM sqlite_master WHERE name='social_profiles'").fetchone()[0] == released   # version 37's own table again
print(json.dumps(ids))
"""
# ST-172: a database of version 46 with Ana's confirmed address, before the Gravatar choice existed.
FORTY_SIX = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:46]
upgrade.available = lambda: earlier
""" + PRELUDE + """
owner = setup()
for name in ('ana', 'ben'):
    add_member(owner, name)
from app.core.database import database
with database(write=True) as conn:
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 47))
    ids = dict(conn.execute('SELECT username, id FROM users').fetchall())
    conn.execute("INSERT INTO mail_identities VALUES (?,?,?,?)", (ids['ana'], 'ana.v46@example.invalid', 'ana.v46@example.invalid', '2026-12-01T00:00:00'))
print(json.dumps(ids))
"""
# Today: a new account takes part with nothing to set up; Cara stays out until she turns hers on herself.
AFTER_THIRTY_SEVEN = """
owner = sign_in(TestClient(app))
add_member(owner, 'fay')
fay, cara, eve = (sign_in(TestClient(app), name) for name in ('fay', 'cara', 'eve'))
assert fay.get('/api/social/me').json()['profile']['state'] == 'on'
made = fay.post('/api/social/posts', json={'op_id': 'op-post-fay1', 'audience': 'followers', 'body': 'Invented first post'})
assert made.status_code == 200 and (made.json()['author']['username'], made.json()['author']['name']) == ('fay', 'fay'), made.text
refused = cara.post('/api/social/posts', json={'op_id': 'op-post-cara', 'audience': 'followers', 'body': 'x'})
assert refused.status_code == 409 and refused.json()['detail']['code'] == 'social_profile_needed', refused.text
assert cara.put('/api/social/me/state', json={'state': 'on'}).json()['profile']['visibility'] == 'private'
assert eve.post('/api/social/posts', json={'op_id': 'op-post-eve1', 'audience': 'followers', 'body': 'Invented'}).status_code == 200
"""


def every_file(case):
    """Every file in the data folder but the database itself, its recovery snapshots and the logs."""
    return {path.relative_to(case.data).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(case.data.rglob("*"))
            if path.is_file() and path.relative_to(case.data).parts[0] not in ("backups", "logs") and not path.name.startswith(case.db.name)}


def assert_profiles_upgraded(case, after, before, left=()):
    """Every profile there was is kept as it was; every other account has the default one, closed for those who left."""
    kept = {row["user_id"]: row for row in after["social_profiles"]}
    for row in before["social_profiles"]:
        now = kept.pop(row["user_id"])
        case.assertEqual({name: value for name, value in now.items() if name in row}, row)
        case.assertEqual(now.get("gravatar", 0), row.get("gravatar", 0))   # ST-172, v0047: off for everybody who had not chosen it
    case.assertEqual(sorted(kept), sorted(user["id"] for user in after["users"] if user["id"] not in {row["user_id"] for row in before["social_profiles"]}))
    for user_id, row in kept.items():
        shut = user_id in left
        case.assertEqual((row["display_name"], row["bio"], row["avatar_sha256"], row["visibility"], row["state"], row["version"], len(row["public_id"])),
                         (None, "", None, "private" if shut else "members", "off" if shut else "on", 1, 22))
    return kept


class SocialTests(StorageCase):
    def test_social_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "social_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_gravatar_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "gravatar_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_the_upgrade_gives_every_account_its_profile_and_posts_nothing(self):
        self.run_step(ELEVEN)
        before = self.dump()
        self.start()
        after = self.dump()
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][11]["report_json"]), {"profiles": 0, "posts": 0, "follows": 0, "shares_kept": 2})
        accounts = len(after["users"])
        self.assertEqual(json.loads(after["schema_migrations"][37]["report_json"]), {"accounts": accounts, "profiles": accounts, "made_open": accounts, "kept_closed": 0})
        self.assertEqual(json.loads(after["schema_migrations"][46]["report_json"]), {"profiles": accounts, "on": 0})   # ST-172: off for all
        self.assertEqual({row["gravatar"] for row in after["social_profiles"]}, {0})
        for table in ("shares", "share_names", "share_requests", "pattern_copies", "users", "recipes", "inventory_items"):
            self.assertEqual(after[table], before[table], table)
        self.assertEqual(len(assert_profiles_upgraded(self, after, {"social_profiles": []})), accounts)
        for table in ("social_posts", "social_follows", "social_likes", "social_comments", "social_media", "social_uploads"):
            self.assertEqual(after[table], [], table)

    def test_schema_38_keeps_every_choice_and_brings_nobody_back_who_left(self):
        ids = json.loads(self.run_step(THIRTY_SEVEN).strip().splitlines()[-1])
        schema, before = self.everything()
        files = every_file(self)
        self.assertGreaterEqual(sum(path.startswith("revisions/") for path in files), 2, files)   # her picture and the post's
        # v38 rebuilds social_profiles: if it fails, or the server stops in the middle, everything is as it was, every file too.
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0038_account_identity")
            self.assertEqual((self.everything(), every_file(self)), ((schema, before), files), failure)
        self.start()
        after_schema, after = self.everything()
        # Only the documented change: social_profiles again with the same columns, keys and checks, but a preferred name that may
        # be missing, and the trigger that gives each new account its profile. Every other table, row and file is as it was.
        later = {row[1] for row in set(after_schema) - set(schema)   # v0039 to v0049, each with its own tables, index or triggers
                 if row[1].removeprefix("sqlite_autoindex_").startswith(("ravelry_", "pattern_notes", "pattern_provider", "project_pattern", "users_username_key",
                                                                         "removed_mailbox_ends_gravatar", "replaced_mailbox_ends_gravatar", "share_folder_members"))}
        self.assertEqual(later, {"ravelry_settings", "ravelry_metadata_cache", "ravelry_cache_checked", "sqlite_autoindex_ravelry_metadata_cache_1",
                                 "pattern_notes", "pattern_notes_user", "sqlite_autoindex_pattern_notes_1",
                                 "project_patterns", "project_patterns_recipe", "project_patterns_revision", "project_pattern_is_ones_own",
                                 "project_pattern_is_pinned", "project_pattern_positions", "sqlite_autoindex_project_patterns_1",
                                 "sqlite_autoindex_project_patterns_2", "sqlite_autoindex_project_pattern_positions_1",
                                 "ravelry_oauth_settings", "ravelry_oauth_pending", "ravelry_connections",   # v0042, ST-152
                                 "sqlite_autoindex_ravelry_oauth_pending_1", "sqlite_autoindex_ravelry_oauth_pending_2",
                                 "sqlite_autoindex_ravelry_connections_1", "sqlite_autoindex_ravelry_connections_2",
                                 "ravelry_member_cache", "ravelry_member_waits",   # v0043, members' own answers
                                 "sqlite_autoindex_ravelry_member_cache_1", "sqlite_autoindex_ravelry_member_waits_1",
                                 "ravelry_library_imports", "ravelry_library_import_once", "ravelry_library_import_recipe",   # v0045, ST-169
                                 "sqlite_autoindex_ravelry_library_imports_1", "pattern_provider_origins",
                                 "pattern_provider_origins_are_immutable", "sqlite_autoindex_pattern_provider_origins_1",
                                 "users_username_key", "users_username_key_insert", "users_username_key_update",   # v0046, ST-170
                                 "removed_mailbox_ends_gravatar", "replaced_mailbox_ends_gravatar",   # v0047, ST-172
                                 "share_folder_members", "share_folder_members_folder", "sqlite_autoindex_share_folder_members_1"})   # v0049, ST-187
        # v0044 rebuilds user_preferences so that the start page defaults to My Library: the same columns, a wider check.
        # v0046 adds the sign-in key to users, which SQLite writes into the table's definition.
        self.assertEqual(({row[1] for row in set(schema) - set(after_schema)}, {row[1] for row in set(after_schema) - set(schema)} - later),
                         ({"social_profiles", "user_preferences", "users"}, {"social_profiles", "new_account_has_a_profile", "user_preferences", "users"}))
        taken = sorted((self.data / "backups").glob("before-v0038-*.db"))   # one for each attempt
        self.assertTrue(taken)
        for snapshot in taken:
            self.assertEqual(self.everything(snapshot), (schema, before), snapshot.name)
        with closing(sqlite3.connect(snapshot)) as old, closing(sqlite3.connect(self.db)) as new:
            shape = lambda conn, pragma: conn.execute(f"PRAGMA {pragma}(social_profiles)").fetchall()
            # v0047 (ST-172) adds the Gravatar choice at the end, off by default, and v0048 (ST-183) the kind of random picture.
            self.assertEqual([row for row in shape(new, "table_info") if row[1] not in ("display_name", "gravatar", "avatar_style")], [row for row in shape(old, "table_info") if row[1] != "display_name"])
            self.assertEqual([row[2:] for row in shape(new, "table_info") if row[1] == "gravatar"], [("INTEGER", 1, "0", 0)])
            self.assertEqual([row[2:] for row in shape(new, "table_info") if row[1] == "avatar_style"], [("TEXT", 1, "'identicon'", 0)])
            for pragma in ("index_list", "foreign_key_list"):
                self.assertEqual(shape(new, pragma), shape(old, pragma), pragma)
            self.assertEqual((new.execute("PRAGMA foreign_key_check").fetchall(), new.execute("PRAGMA integrity_check").fetchone()[0]), ([], "ok"))
        for table in set(before) - {"schema_migrations", "social_profiles"}:
            self.assertEqual(after[table], before[table], table)
        self.assertEqual(after["schema_migrations"][:37], before["schema_migrations"])
        self.assertEqual(every_file(self), files)
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][37]["report_json"]), {"accounts": 6, "profiles": 6, "made_open": 2, "kept_closed": 1})
        made = assert_profiles_upgraded(self, after, before, left={ids["cara"]})
        self.assertEqual(sorted(made), sorted((ids["owner"], ids["cara"], ids["eve"])))
        self.start(AFTER_THIRTY_SEVEN)
        self.assertEqual(len(self.dump()["social_profiles"]), 7)

    def test_v47_adds_the_gravatar_choice_off_for_everybody_or_nothing_at_all(self):
        ids = json.loads(self.run_step(FORTY_SIX).strip().splitlines()[-1])
        schema, before = self.everything()
        for failure in ("migration", "crash"):   # it fails, or the server stops in the middle: everything is as it was
            self.fail_to_start(failure, "v0047_gravatar_choice")
            self.assertEqual(self.everything(), (schema, before), failure)
        self.start()
        after_schema, after = self.everything()
        # Only the documented change: the choice added to social_profiles, and the two triggers that end it with the address.
        self.assertEqual(({row[1] for row in set(schema) - set(after_schema)}, {row[1] for row in set(after_schema) - set(schema)}),
                         ({"social_profiles"}, {"social_profiles", "removed_mailbox_ends_gravatar", "replaced_mailbox_ends_gravatar",
                                                "share_folder_members", "share_folder_members_folder", "sqlite_autoindex_share_folder_members_1"}))
        for table in set(before) - {"schema_migrations", "social_profiles"}:
            self.assertEqual(after[table], before[table], table)
        # v0048 (ST-183) comes with it: the pattern for everybody (test_v48_... below); and v0049 (ST-187), the table that
        # files a shared pattern in one's own folder, empty.
        self.assertEqual([{**row, "gravatar": 0, "avatar_style": "identicon"} for row in before["social_profiles"]], after["social_profiles"])
        self.assertEqual(after["schema_migrations"][:46], before["schema_migrations"])   # versions 1 to 46 as they were installed
        made = after["schema_migrations"][46]
        files = BACKEND / "app" / "db" / "versions" / "v0047_gravatar_choice"
        self.assertEqual((made["version"], made["name"], json.loads(made["report_json"]), made["checksum"]),
                         (47, "v0047_gravatar_choice", {"profiles": len(after["social_profiles"]), "on": 0},
                          hashlib.sha256(files.with_suffix(".sql").read_bytes() + b"\0" + files.with_suffix(".py").read_bytes()).hexdigest()))
        # The triggers on the upgraded database: an address that goes or changes ends the choice once, and only when it was on.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            ana = lambda: conn.execute("SELECT version, gravatar FROM social_profiles WHERE user_id=?", (ids["ana"],)).fetchone()
            first = ana()
            for change in ("UPDATE mail_identities SET verified_at='2026-12-02T00:00:00' WHERE user_id=?",
                           "UPDATE mail_identities SET address='b@example.invalid', address_key='b@example.invalid' WHERE user_id=?",
                           "DELETE FROM mail_identities WHERE user_id=?"):
                conn.execute(change, (ids["ana"],))
                self.assertEqual(ana(), first, change)   # off already: nothing changes, not even the version
            conn.execute("INSERT INTO mail_identities VALUES (?,?,?,?)", (ids["ana"], 'ana.v46@example.invalid', 'ana.v46@example.invalid', '2026-12-03T00:00:00'))
            for change, ends in (("UPDATE mail_identities SET verified_at='2026-12-04T00:00:00' WHERE user_id=?", False),
                                 ("UPDATE mail_identities SET address='ANA.v46@example.invalid' WHERE user_id=?", False),
                                 ("UPDATE mail_identities SET address='c@example.invalid', address_key='c@example.invalid' WHERE user_id=?", True),
                                 ("DELETE FROM mail_identities WHERE user_id=?", True)):
                conn.execute("UPDATE social_profiles SET gravatar=1 WHERE user_id=?", (ids["ana"],))
                chosen = ana()
                conn.execute(change, (ids["ana"],))
                self.assertEqual(ana(), (chosen[0] + 1, 0) if ends else chosen, change)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_v48_gives_everybody_the_pattern_and_keeps_the_letter_out_of_nothing_else(self):
        self.run_step(FORTY_SIX)
        schema, before = self.everything()
        for failure in ("migration", "crash"):   # it fails, or the server stops in the middle: everything is as it was
            self.fail_to_start(failure, "v0048_avatar_style")
            self.assertEqual(self.everything(), (schema, before), failure)
        self.start()
        after_schema, after = self.everything()
        for table in set(before) - {"schema_migrations", "social_profiles"}:
            self.assertEqual(after[table], before[table], table)
        self.assertEqual([{**row, "gravatar": 0, "avatar_style": "identicon"} for row in before["social_profiles"]], after["social_profiles"])
        made = after["schema_migrations"][47]
        files = BACKEND / "app" / "db" / "versions" / "v0048_avatar_style"
        self.assertEqual((made["version"], made["name"], json.loads(made["report_json"]), made["checksum"]),
                         (48, "v0048_avatar_style", {"profiles": len(after["social_profiles"])},
                          hashlib.sha256(files.with_suffix(".sql").read_bytes() + b"\0" + files.with_suffix(".py").read_bytes()).hexdigest()))
        with closing(sqlite3.connect(self.db)) as conn:
            for style in ("letter", "identicon", "retro", "monsterid", "robohash", "wavatar"):
                conn.execute("UPDATE social_profiles SET avatar_style=?", (style,))
            for wrong in ("mp", "", None, "Identicon"):
                with self.assertRaises(sqlite3.IntegrityError, msg=wrong):
                    conn.execute("UPDATE social_profiles SET avatar_style=?", (wrong,))
            conn.rollback()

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
        self.assertEqual(sorted(row["gravatar"] for row in after["social_profiles"]).count(1), 1)   # her Gravatar choice came back with it
        self.start(READ.replace("os.environ['IDS']", repr(ids)))


if __name__ == "__main__":
    unittest.main()
