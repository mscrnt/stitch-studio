"""Invented text/site/PDF imports, before native approval. No network or provider traffic."""
import time
import os
from pathlib import Path
import unittest

from app.conversion import service
from app.core.database import database
from app.main import app
from fastapi.testclient import TestClient
from project_scenarios import Household, new_id
import native_fixtures as F
from product_scenarios import HTML, Shop
from test_stitch_foundation import tiny_pdf


class Conversion(Household):
    def setUp(self):
        service._paused.clear()
        service.wake()

    def import_text(self, words=F.KNIT, auto=True):
        staged = self.ok(self.ana.post('/api/import/text', json={'text': words, 'title': 'Invented native import', 'format': 'plain'}))
        data = {'title': 'Invented native import', 'details': {}}
        if auto:
            data['native_import'] = True
        return self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json=data))['recipe_id']

    def wait(self, recipe, states=('review', 'choices', 'needs_source', 'failed')):
        for _ in range(300):
            row = self.ok(self.ana.get(f'/api/recipes/{recipe}/native-import'))['run']
            if row and row['state'] in states:
                return row
            time.sleep(.05)
        self.fail(f'conversion still {row}')

    def test_confirming_an_import_reads_and_parses_it_without_approval_or_a_browser_poll(self):
        recipe = self.import_text()
        run = self.wait(recipe)
        self.assertEqual(run['state'], 'review', run)
        self.assertEqual(run['settings']['craft'], 'knitting')
        self.assertTrue(run['extraction_id']); self.assertTrue(run['draft_id'])
        extracted = self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}/manifest"))
        self.assertEqual(extracted['extractor']['version'], '1.1')
        draft = self.ok(self.ana.get(f"/api/native-drafts/{run['draft_id']}/document"))
        self.assertEqual(draft['document']['schema'], 'stitch-native')
        self.assertEqual(draft['document']['review']['profile'], 'community-en/6')
        self.assertEqual(draft['document']['source']['file_sha256'],
                         self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}"))['source_sha256'])
        self.assertIsNone(run['approved_revision_id'])
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM pattern_revision_native WHERE revision_id IN '
                                          '(SELECT id FROM pattern_revisions WHERE recipe_id=?)', (recipe,)).fetchone()[0], 0)
        for client in (self.ben, self.admin):
            self.assertEqual(client.get(f'/api/recipes/{recipe}/native-import').status_code, 404)
        self.assertIn(TestClient(app).get(f'/api/recipes/{recipe}/native-import').status_code, (401,403))
        self.ok(self.ana.put(f'/api/recipes/{recipe}/text-version', json={'content_markdown': F.KNIT + '\nChanged source instructions.\n'}))
        self.assertEqual(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json={'operation_id': new_id()}).status_code, 409)
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{recipe}/native-import'))['run']['revision_id'], run['revision_id'])
        # A second, fully understood source keeps the original unresolved-knitting case intact
        # and exercises the joined approval -> primary result -> explicit project handoff.
        ready_recipe = self.import_text(F.ROUNDS)
        ready = self.wait(ready_recipe)
        self.assertEqual((ready['state'], ready['settings']['craft']), ('review', 'crochet'))
        finish_url = f'/api/recipes/{ready_recipe}/native-import/finish'
        asked = {'operation_id': new_id(), 'run': ready['id'], 'version': ready['version'], 'revision_id': ready['revision_id']}
        self.assertEqual(self.ana.post(finish_url, json=asked).status_code, 409)  # a source snapshot is not a reviewed conversion
        doc = self.ok(self.ana.get(f"/api/native-drafts/{ready['draft_id']}/document"))
        draft = doc['draft']
        self.assertTrue(doc['document']['summary']['approvable'])
        approved = self.ok(self.ana.post(f"/api/native-drafts/{draft['id']}/approve", json={
            'operation_id': new_id(), 'version': draft['version'], 'document_sha256': draft['document_sha256'],
            'source_revision_id': draft['revision_id'], 'manifest_sha256': draft['manifest_sha256'], 'source_reviewed': True}))
        unrelated = {**asked, 'operation_id': new_id(), 'revision_id': run['revision_id']}
        self.assertEqual(self.ana.post(finish_url, json=unrelated).status_code, 404)
        asked = {**asked, 'revision_id': approved['revision']['id']}
        used = self.ok(self.ana.post(finish_url, json=asked))['run']
        self.assertEqual(used['state'], 'approved')
        self.assertEqual(self.ok(self.ana.post(finish_url, json=asked))['run']['approved_revision_id'], approved['revision']['id'])
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{ready_recipe}'))['native_import']['approved_revision_id'], approved['revision']['id'])
        project = self.ok(self.ana.post('/api/projects', json={'creation_key': new_id(), 'recipe_id': ready_recipe, 'revision_id': approved['revision']['id']}))
        self.assertEqual(project['revision']['native']['sha256'], doc['document_sha256'])

    def test_ambiguous_craft_needs_a_choice_and_replays_do_not_create_more_work(self):
        recipe = self.import_text('An invented pattern.\n\nUse the specified tools and work each instruction carefully.\n')
        run = self.wait(recipe)
        self.assertEqual(run['state'], 'choices', run)
        self.assertIsNone(run['draft_id'])
        # Waiting for the person is not parsing time: coming back tomorrow must still work.
        with database(write=True) as conn:
            conn.execute("UPDATE native_import_runs SET started_at='2000-01-01T00:00:00+00:00' WHERE id=?", (run['id'],))
        body = {'operation_id': new_id(), 'run': run['id'], 'version': run['version'],
                'settings': {'craft': 'crochet', 'language': 'en', 'terminology': 'uk'}}
        first = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/choices', json=body))['run']
        self.assertEqual(self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/choices', json=body))['run']['id'], first['id'])
        later = self.wait(recipe)
        self.assertEqual(later['state'], 'review', later)
        self.assertEqual(later['settings']['terminology'], 'uk')
        result = self.ok(self.ana.get(f"/api/native-drafts/{later['draft_id']}/document"))['document']
        self.assertEqual((result['settings']['craft'], result['settings']['terminology']), ('crochet', 'uk'))
        self.assertEqual(result['review']['profile'], 'community-en/6')
        loaded = self.ok(self.ana.get(f"/api/native-drafts/{later['draft_id']}/document"))
        changed_profile = {**result['review']}
        changed_profile.pop('profile')
        url = f"/api/native-drafts/{later['draft_id']}/save"
        asked = {'operation_id': new_id(), 'base_version': loaded['version'], 'base_sha256': loaded['document_sha256'], 'review': changed_profile}
        self.assertEqual(self.ana.post(url, json=asked).status_code, 400)
        changed_terms = {**result['review'], 'settings': {**result['review']['settings'], 'terminology': 'us'}}
        self.ok(self.ana.post(url, json={**asked, 'operation_id': new_id(), 'review': changed_terms}))
        saved = self.ok(self.ana.get(f"/api/native-drafts/{later['draft_id']}/document"))['document']
        self.assertEqual((saved['review']['profile'], saved['settings']['terminology']), ('community-en/6', 'us'))
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM native_drafts WHERE recipe_id=?', (recipe,)).fetchone()[0], 1)

    def test_legacy_confirmation_stays_source_only_and_explicit_start_replays(self):
        recipe = self.import_text(auto=False)
        self.assertIsNone(self.ok(self.ana.get(f'/api/recipes/{recipe}/native-import'))['run'])
        service._paused.set()
        try:
            body = {'operation_id': new_id()}
            run = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json=body))['run']
            again = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json=body))['run']
            self.assertEqual(run['id'], again['id'])
            self.assertEqual(again['state'], 'queued')
            reused = {**body, 'run': run['id']}
            self.assertEqual(self.ana.post(f'/api/recipes/{recipe}/native-import/cancel', json=reused).status_code, 409)
            stopped = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/cancel', json={'operation_id': new_id(), 'run': run['id']}))['run']
            self.assertEqual(stopped['state'], 'cancelled')
            self.assertEqual(self.ana.get(f'/api/recipes/{recipe}').status_code, 200)
            with database(write=True) as conn:
                conn.execute("UPDATE native_import_runs SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", (run['id'],))
            self.assertIsNone(self.ok(self.ana.get(f'/api/recipes/{recipe}/native-import'))['run'])
            self.assertEqual(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json=body).status_code, 410)
            fresh = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json={'operation_id': new_id()}))['run']
            self.assertNotEqual(fresh['id'], run['id'])
            self.assertEqual(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json=body).status_code, 410)
            self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/cancel', json={'operation_id': new_id(), 'run': fresh['id']}))
        finally:
            service._paused.clear()

    def test_pdf_and_permitted_page_imports_bind_the_native_draft_to_the_chosen_source(self):
        # OCR belongs to local imports, even when provider assistance is disabled.
        self.assertEqual(len(self.ok(self.admin.get('/api/admin/ocr'))['languages']), 6)
        self.assertEqual(self.ana.get('/api/admin/ocr').status_code, 403)
        self.assertIn(TestClient(app).get('/api/admin/ocr').status_code, (401, 403))
        shop = Shop(self)
        shop.routes['shop.test/pebble'] = (200, HTML, ('<html><head><title>Invented Pebble</title></head><body>'
            '<nav>UNWANTED_MENU</nav><article><p>Materials: one ball of invented cotton yarn, a crochet hook, a tapestry needle and scissors.</p>'
            + ''.join('<p>' + line + '</p>' for line in F.ROUNDS.splitlines())
            + '</article><aside>UNWANTED_ADVERT</aside></body></html>').encode())
        pdf = tiny_pdf('US terms.', 'Magic ring.', 'Rnd 1: 6 sc in magic ring (6 sts).', 'Rnd 2: inc in each st around (12 sts).')
        for kind in ('pdf', 'page'):
            with self.subTest(kind=kind):
                staged = self.ok(self.ana.post('/api/import/upload-group', data={'group_name': 'Invented PDF'},
                                              files=[('files', ('invented.pdf', pdf, 'application/pdf'))])) if kind == 'pdf' else self.ok(
                                                  self.ana.post('/api/import/link', json={'url': 'https://shop.test/pebble'}))
                self.assertIn('recipe_id', staged, staged)
                recipe = self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Invented '+kind, 'native_import': True}))['recipe_id']
                run = self.wait(recipe)
                self.assertEqual(run['state'], 'review', run)
                source = self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}"))
                self.assertEqual(source['kind'], 'pdf' if kind == 'pdf' else 'text')
                doc = self.ok(self.ana.get(f"/api/native-drafts/{run['draft_id']}/document"))['document']
                self.assertEqual(doc['source']['file_sha256'], source['source_sha256'])
                self.assertIsNone(run['approved_revision_id'])
                if kind == 'page':
                    extracted = '\n'.join(region['text'] for region in doc['source']['regions'])
                    self.assertIn('magic ring', extracted.lower())
                    self.assertNotIn('UNWANTED_', extracted)
                    self.assertEqual(len(shop.asked), 1, 'import follows no page assets or advertisements')
        if os.environ.get('STITCH_TEST_OCR_MODELS'):
            from app.ocr import models
            from extraction_fixtures import ocr_pattern
            models.install('en', source=Path(os.environ['STITCH_TEST_OCR_MODELS']) / 'eng.traineddata')
            scan, _words = ocr_pattern()
            staged = self.ok(self.ana.post('/api/import/upload-group', data={'group_name': 'Invented scan'},
                                          files=[('files', ('scan.pdf', scan, 'application/pdf'))]))
            recipe = self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Invented scan', 'native_import': True}))['recipe_id']
            run = self.wait(recipe)
            self.assertEqual(run['state'], 'review', run)
            source = self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}/manifest"))
            self.assertEqual(source['extractor']['version'], '1.2-en')
            self.assertEqual(source['pages'][0]['ocr']['model_sha256'], models.PACKS['en']['sha256'])
            loaded = self.ok(self.ana.get(f"/api/native-drafts/{run['draft_id']}/document"))
            self.assertIn('reading_order_uncertain', [item['code'] for item in loaded['document']['diagnostics']])
            self.assertFalse(loaded['document']['summary']['approvable'])
            draft = loaded['draft']
            refused = self.ana.post(f"/api/native-drafts/{draft['id']}/approve", json={
                'operation_id': new_id(), 'version': draft['version'], 'document_sha256': draft['document_sha256'],
                'source_revision_id': draft['revision_id'], 'manifest_sha256': draft['manifest_sha256'], 'source_reviewed': True})
            self.assertEqual(refused.status_code, 409, refused.text)
            models.checked('en').unlink()
            self.assertEqual(self.ok(self.ana.get(f"/api/native-drafts/{run['draft_id']}/document"))['document_sha256'],
                             loaded['document_sha256'], 'stored OCR/native bytes stay readable without the installed model')


if __name__ == '__main__':
    unittest.main(verbosity=2)
