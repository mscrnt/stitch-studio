"""The library: originals, text, search and exports, and the upgrade of a library from before they were recorded."""
import hashlib
import textwrap
import unittest

from test_projects import BACKEND, FIXTURE, PRELUDE, StorageCase

# A real database of the version before this one: projects, pages and an import that nobody confirmed yet.
PREVIOUS = FIXTURE + """
from app.db import upgrade
from app.projects import revisions
from app.recipes import files
files._convert_pdf_to_pages(DATA_DIR / 'bear')
known = upgrade.available()[:3]
upgrade.available = lambda: known
upgrade.start(foundation.init_db)
conn = foundation.get_db()
assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == [1, 2, 3]
pattern('waiting')
conn.execute("INSERT INTO import_queue (recipe_id, group_name, status) VALUES ('waiting', 'Waiting', 'staged')")
conn.execute("INSERT INTO recipe_text_versions (recipe_id, content_markdown, provider, created_at, updated_at) VALUES ('hat', '# Hat by machine', 'openai', '2026-01-01', '2026-01-01')")
conn.commit()
conn.close()
"""


class LibraryTests(StorageCase):
    def test_library_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "library_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_the_upgrade_keeps_every_record_and_file(self):
        self.run_step(PREVIOUS)
        before, files = self.everything(), self.library_files()
        self.assertTrue(before[1]["pattern_revision_assets"] and before[1]["project_positions"])
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0004_library")
            self.assertEqual(self.everything(), before)
            self.assertEqual(self.library_files(), files)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_revisions", "import_queue"}:
            self.assert_kept(after, before[1], table)
        for table, added in (("pattern_revisions", {"facts_json": "{}"}), ("import_queue", {"user_id": ""})):
            self.assertEqual(after[table], [{**row, **added} for row in before[1][table]], table)
        self.assertEqual(after["schema_migrations"][:3], before[1]["schema_migrations"])
        self.assertEqual(after["pattern_originals"], [], "nothing is claimed about files before somebody needs it")
        self.assertEqual({row["recipe_id"] for row in after["pattern_search"]}, {row["id"] for row in after["recipes"]})
        [snapshot] = (self.data / "backups").glob("before-v0004-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.start()
        self.assertEqual(self.dump(), after)
        self.assertEqual(self.library_files(), files)

        self.hand_over()
        self.start("""
            from app.recipes import search
            owner = sign_in(TestClient(app))
            found = lambda words: [item['id'] for item in owner.get('/api/recipes', params={'search': words}).json()['recipes']]
            pinned = owner.get('/api/projects/bear-open').json()
            assert pinned['position']['page_offset'] == 0 and pinned['position']['source'] == 'pdf', pinned
            assert found('magic') == [] and found('machine') == ['hat'], found('machine')
            assert owner.get('/api/recipes/bear').json()['text_state'] == 'pending'
            search.read_pending()
            assert set(found('magic ring')) == {'bear', 'plain', 'scarf'}, found('magic ring')   # not the waiting one, nor the one with a text of its own
            assert owner.get('/api/recipes/hat/text-version').json()['text_state'] == 'generated'
            assert owner.get('/api/projects/bear-open').json() == pinned
            [original] = owner.get('/api/recipes/bear/originals').json()['originals']
            assert original['origin'] == 'found' and original['sha256'] == pinned['revision']['sources'][0]['original']['sha256'], original
            package = owner.get('/api/projects/bear-done/export', params={'format': 'json'}).json()
            assert package['project']['name'] == 'Bear' and package['files'][0]['origin'] == 'found', package
            [waiting] = owner.get('/api/import/queue').json()['items']
            answer = owner.post('/api/import/confirm/waiting', json={'title': 'Waited long enough'})
            assert answer.status_code == 200 and found('magic long') == [answer.json()['recipe_id']], answer.text
        """)

    def test_a_server_stopped_while_deleting_a_picture_keeps_the_original(self):
        """Starts with picture patterns of the previous version. Each stop is the end of the process, and each look a new start."""
        self.run_step(PREVIOUS + """
            import io
            from PIL import Image
            conn = foundation.get_db()
            for name in ('after', 'before'):
                folder = DATA_DIR / name
                (folder / '.originals').mkdir(parents=True)
                for picture, colour in (('b.png', 'red'), ('a.png', 'green'), ('c.png', 'blue')):
                    Image.new('RGB', (60, 80), colour).save(folder / picture)
                Image.new('RGB', (60, 80), 'black').save(folder / '.originals' / 'b.png')   # its colours were adjusted
                conn.execute("INSERT INTO recipes (id, title, file_type, created_date, image_order) VALUES (?,?,'images','2026-01-01',?)",
                             (name, name.title(), '["b.png", "a.png", "c.png"]'))
            conn.commit()
            conn.close()
        """.replace("\n            ", "\n"))
        self.start()
        self.hand_over()
        folders = {name: self.data / "recipes" / name for name in ("after", "before")}
        expected = {name: [(file, hashlib.sha256((folder / path).read_bytes()).hexdigest()) for file, path in
                           (("b.png", ".originals/b.png"), ("a.png", "a.png"), ("c.png", "c.png"))] for name, folder in folders.items()}
        pictures = lambda name: sorted(path.name for path in folders[name].glob("*.png"))
        for name, place, left in (("before", "originals.revisions.store", ["a.png", "b.png", "c.png"]), ("after", "files._generate_thumbnail", ["a.png", "c.png"])):
            stopped = self.python("-c", PRELUDE + textwrap.dedent(f"""
                import os
                from app.recipes import files, originals
                client = sign_in(TestClient(app))
                {place} = lambda *a: os._exit(9)
                client.delete('/api/recipes/{name}/images/b.png')
            """))
            self.assertEqual((stopped.returncode, pictures(name)), (9, left), stopped.stderr)
        self.start(f"""
            import hashlib, io, zipfile
            owner = sign_in(TestClient(app))
            for name, files in {expected!r}.items():
                listed = owner.get(f'/api/recipes/{{name}}/originals').json()['originals']
                assert [(item['filename'], item['sha256']) for item in listed] == files, (name, listed)
                with zipfile.ZipFile(io.BytesIO(owner.get(f'/api/recipes/{{name}}/export', params={{'format': 'original'}}).content)) as archive:
                    found = [(entry.split('-', 1)[1], hashlib.sha256(archive.read(entry)).hexdigest()) for entry in archive.namelist()]
                assert found == files, (name, found)
                assert owner.delete(f'/api/recipes/{{name}}/images/a.png').status_code == 200
                assert [item['sha256'] for item in owner.get(f'/api/recipes/{{name}}/originals').json()['originals']] == [sha for _, sha in files]
        """)


if __name__ == "__main__":
    unittest.main()
