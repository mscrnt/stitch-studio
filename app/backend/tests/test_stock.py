"""Household stock: rules, and the upgrade of a database that counted in whole numbers."""
import json
import unittest

from test_projects import BACKEND, LEGACY, NEWEST, StorageCase

# A real database of the version before this one: its own startup with the one upgrade it knew, then real rows.
BEFORE = LEGACY.replace("foundation.init_db()", """
from app.db import upgrade
known = upgrade.available()[:1]
upgrade.available = lambda: known
upgrade.start(foundation.init_db)
""").replace("assert not conn.execute(\"SELECT 1 FROM sqlite_master WHERE name IN ('pattern_revisions', 'schema_migrations')\").fetchone()", """
assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == [1]
""") + """
from app.core.paths import YARN_DIR
pattern('bear')
(YARN_DIR / 'y1' / 'colours' / 'c1').mkdir(parents=True)
(YARN_DIR / 'y1' / 'yarn.png').write_bytes(b'the original photo')
(YARN_DIR / 'y1' / 'colours' / 'c1' / 'colour.png').write_bytes(b'the original colour')
conn.execute("INSERT INTO yarns (id, name, image_path, created_date) VALUES ('y1', 'Merino', 'y1/yarn.png', '2026-01-01')")
conn.execute("INSERT INTO yarn_colours (id, yarn_id, name, image_path, created_date) VALUES ('c1', 'y1', 'Red', 'y1/colours/c1/colour.png', '2026-01-01')")
def item(name, type, quantity, *log, price='', **more):
    values = {'id': name, 'type': type, 'name': name, 'quantity': quantity, 'purchase_price': price, 'created_date': '2026-01-02', **more}
    conn.execute(f"INSERT INTO inventory_items ({','.join(values)}) VALUES ({','.join('?' * len(values))})", tuple(values.values()))
    for number, change in enumerate(log):
        conn.execute("INSERT INTO inventory_log (id, item_id, change, created_at) VALUES (?,?,?,'2026-01-03')", (f'{name}-{number}', name, change))
item('wool', 'yarn', 7, 10, -3, yarn_id='y1', yarn_colour_id='c1', price='49,90 kr', notes='from the fair')
item('hook', 'tool', 2, 2, category='needle')
item('empty', 'yarn', 0, 4, -4)
item('clamped', 'yarn', 0, 2, -5)       # the old app stopped at zero and logged the request
item('negative', 'yarn', -3, -3)
item('broken', 'tool', 'many')
item('huge', 'yarn', 10**12, 10**12)
conn.commit()
conn.close()
"""


class StockTests(StorageCase):
    def test_stock_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "stock_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_whole_number_stock_becomes_opening_balances_once(self):
        self.run_step(BEFORE)
        before, files = self.everything(), self.library_files()
        self.assertEqual(len(files), 3)
        self.start()
        after = self.dump()

        items = {row["id"]: row for row in after["inventory_items"]}
        for old in before[1]["inventory_items"]:
            new = items[old["id"]]
            self.assertEqual({key: new[key] for key in old if key != "quantity"}, {key: old[key] for key in old if key != "quantity"})
            self.assertEqual(new["legacy_quantity"], old["quantity"])
            self.assertIsNone(new["price_minor"])   # "49,90 kr" stays text
        self.assertEqual({key: items[key]["unit"] for key in ("wool", "hook")}, {"wool": "skein", "hook": "each"})
        self.assertEqual({row["item_id"]: (row["on_hand"], row["reserved"]) for row in after["stock_balances"]}, {
            "wool": (7000, 0), "hook": (2000, 0), "empty": (0, 0), "clamped": (0, 0), "negative": (0, 0), "broken": (0, 0), "huge": (0, 0)})
        self.assertEqual({(row["item_id"], row["kind"], row["delta"], row["reason"]) for row in after["stock_movements"]},
                         {("wool", "opening", 7000, "migration"), ("hook", "opening", 2000, "migration")})
        for table in set(before[1]) - {"inventory_items", "schema_migrations", "sqlite_sequence"}:
            self.assert_kept(after, before[1], table)

        report = json.loads(after["schema_migrations"][1]["report_json"])
        self.assertEqual({row["item_id"]: (row["issue"], row["recorded"], row["log_total"]) for row in report["needs_review"]}, {
            "clamped": ("log_differs", "0", "-3"), "negative": ("negative_quantity", "-3", "-3"),
            "broken": ("invalid_quantity", "many", "0"), "huge": ("invalid_quantity", str(10**12), str(10**12))})
        self.assertEqual((report["lots"], report["opening_skeins"], report["opening_pieces"], report["prices_kept_as_text"]), (7, 7, 2, 1))

        [snapshot] = (self.data / "backups").iterdir()
        self.assertTrue(snapshot.name.startswith("before-v0002-"))
        self.assertEqual(self.everything(snapshot), before)
        self.start()   # a second start adds nothing
        self.assertEqual(self.dump(), after)
        self.assertEqual(self.library_files(), files)

        self.hand_over()
        self.start("""
            owner = sign_in(TestClient(app))
            waiting = owner.get('/api/inventory', params={'state': 'review'}).json()
            assert {item['id'] for item in waiting} == {'clamped', 'negative', 'broken', 'huge'}, waiting
            assert owner.post('/api/inventory/negative/review').json()['review'] is None
            assert len(owner.get('/api/inventory', params={'state': 'review'}).json()) == 3
            wool = owner.get('/api/inventory/wool').json()
            assert (wool['on_hand'], wool['yarn_name'], wool['colour_name'], wool['purchase_price']) == ('7', 'Merino', 'Red', '49,90 kr'), wool
            log = owner.get('/api/inventory/wool/log').json()
            assert [(row['kind'], row['change']) for row in log] == [('opening', '7'), ('legacy', '10'), ('legacy', '-3')], log
            assert log[0]['can_reverse'] is False
            assert owner.post('/api/inventory/wool/adjust', json={'change': -8, 'reason': 'x'}).status_code == 409
            assert owner.get('/api/yarns/y1/image').content == b'the original photo'
        """)

    def test_a_failed_upgrade_leaves_the_stock_as_it_was(self):
        for failure in ("migration", "crash"):
            with self.subTest(failure=failure):
                self.setUp()
                self.run_step(BEFORE)
                before, files = self.everything(), self.library_files()
                for _ in range(2):
                    self.fail_to_start(failure, "v0002_stock")
                    self.assertEqual(self.everything(), before)
                    self.assertEqual(self.library_files(), files)
                    [snapshot] = (self.data / "backups").iterdir()
                    self.assertEqual(self.everything(snapshot), before)
                self.start()
                after = self.dump()
                self.assertEqual(len(after["stock_movements"]), 2)
                self.assertEqual([row["snapshot"] for row in after["schema_migrations"]], ["", *[snapshot.name] * (NEWEST - 1)])

    def test_balances_survive_a_restart(self):
        saved = self.start("""
            owner = setup()
            lot = owner.post('/api/inventory', json={'type': 'yarn', 'unit': 'm', 'name': 'Silk', 'quantity': '12.345',
                                                     'operation_id': 'first-lot-1'}).json()
            owner.post('/api/shopping', json={'name': 'Buttons', 'unit': 'each', 'quantity': '4', 'operation_id': 'buttons-1'})
            print(json.dumps([lot, owner.get('/api/shopping').json()]))
        """).splitlines()[-1]
        after = self.start("""
            owner = sign_in(TestClient(app))
            again = owner.post('/api/inventory', json={'type': 'yarn', 'unit': 'm', 'name': 'Silk', 'quantity': '12.345', 'operation_id': 'first-lot-1'})
            assert again.status_code == 200 and len(owner.get('/api/inventory').json()) == 1, again.text
            print(json.dumps([again.json(), owner.get('/api/shopping').json()]))
        """).splitlines()[-1]
        self.assertEqual(json.loads(after), json.loads(saved))


if __name__ == "__main__":
    unittest.main()
