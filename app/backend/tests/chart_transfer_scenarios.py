"""Sharing frozen chart material and making independent copies. Invented patterns only."""
import json
import unittest
from unittest import mock

from chart_scenarios import Charts
from project_scenarios import new_id
from app.charts import passing, transfer
from app.core.database import database
from app.publishing import rights
import native_fixtures as nf


class Passing(Charts):
    def setUp(self):
        super().setUp()
        from app.sharing import names
        with names._lock:
            names._tried.clear()  # each independent scenario gets its own lookup window
        for client, name in ((self.ana, 'ana.charts'), (self.ben, 'ben.charts')):
            self.ok(client.put('/api/sharing/name', json={'name': name}))

    def chart_share(self, copy=True):
        recipe, source, asset = self.chart_pattern()
        draft = self.drafted(recipe, source, asset)
        review = self.reviewed(draft); review['notes'] = 'PRIVATE chart note'
        draft = self.ok(self.save(draft, review))
        revision = self.ok(self.approve(draft))['revision']
        private = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions/{revision['id']}/charts"))['items'][0]
        body = {'kind': 'pattern', 'id': recipe, 'recipient': 'ben.charts', 'basis': 'own_work',
                'rights': {'copy': copy, 'derive': copy, 'republish': copy}, 'charts': [{'revision': revision['id'], 'position': 0}]}
        preview = self.ok(self.ana.post('/api/sharing/preview', json=body))
        self.assertEqual(preview['shown']['charts'][0]['document']['schema'], transfer.SCHEMA)
        self.assertNotIn('PRIVATE chart note', json.dumps(preview['shown']))
        self.assertNotIn(private['sha256'], json.dumps(preview['shown']))
        asked = {**body, 'operation_id': new_id(), 'expect': preview['expect']}
        made = self.ok(self.ana.post('/api/shares', json=asked))
        return recipe, revision, private, body, preview, asked, made['share']['id']

    def test_frozen_chart_and_conditional_reads_end_with_the_grant(self):
        _recipe, _revision, private, _body, preview, asked, share = self.chart_share()
        with mock.patch('app.charts.passing.make', side_effect=AssertionError('replay prepared material again')):
            self.assertFalse(self.ok(self.ana.post('/api/shares', json=asked))['created'])
        detail = self.ok(self.ben.get(f'/api/shared/{share}'))
        self.assertEqual(detail['charts'][0]['sha256'], preview['shown']['charts'][0]['sha256'])
        self.assertNotIn(private['sha256'], json.dumps(detail))
        url = f'/api/shared/{share}/charts/0'
        data = self.ben.get(url); self.assertEqual(data.status_code, 200, data.text)
        self.assertNotIn('PRIVATE', data.text)
        for path in (url, url + '/preview'):
            response = self.ben.get(path); self.assertEqual(response.status_code, 200)
            self.assertEqual(self.ben.get(path, headers={'If-None-Match': response.headers['etag']}).status_code, 304)
            for other in (self.ana, self.admin): self.assertEqual(other.get(path).status_code, 404)
            self.assertIn(self.guest.get(path).status_code, (401, 403))
        self.ok(self.ana.post(f'/api/shares/{share}/end'))
        self.assertEqual(self.ben.get(url, headers={'If-None-Match': data.headers['etag']}).status_code, 404)

    def test_copy_is_independent_and_has_a_pinnable_received_revision(self):
        _recipe, _revision, _private, _body, _preview, _asked, share = self.chart_share()
        operation = {'operation_id': new_id()}
        copied = self.ok(self.ben.post(f'/api/shared/{share}/copy', json=operation))
        self.assertTrue(copied['content_revision_id'])
        project = self.project(copied['recipe_id'], client=self.ben, revision_id=copied['content_revision_id'])
        detail = self.ok(self.ben.get(f"/api/projects/{project['id']}"))
        chart = detail['revision']['charts'][0]
        self.assertEqual(chart['schema'], transfer.SCHEMA)
        self.assertIsNone(chart['approved_at'])
        self.ok(self.ana.post(f'/api/shares/{share}/end'))
        self.assertEqual(self.ben.get(f"/api/projects/{project['id']}/assets/{chart['file']['id']}").status_code, 200)
        again = self.ok(self.ben.post(f'/api/shared/{share}/copy', json=operation))
        self.assertEqual(again['content_revision_id'], copied['content_revision_id'])

    def test_view_only_and_public_fingerprint(self):
        _recipe, _revision, private, _body, preview, _asked, share = self.chart_share(copy=False)
        response = self.ben.post(f'/api/shared/{share}/copy', json={'operation_id': new_id()})
        self.assertEqual(response.status_code, 409)
        with database() as conn:
            grant = conn.execute('SELECT * FROM shares WHERE id=?', (share,)).fetchone()
            source = conn.execute('SELECT * FROM pattern_revisions WHERE id=?', (grant['revision_id'],)).fetchone()
            actual = rights.shared_fingerprint(conn, grant, source)
            self.assertEqual(actual, passing.fingerprint(source['fingerprint'], None, [preview['shown']['charts'][0]['sha256']]))
        self.assertNotEqual(actual, private['sha256'])

    def test_remix_community_review_adoption_and_report_keep_only_the_transfer(self):
        recipe, revision, private, _body, preview, _asked, share = self.chart_share()
        remixed = self.ok(self.ben.post('/api/remixes', json={'op_id': new_id(), 'source': {'share': share},
                          'title': 'Chart remix', 'credit': 'Invented maker', 'changes': 'New colour choices'}))
        self.assertTrue(remixed['content_revision_id'])
        # A report freezes the same recipient projection, including the JSON and its crop, without private review notes.
        report = self.ok(self.ben.post('/api/reports', json={'op_id': new_id(), 'kind': 'share', 'subject': share, 'reason': 'Invented report'}))
        with database() as conn:
            evidence = conn.execute('SELECT evidence_json FROM reports ORDER BY created_at DESC LIMIT 1').fetchone()[0]
            self.assertNotIn(private['sha256'], evidence)
            self.assertIn(preview['shown']['charts'][0]['sha256'], evidence)
        choices = {'recipe': recipe, 'credit': 'Invented contributor', 'summary': 'Invented chart pattern', 'craft': 'knitting', 'language': 'en',
                   'terms_name': 'Invented terms', 'terms': 'Credit the maker.', 'others_may': {'remix': True, 'publish': True},
                   'basis': 'own_work', 'charts': [{'revision': revision['id'], 'position': 0}]}
        looked = self.ok(self.ana.post('/api/publishing/preview', json=choices))
        asked = {**choices, 'op_id': new_id(), 'expect': looked['expect'], 'confirm': True}
        sent = self.ok(self.ana.post('/api/publishing/submissions', json=asked))['submission']
        url = f"/api/admin/submissions/{sent['id']}/charts/1/0"
        self.assertEqual(self.admin.get(url).status_code, 200)
        self.assertEqual(self.ben.get(url).status_code, 403)
        self.ok(self.admin.post(f"/api/admin/submissions/{sent['id']}/decision", json={
            'version': sent['version'], 'round': sent['round'], 'action': 'approve'}))
        entry = self.ok(self.ana.get(f"/api/publishing/submissions/{sent['id']}"))['entry_id']
        shown = self.ok(self.ben.get(f'/api/community/entries/{entry}'))
        self.assertEqual(shown['charts'][0]['sha256'], preview['shown']['charts'][0]['sha256'])
        route = f'/api/community/charts/0/{entry}'
        response = self.ben.get(route); self.assertEqual(response.status_code, 200, response.text)
        adopted = self.ok(self.ben.post('/api/community/adoptions', json={'operation_id': new_id(), 'entry_id': entry, 'version': shown['version']}))
        self.assertTrue(adopted['content_revision_id'])
        # Withdrawal is checked again before conditional reads; independent copies stay readable.
        self.ok(self.ana.post(f'/api/publishing/entries/withdraw/{entry}', json={'confirm': True}))
        self.assertEqual(self.ben.get(route, headers={'If-None-Match': response.headers['etag']}).status_code, 404)

    def test_written_and_chart_components_form_one_private_free_revision_and_survive_source_deletion(self):
        recipe, source, _asset = self.chart_pattern(text=nf.ROUNDS)
        written = self.written(recipe, source)
        _draft, carrier = self.approved(recipe, written['id'])
        body = {'kind': 'pattern', 'id': recipe, 'recipient': 'ben.charts', 'basis': 'own_work', 'rights': {'copy': True, 'republish': True, 'derive': True},
                'native': {'revision': carrier['id']}, 'charts': [{'revision': carrier['id'], 'position': 0}]}
        preview = self.ok(self.ana.post('/api/sharing/preview', json=body))
        share = self.ok(self.ana.post('/api/shares', json={**body, 'operation_id': new_id(), 'expect': preview['expect']}))['share']['id']
        copied = self.ok(self.ben.post(f'/api/shared/{share}/copy', json={'operation_id': new_id()}))
        self.assertEqual(copied['native_revision_id'], copied['content_revision_id'])
        with database() as conn:
            grant = conn.execute('SELECT * FROM shares WHERE id=?', (share,)).fetchone()
            source_row = conn.execute('SELECT * FROM pattern_revisions WHERE id=?', (source,)).fetchone()
            self.assertEqual(rights.shared_fingerprint(conn, grant, source_row), passing.fingerprint(source_row['fingerprint'],
                preview['shown']['native']['sha256'], [preview['shown']['charts'][0]['sha256']]))
        project = self.project(copied['recipe_id'], client=self.ben, revision_id=copied['content_revision_id'])
        self.assertTrue(project['revision']['native'])
        self.assertEqual(len(project['revision']['charts']), 1)
        # Re-sharing the received set prepares it from its received bytes, without the first person's private source rows.
        again = {**body, 'id': copied['recipe_id'], 'recipient': 'ana.charts', 'native': {'revision': copied['content_revision_id']},
                 'charts': [{'revision': copied['content_revision_id'], 'position': 0}]}
        again.pop('basis'); again.pop('rights')
        looked = self.ok(self.ben.post('/api/sharing/preview', json=again))
        self.assertEqual(looked['shown']['charts'][0]['sha256'], preview['shown']['charts'][0]['sha256'])
        self.ok(self.ana.delete(f'/api/recipes/{recipe}'))
        # Even the copy's own source-only revision may be removed; a project pinned to its carrier retains its components.
        self.assertEqual(self.ben.delete(f"/api/recipes/{copied['recipe_id']}").status_code, 409)  # own projects still block normal deletion
        # Exercise the internal retention path also used for legacy pins owned by another person.
        from app.projects import revisions
        ben_id = self.ok(self.ben.get('/api/auth/me'))['id']
        with revisions.SOURCE_LOCK, database(write=True) as conn:
            revisions.delete_pattern(conn, copied['recipe_id'], ben_id)
        detail = self.ok(self.ben.get(f"/api/projects/{project['id']}"))
        for item in (detail['revision']['native']['file'], detail['revision']['charts'][0]['file']):
            self.assertEqual(self.ben.get(f"/api/projects/{project['id']}/assets/{item['id']}").status_code, 200)

    def test_selection_is_owner_bound_and_a_changed_source_requires_a_new_preview(self):
        recipe, revision, _private, body, preview, asked, _share = self.chart_share()
        foreign, _source, _asset = self.chart_pattern(client=self.ben)
        self.assertEqual(self.ben.post('/api/sharing/preview', json={**body, 'id': foreign, 'recipient': 'ana.charts'}).status_code, 404)
        for bad in (True, -1, 12):
            response = self.ana.post('/api/sharing/preview', json={**body, 'charts': [{'revision': revision['id'], 'position': bad}]})
            self.assertEqual(response.status_code, 400)
        self.ok(self.ana.put(f'/api/recipes/{recipe}/text-version', json={'content_markdown': 'Changed source text'}))
        self.assertEqual(self.ana.post('/api/sharing/preview', json=body).status_code, 409)
        # A previously completed request still answers its original outcome without preparing or re-checking old files.
        self.assertFalse(self.ok(self.ana.post('/api/shares', json=asked))['created'])

    def test_account_state_is_checked_again_after_chart_preparation(self):
        _recipe, _revision, _private, body, _preview, _asked, _share = self.chart_share()
        user_id = self.ok(self.ana.get('/api/auth/me'))['id']
        prepare = passing.prepared
        def finished(selected):
            result = prepare(selected)
            with database(write=True) as conn:
                conn.execute('UPDATE users SET disabled_at=? WHERE id=?', ('2026-12-18T00:00:00Z', user_id))
            return result
        try:
            with mock.patch.object(passing, 'prepared', finished):
                self.assertIn(self.ana.post('/api/sharing/preview', json=body).status_code, (401, 403))
        finally:
            with database(write=True) as conn:
                conn.execute('UPDATE users SET disabled_at=NULL WHERE id=?', (user_id,))
            type(self).ana = self.sign_in('/api/auth/login', 'ana')


if __name__ == '__main__':
    suite = unittest.TestSuite(Passing(name) for name in Passing.__dict__ if name.startswith('test_'))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
