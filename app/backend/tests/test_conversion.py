"""The joined import workflow reads locally, preserves its source and never approves itself."""
import hashlib
import os
import unittest
from test_projects import BACKEND, PRELUDE, StorageCase
from test_admission import BACK_UP


class Conversion(StorageCase):
    def test_v35_upgrade_keeps_patterns_folders_and_files_and_adds_empty_author_receipts(self):
        previous=BACKEND/'app/db/versions/v0035_pattern_folders'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes()+b'\0'+previous.with_suffix('.py').read_bytes()).hexdigest(),
                         '9edb960e9e2311eda2b8a3c124e666fe733e95147d9c151fdba8e4c3075cac38')
        seeded=self.python('-c','from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:35]\n'+PRELUDE+"""
owner=setup()
from app.core.database import database
staged=owner.post('/api/import/text',json={'text':'My earlier pattern.','title':'Earlier private pattern','format':'plain'}).json()
assert owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier private pattern'}).status_code==200
folder=owner.post('/api/pattern-folders',json={'id':'old-folder','name':'Private makes'})
assert folder.status_code==200,folder.text
with database(write=True) as conn:conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0036_authored_patterns')
            self.assertEqual((self.everything(),self.library_files()),(before,files))
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        self.assertEqual(after['schema_migrations'][:35],before[1]['schema_migrations'])
        for table in ('pattern_authoring_requests','pattern_authored_versions'):self.assertEqual(after[table],[])
        self.assertEqual(self.library_files(),files)

    def test_v33_upgrade_preserves_existing_data_and_adds_only_empty_import_guides(self):
        seeded=self.python('-c','from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:33]\n'+PRELUDE+"""
owner=setup()
from app.core.database import database
from app.conversion import service
service._paused.set()
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier guided import','format':'plain'}).json()
assert owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier guided import'}).status_code==200
with database(write=True) as conn:conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0034_import_guide')
            self.assertEqual(self.everything(),before)
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        self.assertEqual(after['native_import_guides'],[])
        self.assertEqual(after['schema_migrations'][:33],before[1]['schema_migrations'])
        self.assertEqual(self.library_files(),files)

    def test_v32_upgrade_preserves_imports_and_adds_no_automatic_requests(self):
        seeded=self.python('-c','from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:32]\n'+PRELUDE+"""
owner=setup()
from app.conversion import service
from app.core.database import database
service._paused.set()
staged=owner.post('/api/import/text',json={'text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','title':'Earlier import','format':'plain'}).json()
made=owner.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Earlier import','native_import':True})
assert made.status_code==200,made.text
with database(write=True) as conn:
    conn.execute("UPDATE native_import_runs SET state='interrupted',failure_code='interrupted'")
    conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0033_automatic_import')
            self.assertEqual(self.everything(),before)
        self.start()
        after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        self.assertEqual(after['schema_migrations'][:32],before[1]['schema_migrations'])
        self.assertEqual(after['import_assistance_preferences'],[])
        self.assertEqual(after['native_import_assistance'],[])
        self.assertEqual(self.library_files(),files)

    def test_v28_upgrade_keeps_originals_and_existing_project_pins(self):
        previous = BACKEND / 'app/db/versions/v0028_ai_import_results'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes() + b'\0' + previous.with_suffix('.py').read_bytes()).hexdigest(),
                         'dd95f6f708e56dc1d064d754e173b5c703458788302f62b900c60911ebc30c66')
        seeded = self.python('-c', 'from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:28]\n' + PRELUDE + """
owner=setup()
from app.core.database import database
from test_stitch_foundation import tiny_pdf
recipe=owner.post('/api/recipes',data={'title':'Unchanged older pattern'},files=[('files',('old.pdf',tiny_pdf('Cast on 4 sts.'),'application/pdf'))]).json()['id']
assert owner.post('/api/projects',json={'recipe_id':recipe,'creation_key':'old-project'}).status_code==200
with database(write=True) as conn: conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode, 0, seeded.stdout + seeded.stderr)
        before, files = self.everything(), self.library_files()
        for failure in ('migration', 'crash'):
            self.fail_to_start(failure, 'v0029_image_readings')
            self.assertEqual(self.everything(), before)
            self.fail_to_start(failure, 'v0030_native_formats')
            self.assertEqual(self.everything(), before)  # both additive upgrades roll back together
        self.start()
        after = self.upgraded(before[1])
        for table, rows in before[1].items():
            if table != 'schema_migrations':
                self.assertEqual(after[table], rows, table)
        self.assertEqual(after['schema_migrations'][:28], before[1]['schema_migrations'])
        self.assertEqual(after['image_readings'], [])
        self.assertEqual(after['native_formats'], [])
        previous = BACKEND / 'app/db/versions/v0029_image_readings'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes()+b'\0'+previous.with_suffix('.py').read_bytes()).hexdigest(),
                         '827300ba29c72bc9a7c8ea5c40f37e01fb1e201c286d9f172229ba65f5c4ea24')
        self.assertEqual(self.library_files(), files)

    def test_local_import_scenarios(self):
        previous = BACKEND / 'app/db/versions/v0023_chart_transfer'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes() + b'\0' + previous.with_suffix('.py').read_bytes()).hexdigest(),
                         'beb16b8f4c5f01f18158e31d53afd21ca313779e3bfa662d56af6aedad379672')
        fixture = {'STITCH_TEST_OCR_MODELS': os.environ['STITCH_TEST_OCR_MODELS']} if os.environ.get('STITCH_TEST_OCR_MODELS') else {}
        result = self.python(str(BACKEND / 'tests/conversion_scenarios.py'), **fixture)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)

    def test_restart_and_restore_keep_the_source_but_do_not_restart_work(self):
        self.start("""
from app.conversion import service
from app.core.database import database
service._paused.set()
owner = setup()
staged = owner.post('/api/import/text', json={'text': 'Cast on 4 sts.\\nRow 1: k4 (4 sts).', 'title': 'Kept original', 'format': 'plain'}).json()
recipe = owner.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Kept original'}).json()['recipe_id']
made = owner.post(f'/api/recipes/{recipe}/native-import/start', json={'operation_id': 'restart-original'})
assert made.status_code == 200, made.text
assert made.json()['run']['state'] == 'queued'
""" + BACK_UP + """
with database() as conn:
    assert conn.execute('SELECT state FROM native_import_runs').fetchone()[0] == 'queued', 'a backup must not stop the live import'
""")
        files = self.library_files()
        self.start(REOPEN)
        self.assertEqual(self.library_files(), files)
        restored = self.root / 'restored'
        result = self.python('-m', 'app.cli', 'restore-backup', str(self.root / 'one.zip'), '--into', str(restored))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data, self.db = restored, restored / 'recipes.db'
        self.start(REOPEN)
        self.assertEqual(self.library_files(), files)


REOPEN = """
owner = sign_in(TestClient(app), 'owner')
recipes = owner.get('/api/recipes').json()['recipes']
assert len(recipes) == 1, recipes
recipe = recipes[0]['id']
run = owner.get(f'/api/recipes/{recipe}/native-import').json()['run']
assert run['state'] == 'interrupted', run
assert run['failure_code'] == 'interrupted'
assert run['extraction_id'] is None and run['draft_id'] is None
again = owner.post(f'/api/recipes/{recipe}/native-import/start', json={'operation_id': 'restart-original'})
assert again.status_code == 200 and again.json()['run']['id'] == run['id'], again.text
assert again.json()['run']['state'] == 'interrupted', 'an old retry must not restart work'
assert owner.get(f'/api/recipes/{recipe}').json()['title'] == 'Kept original'
"""
