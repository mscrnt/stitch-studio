"""Chart reader rules, API checks and the preserving schema-21 boundary."""
import copy
import hashlib
import json
import unittest
import sqlite3
from contextlib import closing

import chart_fixtures as F
import chart_review as R
from app.charts import document, places
from test_projects import BACKEND, REBUILT, StorageCase, as_upgraded


def example():
    data, meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200)
    found = R.detected(data, 'application/pdf', meta['region'], meta['legend_region'])
    review = R.complete(found, F.PALETTE_A)
    review['sizes'] = {'set': ['S', 'M', 'L'], 'applies': 'all'}
    text = found['texts'][0]['id']
    review['repeats'] = [
        {'id': 'r1', 'axis': 'vertical', 'columns': [1, 8], 'rows': [1, 2], 'times': {'per_size': [0, 2, None]}, 'order': 2, 'within': None, 'text': text},
        {'id': 'r2', 'axis': 'horizontal', 'columns': [2, 3], 'rows': [1, 1], 'times': {'count': 3}, 'order': 1, 'within': 'r1', 'text': text},
    ]
    doc = R.derived(found, review)
    document.validate(doc)
    assert doc['summary']['approvable'], doc['diagnostics']
    return doc


class Places(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = example()
        cls.sha = hashlib.sha256(document.encode(cls.doc)).hexdigest()
        cls.index = places.Document(cls.sha, cls.doc)

    def test_turns_zero_unknown_and_exact_paths(self):
        value = {'v': 1, 'document': self.sha, 'size': 1, 'row': 1, 'column': 2,
                 'repeats': [{'id': 'r1', 'turn': 1}, {'id': 'r2', 'turn': 2}]}
        self.assertEqual(places.read(places.check(self.index, value, 'bookmark')), value)
        self.assertFalse(self.index.working(0, 1, 2))
        self.assertTrue(self.index.working(0, 3, 2))
        unknown = copy.deepcopy(value); unknown['size'] = 2; unknown['repeats'][0]['turn'] = 998
        self.assertEqual(places.read(places.check(self.index, unknown, 'bookmark')), unknown)
        for patch in ({'size': 0}, {'v': True}, {'column': 0}, {'row': 7}, {'size': 3}, {'repeats': []}, {'document': 'a' * 64}):
            with self.subTest(patch=patch), self.assertRaises(places.Invalid):
                places.check(self.index, {**value, **patch}, 'bookmark')
        unknown['repeats'][0]['turn'] = 999
        with self.assertRaises(places.Invalid): places.check(self.index, unknown, 'bookmark')

    def test_shared_device_fixture(self):
        path = BACKEND / 'tests' / 'fixtures' / 'charts' / 'reader.json'
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(saved, self.doc)


class Scenarios(StorageCase):
    def test_chart_reading_scenarios(self):
        result = self.python(str(BACKEND / 'tests' / 'chart_reading_scenarios.py'))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Ran 4 tests', result.stderr)

    def test_schema_21_preserves_every_old_value_and_rolls_back_failures(self):
        self.run_step(TWENTY_ONE)
        before, files = self.everything(), self.library_files()
        for failure in ('migration', 'crash'):
            self.fail_to_start(failure, 'v0022_chart_reading')
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        for table, old in before[1].items():
            if table in ('schema_migrations', 'sessions', 'pattern_search'):
                continue
            if old:
                self.assertEqual([{key: row[key] for key in old[0]} for row in after[table]], old, table)
            else:
                self.assertEqual(after[table], old, table)
        for table in ('project_positions', 'project_cues', 'project_bookmarks'):
            self.assertTrue(after[table])
            self.assertEqual({row['chart'] for row in after[table]}, {''})
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
            changed = {name for name, sql in {row[1]: row[3] for row in before[0]}.items()
                       if as_upgraded(name, sql) != conn.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()[0]}
            self.assertEqual(changed - REBUILT, {'project_positions', 'project_cues', 'project_bookmarks'})
        self.assertEqual(self.library_files(), files)

    def test_released_schema_21_is_unchanged(self):
        path = BACKEND / 'app' / 'db' / 'versions' / 'v0021_charts'
        self.assertEqual(hashlib.sha256(path.with_suffix('.sql').read_bytes() + b'\0' + path.with_suffix('.py').read_bytes()).hexdigest(),
                         '6b4f97f04e644b90968ae100f1a99b9175fc630adb79f47e2a00bd0357892198')


TWENTY_ONE = '''
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:21]
upgrade.available = lambda: earlier
from app.projects import service as projects
from app.native import places
def old_position(conn, project_id):
    row = dict(conn.execute('SELECT source,page,page_offset,scroll_y,zoom,section,cue,native,revision FROM project_positions WHERE project_id=?', (project_id,)).fetchone())
    return {**row, 'native': places.read(row['native'])}
projects._position = old_position
from chart_scenarios import Charts
from app.core.database import database
Charts.setUpClass()
h = Charts('runTest'); h.setUp()
recipe, revision, _asset = h.chart_pattern()
_draft, approved = h.approved(recipe, revision)
project = h.project(recipe, revision_id=approved['id'])['id']
source = h.read(project)['revision']['sources'][0]['original']['id']
with database(write=True) as conn:
    conn.execute("INSERT INTO project_cues (project_id,id,label,body,position,source,asset,version,created_at,updated_at) VALUES (?,'cue-old','Step','Continue',1,'pdf',?,1,'2026-12-18','2026-12-18')", (project,source))
    conn.execute("INSERT INTO project_bookmarks (project_id,id,name,position,source,asset,version,created_at,updated_at) VALUES (?,'mark-old','My place',1,'pdf',?,1,'2026-12-18','2026-12-18')", (project,source))
'''
