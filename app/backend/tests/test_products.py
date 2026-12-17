"""Barcodes, shop pages and pictures of lots, and the upgrade that makes room for them."""
import unittest

from test_projects import BACKEND, NEWEST, StorageCase
from test_stock import BEFORE

# A real database of the version before this one, with stock in it.
PREVIOUS = BEFORE.replace("upgrade.available()[:1]", "upgrade.available()[:2]").replace(
    "schema_migrations')] == [1]", "schema_migrations')] == [1, 2]").split("def item(")[0] + """
for number, (kind, code) in enumerate([('yarn', '036000291452'), ('yarn', 'shelf 3'), ('tool', '')]):
    conn.execute("INSERT INTO inventory_items (id, type, name, unit, barcode, created_date) VALUES (?,?,?,?,?,'2026-01-02')",
                 (f'lot-{number}', kind, f'Lot {number}', 'skein' if kind == 'yarn' else 'each', code))
conn.execute("INSERT INTO stock_movements (id, item_id, kind, delta, unit, on_hand_after, created_at) VALUES ('m', 'lot-0', 'opening', 2500, 'skein', 2500, '2026-01-03')")
conn.commit()
conn.close()
"""


class ProductTests(StorageCase):
    def test_product_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "product_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_the_upgrade_adds_room_and_changes_no_record(self):
        self.run_step(PREVIOUS)
        before, files = self.everything(), self.library_files()
        self.fail_to_start("migration", "v0003_products")
        self.assertEqual(self.everything(), before)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"inventory_items", "schema_migrations", "sqlite_sequence"}:
            self.assert_kept(after, before[1], table)
        for old, new in zip(before[1]["inventory_items"], after["inventory_items"], strict=True):
            self.assertEqual(new, {**old, "barcode_type": "", "picture": "", "owner_id": None})
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(after["schema_migrations"][:2], before[1]["schema_migrations"])
        [snapshot] = (self.data / "backups").glob("before-v0003-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.start()
        self.assertEqual(self.dump(), after)
        self.assertEqual(self.library_files(), files)
        self.hand_over()
        self.start("""
            owner = sign_in(TestClient(app))
            [found] = owner.get('/api/inventory/barcode', params={'barcode': '0036000291452'}).json()['matches']
            assert (found['id'], found['on_hand'], found['barcode'], found['barcode_type'], found['product']) == ('lot-0', '2.5', '036000291452', '', None), found
        """)


if __name__ == "__main__":
    unittest.main()
