"""The shared barcode catalog (ADR-016, ADR-027): the rules, and the upgrade from version 15 that keeps everything and
makes no entry from what is there."""
import hashlib
import json
import unittest

from test_projects import BACKEND, NEWEST, PRELUDE, StorageCase
from test_workbench import RELEASED

RELEASED = {**RELEASED, "v0015_workbench": "eb8878ab5c863c9a90e02db4026e62f92a6934121a13e241acbf1e6eb5fc9939"}
NEW = ("catalog_entries", "catalog_revisions", "catalog_submissions", "catalog_rounds", "catalog_requests", "catalog_imports", "catalog_import_rows")
BARCODE = "2000000000015"   # invented: a number a shop makes for itself

# A database of version 15 made by the app: two members, a lot with a barcode and its history. Nothing of the catalog is
# read while it is made: every part of today's code that would asks whether the tables are there.
FIFTEEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:15]
upgrade.available = lambda: earlier
""" + PRELUDE + """
from app.core.database import database
owner = setup()
for name in ('ana', 'ben'):
    assert owner.post('/api/admin/users', json={'username': name, 'password': PASSWORD}).status_code == 200
ana = sign_in(TestClient(app), 'ana')
def ok(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()
lot = ok(ana.post('/api/inventory', json={'type': 'yarn', 'unit': 'g', 'name': 'Sea Wool', 'brand': 'Invented Mill', 'quantity': '50',
                                          'barcode': 'BARCODE', 'operation_id': 'lot-op-000001'}))
found = ok(ana.get('/api/inventory/barcode', params={'barcode': 'BARCODE'}))
assert [item['id'] for item in found['matches']] == [lot['id']] and found['references'] == [] and found['mine'] == [], found
with database(write=True) as conn:
    conn.execute('DELETE FROM sessions')
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 16))
print(json.dumps({'lot': lot['id']}))
""".replace("BARCODE", BARCODE)
# After the upgrade: the catalog is empty, Ana's lot is hers as before, and Ben finds nothing of it.
AFTER = """
ana, ben = sign_in(TestClient(app), 'ana'), sign_in(TestClient(app), 'ben')
found = ana.get('/api/inventory/barcode', params={'barcode': 'BARCODE'}).json()
assert [item['id'] for item in found['matches']] == [LOT] and found['references'] == [] and found['mine'] == [], found
assert ben.get('/api/inventory/barcode', params={'barcode': 'BARCODE'}).json() == {**found, 'matches': []}
made = ana.post('/api/catalog/submissions', json={'op_id': 'suggest-op-01', 'kind': 'new', 'barcode': 'BARCODE', 'barcode_type': '',
                                                  'fields': {'kind': 'yarn', 'name': 'Sea Wool'}, 'confirm': True})
assert made.status_code == 200 and made.json()['submission']['state'] == 'pending', made.text
print('after-ok')
""".replace("BARCODE", BARCODE)


class CatalogTests(StorageCase):
    def test_catalog_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "catalog_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_row_and_adds_only_empty_tables(self):
        lot = json.loads(self.run_step(FIFTEEN).strip().splitlines()[-1])["lot"]
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0016_catalog")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions"}:
            self.assertEqual(after[table], before[1][table], table)
        self.assertEqual(after["schema_migrations"][:15], before[1]["schema_migrations"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][15]["report_json"]), {"stock_items_kept": 1, "catalog_entries": 0})
        self.assertEqual({table: after[table] for table in NEW}, {table: [] for table in NEW})
        triggers = {row[1] for row in before[0] if row[0] == "trigger"}
        self.assertLessEqual(triggers, {row[1] for row in self.everything()[0] if row[0] == "trigger"})
        [snapshot] = (self.data / "backups").glob("before-v0016-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER.replace("LOT", repr(lot))))


if __name__ == "__main__":
    unittest.main()
