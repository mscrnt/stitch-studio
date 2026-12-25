"""Project workbench: rules, upgrade of existing databases, and recovery.

Every step runs in a fresh process against disposable storage, so a second step
on the same directory is a real restart.
"""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import closing
from pathlib import Path

from test_stitch_foundation import PRELUDE, tiny_pdf

BACKEND = Path(__file__).resolve().parents[1]

# The inherited startup code alone creates exactly the schema that existed before projects.
LEGACY = """
import json, os, sqlite3
from app.auth import passwords
from app.core import foundation
from app.core.paths import DATA_DIR
foundation.init_db()
conn = foundation.get_db()
assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name IN ('pattern_revisions', 'schema_migrations')").fetchone()
password = passwords.make_hash('a-disposable-password')
for number, name in enumerate(('owner', 'guest')):
    conn.execute("INSERT INTO users (id, username, password_hash, is_admin, created_date) VALUES (?,?,?,?,?)",
                 (name, name, password, number == 0, f'2026-01-0{number + 1}'))
def pattern(name):
    (DATA_DIR / name).mkdir(parents=True)
    (DATA_DIR / name / 'recipe.pdf').write_bytes(os.environ['PDF'].encode('latin-1'))
    conn.execute("INSERT INTO recipes (id, title, file_type, created_date) VALUES (?,?,'pdf','2026-01-01')", (name, name.title()))
def session(name, recipe, user, finished=None, started='2026-02-01T10:00:00'):
    conn.execute("INSERT INTO project_sessions (id, recipe_id, user_id, username, started_at, finished_at) VALUES (?,?,?,?,?,?)",
                 (name, recipe, user, user or '', started, finished))
def tools(recipe, user, **data):
    conn.execute("INSERT INTO recipe_knitting_tools VALUES (?,?,?,'2026-02-02')", (recipe, user, json.dumps(data)))
def view(recipe, user, **data):
    data = {'recipe_id': recipe, 'user_id': user, 'updated_at': '2026-02-02', **data}
    conn.execute(f"INSERT INTO recipe_viewer_progress ({','.join(data)}) VALUES ({','.join('?' * len(data))})", tuple(data.values()))
"""

FIXTURE = LEGACY + """
pattern('bear')      # one finished and one open project: the open one owns the shared record
session('bear-done', 'bear', 'owner', finished='2026-02-03T10:00:00', started='2026-01-10T10:00:00')
session('bear-open', 'bear', 'owner')
tools('bear', 'owner', currentRow='12', completedRounds=4, counters=[{'id': 1, 'label': 'Sleeve', 'value': 3}],
      noteSheet='use 3mm hook', saves=[{'name': 'Arm', 'count': 2, 'row': 5}])
view('bear', 'owner', source_mode='pdf', pdf_scroll_y=640, zoom=1.5)
session('bear-guest', 'bear', 'guest')   # another person's record of the same pattern stays theirs
tools('bear', 'guest', currentRow=99)
pattern('scarf')     # two open projects: nobody can say whose count this is
session('scarf-1', 'scarf', 'owner', started='2026-01-01T10:00:00')
session('scarf-2', 'scarf', 'owner')
tools('scarf', 'owner', currentRow=30, noteSheet='blue or green?')
pattern('hat')       # counted without any project
tools('hat', 'owner', currentRow=7)
pattern('lost')      # its file is gone
session('lost-1', 'lost', 'owner', finished='2026-02-03T10:00:00')
(DATA_DIR / 'lost' / 'recipe.pdf').unlink()
pattern('plain')     # opened once, never started
view('plain', 'owner', zoom=2)
conn.commit()
conn.close()
"""


# Before projects and drawings had owners: the inherited startup code rewrites all of this.
OWNERLESS = LEGACY + """
pattern('bear')
session('old', 'bear', None)
tools('bear', 'owner', currentRow=5)
conn.execute("INSERT INTO annotations (recipe_id, page_key, user_id, data, updated) VALUES ('bear','p1','','[1]','2026-01-05')")
conn.commit()
conn.executescript('''
    DROP INDEX idx_project_sessions_user;
    ALTER TABLE project_sessions DROP COLUMN user_id;
    ALTER TABLE users DROP COLUMN email;
    CREATE TABLE old_annotations (recipe_id TEXT NOT NULL, page_key TEXT NOT NULL, data TEXT NOT NULL DEFAULT '[]',
                                  updated TEXT NOT NULL, PRIMARY KEY (recipe_id, page_key));
    INSERT INTO old_annotations SELECT recipe_id, page_key, data, updated FROM annotations;
    DROP TABLE annotations;
    ALTER TABLE old_annotations RENAME TO annotations;
    DROP TABLE recipe_viewer_progress;
''')
conn.close()
"""

# Each one breaks a start after it has already changed a great deal.
FAILURES = {
    "initialization": """
        def fail(conn):
            assert foundation.get_db().execute("SELECT COUNT(*) FROM project_sessions WHERE user_id IS NULL").fetchone()[0] == 0
            raise OSError('disk full')
        foundation._cleanup_stale_import_queue = fail
    """,
    "migration": """
        def fail(conn, snapshots):
            real(conn, snapshots)
            raise OSError('disk full')
        version.apply = fail
    """,
    "crash": """
        def fail(conn, snapshots):
            real(conn, snapshots)
            os._exit(9)
        version.apply = fail
    """,
    "undo": """
        def fail(conn, snapshots):
            real(conn, snapshots)
            raise OSError('disk full')
        def refuse(conn):
            raise sqlite3.OperationalError('disk I/O error')
        version.apply = fail
        upgrade._OneTransaction.rollback = refuse
    """,
}


# Tables that a later upgrade rebuilds on purpose, so that their definition is no longer the one an older test saw. Their
# rows are still compared. v0038: a preferred name may be empty, since the account's username is the public name.
REBUILT = {"social_profiles", "user_preferences"}   # v0044: the start page defaults to My Library
START_PAGE = ", start_page TEXT NOT NULL DEFAULT 'resume'\nCHECK (start_page IN ('resume','home','projects','recipes','community','inventory','shared','timeline','stats','help')))"


def as_upgraded(name, sql):
    """An older schema object's definition once later upgrades ran: v0032 adds the start-page choice, and v0046 the key
    that an account signs in with in any case (SQLite writes an added column into the table's definition)."""
    if name == "user_preferences" and "start_page" not in sql:
        return sql[:-1] + START_PAGE
    if name == "users" and "username_key" not in sql:
        return sql[:-1] + ", username_key TEXT)"
    return sql
NEWEST = len(list((BACKEND / "app" / "db" / "versions").glob("v*.py")))


class StorageCase(unittest.TestCase):
    """Starts the real app against disposable storage and looks at what it left behind."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.data = self.root / "data"
        self.db = self.data / "recipes.db"

    def python(self, *arguments, **extra):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("KNITTING_", "STITCH_", "ALLOWED_", "TRUSTED_"))}
        env.update(KNITTING_DATA_DIR=str(self.data), KNITTING_LOG_DIR=str(self.data / "logs"),
                   KNITTING_STATIC_DIR=str(self.root / "static"), PYTHONPATH=os.pathsep.join((str(BACKEND), str(BACKEND / "tests"))), PDF=tiny_pdf().decode("latin-1"), **extra)
        return subprocess.run([sys.executable, *arguments], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=300)

    def run_step(self, script):
        result = self.python("-c", textwrap.dedent(script))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def start(self, script=""):
        return self.run_step(PRELUDE + textwrap.dedent(script))

    def dump(self, path=None, tables=None):
        with closing(sqlite3.connect(path or self.db)) as conn:
            conn.row_factory = sqlite3.Row
            names = tables or [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            # ai/cleanup bookkeeping aside, startup must not touch anything
            return self.keys_checked({name: [dict(row) for row in conn.execute(f'SELECT * FROM "{name}"')] for name in names})

    def keys_checked(self, content):
        """Schema 46 gives every account the key it signs in with, in any case. Every dump checks each key against the
        app's own fold and then leaves it out, so that a test of an earlier upgrade still compares everything it had."""
        if any("username_key" in row for row in content.get("users", [])):
            from app.auth.identity import username_key
            for row in content["users"]:
                self.assertEqual(row["username_key"], username_key(row["username"]), "the sign-in key of an account")
            content["users"] = [{key: value for key, value in row.items() if key != "username_key"} for row in content["users"]]
        return content

    # What later upgrades add to every row of an older table.
    ADDED = {"users": {"disabled_at": None, "temporary_until": None, "totp_pending": None, "admission": "active"}, "sessions": {"failures": 0}, "recipes": {"deleted_at": None},
             "yarns": {"owner_id": None}, "inventory_items": {"owner_id": None}, "shopping_items": {"owner_id": None}, "recipe_pdf_migration_jobs": {"user_id": ""},
             "project_positions": {"cue": "", "native": "", "chart": ""}, "social_profiles": {"gravatar": 0, "avatar_style": "identicon"}}   # v0047, ST-172: the Gravatar choice, off; v0048, ST-183: the random picture's kind

    def new_profiles(self, after, before):
        """Schema 38 gives every account that had no profile its default one. Checked here; returned without those rows, so
        that an older upgrade's test still compares everything it had, row by row."""
        if "social_profiles" not in after:
            return after
        old = {row["user_id"] for row in before.get("social_profiles", [])}
        made = [row for row in after["social_profiles"] if row["user_id"] not in old]
        self.assertEqual(sorted(row["user_id"] for row in made), sorted(user["id"] for user in after["users"] if user["id"] not in old))
        for row in made:
            self.assertEqual((row["display_name"], row["bio"], row["avatar_sha256"], row["visibility"], row["state"], row["version"]),
                             (None, "", None, "members", "on", 1), "a new default profile")
        return {**after, "social_profiles": [row for row in after["social_profiles"] if row["user_id"] in old]}

    def upgraded(self, before):
        """The database after starting today's app, with schema 38's new default profiles checked and set aside."""
        return self.new_profiles(self.dump(), before)

    def assert_kept(self, after, before, table):
        rows, old = ([row for row in content[table] if row.get("key") != "library_id"] for content in (after, before))   # every library gets a name
        self.assertEqual(rows, [{**row, **self.ADDED.get(table, {})} for row in old], table)

    def everything(self, path=None):
        """The whole schema and every row, independent of how SQLite lays out its pages."""
        with closing(sqlite3.connect(path or self.db)) as conn:
            schema = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        return schema, self.dump(path)

    def library_files(self):
        return {path.relative_to(self.data): hashlib.sha256(path.read_bytes()).hexdigest()
                for folder in ("recipes", "yarns") for path in sorted((self.data / folder).rglob("*")) if path.is_file()}

    def hand_over(self, to="owner", **more):
        """Records from before have no owner, and no account sees them. The person with the server says whose they are."""
        result = self.python("-c", f"""
import io, json, sys
from app import cli
sys.stdin = io.StringIO(json.dumps({({"assign": {to: "rest"}, **more})!r}))
sys.exit(cli.main(['assign-ownership', '-', '--apply']))""")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def fail_to_start(self, failure, version="v0001_projects"):
        result = self.python("-c", textwrap.dedent(f"""
            import os, sqlite3
            from app.core import foundation
            from app.db import upgrade
            from app.db.versions import {version} as version
            real = version.apply
        """) + textwrap.dedent(FAILURES[failure]) + "import app.main")
        self.assertNotEqual(result.returncode, 0)
        return result


class ProjectTests(StorageCase):
    def test_project_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "project_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_two_projects_survive_a_restart(self):
        saved = json.loads(self.start("""
            owner = setup()
            files = [('files', ('p.pdf', os.environ['PDF'].encode('latin-1'), 'application/pdf'))]
            recipe = owner.post('/api/recipes', data={'title': 'Ball'}, files=files).json()['id']
            ids = [owner.post('/api/projects', json={'recipe_id': recipe}).json()['id'] for _ in range(2)]
            for number, project in enumerate(ids, 1):
                for _ in range(number):
                    owner.post(f'/api/projects/{project}/counter-events', json={
                        'event_id': os.urandom(8).hex(), 'kind': 'delta', 'counter': 'round', 'delta': 10})
                owner.put(f'/api/projects/{project}/notes', json={'base_revision': 0, 'body': f'note {number}'})
                owner.put(f'/api/projects/{project}/position', json={'base_revision': 0, 'source': 'pdf', 'page_offset': number / 10})
            print(json.dumps([owner.get(f'/api/projects/{project}').json() for project in ids]))
        """).splitlines()[-1])
        after = json.loads(self.start(f"""
            owner = sign_in(TestClient(app))
            print(json.dumps([owner.get(f'/api/projects/{{project}}').json() for project in {[item['id'] for item in saved]!r}]))
        """).splitlines()[-1])
        self.assertEqual(after, saved)
        self.assertEqual([item["counters"]["items"][1]["value"] for item in after], [10, 20])
        self.assertEqual([item["notes"]["body"] for item in after], ["note 1", "note 2"])

    def test_existing_records_move_to_the_right_project_once(self):
        self.run_step(FIXTURE)
        before = self.dump()
        shas = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (self.data / "recipes").rglob("*.pdf")}
        self.start()
        after = self.dump()

        projects = {row["id"]: row for row in after["project_sessions"]}
        self.assertEqual({key: projects[key]["status"] for key in projects}, {
            "bear-done": "completed", "bear-open": "active", "bear-guest": "active", "scarf-1": "active",
            "scarf-2": "active", "lost-1": "completed"})
        for old in before["project_sessions"]:
            self.assertEqual({key: projects[old["id"]][key] for key in old}, old)
        self.assertEqual((projects["scarf-1"]["name"], projects["scarf-2"]["name"]), ("Scarf", "Scarf (2)"))
        values = {(row["project_id"], row["label"] or row["key"]): row["value"] for row in after["project_counters"] if row["value"]}
        self.assertEqual(values, {("bear-open", "row"): 12, ("bear-open", "round"): 4, ("bear-open", "Sleeve"): 3,
                                  ("bear-guest", "row"): 99})
        notes = {row["project_id"]: row["body"] for row in after["project_notes"] if row["body"]}
        self.assertEqual(list(notes), ["bear-open"])
        self.assertIn("use 3mm hook", notes["bear-open"])
        self.assertIn("Arm: 2, 5", notes["bear-open"])
        place = next(row for row in after["project_positions"] if row["project_id"] == "bear-open")
        self.assertEqual((place["source"], place["scroll_y"], place["zoom"]), ("pdf", 640, 1.5))

        report = json.loads(after["schema_migrations"][0]["report_json"])
        self.assertEqual({(row["recipe_id"], row["reason"]) for row in report["progress_unassigned"]},
                         {("scarf", "several_open_projects"), ("hat", "no_open_project")})
        self.assertEqual(report["patterns_without_files"], ["lost"])
        self.assertEqual({row["origin"] for row in after["pattern_revisions"]}, {"migration"})
        # Originals and every inherited table are untouched.
        self.assertEqual(shas, {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in shas})
        for table in set(before) - {"project_sessions", "sqlite_sequence"}:
            self.assert_kept(after, before, table)

        [snapshot] = (self.data / "backups").glob("*.db")
        self.assertEqual(self.dump(snapshot), before)
        self.start()   # a second start changes nothing
        self.assertEqual(self.dump(), after)
        self.assertEqual([snapshot], list((self.data / "backups").iterdir()))

        # An unassigned record is offered to a new project, and can be taken once.
        self.start("""
            owner = sign_in(TestClient(app))
            assert owner.get('/api/projects/scarf-1').json()['earlier_progress'] is True
            taken = owner.post('/api/projects/scarf-2/earlier-progress')
            assert taken.status_code == 200, taken.text
            state = taken.json()
            assert state['counters']['items'][0]['value'] == 30 and state['notes']['body'] == 'blue or green?', state
            assert owner.get('/api/projects/scarf-1').json()['earlier_progress'] is False
            assert owner.post('/api/projects/scarf-1/earlier-progress').json()['detail']['code'] == 'nothing_to_adopt'
            lost = owner.get('/api/projects/lost-1').json()
            assert lost['revision']['sources'] == [], lost
        """)

    def test_a_failed_start_leaves_the_database_as_it_was(self):
        for fixture in (OWNERLESS, FIXTURE):
            for failure in FAILURES:
                with self.subTest(failure=failure, ownerless=fixture is OWNERLESS):
                    self.setUp()
                    self.run_step(fixture)
                    before, files = self.everything(), self.library_files()
                    self.assertTrue(files)
                    for _ in range(2):   # a restart loop changes nothing and does not pile up copies
                        result = self.fail_to_start(failure)
                        self.assertEqual(self.everything(), before)
                        self.assertEqual(self.library_files(), files)
                        [snapshot] = (self.data / "backups").iterdir()
                        self.assertEqual(self.everything(snapshot), before)
                    if failure == "undo":
                        self.assertIn("Undoing the changes also failed: disk I/O error. Do not delete", result.stderr)
                    elif failure != "crash":
                        self.assertIn("disk full. All database changes of this start were undone", result.stderr)

                    self.start()   # succeeds without help, from the same snapshot
                    after = self.everything()
                    self.assertEqual({row["snapshot"] for row in after[1]["schema_migrations"]}, {snapshot.name})
                    self.assertEqual(self.everything(snapshot), before)
                    self.start()
                    self.assertEqual(self.everything(), after)
                    self.assertEqual(self.library_files(), files)
                    self.assertEqual([snapshot], list((self.data / "backups").iterdir()))

    def test_records_without_an_owner_are_reported(self):
        self.run_step(OWNERLESS)
        self.start()
        state = self.dump()
        report = json.loads(state["schema_migrations"][0]["report_json"])
        self.assertEqual(report["owner_assumed_by_inherited_rule"], ["old"])
        self.assertEqual([row["reason"] for row in report["progress_unassigned"]], ["owner_unknown"])
        self.assertEqual({row["value"] for row in state["project_counters"]}, {0})
        # The first version that knew owners gave all of this to the first administrator. That was never known, so it is taken back.
        self.assertIsNone(state["project_sessions"][0]["user_id"])
        self.assertEqual([(row["user_id"], row["data"]) for row in state["annotations"]], [("", "[1]")])
        self.assertEqual(json.loads(state["schema_migrations"][7]["report_json"])["waiting_for_an_owner"],
                         {"patterns": 1, "projects": 1, "drawings": 1, "yarns": 0, "lots": 0, "shopping": 0})
        self.start("""
            owner = sign_in(TestClient(app))
            for path in ('/api/projects', '/api/recipes', '/api/projects/old', '/api/recipes/bear'):
                assert '"old"' not in owner.get(path).text and 'Bear' not in owner.get(path).text, path
            assert owner.get('/api/projects/old').status_code == owner.get('/api/recipes/bear').status_code == 404
        """)

    def test_an_upgrade_waits_for_nobody_and_overwrites_nobody(self):
        self.run_step(OWNERLESS)
        before = self.everything()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            result = self.python("-c", "from app.db import upgrade\nupgrade.LOCK_SECONDS = 0.2\nimport app.main")
            other.execute("ROLLBACK")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("in use by another program", result.stderr)
        self.assertEqual(self.everything(), before)
        self.assertFalse((self.data / "backups").exists())

    def test_the_snapshot_can_be_put_back(self):
        self.run_step(FIXTURE)
        before = self.everything()
        self.start()
        [snapshot] = (self.data / "backups").iterdir()
        for leftover in self.data.glob("recipes.db*"):
            leftover.unlink()
        self.db.write_bytes(snapshot.read_bytes())
        self.assertEqual(self.everything(), before)
        self.start("assert sign_in(TestClient(app)).get('/api/projects/bear-open').status_code == 200")

    def test_fresh_and_unknown_databases(self):
        self.start()
        self.assertEqual([row["version"] for row in self.dump()["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertFalse((self.data / "backups").exists())
        for sql, message in (
            ("UPDATE schema_migrations SET checksum='edited'", "differs from the one already applied"),
            (f"INSERT INTO schema_migrations VALUES ({NEWEST + 1},'v9999_future','x','2027-01-01','','{{}}')", "newer Stitch Studio"),
        ):
            with closing(sqlite3.connect(self.db)) as conn, conn:
                conn.execute(sql)
            before = self.db.read_bytes()
            result = self.python("-c", "import app.main")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
            self.assertEqual(self.db.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
