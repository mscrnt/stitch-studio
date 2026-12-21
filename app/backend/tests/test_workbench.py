"""Working steps, bookmarks and preferences (ADR-026): the rules, and the upgrade from version 14 that keeps everything."""
import hashlib
import json
import unittest

from test_projects import BACKEND, NEWEST, PRELUDE, StorageCase
from test_publishing import RELEASED

RELEASED = {**RELEASED, "v0014_publishing": "60fb158098e0e94850dc55e7fd5ae70556be16d1a78ed15ebd2c88028048f377"}
NEW = ("project_cues", "project_bookmarks", "project_aid_ops", "user_preferences")

# A database of version 14 made by the app: a project with counts, an undo, notes, a reading place, a part and a
# stretch of work. Today's code reads the tables of version 15, so they are there while it is made, and gone after.
FOURTEEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:14]
upgrade.available = lambda: earlier
""" + PRELUDE + """
from app.core.database import database
LATER = {'project_cues': '(project_id TEXT, id TEXT, position REAL, created_at TEXT, removed_at TEXT)',
         'project_bookmarks': '(project_id TEXT, id TEXT, position REAL, created_at TEXT, removed_at TEXT)',
         'project_aid_ops': '(project_id TEXT, op_id TEXT, revision INTEGER, fingerprint TEXT, version INTEGER)'}
with database(write=True) as conn:
    for table, columns in LATER.items():
        conn.execute(f'CREATE TABLE {table} {columns}')
    conn.execute("ALTER TABLE project_positions ADD COLUMN cue TEXT NOT NULL DEFAULT ''")
from app.projects import service as projects
# Version 14 has no written places (v0019): the code of that time read the reading place without one.
projects._position = lambda conn, project_id: dict(conn.execute("SELECT source, page, page_offset, scroll_y, zoom, section, cue, revision "
                                                                "FROM project_positions WHERE project_id=?", (project_id,)).fetchone())
owner = setup()
assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
ana = sign_in(TestClient(app), 'ana')
def ok(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()
recipe = ok(ana.post('/api/recipes', data={'title': 'Ball'}, files=[('files', ('p.pdf', os.environ['PDF'].encode('latin-1'), 'application/pdf'))]))['id']
project = ok(ana.post('/api/projects', json={'recipe_id': recipe}))['id']
for number in range(3):
    ok(ana.post(f'/api/projects/{project}/counter-events', json={'event_id': f'count-{number:04d}', 'kind': 'delta', 'counter': 'row', 'delta': 1}))
ok(ana.post(f'/api/projects/{project}/counter-events', json={'event_id': 'undo-00001', 'kind': 'undo', 'target_event_id': 'count-0002'}))
ok(ana.put(f'/api/projects/{project}/notes', json={'base_revision': 0, 'body': 'Hook 4 mm'}))
ok(ana.put(f'/api/projects/{project}/position', json={'base_revision': 0, 'source': 'pdf', 'page': 0, 'page_offset': 0.5, 'zoom': 1.5}))
ok(ana.post(f'/api/projects/{project}/records', json={'op_id': 'part-op-0001', 'kind': 'part', 'id': 'part-00001', 'base_version': 0, 'set': {'name': 'Body', 'position': 1}}))
ok(ana.post(f'/api/projects/{project}/records', json={'op_id': 'work-op-0001', 'kind': 'work', 'id': 'work-00001', 'base_version': 0,
                                                     'set': {'started_at': '2026-12-01T10:00:00.000Z', 'ended_at': '2026-12-01T11:00:00.000Z', 'source': 'timer'}}))
with database(write=True) as conn:
    for table in LATER:
        conn.execute(f'DROP TABLE {table}')
    conn.execute('ALTER TABLE project_positions DROP COLUMN cue')
    conn.execute('DELETE FROM sessions')
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 15))
print(json.dumps({'project': project}))
"""
# After the upgrade: Ana goes on where she was, and her first step follows the changes that were there before.
AFTER = """
ana = sign_in(TestClient(app), 'ana')
project = PROJECT
detail = ana.get(f'/api/projects/{project}').json()
assert {item['key']: item['value'] for item in detail['counters']['items']}['row'] == 2, detail['counters']
assert (detail['notes']['body'], detail['position']['page_offset'], detail['position']['zoom'], detail['position']['cue']) == ('Hook 4 mm', 0.5, 1.5, '')
assert detail['records']['cues'] == [] and detail['records']['bookmarks'] == [] and [item['name'] for item in detail['records']['parts']] == ['Body']
before = detail['records']['revision']
made = ana.post(f'/api/projects/{project}/records', json={'op_id': 'cue-op-00001', 'kind': 'cue', 'id': 'cue-0000001', 'base_version': 0, 'set': {'body': 'Row 3', 'position': 1}})
assert made.status_code == 200 and made.json()['records']['revision'] == before + 1, made.text
again = ana.post(f'/api/projects/{project}/records', json={'op_id': 'part-op-0001', 'kind': 'part', 'id': 'part-00001', 'base_version': 0, 'set': {'name': 'Body', 'position': 1}})
assert again.json()['replayed'] is True, again.text
assert ana.get('/api/me/preferences').json()['version'] == 0
print('after-ok')
"""


class WorkbenchTests(StorageCase):
    def test_workbench_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "workbench_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_row_and_adds_only_empty_tables(self):
        project = json.loads(self.run_step(FOURTEEN).strip().splitlines()[-1])["project"]
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0015_workbench")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions"}:
            self.assert_kept(after, before[1], table)
        self.assertEqual(after["sqlite_sequence"][:len(before[1]["sqlite_sequence"])], before[1]["sqlite_sequence"])
        self.assertEqual(after["schema_migrations"][:14], before[1]["schema_migrations"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][14]["report_json"]),
                         {"projects_kept": 1, "places_kept": 1, "record_ops_kept": 2, "counter_events_kept": 4})
        self.assertEqual({table: after[table] for table in NEW}, {table: [] for table in NEW})
        triggers = {row[1] for row in before[0] if row[0] == "trigger"}
        self.assertLessEqual(triggers, {row[1] for row in self.everything()[0] if row[0] == "trigger"})
        [snapshot] = (self.data / "backups").glob("before-v0015-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER.replace("PROJECT", repr(project))))


if __name__ == "__main__":
    unittest.main()
