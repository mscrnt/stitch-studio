"""Everything belongs to one person: the rule, the upgrade that began it, and saying whose the old records are."""
import json

import sqlite3
import unittest
from contextlib import closing

from test_projects import BACKEND, FIXTURE, NEWEST, StorageCase
from test_records import RELEASED

RELEASED = {**RELEASED, "v0007_records": "3ef508805e71c368c60a944c9ca106793c555428bc25c6992886dfd391820fe6"}
# A real database of the version before this one, in which a household shared its patterns and stock.
BEFORE = FIXTURE + """
from app.core.paths import YARN_DIR
from app.db import upgrade
known = upgrade.available()[:7]
upgrade.available = lambda: known
upgrade.start(foundation.init_db)
conn = foundation.get_db()
assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == [1, 2, 3, 4, 5, 6, 7]
for token, user in (('kept', 'owner'), ('hers', 'guest')):
    conn.execute("INSERT INTO sessions (token, user_id, created_date, expires_at) VALUES (?,?,'2026-01-01','2099-01-01T00:00:00')", (token, user))
pattern('waiting')
conn.execute("INSERT INTO import_queue (recipe_id, group_name, status, user_id) VALUES ('waiting', 'w', 'staged', 'guest')")
for number, (name, recipe) in enumerate((('Toys', 'bear'), ('Unused', None), ('Secret', 'waiting')), 101):
    conn.execute("INSERT INTO tags (id, name) VALUES (?,?)", (number, name))
    if recipe:
        conn.execute("INSERT INTO recipe_tags VALUES (?,?)", (recipe, number))
(YARN_DIR / 'y1').mkdir(parents=True)
(YARN_DIR / 'y1' / 'yarn.png').write_bytes(b'the original photo')
conn.execute("INSERT INTO yarns (id, name, image_path, created_date) VALUES ('y1', 'Tealish yarn', 'y1/yarn.png', '2026-01-01')")
for number, code in enumerate(('036000291452', 'shelf 3', '')):
    conn.execute("INSERT INTO inventory_items (id, type, name, unit, barcode, created_date) VALUES (?,'yarn',?,'skein',?,'2026-01-02')", (f'lot-{number}', f'Tealish lot {number}', code))
conn.execute("INSERT INTO stock_movements (id, item_id, kind, delta, unit, on_hand_after, created_at) VALUES ('m', 'lot-0', 'opening', 2500, 'skein', 2500, '2026-01-03')")
conn.execute("UPDATE inventory_items SET yarn_id='y1' WHERE id='lot-1'")
conn.execute("UPDATE project_sessions SET yarn_id='y1' WHERE id='scarf-1'")
move = "INSERT INTO stock_movements (id, item_id, kind, delta, unit, from_hold, on_hand_after, actor_id, project_id, project_owner_id, created_at) VALUES (?,?,?,?,'skein',0,?,?,?,?,'2026-02-03')"
conn.execute(move, ('bought', 'lot-0', 'purchase', 4000, 6500, 'guest', None, None))
conn.execute(move, ('used', 'lot-0', 'consumption', -1000, 5500, 'owner', 'bear-open', 'owner'))
for project, quantity in (('bear-open', 2000), ('bear-guest', 1000)):
    conn.execute("INSERT INTO stock_reservations VALUES (?, 'lot-0', ?, '2026-02-03')", (project, quantity))
conn.execute("INSERT INTO project_material_needs (id, project_id, name, quantity, unit, basis, item_id, created_at) VALUES ('need', 'bear-guest', 'Body', 1000, 'skein', 'measured', 'lot-0', '2026-02-03')")
shop = "INSERT INTO shopping_items (id, name, quantity, unit, basis, item_id, project_id, added_by, created_at, updated_at) VALUES (?,?,1000,'skein','estimated',?,?,?,'2026-02-03','2026-02-03')"
conn.execute(shop, ('wish', 'Tealish wish', 'lot-0', 'bear-guest', 'guest'))
conn.execute(shop, ('buttons', 'Tealish buttons', None, None, 'owner'))
conn.execute("INSERT INTO shopping_receipts VALUES ('bought', 'wish')")
conn.execute("INSERT INTO project_sessions (id, recipe_id, user_id, username, started_at, name, status) VALUES ('nobodys', 'plain', NULL, 'guest', '2026-02-01T10:00:00', 'Tealish scarf', 'active')")
from app.projects import revisions
conn.execute("UPDATE project_sessions SET revision_id=? WHERE id='nobodys'", (revisions.record(conn, revisions.read_source(conn, 'plain')),))
for table in ('project_notes', 'project_positions'):
    conn.execute(f"INSERT INTO {table} (project_id) VALUES ('nobodys')")
conn.execute("INSERT INTO annotations (recipe_id, page_key, user_id, data, updated) VALUES ('hat', 'p1', '', '[1]', '2026-01-05')")
conn.execute("INSERT INTO ai_text_jobs (id, recipe_id, recipe_title, status, requester_id, created_at) VALUES ('asked', 'bear', 'Bear', 'awaiting_approval', 'guest', '2026-02-03')")
conn.execute("UPDATE recipes SET title='Tealish ' || title")
conn.commit()
conn.close()
"""
PATTERNS, KINDS = {"bear", "scarf", "hat", "lost", "plain"}, ("patterns", "yarns", "lots", "shopping", "projects")
# A command that stops after everything was changed and before it was saved.
STOPPED = """
import io, json, os, sys
from app import cli, ownership
ownership._check = lambda *a: {how}
sys.stdin = io.StringIO(json.dumps({mapping!r}))
sys.exit(cli.main(['assign-ownership', '-', '--apply']))
"""


class PrivacyTests(StorageCase):
    def test_privacy_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "privacy_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def command(self, *arguments, mapping=None, code=0):
        """Returns what the command printed, as data, and what it said."""
        if mapping is not None:
            (self.root / "mapping.json").write_text(mapping if isinstance(mapping, str) else json.dumps(mapping), encoding="utf-8")
            arguments = ("assign-ownership", self.root / "mapping.json", *arguments)
        result = self.python("-m", "app.cli", *map(str, arguments))
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout else None, result.stderr

    def upgraded(self):
        self.run_step(BEFORE)
        before = self.everything()
        self.start()
        return before

    # ── the upgrade ──
    def test_the_upgrade_hides_what_nobody_owns_and_loses_nothing(self):
        self.run_step(BEFORE)
        before, files = self.everything(), self.library_files()
        self.assertEqual([row["version"] for row in before[1]["schema_migrations"]], list(range(1, 8)))
        for failure in ("migration", "crash"):
            for _ in range(2):
                self.fail_to_start(failure, "v0008_owners")
                self.assertEqual((self.everything(), self.library_files()), (before, files), failure)
        said = self.python("-c", "import app.main")
        self.assertEqual(said.returncode, 0, said.stderr)
        self.assertIn('{"patterns": 5, "yarns": 1, "lots": 3, "shopping": 2, "projects": 1}', said.stderr)
        self.assertNotIn("Tealish", said.stderr + said.stdout)
        after = self.dump()
        added = {"pattern_owners": {"recipe_id": "waiting", "user_id": "guest"}}
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions", "label_owners", "ai_text_jobs", "community_entries", "community_versions", *added}:
            self.assert_kept(after, before[1], table)
        self.assertEqual({table: after[table] for table in added}, {table: [row] for table, row in added.items()})
        self.assertEqual([(row["status"], row["requester_id"]) for row in after["ai_text_jobs"]], [("cancelled", "guest")])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][7]["report_json"])["waiting_for_an_owner"], {"patterns": 5, "yarns": 1, "lots": 3, "shopping": 2, "projects": 0, "drawings": 0})
        [snapshot] = (self.data / "backups").glob("before-v0008-*.db")
        self.assertEqual(self.everything(snapshot), before)
        for _ in range(2):
            self.start()
            self.assertEqual((self.dump(), self.library_files()), (after, files))
        self.start("""
            people = {name: TestClient(app, headers={'X-Session-Token': token}) for name, token in (('owner', 'kept'), ('guest', 'hers'))}
            def ok(answer):
                assert answer.status_code == 200, answer.text
                return answer.json()
            for name, client in people.items():
                for path in ('/api/recipes?per_page=200', '/api/recipes?search=tealish', '/api/yarns', '/api/inventory', '/api/inventory/export.csv', '/api/inventory/barcode?barcode=036000291452', '/api/shopping', '/api/shopping/export.csv',
                             '/api/work-queue', '/api/tags?all=true', '/api/categories?all=true', '/api/projects', '/api/stats', *(['/api/admin/user-actions', '/api/admin/logs', '/api/admin/backups'] if name == 'owner' else [])):
                    answer = client.get(path)
                    assert answer.status_code == 200, (path, answer.text)
                    for hidden in ('Tealish ', 'lot-0', 'lot-1', 'y1"', 'wish', 'buttons', 'nobodys', 'Toys'):
                        assert hidden not in answer.text.replace('Tealish Waiting', ''), (name, path, hidden)
                    assert name == 'guest' and path == '/api/work-queue' or 'Waiting' not in answer.text, (name, path)   # the import they started themselves
                for path in ('/api/recipes/bear', '/api/recipes/bear/pdf', '/api/yarns/y1', '/api/yarns/y1/image', '/api/inventory/lot-0', '/api/inventory/lot-0/log', '/api/projects/nobodys'):
                    assert client.get(path).status_code == 404, (name, path)
            # An administrator hears that there is something, and nothing about it.
            assert ok(people['owner'].get('/api/auth/me'))['records_waiting'] is True and 'records_waiting' not in ok(people['guest'].get('/api/auth/me'))
            assert [item['recipe_id'] for item in ok(people['guest'].get('/api/import/queue'))['items']] == ['waiting'] and ok(people['owner'].get('/api/import/queue'))['items'] == []
            # Projects always had an owner. They go on, with the pattern they are pinned to, and without the names of what is hidden.
            for client, own, other in ((people['owner'], 'bear-open', 'bear-guest'), (people['guest'], 'bear-guest', 'bear-open')):
                seen = ok(client.get('/api/projects/' + own))
                assert (seen['pattern_available'], seen['pattern_title']) == (False, 'Bear'), seen
                assert client.get(f"/api/projects/{own}/assets/{seen['revision']['sources'][0]['original']['id']}").content == os.environ['PDF'].encode('latin-1')
                assert client.get('/api/projects/' + other).status_code == 404
                assert ok(client.post(f'/api/projects/{own}/counter-events', json={'event_id': 'one-more-' + own, 'kind': 'delta', 'counter': 'row', 'delta': 1}))
                used = client.get(f'/api/projects/{own}/materials')
                assert used.status_code == 200 and used.json()['lots'] == [] and used.json()['earlier'], used.text
                assert 'Tealish' not in used.text and 'lot-0' not in used.text, used.text
        """)

    def test_released_upgrades_are_as_they_were(self):
        import hashlib
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    # ── saying whose it is ──
    def test_the_report_names_no_titles(self):
        self.upgraded()
        before = self.everything()
        report, _ = self.command("ownership-report")
        self.assertEqual(self.everything(), before)
        self.assertNotIn("Tealish", json.dumps(report))
        self.assertEqual(report["waiting"], {"patterns": 5, "yarns": 1, "lots": 3, "shopping": 2, "projects": 1})
        self.assertEqual({item["id"]: item["known_to_accounts"] for item in report["patterns"]}, {"bear": ["guest", "owner"], "scarf": ["owner"], "hat": [], "lost": ["owner"], "plain": []})
        found = {min(record for kind in KINDS[1:] for record in group[kind]): group for group in report["stash"]}
        together = {key: {record for kind in KINDS[1:] for record in group[kind]} for key, group in found.items()}
        self.assertEqual(together, {"lot-0": {"lot-0", "wish"}, "lot-1": {"lot-1", "y1"}, "lot-2": {"lot-2"}, "buttons": {"buttons"}, "nobodys": {"nobodys"}})
        self.assertEqual({key: (group["tied_to_accounts"], group["entries_by_accounts"]) for key, group in found.items()},
                         {"lot-0": (["guest", "owner"], ["guest", "owner"]), "lot-1": (["owner"], []), "lot-2": ([], []), "buttons": ([], ["owner"]), "nobodys": ([], ["guest"])})
        self.assertEqual([(item["id"], item["administrator"], item["active"]) for item in report["accounts"]], [("owner", True, True), ("guest", False, True)])

    def test_an_unclear_mapping_changes_nothing(self):
        self.upgraded()
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO users (id, username, username_key, password_hash, is_admin, created_date, disabled_at) VALUES ('left', 'left', 'left', 'x', 0, '2026-01-03', '2026-03-01')")
        before = self.everything()
        ids = lambda **lists: {"assign": {"owner": lists}}
        for mapping, reason in (
                ("{", "cannot be read"), ('{"assign": {"owner": "rest", "owner": "rest"}}', "in it twice"), ([], "JSON object"), ({}, "JSON object"), ({"assign": {}}, "JSON object"), ({"assign": {"owner": "rest"}, "x": 1}, "JSON object"),
                ({"assign": {"owner": "rest"}, "separate": "yes"}, "true or false"), ({"assign": {"nobody": "rest"}}, "no account"), ({"assign": {"left": "rest"}}, "turned off"),
                ({"assign": {"owner": "rest", "guest": "rest"}}, "Only one account"), (ids(recipes=["bear"]), "needs lists"), (ids(patterns="bear"), "list of ids"), (ids(patterns=[1]), "list of ids"),
                (ids(patterns=["Tealish Bear"]), "no record"), (ids(patterns=["hat", "hat"]), "twice"), ({"assign": {"owner": {"patterns": ["hat"]}, "guest": {"patterns": ["hat"]}}}, "twice"),
                (ids(patterns=["waiting"]), "already has an owner"), (ids(projects=["bear-guest"]), "already has an owner"), (ids(patterns=[]), "nobody anything"),
                (ids(lots=["lot-1"]), "Put both into the mapping"), (ids(lots=["lot-0"], shopping=["wish"]), "different owners"), ({"assign": {"owner": {"lots": ["lot-0"]}, "guest": {"shopping": ["wish"]}}}, "different owners"),
                ({"assign": {"guest": {"lots": ["lot-1"], "yarns": ["y1"]}}}, "different owners")):
            for more in ((), ("--apply",)):
                with self.subTest(mapping=mapping, more=more):
                    _, said = self.command(*more, mapping=mapping, code=1)
                    self.assertIn(reason, said)
                    self.assertIn("Nothing was changed", said)
                    self.assertNotIn("Traceback", said)
                    self.assertEqual(self.everything(), before)
        self.assertEqual(list((self.data / "backups").glob("before-ownership-*")), [])

    def test_records_are_given_to_their_owners(self):
        self.upgraded()
        self.start("""
            owner = TestClient(app, headers={'X-Session-Token': 'kept'})
            assert owner.post('/api/shopping', json={'operation_id': 'her-own-wish', 'name': 'Her own', 'unit': 'g', 'quantity': '1'}).status_code == 200
        """)
        before, files = self.everything(), self.library_files()
        mapping = {"assign": {"owner": {"patterns": ["bear", "scarf"], "lots": ["lot-0"], "shopping": ["wish"], "yarns": "rest"}, "guest": {"patterns": "rest", "lots": ["lot-1"], "projects": ["nobodys"]}}, "separate": True}
        tried, said = self.command(mapping=mapping)
        self.assertIn("Add --apply", said)
        self.assertEqual((tried["applied"], self.everything()), (False, before))
        # Whatever stops it, the whole of it is undone.
        for how, code in (("os._exit(9)", 9), ("(_ for _ in ()).throw(RuntimeError('The stock does not add up any more'))", 1)):
            stopped = self.python("-c", STOPPED.format(how=how, mapping=mapping))
            self.assertEqual(stopped.returncode, code, stopped.stderr)
            self.assertEqual((self.everything(), self.library_files()), (before, files))
        with closing(sqlite3.connect(self.db, isolation_level=None)) as other:   # and while the app is writing it waits
            other.execute("BEGIN IMMEDIATE")
            stopped = self.python("-c", STOPPED.format(how="None", mapping=mapping).replace("ownership._check =", "real = ownership.sqlite3.connect\nownership.sqlite3 = type('S', (), {**vars(ownership.sqlite3), 'connect': staticmethod(lambda path, **more: real(path, **{**more, 'timeout': 0.2}))})\nownership._check ="))
            other.execute("ROLLBACK")
        self.assertEqual((stopped.returncode, self.everything()), (1, before), stopped.stderr)
        done, _ = self.command("--apply", mapping=mapping)
        self.assertEqual({key: value for key, value in done.items() if key not in ("applied", "snapshot")}, {key: value for key, value in tried.items() if key != "applied"})
        self.assertEqual(done["separated"], {"lot_of_a_yarn": 1, "held_for_a_project": 1, "needed_by_a_project": 1, "shopping_for_a_project": 1})
        self.assertEqual(done["still_waiting"], {"patterns": 0, "yarns": 0, "lots": 1, "shopping": 1, "projects": 0})
        self.assertEqual(self.everything(self.data / "backups" / done["snapshot"]), before)
        self.assertEqual(self.library_files(), files)
        after = self.dump()
        self.assertEqual({row["recipe_id"]: row["user_id"] for row in after["pattern_owners"]}, {"waiting": "guest", "bear": "owner", "scarf": "owner", "hat": "guest", "lost": "guest", "plain": "guest"})
        self.assertEqual({(row["name"], row["user_id"]) for row in after["label_owners"]}, {("Secret", "guest"), ("Toys", "owner")})
        self.assertEqual([row["user_id"] for row in after["annotations"] if row["recipe_id"] == "hat"], ["guest"])
        self.assertEqual({row["item_id"]: (row["on_hand"], row["reserved"]) for row in after["stock_balances"]}, {"lot-0": (5500, 2000), "lot-1": (0, 0), "lot-2": (0, 0)})
        for table in ("stock_movements", "stock_operations", "pattern_revisions", "recipes", "shopping_receipts"):
            self.assertEqual(after[table], before[1][table], table)
        entry = after["user_action_log"][-1]
        self.assertEqual((entry["action"], entry["username"], json.loads(entry["metadata_json"])), ("ownership_assigned", "", {"method": "container_cli", "patterns": 5, "yarns": 1, "lots": 2, "shopping": 1, "projects": 1}))
        self.command("--apply", mapping=mapping, code=1)   # owners never change
        self.assertEqual(self.dump(), after)
        self.start("""
            owner, guest = (TestClient(app, headers={'X-Session-Token': token}) for token in ('kept', 'hers'))
            ids = lambda client, path, key=None: {item['id'] for item in (client.get(path).json()[key] if key else client.get(path).json())}
            assert (ids(owner, '/api/recipes', 'recipes'), ids(guest, '/api/recipes', 'recipes')) == ({'bear', 'scarf'}, {'hat', 'lost', 'plain'})
            assert (ids(owner, '/api/inventory'), ids(guest, '/api/inventory')) == ({'lot-0'}, {'lot-1'}), owner.get('/api/inventory').text + guest.get('/api/inventory').text
            assert (ids(owner, '/api/yarns'), ids(guest, '/api/yarns')) == ({'y1'}, set())
            assert {item['name'] for item in owner.get('/api/shopping').json()['entries']} == {'Tealish wish', 'Her own'} and guest.get('/api/shopping').json()['entries'] == []
            assert guest.get('/api/projects/nobodys').json()['pattern_available'] is True and guest.get('/api/projects/bear-guest').json()['pattern_available'] is False
            assert owner.get('/api/projects/bear-open').json()['pattern_available'] is True and owner.get('/api/projects/scarf-1').status_code == 200
            use = owner.get('/api/recipes/bear/project-use').json()
            assert use['own'] == 2 and len(use['project_ids']) == 2 and 'bear-open' in use['project_ids'] and 'bear-guest' not in use['project_ids']
            log = owner.get('/api/inventory/lot-0/log').text
            assert 'guest' not in log, log
            [lot] = owner.get('/api/projects/bear-open/materials').json()['lots']
            assert (lot['item']['name'], lot['reserved'], lot['used']) == ('Tealish lot 0', '2', '1'), lot
        """)
        self.assertEqual(self.command("ownership-report")[0]["waiting"]["lots"], 1)

    # ── backups from before and after ──
    def test_backups_keep_what_is_hidden_hidden(self):
        self.run_step(BEFORE + """
from app.backups import service
run = service._begin('manual', None)
service._run(run)
print(service.FOLDER / run['file_name'])
""")
        [old] = self.data.rglob("*.zip")
        rows, files = self.dump(), self.library_files()
        restored = self.root / "from the old version"
        self.python("-m", "app.cli", "check-backup", str(old))
        result = self.python("-m", "app.cli", "restore-backup", str(old), "--into", str(restored))
        self.assertEqual(result.returncode, 0, result.stderr)
        here = self.data, self.db
        self.data, self.db = restored, restored / "recipes.db"
        self.start()
        self.assertEqual(self.library_files(), files)
        self.assertEqual({row["id"]: row["title"] for row in self.dump()["recipes"]}, {row["id"]: row["title"] for row in rows["recipes"]})
        self.assertEqual(self.command("ownership-report")[0]["waiting"], {"patterns": 5, "yarns": 1, "lots": 3, "shopping": 2, "projects": 1})
        # Given to their owners in part, and deleted in part: the next backup has all of that.
        self.hand_over("owner", assign={"owner": {"patterns": ["bear", "hat"]}})
        self.start("""
            from app.backups import service
            owner = sign_in(TestClient(app))
            for project in ('bear-open', 'bear-done'):
                assert owner.delete('/api/projects/' + project).status_code == 200
            assert owner.delete('/api/recipes/bear').status_code == 200   # somebody else's project is still pinned to it
            run = service._begin('manual', None)
            assert service._run(run) == 'incomplete' and service.overview({})['runs'][0]['problems'] == [{'path': 'recipes/…', 'problem': 'missing', 'count': 1}]   # that one was lost before
        """)
        rows = self.dump()
        self.assertEqual([row["file_type"] for row in rows["recipes"] if row["id"] == "bear"], ["deleted"])
        [new] = [path for path in self.data.rglob("*.zip") if path.name != old.name]
        checked = self.python("-m", "app.cli", "check-backup", str(new))
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertRegex(checked.stdout, r"\b5 patterns\b")
        again = self.root / "from the new version"
        self.assertEqual(self.python("-m", "app.cli", "restore-backup", str(new), "--into", str(again)).returncode, 0)
        self.data, self.db = again, again / "recipes.db"
        self.start("""
            guest = sign_in(TestClient(app), 'guest')
            seen = guest.get('/api/projects/bear-guest').json()
            assert seen['pattern_available'] is False and guest.get(f"/api/projects/bear-guest/assets/{seen['revision']['sources'][0]['original']['id']}").status_code == 200
            assert guest.get('/api/recipes').json()['recipes'] == []
            assert [item['id'] for item in sign_in(TestClient(app)).get('/api/recipes').json()['recipes']] == ['hat']
        """)
        for table in ("recipes", "pattern_owners", "label_owners", "yarns", "inventory_items", "shopping_items", "project_sessions", "pattern_revisions"):
            self.assertEqual(self.dump()[table], rows[table], table)
        self.data, self.db = here


if __name__ == "__main__":
    unittest.main()
