"""The library: originals, text, search and exports, and the upgrade of a library from before they were recorded."""
import hashlib
import json
import textwrap
import unittest

from test_projects import BACKEND, FIXTURE, PRELUDE, StorageCase, as_upgraded

# What an upgrade after the one under test adds to an older table's rows: v0047 (ST-172) the Gravatar choice, off for
# everybody. (v0046's sign-in key is checked against the app's own fold and set aside by StorageCase.keys_checked.)
LATER = {"social_profiles": {"gravatar": 0, "avatar_style": "identicon"}}   # v0047 and v0048 (ST-183)
# SQLite writes an added column into the definition after the last column, before the table's own CHECK.
LAST_PROFILE_COLUMN = "updated_at    TEXT NOT NULL"
GRAVATAR = ", gravatar INTEGER NOT NULL DEFAULT 0 CHECK (gravatar IN (0, 1))"
AVATAR_STYLE = ", avatar_style TEXT NOT NULL DEFAULT 'identicon'\n  CHECK (avatar_style IN ('letter', 'identicon', 'retro', 'monsterid', 'robohash', 'wavatar'))"


def as_now(name, sql):
    """An older definition once today's upgrades ran: as_upgraded, and v0047's and v0048's columns in social_profiles."""
    sql = as_upgraded(name, sql)
    if name == "social_profiles" and "avatar_style" not in sql:
        last = LAST_PROFILE_COLUMN + (GRAVATAR if "gravatar" in sql else "")
        assert sql.count(last) == 1, sql
        return sql.replace(last, LAST_PROFILE_COLUMN + GRAVATAR + AVATAR_STYLE)
    return sql


class WebpageStructure(unittest.TestCase):
    def test_html_sections_survive_without_turning_heading_instructions_into_labels(self):
        from app.recipes import webpage
        from app.native import document
        import native_fixtures as nf

        html=b'''<article><h1>&#129526; Invented Tunisian crochet practice</h1>
          <h2>Starting chain</h2><p>Ch 5.</p><h2>Forward pass</h2>
          <h3>Row 1:</h3><!-- layout --><p>Pick up a loop in each chain, keeping each loop on the hook.</p>
          <p>Keep all loops on the hook while you finish this pass.</p>
          <h2>Return pass</h2><h3>Row 1: Yarn over and draw through one loop.</h3>
          <p>Then yarn over and draw through two loops until one loop remains.</p>
          <p><strong>Row 2 Forward Pass:</strong> Insert the hook through the next bar and pull up a loop.</p>
          <p><strong>Row 2 Return Pass:</strong> YO and draw through two loops until one remains.</p>
          <h2>Finishing</h2><p>Weave in all ends.</p>
          <h3>Bind Off</h3><p>Fasten off, then weave in the yarn tail.</p>
          <h2>Why does it curl?</h2><p>This is background for the practice piece.</p></article>'''
        page=webpage.read(html,'https://patterns.test/tutorial')
        self.assertEqual(page['outcome'],'text')
        content=page['content']
        self.assertIn('## Forward pass',content)
        self.assertIn('## Return pass',content)
        self.assertNotIn('# Row 1:',content)
        self.assertNotIn('# Yarn over',content)
        self.assertIn('Row 1: Pick up a loop',content)
        self.assertIn('### Row 2 Forward Pass:\n\nInsert',content)
        self.assertIn('### Bind Off\n\nFasten off',content)
        forward=next(s for s in page['sections'] if s['title']=='Forward pass')
        chosen=content[forward['start']:forward['end']]
        self.assertTrue(chosen.startswith('## Forward pass\n'))
        self.assertIn('keeping each loop on the hook',chosen)
        self.assertNotIn('Return pass',chosen)
        self.assertEqual(len(webpage.sections(''.join(f'## Part {i}\nbody\n' for i in range(201)))),0)
        self.assertEqual(webpage.sections('Body without headings.\n'),[])
        self.assertEqual(webpage.sections('# Whole page\n\nBody.\n'),[])
        source=nf.manifest_of(content);info=nf.info_of(source)
        review=document.empty_review('crochet','en','us',profile='community-en/7')
        made=document.derive(source,info,review)
        self.assertTrue({'Forward pass','Return pass','Row 2 Forward Pass:','Row 2 Return Pass:'} <= {s['title'] for s in made['sections']})
        stack=[i for s in made['sections'] for i in s['items']]
        self.assertEqual([i['from'] for i in stack if i['type']=='row'],[1,1])
        while stack:
            item=stack.pop();stack.extend(item.get('clauses',[])+item.get('body',[]))
            if item['type'] in ('unknown','prose'):
                from app.native.wording import work_hint
                review['classifications'].append({'id':f'w{len(review["classifications"])}','target':item['id'],
                    'target_sha256':document._sha(item['text']),'as':'work' if item['type']=='unknown' or work_hint(item['text']) else 'prose',
                    'reason':None,'note':'Keep these exact source words; no stitch calculation.'})
        native=document.derive(source,info,review);document.validate(native,source,info)
        self.assertTrue(native['summary']['approvable'],native['diagnostics'])
        row=next(i for s in native['sections'] for i in s['items'] if i['type']=='row')
        self.assertEqual(row['computed'],[None])
        self.assertIn('keeping each loop on the hook',' '.join(c.get('text','') for c in row['clauses']))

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
    def test_v34_upgrade_keeps_every_row_and_file_and_adds_empty_private_folders_and_post_links(self):
        previous=BACKEND/'app/db/versions/v0034_import_guide'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes()+b'\0'+previous.with_suffix('.py').read_bytes()).hexdigest(),
                         '5ef1042b79719171ef6cbbdf708c1ca9da0325df073f51ff96a95d54375f3e0d')
        seeded=self.python('-c','from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:34]\n'+PRELUDE+"""
owner=setup()
from app.core.database import database
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier personal pattern','format':'plain'}).json()
made=owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier personal pattern'})
assert made.status_code==200,made.text
with database(write=True) as conn:conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0035_pattern_folders')
            self.assertEqual(self.everything(),before)
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        for table in ('pattern_folders','pattern_folder_members','social_post_patterns'):self.assertEqual(after[table],[])
        self.assertEqual(after['schema_migrations'][:34],before[1]['schema_migrations'])
        self.assertEqual(self.library_files(),files)

    def assert_rows_kept(self, after, before):
        """Every older row is still there exactly, column by column; a column a later upgrade added holds exactly its value."""
        for table, rows in before.items():
            if table != 'schema_migrations':
                for row in rows:
                    self.assertFalse(set(LATER.get(table, {})) & set(row), table)
                self.assertEqual(after[table], [{**row, **LATER.get(table, {})} for row in rows], table)

    def test_v39_upgrade_adds_only_empty_private_pattern_notes_and_keeps_project_notes(self):
        previous = BACKEND / 'app/db/versions/v0039_ravelry_discovery'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes() + b'\0' + previous.with_suffix('.py').read_bytes()).hexdigest(),
                         '05f9a06c047070c9829f24d65e8ca6bac93aca16308fc82f4ebfe4729de3c9b9')
        seeded = self.python('-c', 'from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:39]\n' + PRELUDE + """
owner=setup()
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier noted pattern','format':'plain'}).json()
made=owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier noted pattern'})
assert made.status_code==200,made.text
started=owner.post('/api/projects',json={'recipe_id':made.json()['recipe_id'],'creation_key':'notes-upgrade'})
assert started.status_code==200,started.text
written=owner.put(f"/api/projects/{started.json()['id']}/notes",json={'base_revision':0,'body':'Earlier project words'})
assert written.status_code==200,written.text
""")
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)
        before, files = self.everything(), self.library_files()
        self.assertEqual([row['body'] for row in before[1]['project_notes']], ['Earlier project words'])
        for failure in ('migration', 'crash'):
            self.fail_to_start(failure, 'v0040_pattern_notes')
            self.assertEqual((self.everything(), self.library_files()), (before, files))
        self.start()
        after = self.upgraded(before[1])
        self.assert_rows_kept(after, before[1])
        self.assertEqual(after['pattern_notes'], [])   # nobody had any, and nobody gets any without writing one
        self.assertEqual(after['schema_migrations'][:39], before[1]['schema_migrations'])
        self.assertEqual(json.loads(after['schema_migrations'][39]['report_json']), {'pattern_notes': 0, 'project_notes_kept': 1})
        self.assertEqual(self.library_files(), files)

    def test_v40_upgrade_adds_only_empty_project_patterns_and_keeps_every_project(self):
        previous = BACKEND / 'app/db/versions/v0040_pattern_notes'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes() + b'\0' + previous.with_suffix('.py').read_bytes()).hexdigest(),
                         'd4bec587a5f3b2cf61ac58d2266a775bcc9028a27974f427f0f3fbc26c1f63f0')
        seeded = self.python('-c', 'from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:40]\n' + PRELUDE + """
owner=setup()
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier project pattern','format':'plain'}).json()
made=owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier project pattern'})
assert made.status_code==200,made.text
started=owner.post('/api/projects',json={'recipe_id':made.json()['recipe_id'],'creation_key':'patterns-upgrade'})
assert started.status_code==200,started.text
for path,body in (('notes',{'base_revision':0,'body':'Earlier words'}),('position',{'base_revision':0,'source':'text','scroll_y':40})):
    written=owner.put(f"/api/projects/{started.json()['id']}/{path}",json=body)
    assert written.status_code==200,written.text
""")
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)
        before, files = self.everything(), self.library_files()
        self.assertEqual(len(before[1]['project_sessions']), 1)
        for failure in ('migration', 'crash'):
            self.fail_to_start(failure, 'v0041_project_patterns')
            self.assertEqual((self.everything(), self.library_files()), (before, files))
        self.start()
        after = self.upgraded(before[1])
        self.assert_rows_kept(after, before[1])
        self.assertEqual((after['project_patterns'], after['project_pattern_positions']), ([], []))
        self.assertEqual(after['schema_migrations'][:40], before[1]['schema_migrations'])
        self.assertEqual(json.loads(after['schema_migrations'][40]['report_json']), {'project_patterns': 0, 'projects_kept': 1, 'positions_kept': 1})
        self.assertEqual(self.library_files(), files)

    def test_v44_upgrade_adds_only_empty_ravelry_imports_and_keeps_every_pattern_and_connection(self):
        """ST-169's v45 on a library of the version before it: every row and file stays, the two new tables start empty,
        and an upgrade that fails or stops at v45 leaves the version-44 library exactly as it was."""
        for name, digest in (('v0044_library_start', 'd90af084c2bd7bc4e84d1e1d05bc38abb81c6c3c139b3240336276aaa01281d6'),
                             ('v0045_ravelry_library_imports', 'f2627be5ee6a870df0f1b2e56ca8d8350f75e801cf2c7121358eab2eb6a918c9')):
            source = BACKEND / 'app/db/versions' / name
            self.assertEqual(hashlib.sha256(source.with_suffix('.sql').read_bytes() + b'\0' + source.with_suffix('.py').read_bytes()).hexdigest(),
                             digest, name)
        seeded = self.python('-c', 'from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:44]\n' + PRELUDE + """
import os
owner=setup()
uploaded=owner.post('/api/recipes',data={'title':'Earlier uploaded pattern'},files=[('files',('earlier.pdf',os.environ['PDF'].encode('latin-1'),'application/pdf'))])
assert uploaded.status_code==200,uploaded.text
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier typed pattern','format':'plain'}).json()
made=owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier typed pattern'})
assert made.status_code==200,made.text
started=owner.post('/api/projects',json={'recipe_id':made.json()['recipe_id'],'creation_key':'ravelry-upgrade'})
assert started.status_code==200,started.text
written=owner.put(f"/api/projects/{started.json()['id']}/notes",json={'base_revision':0,'body':'Earlier project words'})
assert written.status_code==200,written.text
from app.core.database import database
with database(write=True) as conn:
    user=conn.execute('SELECT id FROM users').fetchone()[0]
    conn.execute("INSERT INTO ravelry_connections (user_id,purpose,connection_id,generation,status,ravelry_user_id,ravelry_username,"
                 "access_token,refresh_token,expires_at,scope,connected_at) VALUES (?,'normal','invented-connection-44',1,'connected',4242,"
                 "'invented_ravelry_ana','invented-sealed-access','invented-sealed-refresh',4102444800,'offline_access','2026-12-01T10:00:00')",(user,))
    conn.execute("INSERT INTO ravelry_member_waits VALUES ('invented-connection-44', 4102444800)")
    conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)
        before, files = self.everything(), self.library_files()
        self.assertEqual(len(before[1]['schema_migrations']), 44)
        self.assertEqual([len(before[1][table]) for table in ('ravelry_connections', 'ravelry_member_waits', 'project_notes')], [1, 1, 1])
        self.assertEqual(sum(1 for row in before[1]['recipes'] if row['file_type'] == 'pdf'), 1)
        self.assertFalse({'ravelry_library_imports', 'pattern_provider_origins'} & set(before[1]))
        for failure in ('migration', 'crash'):
            self.fail_to_start(failure, 'v0045_ravelry_library_imports')
            self.assertEqual((self.everything(), self.library_files()), (before, files), failure)
        self.start()
        after = self.upgraded(before[1])
        self.assert_rows_kept(after, before[1])
        self.assertEqual((after['ravelry_library_imports'], after['pattern_provider_origins']), ([], []))
        self.assertEqual(after['schema_migrations'][:44], before[1]['schema_migrations'])
        self.assertEqual(json.loads(after['schema_migrations'][44]['report_json']), {'ravelry_connections': 1, 'imports': 0, 'origins': 0})
        schema = set(self.everything()[0])
        earlier = {(kind, name, table, as_now(name, sql) if sql else sql) for kind, name, table, sql in before[0]}   # v0046 users, v0047 social_profiles
        self.assertTrue(earlier <= schema, 'every earlier table, index and trigger stays as it was defined')
        self.assertEqual(self.library_files(), files)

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
