"""Invented text/site/PDF imports, before native approval. No network or provider traffic."""
import time
import copy
import hashlib
import io
import zipfile
import threading
from unittest import mock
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

    def test_authoring_uses_exact_written_sections_without_ai_and_replays_never_recreate_a_deleted_pattern(self):
        body={'operation_id':new_id(),'title':'My own wool swatch','description':'A small pattern I wrote.',
              'craft':'crochet','terminology':'us','sizes':['S','M','L'],
              'details':{'designer':'Invented author','materials':'Soft wool','hook_sizes':'4 mm'},
              'sections':[{'title':'Body','text':'Ch 4.\nWork into the ring.\n\nRepeat until it fits comfortably.'},
                          {'title':'Finishing','text':'Sew the edge neatly. Keep the bow loose.'}]}
        with mock.patch.object(service.automatic,'enrol',side_effect=AssertionError('Authored patterns need no AI')):
            made=self.ok(self.ana.post('/api/pattern-authoring',json=body))
        recipe=made['recipe_id'];run=self.wait(recipe,('approved','failed','review'))
        self.assertEqual(run['state'],'approved',run)
        self.assertEqual(self.ok(self.ana.post('/api/pattern-authoring',json=body))['recipe_id'],recipe)
        self.assertEqual(self.ana.post('/api/pattern-authoring',json={**body,'title':'A changed request'}).status_code,409)
        for client in (self.ben,self.admin):self.assertEqual(client.get('/api/pattern-authoring/'+made['id']).status_code,404)
        self.assertIn(TestClient(app).get('/api/pattern-authoring/'+made['id']).status_code,(401,403))
        self.assertEqual(self.rows('SELECT COUNT(*) FROM native_import_assistance WHERE run_id=?',run['id'])[0][0],0)
        project=self.ok(self.ana.post('/api/projects',json={'recipe_id':recipe,'revision_id':run['approved_revision_id'],'creation_key':new_id()}))
        response=self.ana.get(f"/api/projects/{project['id']}/native");self.assertEqual(response.status_code,200)
        native=response.json();nodes=[node for section in native['sections'] for node in section['items']]
        self.assertEqual([node['text'] for node in nodes if node['type']=='work'],
                         ['Ch 4.\nWork into the ring.','Repeat until it fits comfortably.','Sew the edge neatly. Keep the bow loose.'])
        self.assertEqual([item['label'] for item in native['sizes']['labels']],['S','M','L'])
        self.assertEqual(native['summary']['blocking'],0)
        self.assertTrue(project['revision']['native']['authored'])
        self.assertEqual(project['revision']['native']['details']['materials'],'Soft wool')
        self.assertEqual(self.ok(self.ana.get('/api/recipes/'+recipe))['details']['designer'],'Invented author')
        self.ok(self.ana.request('DELETE','/api/recipes/'+recipe,json={'keep_projects':True}))
        self.assertEqual(self.ana.post('/api/pattern-authoring',json=body).status_code,410)
        self.assertEqual(self.ana.get(f"/api/projects/{project['id']}/native").content,response.content)
        self.assertEqual(self.rows('SELECT recipe_id,plan_json FROM pattern_authoring_requests WHERE id=?',made['id']),[(None,'[]')])

    def test_authoring_never_approves_over_later_source_edits(self):
        service._paused.set()
        try:
            body={'operation_id':new_id(),'title':'A written pattern','craft':'knitting','terminology':'unknown',
                  'sections':[{'title':'Body','text':'Cast on 4 sts. Then knit until the piece fits.'}]}
            made=self.ok(self.ana.post('/api/pattern-authoring',json=body));recipe=made['recipe_id']
            current=self.ok(self.ana.get(f'/api/recipes/{recipe}/text-version'))
            self.ok(self.ana.put(f'/api/recipes/{recipe}/text-version',json={'content_markdown':'My newer private instructions.',
                         'format_version':'plain','base_updated_at':current.get('updated_at') or ''}))
        finally:
            service._paused.clear();service.wake()
        run=self.wait(recipe,('approved','failed'))
        self.assertEqual((run['state'],run['failure_code']),('failed','author_source_changed'))
        self.assertEqual(self.rows('SELECT COUNT(*) FROM pattern_revision_native n JOIN pattern_revisions r ON r.id=n.revision_id WHERE r.recipe_id=?',recipe)[0][0],0)
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{recipe}/text-version'))['content_markdown'],'My newer private instructions.')

    def test_interrupted_authoring_retries_once_without_ai_or_another_pattern(self):
        service._paused.set()
        try:
            body={'operation_id':new_id(),'title':'Interrupted author','craft':'knitting',
                  'sections':[{'title':'Body','text':'Knit a soft square.\n\nSew the edges.'}]}
            made=self.ok(self.ana.post('/api/pattern-authoring',json=body))
            from app.conversion import stored
            with database(write=True) as conn:stored.interrupt(conn)
            retry={'operation_id':new_id()}
            for client in (self.ben,self.admin):
                self.assertEqual(client.post('/api/pattern-authoring/'+made['id']+'/retry',json=retry).status_code,404)
            with mock.patch.object(service.automatic,'enrol',side_effect=AssertionError('No AI for own words')):
                again=self.ok(self.ana.post('/api/pattern-authoring/'+made['id']+'/retry',json=retry))
                replay=self.ok(self.ana.post('/api/pattern-authoring/'+made['id']+'/retry',json=retry))
            self.assertEqual(again,replay)
            self.assertNotEqual(again['run']['id'],made['run']['id'])
            self.assertEqual(again['recipe_id'],made['recipe_id'])
        finally:service._paused.clear();service.wake()
        done=self.wait(made['recipe_id'],('approved','failed'))
        self.assertEqual(done['state'],'approved',done)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM pattern_authoring_requests WHERE id=?',made['id']),[(1,)])

    def test_confirming_an_import_reads_and_parses_it_without_approval_or_a_browser_poll(self):
        recipe = self.import_text()
        run = self.wait(recipe)
        self.assertEqual(run['state'], 'review', run)
        self.assertEqual(run['settings']['craft'], 'knitting')
        self.assertTrue(run['extraction_id']); self.assertTrue(run['draft_id'])
        extracted = self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}/manifest"))
        self.assertEqual(extracted['extractor']['version'], '1.5')
        draft = self.ok(self.ana.get(f"/api/native-drafts/{run['draft_id']}/document"))
        self.assertEqual(draft['document']['schema'], 'stitch-native')
        self.assertEqual(draft['document']['review']['profile'], 'community-en/12')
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

    def test_optional_steps_read_the_edited_copy_and_keep_pdf_pictures_and_existing_project_pins(self):
        recipe=self.pattern(('original.pdf',tiny_pdf('Cast on 4 sts. Row 1: k4 (4 sts).'),'application/pdf'),client=self.ana)
        project=self.ok(self.ana.post('/api/projects',json={'recipe_id':recipe,'creation_key':new_id()}))
        self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start',json={'operation_id':new_id()}));old=self.wait(recipe)
        before=self.rows('SELECT sha256 FROM pattern_revision_assets WHERE revision_id=? AND role=\'pdf\'',project['revision_id'])
        current=self.ok(self.ana.get(f'/api/recipes/{recipe}/text-version'))
        saved=self.ok(self.ana.put(f'/api/recipes/{recipe}/text-version',json={'content_markdown':F.ROUNDS,'format_version':'gfm-v1','base_updated_at':current.get('updated_at') or ''}))
        self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/cancel',json={'operation_id':new_id(),'run':old['id']}))
        self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start',json={'operation_id':new_id()}));run=self.wait(recipe)
        self.assertEqual(run['state'],'review',run)
        manifest=self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}/manifest"))
        self.assertEqual(manifest['source']['role'],'text')
        self.assertEqual(manifest['source']['sha256'],hashlib.sha256(saved['content_markdown'].encode()).hexdigest())
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{project['id']}"))['revision_id'],project['revision_id'])
        self.assertEqual(self.rows('SELECT sha256 FROM pattern_revision_assets WHERE revision_id=? AND role=\'pdf\'',project['revision_id']),before)

    def test_ocr_opt_out_keeps_image_originals_without_starting_a_reader(self):
        from PIL import Image
        preferences=self.ok(self.ana.get('/api/import-ai/settings'))['preferences']
        self.ok(self.ana.put('/api/import-ai/preferences',json={**preferences,'ocr_enabled':False}))
        def restore():
            current=self.ok(self.ana.get('/api/import-ai/settings'))['preferences']
            self.ok(self.ana.put('/api/import-ai/preferences',json={**preferences,'version':current['version']}))
        self.addCleanup(restore)
        image=io.BytesIO();Image.new('RGB',(12,12),'white').save(image,'PNG')
        recipe=self.pattern(('scan.png',image.getvalue(),'image/png'),client=self.ana)
        with mock.patch.object(service.readings,'prepare',side_effect=AssertionError('OCR was turned off')) as reader:
            self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start',json={'operation_id':new_id()}))
            run=self.wait(recipe)
            reader.assert_not_called()
        self.assertEqual((run['state'],run['failure_code']),('needs_source','ocr_disabled'))
        self.assertIsNone(run['extraction_id'])
        self.assertEqual(self.ana.get(f'/api/recipes/{recipe}').status_code,200)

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
        self.assertEqual(result['review']['profile'], 'community-en/12')
        loaded = self.ok(self.ana.get(f"/api/native-drafts/{later['draft_id']}/document"))
        changed_profile = {**result['review']}
        changed_profile.pop('profile')
        url = f"/api/native-drafts/{later['draft_id']}/save"
        asked = {'operation_id': new_id(), 'base_version': loaded['version'], 'base_sha256': loaded['document_sha256'], 'review': changed_profile}
        self.assertEqual(self.ana.post(url, json=asked).status_code, 400)
        changed_terms = {**result['review'], 'settings': {**result['review']['settings'], 'terminology': 'us'}}
        self.ok(self.ana.post(url, json={**asked, 'operation_id': new_id(), 'review': changed_terms}))
        saved = self.ok(self.ana.get(f"/api/native-drafts/{later['draft_id']}/document"))['document']
        self.assertEqual((saved['review']['profile'], saved['settings']['terminology']), ('community-en/12', 'us'))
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

    def test_stopping_picture_preparation_remains_responsive_and_starts_no_extraction(self):
        from PIL import Image
        from app.extraction import service as extraction
        ready, release, ended = threading.Event(), threading.Event(), threading.Event()
        original_child = extraction._child

        def child(request, stop, seconds, *args):
            if request['mode'] == 'image_pages':
                ready.set()
                if not release.wait(5):
                    raise AssertionError('Picture preparation did not remain responsive')
            try:
                return original_child(request, stop, seconds, *args)
            finally:
                if request['mode'] == 'image_pages':
                    ended.set()

        data = io.BytesIO()
        Image.new('RGB', (100, 100), 'white').save(data, format='PNG')
        staged = self.ok(self.ana.post('/api/import/upload-group', data={'group_name': 'Cancelled picture'},
                                      files=[('files', ('one.png', data.getvalue(), 'image/png'))]))
        recipe = self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Cancelled picture'}))['recipe_id']
        with mock.patch.object(extraction, '_child', child):
            run = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json={'operation_id': new_id()}))['run']
            try:
                self.assertTrue(ready.wait(5), 'picture preparation started')
                stopped = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/cancel', json={'operation_id': new_id(), 'run': run['id']}))['run']
                self.assertEqual(stopped['state'], 'cancelled')
            finally:
                release.set()
            self.assertTrue(ended.wait(5), 'the stopped preparation returned')
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM image_readings WHERE revision_id=?', (run['revision_id'],)).fetchone()[0], 0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?', (recipe,)).fetchone()[0], 0)
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{recipe}/native-import'))['run']['state'], 'cancelled')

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
            self.assertEqual(source['extractor']['version'], '1.6-en')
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

    @unittest.skipUnless(os.environ.get('STITCH_TEST_OCR_MODELS'), 'Prepare pinned language data explicitly')
    def test_ordered_pictures_convert_without_changing_old_projects_or_originals(self):
        from app.ocr import models
        from app.projects import revisions
        from extraction_fixtures import picture_pattern
        models.install('en', source=Path(os.environ['STITCH_TEST_OCR_MODELS']) / 'eng.traineddata')
        pictures, _lines = picture_pattern()
        staged = self.ok(self.ana.post('/api/import/upload-group', data={'group_name': 'Invented pictures'},
                                      files=[('files', (name, data, 'image/png')) for name, data in pictures]))
        recipe = self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Two source pictures'}))['recipe_id']
        old = self.ok(self.ana.post('/api/projects', json={'creation_key': new_id(), 'recipe_id': recipe}))
        with database() as conn:
            source = revisions.read_source(conn, recipe)
            before = [dict(item) for item in revisions.assets_of(conn, old['revision_id'])]
        made = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/start', json={
            'operation_id': new_id(), 'settings': {'craft': 'crochet', 'language': 'en', 'terminology': 'us'}}))
        run = self.wait(recipe)
        self.assertEqual(run['state'], 'review', run)
        extracted = self.ok(self.ana.get(f"/api/extractions/{run['extraction_id']}/manifest"))
        self.assertEqual((extracted['counts']['pages'], extracted['source']['role']), (2, 'reading'))
        self.assertTrue(extracted['source']['asset_id'].startswith('reading-'))
        for number, (_name, data) in enumerate(pictures, 1):
            response = self.ana.get(f"/api/extractions/{run['extraction_id']}/pages/{number}/picture")
            self.assertEqual(response.content, data)
        loaded = self.ok(self.ana.get(f"/api/native-drafts/{run['draft_id']}/document"))
        self.assertFalse(loaded['document']['summary']['approvable'])
        rows = [node for section in loaded['document']['sections'] for node in section['items'] if node['type'] == 'row']
        self.assertEqual([node['from'] for node in rows], [1, 2])
        self.assertEqual([node['computed'] for node in rows], [[6], [6]])
        review = copy.deepcopy(loaded['document']['review'])
        review['pages'] = [{'id': f'page-{n}-{decision}', 'page': n, 'decision': decision,
                            'note': 'Compared every written instruction with its source picture; no chart on this page'}
                           for n in (1, 2) for decision in ('order_reviewed', 'graphics_photo')]
        saved = self.ok(self.ana.post(f"/api/native-drafts/{run['draft_id']}/save", json={
            'operation_id': new_id(), 'base_version': loaded['version'], 'base_sha256': loaded['document_sha256'], 'review': review}))
        self.assertEqual(saved['blocking'], 0, saved)
        approved = self.ok(self.ana.post(f"/api/native-drafts/{run['draft_id']}/approve", json={
            'operation_id': new_id(), 'version': saved['version'], 'document_sha256': saved['document_sha256'],
            'source_revision_id': saved['revision_id'], 'manifest_sha256': saved['manifest_sha256'], 'source_reviewed': True}))['revision']
        finished = self.ok(self.ana.post(f'/api/recipes/{recipe}/native-import/finish', json={
            'operation_id': new_id(), 'run': run['id'], 'version': run['version'], 'revision_id': approved['id']}))['run']
        self.assertEqual(finished['state'], 'approved')
        current = self.ok(self.ana.post('/api/projects', json={'creation_key': new_id(), 'recipe_id': recipe, 'revision_id': approved['id']}))
        self.assertTrue(current['revision']['native']['source']['previews'])
        self.assertEqual(current['revision']['native']['version'],2)
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{current['id']}/native"))['version'],2)
        self.assertEqual(current['revision']['file_type'], 'images')
        old_after = self.ok(self.ana.get(f"/api/projects/{old['id']}"))['revision']
        self.assertEqual({key: value for key, value in old_after.items() if key != 'latest_number'},
                         {key: value for key, value in old['revision'].items() if key != 'latest_number'})
        with database() as conn:
            self.assertEqual(revisions.read_source(conn, recipe), source)
            self.assertEqual([dict(item) for item in revisions.assets_of(conn, old['revision_id'])], before)
            reading = dict(conn.execute('SELECT * FROM image_readings WHERE revision_id=?', (run['revision_id'],)).fetchone())
        pdf = current['revision']['native']['source']['file']
        received = self.ana.get(f"/api/projects/{current['id']}/assets/{pdf['id']}")
        self.assertEqual(hashlib.sha256(received.content).hexdigest(), reading['pdf_sha256'])
        self.assertEqual(self.ben.get(f"/api/projects/{current['id']}/assets/{pdf['id']}").status_code, 404)
        sources = self.ok(self.ana.get(f'/api/recipes/{recipe}/extraction-sources'))
        self.assertEqual(sources['current_revision_id'], run['revision_id'])
        self.assertTrue(any(f['role'] == 'reading' for r in sources['revisions'] if r['id'] == run['revision_id'] for f in r['files']))
        package = self.ana.get(f"/api/projects/{current['id']}/export?format=zip")
        self.assertEqual(package.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(package.content)) as exported:
            self.assertEqual(hashlib.sha256(exported.read('native/source.pdf')).hexdigest(), reading['pdf_sha256'])
            for _name, data in pictures:
                self.assertTrue(any(exported.read(name) == data for name in exported.namelist()))
        # Explicit native selection passes its reading source; a plain share has
        # exactly the original image files, even after conversion/approval.
        self.ok(self.ana.put('/api/sharing/name', json={'name': 'ana'}))
        self.ok(self.ben.put('/api/sharing/name', json={'name': 'ben'}))
        body = {'kind': 'pattern', 'id': recipe, 'recipient': 'ben', 'basis': 'own_work', 'rights': {'copy': True}}
        plain = self.ok(self.ana.post('/api/sharing/preview', json=body))
        self.assertFalse(any(f['role'] == 'pdf' for f in plain['shown']['pattern']['files']))
        body.update(native={'revision': approved['id']}, charts=[])
        preview = self.ok(self.ana.post('/api/sharing/preview', json=body))
        share = self.ok(self.ana.post('/api/shares', json={**body, 'operation_id': new_id(), 'expect': preview['expect']}))['share']
        shared = self.ok(self.ben.get(f"/api/shared/{share['id']}"))
        shared_pdf = next(f for f in shared['pattern']['files'] if f['role'] == 'pdf')
        response = self.ben.get(f"/api/shared/{share['id']}/files/{shared_pdf['id']}")
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.assertEqual(hashlib.sha256(response.content).hexdigest(), reading['pdf_sha256'])
        copied = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={'operation_id': new_id()}))
        copy_project = self.ok(self.ben.post('/api/projects', json={'recipe_id': copied['recipe_id'],
            'revision_id': copied['native_revision_id'], 'creation_key': new_id()}))
        self.assertEqual(copy_project['revision']['native']['source']['sha256'], reading['pdf_sha256'])
        self.assertEqual(copy_project['revision']['native']['version'],2)
        self.assertEqual(self.ok(self.ben.get(f"/api/projects/{copy_project['id']}/native"))['version'],2)
        crossed = self.ben.post(f"/api/recipes/{copied['recipe_id']}/extractions", json={
            'operation_id': new_id(), 'revision_id': run['revision_id'], 'asset_id': extracted['source']['asset_id'], 'profile': 'community-ocr/1/en'})
        self.assertEqual(crossed.status_code, 404, 'an owned copy cannot address the other owner\'s private reading sidecar')
        self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.assertEqual(self.ben.get(f"/api/shared/{share['id']}/files/{shared_pdf['id']}", headers={'If-None-Match': response.headers['etag']}).status_code, 404)
        self.assertEqual(self.ben.get(f"/api/projects/{copy_project['id']}/native").status_code, 200)
        # Community retains images as its instructions, with the explicitly
        # chosen native source beside them; adoption must remain self-contained.
        publish = {'recipe': recipe, 'credit': 'Invented Picture Maker', 'summary': 'Invented two-picture instructions',
                   'craft': 'crochet', 'language': 'en', 'terms_name': 'Invented terms', 'terms': 'Keep this invented credit.',
                   'others_may': {'remix': True, 'publish': True}, 'basis': 'own_work', 'native': {'revision': approved['id']}, 'charts': []}
        looked = self.ok(self.ana.post('/api/publishing/preview', json=publish))
        proposal = self.ok(self.ana.post('/api/publishing/submissions', json={**publish, 'op_id': new_id(),
                            'expect': looked['expect'], 'confirm': True}))['submission']
        queued = self.ok(self.admin.get(f"/api/admin/submissions/{proposal['id']}"))
        self.ok(self.admin.post(f"/api/admin/submissions/{proposal['id']}/decision", json={
            'version': queued['version'], 'round': 1, 'action': 'approve', 'feedback': ''}))
        entry = self.ok(self.ana.get(f"/api/publishing/submissions/{proposal['id']}"))['entry_id']
        catalog = self.ok(self.ben.get(f'/api/community/entries/{entry}'))
        self.assertEqual(catalog['instructions'], 'images')
        adopted = self.ok(self.ben.post('/api/community/adoptions', json={'operation_id': new_id(), 'entry_id': entry, 'version': 1}))
        adopted_project = self.ok(self.ben.post('/api/projects', json={'recipe_id': adopted['recipe_id'],
            'revision_id': adopted['native_revision_id'], 'creation_key': new_id()}))
        self.assertEqual(adopted_project['revision']['native']['source']['sha256'], reading['pdf_sha256'])
        # Editing details in the guide keeps the immutable image reading copy,
        # while every project already started remains on its own version.
        extra=self.ok(self.ana.post(f'/api/recipes/{recipe}/native-drafts',json={'operation_id':new_id(),
            'extraction_id':run['extraction_id'],'craft':'crochet','language':'en','terminology':'us','profile':'community-en/12'}))
        for _ in range(400):
            extra=self.ok(self.ana.get(f"/api/native-drafts/{extra['id']}"))
            if extra['status'] not in ('queued','running'):break
            time.sleep(.025)
        extra=self.ok(self.ana.post(f"/api/native-drafts/{extra['id']}/save",json={'operation_id':new_id(),
            'base_version':extra['version'],'base_sha256':extra['document_sha256'],'review':review}))
        guide_path=f"/api/native-drafts/{extra['id']}/guide";guide=self.ok(self.ana.get(guide_path))
        guide=self.ok(self.ana.put(guide_path,json={**{key:guide[key] for key in ('version','details','base')},'stage':3,'title':'My picture pattern'}))
        renamed=self.ok(self.ana.post(f"/api/native-drafts/{extra['id']}/approve",json={'operation_id':new_id(),
            'version':extra['version'],'document_sha256':extra['document_sha256'],'source_revision_id':extra['revision_id'],
            'manifest_sha256':extra['manifest_sha256'],'source_reviewed':True,'guide_version':guide['version']}))['revision']
        renamed_project=self.ok(self.ana.post('/api/projects',json={'creation_key':new_id(),'recipe_id':recipe,'revision_id':renamed['id']}))
        self.assertTrue(renamed_project['revision']['native']['source']['previews'])
        self.assertEqual(renamed_project['revision']['native']['source']['sha256'],reading['pdf_sha256'])
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{current['id']}"))['revision_id'],current['revision_id'])
        source_file=renamed_project['revision']['native']['source']['file']
        self.assertEqual(hashlib.sha256(self.ana.get(f"/api/projects/{renamed_project['id']}/assets/{source_file['id']}").content).hexdigest(),reading['pdf_sha256'])
        self.ok(self.ana.delete(f"/api/projects/{renamed_project['id']}"))
        self.ok(self.ana.delete(f"/api/projects/{old['id']}"))
        self.ok(self.ana.delete(f"/api/projects/{current['id']}"))
        self.ok(self.ana.delete(f'/api/recipes/{recipe}'))
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM image_readings WHERE revision_id=?', (run['revision_id'],)).fetchone()[0], 0)
            self.assertIsNone(conn.execute('SELECT 1 FROM native_formats WHERE sha256=?',(current['revision']['native']['sha256'],)).fetchone())
            self.assertEqual(conn.execute('SELECT version FROM native_formats WHERE sha256=?',(copy_project['revision']['native']['sha256'],)).fetchone()[0],2)
        self.assertEqual(self.ben.get(f"/api/projects/{copy_project['id']}/native").status_code, 200)
        kept_file = copy_project['revision']['native']['source']['file']
        kept_source = self.ben.get(f"/api/projects/{copy_project['id']}/assets/{kept_file['id']}")
        self.assertEqual(hashlib.sha256(kept_source.content).hexdigest(), reading['pdf_sha256'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
