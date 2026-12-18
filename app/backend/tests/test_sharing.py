"""Sharing chosen things with chosen people: the rules, the upgrade, a restart and a backup."""
import json
import unittest

from test_mail import BEFORE as TEN_BEFORE
from test_projects import BACKEND, NEWEST, StorageCase
from test_admission import BACK_UP

# A real database of the version before this one, with a pattern and its originals.
BEFORE = TEN_BEFORE.replace("[:9]", "[:10]").replace("7, 8, 9]", "7, 8, 9, 10]")
# Ana shares a lot and a pattern with Ben; Ben has a copy. Prints the ids.
SHARED = """
owner = setup()
for name in ('ana', 'ben'):
    assert owner.post('/api/admin/users', json={'username': name, 'password': PASSWORD}).status_code == 200
ana, ben = (sign_in(TestClient(app), name) for name in ('ana', 'ben'))
for client, name in ((ana, 'ana'), (ben, 'ben')):
    assert client.put('/api/sharing/name', json={'name': name}).status_code == 200
lot = ana.post('/api/inventory', json={'type': 'yarn', 'unit': 'g', 'name': 'Lot', 'quantity': '5', 'operation_id': 'op-lot-0001', 'brand': 'Fjord'}).json()
pdf = os.environ['PDF'].encode('latin-1')
recipe = ana.post('/api/recipes', data={'title': 'Kept'}, files=[('files', ('kept.pdf', pdf, 'application/pdf'))]).json()['id']
ids = {}
for kind, thing, more in (('item', lot['id'], {'fields': ['brand']}), ('pattern', recipe, {'basis': 'own_work', 'rights': {'copy': True}})):
    body = {'kind': kind, 'id': thing, 'recipient': 'ben', **more}
    seen = ana.post('/api/sharing/preview', json=body).json()
    made = ana.post('/api/shares', json={**body, 'operation_id': f'op-{kind}-0001', 'expect': seen['expect']})
    assert made.status_code == 200, made.text
    ids[kind] = made.json()['share']['id']
copy = ben.post(f"/api/shared/{ids['pattern']}/copy", json={'operation_id': 'op-copy-0001'})
assert copy.status_code == 200, copy.text
ids['copy'] = copy.json()['recipe_id']
print(json.dumps(ids))
"""
# What Ben finds, signed in anew.
READ = """
ids = json.loads(os.environ['IDS'])
ben = sign_in(TestClient(app), 'ben')
assert sorted(row['id'] for row in ben.get('/api/shared').json()['shared']) == sorted([ids['item'], ids['pattern']])
assert ben.get(f"/api/shared/{ids['item']}").json()['item'] == {'type': 'yarn', 'name': 'Lot', 'brand': 'Fjord'}
assert ben.get(f"/api/recipes/{ids['copy']}").json()['shared_copy']['credit']['shared_by'] == 'ana'
again = ben.post(f"/api/shared/{ids['pattern']}/copy", json={'operation_id': 'op-copy-0001'}).json()
assert (again['recipe_id'], again['created']) == (ids['copy'], False), again
"""


class SharingTests(StorageCase):
    def test_sharing_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "sharing_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_the_upgrade_shares_nothing(self):
        self.run_step(BEFORE)
        before = self.dump()
        self.start()
        after = self.dump()
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][10]["report_json"]), {"originals_kept": len(before["pattern_originals"]), "shares": 0, "share_names": 0})
        self.assertEqual(after["pattern_originals"], before["pattern_originals"])
        for table in ("recipes", "pattern_revisions", "pattern_revision_assets", "pattern_owners", "inventory_items", "users"):
            self.assertEqual(after[table], before[table], table)
        self.assertEqual((after["shares"], after["share_names"], after["share_requests"], after["pattern_copies"]), ([], [], [], []))

    def test_shares_and_copies_outlast_a_restart_and_a_restore(self):
        ids = self.start(SHARED).strip().splitlines()[-1]
        self.start(READ.replace("os.environ['IDS']", repr(ids)))
        before = self.dump()
        self.run_step(BACK_UP)
        target = self.root / "restored"
        result = self.python("-m", "app.cli", "restore-backup", str(self.root / "one.zip"), "--into", str(target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data.rename(self.root / "old")
        target.rename(self.data)
        after = self.dump()
        for table in ("shares", "share_names", "share_requests", "pattern_copies"):
            self.assertEqual(after[table], before[table], table)
        self.assertEqual(after["sessions"], [])
        self.start(READ.replace("os.environ['IDS']", repr(ids)))


if __name__ == "__main__":
    unittest.main()
