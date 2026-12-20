"""Community starter patterns and personal copies: the rules, the upgrade, restarts, and a backup with both in it."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

from test_household import EARLIER
from test_projects import BACKEND, NEWEST, StorageCase

# The upgrades that were released before this one. People's databases have these numbers in them.
RELEASED = {
    "v0001_projects": "9d3f5fd16ab126f54345147b829c31d225d65cbf7f35d98b6f2b409ec8a0aef4",
    "v0002_stock": "31604cfacfa33d8e5337d37ca5b364c240488a4892ba5bddc2bb273c14e24a60",
    "v0003_products": "e296e19996af582e7ca8ded85c748f495665cfd8ba3db9066ec4757ce678b681",
    "v0004_library": "a0ef5b64e4a80a69373709fbdc98b72db518c3afcdb1f25c03dedc1c654fc59e",
    "v0005_household": "ca0c02dc0c24a99e10b0542386405240dc1e0b3c00a819684e1ca4642a5338b5",
}
# A real database of the version before this one, with labels, originals and somebody's waiting import.
BEFORE = EARLIER.replace("upgrade.available()[:4]", "upgrade.available()[:5]").replace("== [1, 2, 3, 4]", "== [1, 2, 3, 4, 5]")
assert BEFORE != EARLIER
BEFORE = BEFORE[:BEFORE.rindex("conn.commit()")] + """
pattern('waiting')
conn.execute("INSERT INTO sessions (token, user_id, created_date, expires_at) VALUES ('hers', 'guest', '2026-01-01', '2099-01-01T00:00:00')")
conn.execute("INSERT INTO import_queue (recipe_id, group_name, status, user_id) VALUES ('waiting', 'w', 'staged', 'guest')")
for number, (name, recipe) in enumerate((('Toys', 'bear'), ('Unused', None), ('Secret', 'waiting')), 101):
    conn.execute("INSERT INTO tags (id, name) VALUES (?,?)", (number, name))
    if recipe:
        conn.execute("INSERT INTO recipe_tags VALUES (?,?)", (recipe, number))
for position, origin in enumerate(('upload', 'found', 'website')):
    conn.execute("INSERT INTO pattern_originals VALUES (?, 'bear', ?, 'pdf', 'a.pdf', 'application/pdf', ?, 5, '', ?, '', 'owner', '2026-01-01')", (f'o{position}', position, 'a' * 64, origin))
conn.commit()
conn.close()
"""
CATALOG = ("community_entries", "community_versions")


class CommunityTests(StorageCase):
    def test_community_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "community_scenarios.py"), STITCH_AI_ENABLED='true')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_gives_nobody_a_copy_and_changes_no_record(self):
        self.run_step(BEFORE)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0006_community")
            self.assertEqual(self.everything(), before)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions"}:
            self.assert_kept(after, before[1], table)
        self.assertEqual(after["schema_migrations"][:5], before[1]["schema_migrations"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual([(row["checksum"], row["name"]) for row in after["schema_migrations"][:5]], [(checksum, name) for name, checksum in RELEASED.items()])
        self.assertEqual([after[table] for table in ("community_adoptions", "community_requests")], [[], []])
        self.assertEqual(after["pattern_owners"], [{"recipe_id": "waiting", "user_id": "guest"}], "only of an import that waits is the owner known")
        self.assertEqual(after["label_owners"], [{"kind": "tag", "name": "Secret", "user_id": "guest"}])
        self.assertEqual((len(after["community_entries"]), {row["number"] for row in after["community_versions"]}), (6, {1}))
        [snapshot] = (self.data / "backups").glob("before-v0006-*.db")
        self.assertEqual(self.everything(snapshot), before)
        for _ in range(3):
            self.start()
            self.assertEqual((self.dump(), self.library_files()), (after, files))
        self.start("""
            owner, guest = (TestClient(app, headers={'X-Session-Token': token}) for token in ('kept', 'hers'))
            for client in (owner, guest):   # nobody knows whose the old patterns are, so they are nobody's until the person with the server says it
                assert client.get('/api/recipes').json()['recipes'] == []
                assert client.get('/api/recipes/bear').status_code == 404 and client.put('/api/recipes/bear', data={'title': 'Bear', 'tags': 'Toys'}).status_code == 404
            names = lambda client: {item['name'] for item in client.get('/api/tags?all=true&details=true').json()}
            assert names(owner) == set() and names(guest) == {'Secret'}, (names(owner), names(guest))
        """)

    def test_a_copy_and_what_administrators_decided_survive_restarts(self):
        facts = json.loads(self.start("""
            owner = setup()
            assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
            ana = sign_in(TestClient(app), 'ana')
            add = {'operation_id': 'the-lost-answer', 'entry_id': 'stitch-studio/sc-mug-rug', 'version': 1}
            recipe = ana.post('/api/community/adoptions', json=add).json()['recipe_id']
            assert owner.put('/api/admin/community/state/stitch-studio/sc-mug-rug', json={'revision': 1, 'action': 'archive'}).status_code == 200
            print(json.dumps({'recipe': recipe, 'add': add}))
        """).splitlines()[-1])
        before = self.dump()
        for _ in range(2):
            self.start()
            self.assertEqual(self.dump(), before)
        self.start(f"""
            facts = {facts!r}
            ana = sign_in(TestClient(app), 'ana')
            answer = ana.post('/api/community/adoptions', json=facts['add']).json()
            assert (answer['recipe_id'], answer['created']) == (facts['recipe'], False), answer
            assert 'sc-mug-rug' not in ana.get('/api/community').text
            assert ana.get('/api/recipes/' + facts['recipe']).json()['community']['entry_id'] == 'stitch-studio/sc-mug-rug'
            assert ana.delete('/api/recipes/' + facts['recipe']).status_code == 200
        """)
        self.start(f"""
            facts = {facts!r}
            ana = sign_in(TestClient(app), 'ana')
            answer = ana.post('/api/community/adoptions', json=facts['add'])
            assert answer.json()['detail']['code'] == 'community_copy_deleted', answer.text
            assert ana.get('/api/recipes').json()['total'] == 0
        """)

    def test_a_backup_brings_back_the_catalog_and_everybodys_copies(self):
        facts = json.loads(self.start("""
            from app.backups import service
            from community_scenarios import RUG, BALL, SQUARE, written
            owner = setup()
            people = {'owner': owner}
            for name in ('ana', 'ben'):
                assert owner.post('/api/admin/users', json={'username': name, 'password': PASSWORD}).status_code == 200
                people[name] = sign_in(TestClient(app), name)
            def ok(answer):
                assert answer.status_code == 200, answer.text
                return answer.json()
            state = lambda entry, **body: ok(owner.put('/api/admin/community/state/' + entry, json=body))
            ok(owner.post('/api/admin/community', json={'key': 'edging-3', **written()}))
            state('local/edging-3', revision=1, action='publish', version=1)
            copies = {name: ok(people[name].post('/api/community/adoptions', json={'operation_id': 'op-' + name + '-1', 'entry_id': entry, 'version': 1}))['recipe_id']
                      for name, entry in (('ana', 'local/edging-3'), ('ben', SQUARE))}
            project = ok(people['ana'].post('/api/projects', json={'recipe_id': copies['ana']}))['id']
            ok(people['ana'].put('/api/recipes/' + copies['ana'] + '/text-version', json={'content_markdown': 'Row 1: my own words'}))
            ok(people['ana'].put('/api/recipes/' + copies['ana'], data={'title': 'Mine', 'tags': 'secret-word'}))
            ok(owner.put('/api/admin/community/entries/local/edging-3', json={'revision': 2, **written(content='Row 1: second version')}))
            state('local/edging-3', revision=3, action='publish', version=2)
            ok(owner.put('/api/admin/community/entries/' + RUG, json={'revision': 1, **written(title='Our own rug')}))
            state(RUG, revision=2, action='publish', version=2)
            state(BALL, revision=1, action='archive')
            run = service._begin('manual', None)
            assert service._run(run) == 'succeeded'
            print(json.dumps({'archive': str(service.FOLDER / run['file_name']), 'copies': copies, 'project': project}))
        """).splitlines()[-1])
        rows, blobs = self.dump(), {path.name for path in (self.data / "revisions" / "blobs").rglob("*") if path.is_file()}
        script = f"""
            import io, zipfile
            def contents(data):   # a ZIP has the time in it
                if not data.startswith(b'PK'):
                    return data.decode()
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    return {{name: archive.read(name).decode() for name in archive.namelist()}}
            facts = {facts!r}
            people = {{name: sign_in(TestClient(app), name) for name in ('owner', 'ana', 'ben')}}
            def ok(answer):
                assert answer.status_code == 200, answer.text
                return answer.json()
            seen = {{'catalog': ok(people['owner'].get('/api/admin/community')), 'offered': ok(people['ana'].get('/api/community')),
                     'one': ok(people['owner'].get('/api/admin/community/entries/local/edging-3')), 'project': ok(people['ana'].get('/api/projects/' + facts['project']))}}
            for name, recipe in facts['copies'].items():
                seen[name] = [ok(people[name].get('/api/recipes/' + recipe)), ok(people[name].get('/api/recipes/' + recipe + '/text-version')),
                              contents(people[name].get('/api/recipes/' + recipe + '/export?format=original').content), people[name].get('/api/recipes/' + recipe + '/export?format=markdown').text]
                for other, client in people.items():
                    assert (client.get('/api/recipes/' + recipe).status_code == 200) == (other == name), (other, name)
                    assert (recipe in client.get('/api/recipes').text) == (other == name)
                    assert ('secret-word' in client.get('/api/tags?all=true').text) == (other == 'ana')
            seen['pinned'] = people['ana'].get('/api/projects/' + facts['project'] + '/export?format=markdown').text
            print(json.dumps(seen))
        """
        seen = json.loads(self.start(script).splitlines()[-1])
        self.assertEqual({item["id"]: item["state"] for item in seen["catalog"]["entries"]}["stitch-studio/amigurumi-ball"], "archived")
        self.assertNotIn("amigurumi-ball", json.dumps(seen["offered"]))
        self.assertIn("Our own rug", json.dumps(seen["offered"]))
        self.assertIn("5 dc in every sixth st", seen["pinned"])
        self.assertIn("Do not sell it", seen["pinned"])
        self.assertIn("Row 1: my own words", seen["ana"][3])

        target = self.root / "empty volume"
        for command in (("check-backup", facts["archive"]), ("restore-backup", facts["archive"], "--into", str(target))):
            result = self.python("-m", "app.cli", *command)
            self.assertEqual(result.returncode, 0, result.stderr)
        after = self.dump(target / "recipes.db")
        for table in (*CATALOG, "community_adoptions", "community_requests", "pattern_owners", "label_owners", "recipes", "pattern_originals", "pattern_revisions", "project_sessions"):
            self.assertEqual(after[table], rows[table], table)
        self.data, self.db = target, target / "recipes.db"
        self.assertEqual({path.name for path in (self.data / "revisions" / "blobs").rglob("*") if path.is_file()}, blobs)
        self.assertEqual(json.loads(self.start(script).splitlines()[-1]), seen)
        self.start()
        again = self.dump()
        self.assertEqual({table: again[table] for table in CATALOG}, {table: rows[table] for table in CATALOG})
        # The phone that never got its answer sends the request once more, to the restored library.
        self.start(f"""
            ana = sign_in(TestClient(app), 'ana')
            answer = ana.post('/api/community/adoptions', json={{'operation_id': 'op-ana-1', 'entry_id': 'local/edging-3', 'version': 1}}).json()
            assert (answer['recipe_id'], answer['created']) == ({facts['copies']['ana']!r}, False), answer
        """)

    def test_a_database_from_before_the_catalog_is_still_accepted(self):
        self.run_step(BEFORE)
        with closing(sqlite3.connect(self.db)) as conn, conn:   # this fixture names originals that were never stored
            conn.execute("DROP TRIGGER pattern_originals_are_immutable")
            conn.execute("DELETE FROM pattern_originals")
            conn.execute("DELETE FROM sessions")
        result = self.python("-c", f"""
from pathlib import Path
from app.backups import archive
facts, needed = archive._examine(Path({str(self.db)!r}))
assert facts['schema_version'] == 5 and facts['patterns'] == 2, facts""")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
