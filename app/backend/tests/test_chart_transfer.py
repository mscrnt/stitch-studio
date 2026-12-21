"""Chart transfer is material with an explicit audience, never a private approval."""
import copy
import hashlib
import json
import unittest
import sqlite3
from contextlib import closing

from app.charts import document, transfer
from test_chart_reading import example
from test_projects import BACKEND, REBUILT, StorageCase, as_upgraded


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = example()
        review = copy.deepcopy(base['review'])
        review['notes'] = 'PRIVATE owner note'
        review['outdated'] = 2
        obs = base['detection']['observed'][-1]['id']
        review['cells'] = [{'row': 1, 'column': 1, 'observed': obs, 'note': 'PRIVATE correction reason'}]
        cls.private = document.derive(base['detection'], review, base['profile'])
        cls.passed = transfer.project(cls.private)

    def test_private_notes_and_approval_identity_do_not_go(self):
        before = document.encode(self.private)
        passed = transfer.project(self.private)
        self.assertEqual(transfer.validate(passed), passed)
        self.assertEqual(passed['derived']['cells'], self.private['derived']['cells'])
        self.assertEqual(passed['derived']['counts'], self.private['derived']['counts'])
        for key in ('rows', 'repeats', 'sizes', 'legend', 'construction', 'craft', 'terminology'):
            self.assertEqual(passed['review'][key], self.private['review'][key])

        self.assertNotIn(b'PRIVATE', transfer.encode(passed))
        self.assertNotIn(hashlib.sha256(before).hexdigest().encode(), transfer.encode(passed))
        self.assertEqual(before, document.encode(self.private))
        self.assertEqual(passed['provenance'], {'conversion': 'reviewed_before_transfer'})

    def test_received_device_fixture_is_exactly_the_server_projection(self):
        fixture = json.loads((BACKEND / 'tests/fixtures/charts/transfer.json').read_text(encoding='utf-8'))
        self.assertEqual(fixture, transfer.project(example()))

    def test_explanations_are_new_choices_and_repassing_does_not_need_the_private_source(self):
        chosen = transfer.project(self.private, {'1:1': 'The chosen correction for this audience'})
        self.assertIn('this audience', chosen['explanations']['1:1'])
        self.assertEqual(transfer.project(self.passed), self.passed)
        self.assertEqual(transfer.project(chosen)['explanations'], {})
        with self.assertRaises(document.Invalid): transfer.project(self.private, {'9:9': 'Not a correction'})

    def test_changed_shapes_counts_private_fields_and_forged_approval_are_refused(self):
        for change in (lambda d: d.update(private=True), lambda d: d['review'].update(notes='private'),
                       lambda d: d['review']['cells'][0].update(note='private'), lambda d: d['summary'].update(approvable=False),
                       lambda d: d['derived']['cells'][0].reverse(), lambda d: d['detection']['grid'].update(columns=999),
                       lambda d: d.update(provenance={'conversion': 'approved_by_me'}), lambda d: d.update(version=True)):
            changed = copy.deepcopy(self.passed); change(changed)
            with self.assertRaises(document.Invalid): transfer.validate(changed)
        unapproved = copy.deepcopy(self.private); unapproved['review']['grid'] = None
        unapproved = document.derive(unapproved['detection'], unapproved['review'], unapproved['profile'])
        with self.assertRaises(document.Invalid): transfer.project(unapproved)

    def test_private_note_changes_do_not_change_public_material(self):
        changed = copy.deepcopy(self.private['review']); changed['notes'] = 'Another private note'; changed['cells'][0]['note'] = 'Another private reason'
        other = document.derive(self.private['detection'], changed, self.private['profile'])
        self.assertNotEqual(document.encode(other), document.encode(self.private))
        self.assertEqual(transfer.encode(transfer.project(other)), transfer.encode(self.passed))


class Scenarios(StorageCase):
    def test_released_version_22_is_unchanged(self):
        path = BACKEND / 'app' / 'db' / 'versions' / 'v0022_chart_reading'
        self.assertEqual(hashlib.sha256(path.with_suffix('.sql').read_bytes() + b'\0' + path.with_suffix('.py').read_bytes()).hexdigest(),
                         '6261db763f60173d10430dfa982789414d4d11d333816e5e4b360ebc4283aff2')

    def test_chart_transfer_scenarios(self):
        result = self.python(str(BACKEND / 'tests' / 'chart_transfer_scenarios.py'))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('Ran 0 tests', result.stderr)

    def test_version_22_rows_files_and_schema_are_preserved_and_failed_upgrades_roll_back(self):
        self.run_step(VERSION_22)
        before, files = self.everything(), self.library_files()
        for failure in ('migration', 'crash'):
            self.fail_to_start(failure, 'v0023_chart_transfer')
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        for table, rows in before[1].items():
            if table not in ('schema_migrations', 'sessions', 'pattern_search'):
                self.assertEqual(after[table], rows, table)
        with closing(sqlite3.connect(self.db)) as conn:
            for row in before[0]:
                if row[1] not in REBUILT:
                    self.assertEqual(conn.execute('SELECT sql FROM sqlite_master WHERE name=?', (row[1],)).fetchone()[0], as_upgraded(row[1], row[3]), row[1])
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
        for table in ('chart_projections', 'share_charts', 'pattern_revision_chart_received', 'submission_round_charts', 'community_version_charts'):
            self.assertEqual(after[table], [], table)
        self.assertEqual(self.library_files(), files)

    def test_shared_chart_and_independent_copy_restore_without_web_imports(self):
        facts = json.loads(self.run_step(TRANSFERRED).splitlines()[-1])
        volume = self.root / 'empty volume'
        volume.mkdir()
        alone = self.python('-c', "import os,sys; os.environ['KNITTING_DATA_DIR']=sys.argv[1]; from app import cli; sys.exit(cli.main(['restore-backup',sys.argv[2]]))", str(volume), facts['archive'])
        self.assertEqual(alone.returncode, 0, alone.stdout + alone.stderr)
        with closing(sqlite3.connect(volume / 'recipes.db')) as conn:
            self.assertEqual(conn.execute('SELECT transfer_sha256 FROM share_charts').fetchall(), [(facts['sha256'],)])
            self.assertEqual(conn.execute('SELECT transfer_sha256 FROM pattern_revision_chart_received').fetchall(), [(facts['sha256'],)])
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
        for sha in facts['files']:
            self.assertTrue((volume / 'revisions' / 'blobs' / sha[:2] / sha).is_file(), sha)


VERSION_22 = '''
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:22]
upgrade.available = lambda: earlier
from chart_scenarios import Charts
Charts.setUpClass()
h=Charts('runTest'); h.setUp()
recipe, source, asset = h.chart_pattern()
_draft, approved = h.approved(recipe, source)
h.project(recipe, revision_id=approved['id'])
'''

TRANSFERRED = '''
import json
from chart_transfer_scenarios import Passing
from app.backups import service as backups
from app.core.database import database
from project_scenarios import new_id
Passing.setUpClass()
h=Passing('runTest'); h.setUp()
recipe, revision, private, body, preview, asked, share = h.chart_share()
copy = h.ok(h.ben.post(f'/api/shared/{share}/copy', json={'operation_id':new_id()}))
h.project(copy['recipe_id'], client=h.ben, revision_id=copy['content_revision_id'])
run = backups._begin('manual', None)
assert backups._run(run) == 'succeeded'
with database() as conn:
    row = conn.execute('SELECT * FROM chart_projections').fetchone()
    files = [row['sha256'], row['preview_sha256'], row['file_sha256']]
print(json.dumps({'archive':str(backups.FOLDER / run['file_name']), 'sha256':row['sha256'], 'files':files}))
'''
