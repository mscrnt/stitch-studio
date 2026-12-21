"""Real supervised HTTP fixture -> chosen wording -> native approval; invented text only."""
import json
import threading
import time
import unittest
from unittest import mock
from http.server import ThreadingHTTPServer

from app.ai_import import execution,worker
from app.core.database import database
from app.native import as_written,crochet_loops,crochet_joins,crochet_spaces,references,sections,illustrations,roles,crochet_foundations
import ai_consent_scenarios as controls
from import_ai_fixture import Provider
from project_scenarios import Household,new_id


class Execution(Household):
    setUp=controls.Consent.setUp
    make_connection=controls.Consent.make_connection
    preview=controls.Consent.preview
    approve=controls.Consent.approve

    def local(self,model='invented',provider='openai_compatible',**more):
        server=ThreadingHTTPServer(('127.0.0.1',0),Provider)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        endpoint=f'http://127.0.0.1:{server.server_port}'
        with database(write=True) as conn:conn.execute('UPDATE users SET is_admin=1 WHERE id=?',(self.ana_user['id'],))
        policy=self.ok(self.ana.get('/api/import-ai/settings'))['local_policy']
        self.ok(self.ana.put('/api/import-ai/local-policy',json={'operation_id':new_id(),'version':policy['version'],'origins':[endpoint]}))
        return self.make_connection(self.ana,billing='local',provider=provider,base_url=endpoint,model=model,input_rate=None,output_rate=None,rate_date=None,**more)

    def start(self,connection):
        shown=self.ok(self.preview(connection)[0]);return self.ok(self.approve(shown)[0])

    def wait(self,work):
        for _ in range(500):
            answer=work()
            if answer:return answer
            time.sleep(.02)
        self.fail('Controlled operation did not finish')

    def source(self,text):
        self.ok(self.ana.put(f'/api/recipes/{self.pattern_id}/text-version',json={'content_markdown':text}))
        self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/revisions'))
        source=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(x for x in source['files'] if x['kind']=='text')['asset_id']
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={'operation_id':new_id(),'revision_id':source['id'],'asset_id':asset}))['id']
        self.wait(lambda:self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete')

    def test_real_request_choice_native_review_and_old_pins(self):
        self.source('Cast on 4 sts.\nRow 1: Knit four stitches (4 sts).')
        pinned=self.ok(self.ana.post('/api/projects',json={'recipe_id':self.pattern_id,'creation_key':new_id()}))
        connection=self.local('structured',response_mode='json_schema')
        with mock.patch.object(execution,'handler',worker.Executor()):
            attempt=self.start(connection)
            result=self.wait(lambda:(lambda value:value if value['result'] and value['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        self.assertEqual(result['attempt']['state'],'succeeded');self.assertEqual(result['attempt']['cost_state'],'local')
        self.assertTrue(next(item for item in self.ok(self.ana.get('/api/import-ai/settings'))['personal'] if item['id']==connection['id'])['tested'])
        draft=result['result']['draft'];self.assertNotEqual(draft['status'],'approved')
        for client in (self.ben,self.admin):self.refused(client.get('/api/import-ai/attempts/'+attempt['id']),404,'ai_attempt_unknown')
        target=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/native-drafts',json={'operation_id':new_id(),'extraction_id':self.extraction,
            'craft':'knitting','language':'en','terminology':'us','profile':crochet_foundations.PROFILE}))
        self.wait(lambda:self.ok(self.ana.get('/api/native-drafts/'+target['id']))['status']=='open')
        manual=self.ok(self.ana.get('/api/native-drafts/'+target['id']+'/document'))
        setup=next(item for item in result['result']['entries'] if item['original'].startswith('Cast on'))
        manual['document']['review']['corrections'].append({'id':'my-setup','target':setup['target'],'target_sha256':setup['target_sha256'],
            'text':setup['original'],'reason':'Keep my setup wording.'})
        self.ok(self.ana.post('/api/native-drafts/'+target['id']+'/save',json={'operation_id':new_id(),'base_version':manual['version'],
            'base_sha256':manual['document_sha256'],'review':manual['document']['review']}))
        draft=self.ok(self.ana.get('/api/native-drafts/'+target['id']))
        # The source snapshot survives extraction removal; suggestions cannot silently lose their evidence.
        self.ok(self.ana.post('/api/extractions/'+self.extraction+'/delete',json={'operation_id':new_id()}))
        before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertGreater(before['document']['summary']['blocking'],0)
        selected=[item['target'] for item in result['result']['entries'] if item.get('context') or item['original'].startswith('Row')]
        choice={'operation_id':new_id(),'draft_id':draft['id'],'base_version':before['version'],'base_sha256':before['document_sha256'],'selected':selected,'confirm':True}
        for _ in range(2):self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=choice))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['version'],3);self.assertEqual(after['document']['summary']['blocking'],0)
        self.assertEqual(next(x for x in after['document']['review']['corrections'] if x['id']=='my-setup')['reason'],'Keep my setup wording.')
        self.assertEqual(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))['result']['draft']['id'],draft['id'])
        rows=[node for section in after['document']['sections'] for node in section['items'] if node['type']=='row']
        self.assertEqual(rows[0]['computed'],[4])
        approved=self.ok(self.ana.post('/api/native-drafts/'+draft['id']+'/approve',json={'operation_id':new_id(),'version':after['version'],
            'document_sha256':after['document_sha256'],'source_revision_id':draft['revision_id'],'manifest_sha256':draft['manifest_sha256'],'source_reviewed':True}))
        self.assertNotEqual(approved['revision']['id'],pinned['revision_id'])
        self.assertEqual(self.ok(self.ana.get('/api/projects/'+pinned['id']))['revision_id'],pinned['revision_id'])

    def test_new_imports_get_editable_ai_suggestions_without_a_browser_and_respect_opt_out(self):
        connection=self.local('structured',response_mode='json_schema')
        shared=self.make_connection(self.ana,server=True,billing='local',provider='openai_compatible',base_url=connection['config']['base_url'],
                                    model='structured',response_mode='json_schema',input_rate=None,output_rate=None,rate_date=None)
        default=self.ok(self.ana.get('/api/import-ai/settings'))['default']
        self.ok(self.ana.put('/api/import-ai/default',json={'operation_id':new_id(),'version':default['version'],'connection_id':shared['id']}))
        # The operator offers one local default; the importer is an ordinary member.
        with database(write=True) as conn:
            conn.execute('UPDATE users SET is_admin=0 WHERE id=?',(self.ana_user['id'],))
        preferences=self.ok(self.ana.get('/api/import-ai/settings'))['preferences']
        self.ok(self.ana.put('/api/import-ai/preferences',json={**preferences,'enabled':True,'connection_id':None}))
        def imported():
            words='Cast on 4 sts.\n\n'+'\n\n'.join(f'Row {n}: Knit four stitches (4 sts).' for n in range(1,14))
            staged=self.ok(self.ana.post('/api/import/text',json={'text':words, 'title':'Automatic suggestions','format':'plain'}))
            url=f"/api/import/confirm/{staged['recipe_id']}"
            body={'title':'Automatic suggestions','native_import':True,'details':{}}
            identity=self.ok(self.ana.post(url,json=body))['recipe_id']
            request={'operation_id':new_id()}
            first=self.ok(self.ana.post(f'/api/recipes/{identity}/native-import/start',json=request))['run']
            self.assertEqual(self.ok(self.ana.post(f'/api/recipes/{identity}/native-import/start',json=request))['run']['id'],first['id'])
            return identity
        def completed(identity):
            with database() as conn:
                row=conn.execute('SELECT * FROM native_import_runs WHERE recipe_id=?',(identity,)).fetchone()
                return dict(row) if row and row['state'] in ('review','failed') else None
        seen=len(Provider.seen)
        with mock.patch.object(execution,'handler',worker.Executor()):
            identity=imported()
            row=self.wait(lambda:completed(identity))
        shown=self.ok(self.ana.get(f'/api/recipes/{identity}/native-import'))['run']
        self.assertEqual(shown['state'],'review',shown)
        self.assertEqual(shown['assistance']['state'],'review',shown)
        self.assertEqual(len(Provider.seen)-seen,2)
        self.assertIsNone(shown['approved_revision_id'])
        doc=self.ok(self.ana.get('/api/native-drafts/'+row['draft_id']+'/document'))
        self.assertEqual(doc['version'],3)
        self.assertTrue(doc['document']['review']['corrections'])
        self.assertEqual([p for p in self.ok(self.ana.get('/api/projects'))['projects'] if p['recipe_id']==identity],[])
        settings=self.ok(self.ana.get('/api/import-ai/settings'))['preferences']
        asked={**settings,'enabled':False,'ocr_enabled':False}
        saved=self.ok(self.ana.put('/api/import-ai/preferences',json=asked))
        self.assertEqual(self.ok(self.ana.put('/api/import-ai/preferences',json=asked)),saved)
        with mock.patch.object(execution,'handler',worker.Executor()):
            manual=imported();self.wait(lambda:completed(manual))
        self.assertEqual(len(Provider.seen)-seen,2,'opting out must prevent any further provider calls')
        manual_run=self.ok(self.ana.get(f'/api/recipes/{manual}/native-import'))['run']
        self.assertEqual(manual_run['assistance']['state'],'skipped')
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+manual_run['draft_id']+'/document'))['version'],1)
        self.assertFalse(self.ok(self.ana.get('/api/import-ai/export'))['preferences']['ocr_enabled'])

    def test_a_provider_failure_leaves_an_editable_import_without_retrying(self):
        connection=self.local('reject',response_mode='json_schema')
        preferences=self.ok(self.ana.get('/api/import-ai/settings'))['preferences']
        self.ok(self.ana.put('/api/import-ai/preferences',json={**preferences,'enabled':True,'connection_id':connection['id']}))
        before=len(Provider.seen)
        staged=self.ok(self.ana.post('/api/import/text',json={'text':'Cast on 4 sts.\nRow 1: Knit four stitches (4 sts).','title':'Provider unavailable','format':'plain'}))
        with mock.patch.object(execution,'handler',worker.Executor()):
            identity=self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Provider unavailable','native_import':True}))['recipe_id']
            def ready():
                answer=self.ok(self.ana.get(f'/api/recipes/{identity}/native-import'))['run']
                return answer if answer and answer['state']=='review' else None
            run=self.wait(ready)
        self.assertEqual(run['assistance']['state'],'failed',run)
        self.assertEqual(len(Provider.seen)-before,1)
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+run['draft_id']+'/document'))['version'],1)
        self.assertIsNone(run['approved_revision_id'])

    def test_stopping_automatic_help_keeps_the_draft_and_prevents_a_late_reply(self):
        connection=self.local('stall',response_mode='json_schema')
        preferences=self.ok(self.ana.get('/api/import-ai/settings'))['preferences']
        self.ok(self.ana.put('/api/import-ai/preferences',json={**preferences,'enabled':True,'connection_id':connection['id']}))
        staged=self.ok(self.ana.post('/api/import/text',json={'text':'Cast on 4 sts.\nRow 1: Knit four stitches (4 sts).','title':'Stopped assistance','format':'plain'}))
        with mock.patch.object(execution,'handler',worker.Executor()):
            identity=self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}",json={'title':'Stopped assistance','native_import':True}))['recipe_id']
            def sending():
                answer=self.ok(self.ana.get(f'/api/recipes/{identity}/native-import'))['run']
                return answer if answer and answer['assistance']['attempt_id'] and self.ok(self.ana.get('/api/import-ai/attempts/'+answer['assistance']['attempt_id']))['attempt']['state']=='sending' else None
            run=self.wait(sending)
            import sqlite3
            from app.backups import archive
            copy=sqlite3.connect(':memory:')
            try:
                with database() as conn:conn.backup(copy)
                archive.forget_sign_ins(copy)
                self.assertIsNone(copy.execute('PRAGMA foreign_key_check').fetchone())
                self.assertEqual(copy.execute('SELECT state,consent_id FROM native_import_assistance WHERE run_id=?',(run['id'],)).fetchone(),('cancelled',None))
                kept=copy.execute('SELECT * FROM native_import_assistance WHERE run_id=?',(run['id'],)).fetchone()
                archive.forget_sign_ins(copy)
                self.assertEqual(copy.execute('SELECT * FROM native_import_assistance WHERE run_id=?',(run['id'],)).fetchone(),kept)
            finally:copy.close()
            path=f'/api/recipes/{identity}/native-import/assistance/cancel'
            self.assertEqual(self.ben.post(path,json={'run':run['id']}).status_code,404)
            self.ok(self.ana.post(path,json={'run':run['id']}));self.ok(self.ana.post(path,json={'run':run['id']}))
            self.wait(lambda:self.ok(self.ana.get(f'/api/recipes/{identity}/native-import'))['run']['state']=='review')
            # A provider result that arrives after stopping is not published or applied.
            from app.ai_import import results,consent
            with database(write=True) as conn:
                self.assertFalse(results.publish(conn,run['assistance']['attempt_id'],{}))
            self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+run['draft_id']+'/document'))['version'],1)
            self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{identity}/native-import'))['run']['assistance']['state'],'cancelled')

    def test_consented_source_images_reach_the_provider_and_choices_still_enter_native_review(self):
        controls.Consent.pdf_source(self)
        connection=self.local('structured',response_mode='json_schema')
        before_calls=len(Provider.seen)
        shown=self.ok(self.preview(connection,image_views=[{'page':1,'crop':[.05,.05,.65,.25]},
            {'page':2,'crop':[.05,.05,.65,.25]}])[0])
        self.assertEqual(len(Provider.seen),before_calls)
        expected=[r['image']['sha256'] for r in shown['payload']['images']]
        with mock.patch.object(execution,'handler',worker.Executor()):
            attempt=self.ok(self.approve(shown)[0])
            result=self.wait(lambda:(lambda value:value if value['result'] and value['result']['draft']['status']=='open' else None)(
                self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        self.assertEqual(len(Provider.seen)-before_calls,1)
        self.assertEqual(Provider.seen[-1]['image_hashes'],expected)
        import hashlib
        self.assertEqual(Provider.seen[-1]['context_hashes'],[hashlib.sha256(json.dumps(r['context'],sort_keys=True).encode()).hexdigest()
            for r in shown['payload']['images']])
        self.assertEqual(result['attempt']['state'],'succeeded')
        self.assertEqual(result['attempt']['usage']['input_tokens'],20)
        self.refused(self.ana.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertNotEqual(draft['status'],'approved')
        selected=[e['target'] for e in result['result']['entries'] if e.get('context') or e['original'].startswith('Row')]
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={'operation_id':new_id(),'draft_id':draft['id'],
            'base_version':before['version'],'base_sha256':before['document_sha256'],'selected':selected,'confirm':True}))
        after=self.wait(lambda:(lambda v:v if v['version']>before['version'] else None)(
            self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))))
        row=next(n for s in after['document']['sections'] for n in s['items'] if n['type']=='row')
        self.assertEqual(row['computed'],[4])
        self.assertEqual(after['document']['source'],before['document']['source'])

    def test_image_legend_frames_a_source_round_and_keeps_its_incorrect_printed_total(self):
        import io
        from reportlab.pdfgen import canvas
        pdf=io.BytesIO();page=canvas.Canvas(pdf,invariant=1)
        page.setFont('Helvetica',12);page.drawString(60,750,'rd round')
        page.drawString(60,150,'Ch 3.');page.showPage()
        page.setFont('Helvetica',12)
        page.drawString(60,750,'1. rd: 5 single crochets in third ch from hook (= 4 sts)')
        page.showPage();page.save()
        self.pattern_id=self.pattern(('source-frame.pdf',pdf.getvalue(),'application/pdf'),client=self.ana)
        self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/revisions'))
        source=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(f for f in source['files'] if f['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={
            'operation_id':new_id(),'revision_id':source['id'],'asset_id':asset['asset_id']}))['id']
        self.wait(lambda:self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete')
        connection=self.local('source-frame',response_mode='json_schema');before_calls=len(Provider.seen)
        shown=self.ok(self.preview(connection,pages=[2],craft='crochet',image_views=[{'page':1,'crop':[.05,.05,.65,.25]},
             {'page':2,'crop':[.05,.05,.65,.25]}])[0])
        legend=' '.join(line['text'] for line in shown['payload']['images'][0]['context']['lines'])
        self.assertIn('rd round',legend);self.assertNotIn('Ch 3',legend)
        attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        settled=self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))
        self.assertEqual(settled['attempt']['state'],'succeeded',settled)
        result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(
            self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        self.assertEqual(len(Provider.seen)-before_calls,1)
        entry,=result['result']['entries']
        self.assertEqual(entry['text'],'Round 1: 5 sc in third ch from hook (4 sts)')
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={'operation_id':new_id(),
            'base_version':before['version'],'base_sha256':before['document_sha256'],'selected':[entry['target']],'confirm':True}))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertIsNone(after['draft']['approved_revision_id'])
        self.assertFalse(after['document']['summary']['approvable'])
        row=next(n for s in after['document']['sections'] for n in s['items'] if n['type']=='row')
        self.assertEqual((row['computed'],row['corrected_stated']),([5],{'n':4}))
        self.assertIn('count_mismatch',[d['code'] for d in after['document']['diagnostics']])

    def test_source_legend_operations_survive_the_provider_and_build_native_rows_with_exact_counts(self):
        import io
        from reportlab.pdfgen import canvas
        pdf=io.BytesIO();page=canvas.Canvas(pdf,invariant=1)
        page.setFont('Helvetica',12)
        for y,text in ((750,'rd round'),(728,'X single crochet'),(706,'V 2 stitches into 1 stitch')):page.drawString(60,y,text)
        page.showPage();page.setFont('Helvetica',12)
        for y,text in ((750,'Ch 8.'),(728,'1. rd: (3X, V) 2 times (= 10 sts)'),(706,'2. rd: 10X (= 10 sts)'),
                       (684,'3. rd: in every stitch of the round before 2X (= 20 sts)')):page.drawString(60,y,text)
        page.showPage();page.save()
        self.pattern_id=self.pattern(('source-symbols.pdf',pdf.getvalue(),'application/pdf'),client=self.ana)
        self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/revisions'))
        source=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(f for f in source['files'] if f['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={
            'operation_id':new_id(),'revision_id':source['id'],'asset_id':asset['asset_id']}))['id']
        self.wait(lambda:self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete')
        connection=self.local('source-symbols',response_mode='json_schema');before_calls=len(Provider.seen)
        shown=self.ok(self.preview(connection,pages=[2],craft='crochet',image_views=[{'page':1,'crop':[.05,.05,.65,.25]}])[0])
        self.assertEqual(shown['payload']['input']['library']['schema'],'stitch-import-library/12')
        candidates=[v for v in shown['payload']['input']['library']['source_constructions'].values() if v]
        self.assertEqual(len(candidates),3)
        attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        settled=self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))
        self.assertEqual(settled['attempt']['state'],'succeeded',settled)
        result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(
            self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        self.assertEqual(len(Provider.seen)-before_calls,1)
        entries=[entry for entry in result['result']['entries'] if entry['text'].startswith('Round')]
        self.assertEqual([entry['text'] for entry in entries],[v['text'] for v in candidates])
        self.assertTrue(all(entry['origin']=='source_legend' for entry in entries))
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        choice={'operation_id':new_id(),'base_version':before['version'],'base_sha256':before['document_sha256'],
                'selected':[entry['target'] for entry in entries],'confirm':True}
        for _ in range(2):self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=choice))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['version'],before['version']+1)
        self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertIsNone(after['draft']['approved_revision_id'])
        rows=[node for section in after['document']['sections'] for node in section['items'] if node['type']=='row']
        self.assertEqual([node['computed'] for node in rows],[[10],[10],[20]])
        self.assertTrue(all(change['reason'].startswith('Source legend reading chosen.')
                            for change in after['document']['review']['corrections']))
        current=next(c for c in self.ok(self.ana.get('/api/import-ai/settings'))['personal'] if c['id']==connection['id'])
        self.ok(self.ana.put('/api/import-ai/connections/'+current['id'],json={'operation_id':new_id(),
            'version':current['version'],'config':{**current['config'],'model':'no-source-wording','enabled':True}}))
        again=self.ok(self.preview(current,pages=[2],craft='crochet',image_views=[{'page':1,'crop':[.05,.05,.65,.25]}])[0])
        fallback=self.ok(self.approve(again)[0]);worker.run(fallback['id'])
        self.assertEqual(self.ok(self.ana.get('/api/import-ai/attempts/'+fallback['id']))['attempt']['state'],'succeeded')
        offered=self.wait(lambda:(lambda v:v['result'] if v['result'] and v['result']['draft']['status']=='open' else None)(
            self.ok(self.ana.get('/api/import-ai/attempts/'+fallback['id']))))
        self.assertEqual([e['text'] for e in offered['entries']],[v['text'] for v in candidates])
        self.assertTrue(all(e['origin']=='source_legend' and 'AI did not review' in e['uncertainty'] for e in offered['entries']))
        self.assertIsNone(offered['draft']['approved_revision_id'])

    def test_interpreted_custom_work_keeps_source_other_fragments_and_prior_choices_across_replay(self):
        import io
        from reportlab.pdfgen import canvas
        pdf=io.BytesIO();page=canvas.Canvas(pdf,invariant=1);page.setFont('Helvetica',12)
        for y,text in ((750,'rd round'),(728,'X single crochet'),(706,'Z petal stitch'),(650,'Chain 7.'),
            (625,'1. rd: 2X, 1Z, 2X (= 5 sts)'),
            (600,'Round 2: sc 1, add 1 petal stitch, sc 2, add 1 leaf stitch (5 sts).')):
            page.drawString(60,y,text)
        page.showPage();page.save()
        self.pattern_id=self.pattern(('custom-work.pdf',pdf.getvalue(),'application/pdf'),client=self.ana)
        revision=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(a for a in revision['files'] if a['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={
            'operation_id':new_id(),'revision_id':revision['id'],'asset_id':asset['asset_id']}))['id']
        self.wait(lambda:self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete')
        connection=self.local('custom-work',response_mode='json_schema')
        shown=self.ok(self.preview(connection,craft='crochet',image_views=[{'page':1,'crop':[.05,.05,.7,.25]}])[0])
        attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        result=self.wait(lambda:(lambda v:v['result'] if v['result'] and v['result']['draft']['status']=='open' else None)(
            self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        draft=result['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        entries=[v for v in result['entries'] if v['action']=='rewrite_work']
        self.assertEqual(len(entries),3,result['entries'])
        self.assertTrue(all(v['placement']=='interpreted' and v['uncertainty'] is None for v in entries))
        row=next(v for v in entries if v['text'].startswith('Round 1:'))
        petal=next(v for v in entries if v['text']=='make 1 petal stitch')
        leaf=next(v for v in entries if v['text']=='make 1 leaf stitch')
        choice={'operation_id':new_id(),'base_version':before['version'],'base_sha256':before['document_sha256'],
            'selected':[row['target'],petal['target']],'confirm':True}
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=choice))
        current=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        rows=[n for s in current['document']['sections'] for n in s['items'] if n['type']=='row']
        self.assertEqual([n['computed'] for n in rows],[[None],[None]])
        self.assertEqual([n['text'] for n in rows[1]['clauses'] if n['type']=='unknown'],['add 1 leaf stitch'])
        preserved=list(current['document']['review']['classifications'])
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={
            'operation_id':new_id(),'base_version':current['version'],'base_sha256':current['document_sha256'],
            'selected':[leaf['target']],'confirm':True}))
        final=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(final['document']['source'],before['document']['source'])
        self.assertTrue(all('not checked' in c['reason'] for c in final['document']['review']['corrections']))
        self.assertEqual(final['version'],before['version']+2)
        self.assertIsNone(final['draft']['approved_revision_id'])
        self.assertTrue(all(c in final['document']['review']['classifications'] for c in preserved))
        final_rows=[n for s in final['document']['sections'] for n in s['items'] if n['type']=='row']
        self.assertTrue(all(n['type']!='unknown' for row in final_rows for n in row['clauses']))
        # The selected instructions change, not the three still-unreviewed
        # source legend definitions elsewhere on the page.
        self.assertEqual([n for s in final['document']['sections'] for n in s['items'] if n['type']=='prose'],
                         [n for s in before['document']['sections'] for n in s['items'] if n['type']=='prose' and not n['text'].startswith('1. rd:')])
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=choice))
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document')),final)

    def test_source_qualified_work_stays_distinct_from_full_rounds_after_apply_and_replay(self):
        import io
        from reportlab.pdfgen import canvas
        pdf=io.BytesIO();page=canvas.Canvas(pdf,invariant=1);page.setFont('Helvetica',12)
        for y,text in ((750,'rd round'),(728,'sr shortened row'),(706,'X single crochet'),(650,'Chain 4.'),
            (625,'37 - 39. rd: 4X (= 5 sts)'),(600,'40. sr: 4X, turn (= 4 sts)'),
            (575,'41. rd*: 4X (= 4 sts)'),(550,'* Keep the stitch marker at the displaced end.')):page.drawString(60,y,text)
        page.showPage();page.save()
        self.pattern_id=self.pattern(('qualified-work.pdf',pdf.getvalue(),'application/pdf'),client=self.ana)
        revision=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(a for a in revision['files'] if a['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={
            'operation_id':new_id(),'revision_id':revision['id'],'asset_id':asset['asset_id']}))['id']
        self.wait(lambda:self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete')
        connection=self.local('qualified-sequence',response_mode='json_schema')
        partial=self.ok(self.preview(connection,craft='crochet',image_views=[{'page':1,'crop':[.05,.05,.85,.33]}])[0])
        self.assertEqual(partial['payload']['input']['source_notes'],[])
        star_target=next(u['target'] for u in partial['payload']['input']['units'] if u['text'].startswith('41. rd*:'))
        self.assertIsNone(partial['payload']['input']['library']['sequence_frames'][star_target])
        shown=self.ok(self.preview(connection,craft='crochet',
            image_views=[{'page':1,'crop':[.05,.05,.85,.42]}])[0])
        self.assertEqual(shown['payload']['input']['library']['schema'],'stitch-import-library/13')
        star=next(f for f in shown['payload']['input']['library']['sequence_frames'].values() if f and f['marker']=='*')
        self.assertTrue(any('displaced end' in n['text'] for n in star['notes']))
        attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        result=self.wait(lambda:(lambda v:v['result'] if v['result'] and v['result']['draft']['status']=='open' else None)(
            self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        draft=result['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        entries=[e for e in result['entries'] if e['action'] in ('rewrite','rewrite_work') and e['original'].startswith(('37','40','41'))]
        self.assertEqual([e['text'] for e in entries],['Rounds 37-39: 4 sc (5 sts)',
            'Shortened row 40: 4 sc, turn (4 sts)','Round 41*: 4 sc (4 sts)\n* Keep the stitch marker at the displaced end.'])
        self.assertTrue(all(e['placement']=='interpreted' for e in entries if e['action']=='rewrite_work'))
        ask={'operation_id':new_id(),'base_version':before['version'],'base_sha256':before['document_sha256'],
            'selected':[e['target'] for e in entries],'confirm':True}
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=ask))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        nodes=[n for s in after['document']['sections'] for n in s['items']]
        self.assertEqual([n['text'] for n in nodes if n['type']=='work'],[entries[1]['text'],entries[2]['text']])
        self.assertEqual([(n['from'],n['to'],n['computed']) for n in nodes if n['type']=='row'],[(37,39,[4])])
        self.assertIn('count_mismatch',[d['code'] for d in after['document']['diagnostics']])
        self.assertTrue(any(n['type']=='prose' and 'displaced end' in n['text'] for n in nodes))
        self.assertEqual(after['document']['source'],before['document']['source']);self.assertIsNone(after['draft']['approved_revision_id'])
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=ask))
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document')),after)

    def test_source_slots_keep_order_conditions_and_guidance_through_native_apply(self):
        import io
        from reportlab.pdfgen import canvas
        pdf=io.BytesIO();page=canvas.Canvas(pdf,invariant=1);page.setFont('Helvetica',12)
        for y,text in ((800,'rd round'),(780,'sr shortened row'),(760,'X single crochet'),(740,'O chain'),(720,'slip stitch'),
            (700,'crochet 1 slip stitch into the previous slip stitch'),(640,'Chain 9.'),
            (615,'6. rd: 7X \u00b7 (continue into the stitches below) 2X (= 9 sts)'),
            (590,'7. sr: \u00b7 7X \u00b7 1 \u00b7 1O \u00b7 turn (= 9 sts)'),(565,'8. rd: 5X (= 4 sts)')):page.drawString(40,y,text)
        page.showPage();page.save()
        self.pattern_id=self.pattern(('ordered-source.pdf',pdf.getvalue(),'application/pdf'),client=self.ana)
        revision=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(a for a in revision['files'] if a['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={
            'operation_id':new_id(),'revision_id':revision['id'],'asset_id':asset['asset_id']}))['id']
        self.wait(lambda:self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete')
        connection=self.local('source-slots',response_mode='json_schema')
        shown=self.ok(self.preview(connection,craft='crochet',image_views=[{'page':1,'crop':[.03,.03,.98,.4]}])[0])
        self.assertEqual(shown['payload']['input']['library']['schema'],'stitch-import-library/14')
        self.assertEqual(shown['payload']['input']['reading_guidance']['schema'],'stitch-reading-guidance/2')
        calls=len(Provider.seen);attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        result=self.wait(lambda:(lambda v:v if v and v['draft']['status']=='open' else None)(
            self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))['result']))
        self.assertEqual(len(Provider.seen)-calls,1);self.assertEqual(Provider.seen[-1]['reading_guidance'],'stitch-reading-guidance/2')
        draft=result['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        selected=[e for e in result['entries'] if e['action'] in ('rewrite','rewrite_work')]
        self.assertEqual([e['text'] for e in selected],[
            'Round 6: 7 sc, (continue into the stitches below) 2 sc (9 sts)',
            'Shortened row 7: crochet 1 slip stitch into the previous slip stitch, 7 sc, 1 slip stitch, ch 1, turn (9 sts)',
            'Round 8: 5 sc (4 sts)'])
        ask={'operation_id':new_id(),'base_version':before['version'],'base_sha256':before['document_sha256'],
            'selected':[e['target'] for e in selected],'confirm':True}
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=ask))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['document']['source'],before['document']['source']);self.assertIsNone(after['draft']['approved_revision_id'])
        nodes=[n for s in after['document']['sections'] for n in s['items']]
        self.assertEqual(next(n for n in nodes if n['type']=='work')['text'],selected[1]['text'])
        rows=[n for n in nodes if n['type']=='row'];self.assertEqual([n['computed'] for n in rows],[[None],[5]])
        self.assertIn('count_mismatch',[d['code'] for d in after['document']['diagnostics']])
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=ask))
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document')),after)

    def test_two_unread_fragments_keep_manual_surroundings_across_choices_and_replay(self):
        source='Cast on 8 sts.\nRow 1: k2, Knit two stitches, Purl two stitches, k2 (8 sts).'
        self.source(source);attempt=self.start(self.local('fragments'));worker.run(attempt['id'])
        result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        draft=result['result']['draft'];current=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        entries=[e for e in result['result']['entries'] if e.get('context')];self.assertEqual(len(entries),2)
        units=self.ok(self.preview()[0])['payload']['input']['units'];parent=next(u['fragment'] for u in units if 'fragment' in u)
        current['document']['review']['corrections'].append({'id':'my-row','target':parent['statement_target'],'target_sha256':parent['statement_sha256'],
            'text':parent['statement_text'].replace('k2,','knit 2,',1),'reason':'Keep my spelling of the first stitches.'})
        self.ok(self.ana.post('/api/native-drafts/'+draft['id']+'/save',json={'operation_id':new_id(),'base_version':current['version'],
            'base_sha256':current['document_sha256'],'review':current['document']['review']}))
        asks=[]
        for entry in entries:
            current=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
            ask={'operation_id':new_id(),'base_version':current['version'],'base_sha256':current['document_sha256'],'selected':[entry['target']],'confirm':True};asks.append(ask)
            self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=ask))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'));self.assertEqual(after['version'],4)
        self.assertEqual(after['document']['summary']['blocking'],0)
        correction=next(c for c in after['document']['review']['corrections'] if c['target']==parent['statement_target'])
        self.assertEqual(correction['text'],'Row 1: knit 2, k2, p2, k2 (8 sts).')
        self.assertIn('Keep my spelling',correction['reason'])
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=asks[0]))
        self.refused(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={**asks[0],'operation_id':new_id(),
            'base_version':after['version'],'base_sha256':after['document_sha256']}),409,'ai_result_target')
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))['document_sha256'],after['document_sha256'])

    def test_an_older_draft_keeps_its_parser_across_an_ai_request(self):
        self.source('Cast on 4 sts.\nRow 1: Knit four stitches (4 sts).')
        connection=self.local()
        # Both the original fragment contract and reference-note proposal 3 stay supported.
        for profile,proposal_version in ((crochet_spaces.PROFILE,1),(references.PROFILE,3),(roles.PROFILE,5)):
            with self.subTest(profile=profile):
                old=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/native-drafts',json={'operation_id':new_id(),'extraction_id':self.extraction,
                    'craft':'knitting','language':'en','terminology':'us','profile':profile}))
                self.wait(lambda:self.ok(self.ana.get('/api/native-drafts/'+old['id']))['status']=='open')
                shown=self.ok(self.preview(connection,draft_id=old['id'])[0])
                self.assertEqual(shown['payload']['input']['parser_profile'],profile)
                self.assertEqual(shown['payload']['input'].get('proposal_version',1),proposal_version)
                self.assertEqual(self.ok(self.preview(connection)[0])['payload']['input']['parser_profile'],crochet_foundations.PROFILE)
                self.refused(self.preview(connection,draft_id=old['id'],craft='crochet')[0],409,'ai_result_target')
                self.refused(self.preview(connection,draft_id=new_id())[0],404,'native_draft_not_found')
                attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
                result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
                before=self.ok(self.ana.get('/api/native-drafts/'+old['id']+'/document'))
                self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={'operation_id':new_id(),'draft_id':old['id'],
                    'base_version':before['version'],'base_sha256':before['document_sha256'],'selected':[e['target'] for e in result['result']['entries'] if e.get('context')],'confirm':True}))
                after=self.ok(self.ana.get('/api/native-drafts/'+old['id']+'/document'))
                self.assertEqual(after['document']['review']['profile'],profile)
                self.assertEqual(after['document']['summary']['blocking'],0)

    def test_a_chosen_ai_join_keeps_the_beginning_chain_and_surrounding_stitches(self):
        self.source('# Invented Joining Swatch\n\nUS terms.\nMagic ring.\nRound 1: 4 sc in ring, Close this round using a slip stitch at the top of the starting two chain.')
        shown=self.ok(self.preview(self.local('joins'),craft='crochet')[0]);attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        self.assertEqual(shown['payload']['input']['parser_profile'],crochet_foundations.PROFILE)
        result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        entry,=result['result']['entries'];self.assertIn('4 sc in ring',entry['context'])
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={'operation_id':new_id(),'base_version':before['version'],
            'base_sha256':before['document_sha256'],'selected':[entry['target']],'confirm':True}))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['document']['summary']['blocking'],0)
        self.assertEqual(after['document']['source'],before['document']['source'])
        row=next(i for s in after['document']['sections'] for i in s['items'] if i['type']=='row')
        self.assertEqual(row['clauses'][0]['n'],{'n':4})
        self.assertEqual(row['clauses'][-1]['target'],{'kind':'join','where':'beginning_chain','chains':2})
        self.assertEqual(row['computed'],[None]);self.assertEqual(after['draft']['status'],'open')

    def test_one_native_tool_request_keeps_work_while_chosen_builders_improve_the_reader(self):
        self.source('2 balls of Invented Cotton in Moss.\n13 sts and 8 rows to 10 cm square.\nUS terms.\nMagic ring.\n'
                    'Round 1: ch 2 (counts as a st), 5 hdc in ring, Close this round with a slip stitch into the top of the initial ch-2 (6 sts).\n'
                    'Round 2: [2 dc(tr), ch 2, 3 dc(tr)] in next 2chsp.\nRound 3: do a mysterious stitch.\nSew the side seams and weave in the ends.')
        connection=self.local('native-tools',response_mode='native_tools',thinking='off')
        # A retained profile-6 request must keep its plan-2 contract.
        old=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/native-drafts',json={'operation_id':new_id(),
            'extraction_id':self.extraction,'craft':'crochet','language':'en','terminology':'us','profile':crochet_loops.PROFILE}))
        self.wait(lambda:self.ok(self.ana.get('/api/native-drafts/'+old['id']))['status']=='open')
        shown=self.ok(self.preview(connection,craft='crochet',draft_id=old['id'])[0])
        self.assertIn('library',shown['payload']['input']);self.assertIn('tool_schema',shown['payload'])
        self.assertEqual(shown['payload']['input']['library']['schema'],'stitch-import-library/2')
        self.assertEqual(shown['destination']['thinking'],'off')
        before_calls=sum(x['model']=='native-tools' for x in Provider.seen)
        attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        self.assertEqual(sum(x['model']=='native-tools' for x in Provider.seen)-before_calls,1)
        self.assertEqual(result['attempt']['usage']['output_tokens'],6)
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(len(result['result']['entries']),5)
        self.assertEqual([e.get('placement') for e in result['result']['entries']].count('details'),2)
        self.assertEqual([e.get('placement') for e in result['result']['entries']].count('manual'),1)
        facts=next(e for e in result['result']['entries'] if e.get('placement')=='details' and e['text'].startswith('Materials:'))
        edited=__import__('copy').deepcopy(before['document']['review'])
        edited['corrections'].append({'id':'my-materials','target':facts['target'],'target_sha256':facts['target_sha256'],
            'text':'Materials: 3 balls of Invented Cotton in Moss.','reason':'My own quantity correction.'})
        self.ok(self.ana.post('/api/native-drafts/'+draft['id']+'/save',json={'operation_id':new_id(),'base_version':before['version'],
            'base_sha256':before['document_sha256'],'review':edited}))
        current=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.refused(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={'operation_id':new_id(),
            'base_version':current['version'],'base_sha256':current['document_sha256'],'selected':[facts['target']],'confirm':True}),409,'ai_result_target')
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))['document_sha256'],current['document_sha256'])
        self.ok(self.ana.post('/api/native-drafts/'+draft['id']+'/save',json={'operation_id':new_id(),'base_version':current['version'],
            'base_sha256':current['document_sha256'],'review':before['document']['review']}))
        restored=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        body={'operation_id':new_id(),'base_version':before['version'],'base_sha256':before['document_sha256'],
              'selected':[e['target'] for e in result['result']['entries']],'confirm':True}
        body.update(base_version=restored['version'],base_sha256=restored['document_sha256'])
        for _ in range(2):self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=body))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertEqual(after['document']['summary']['blocking'],before['document']['summary']['blocking']-5)
        metadata=[n for s in after['document']['sections'] for n in s['items'] if n['type']=='meta']
        self.assertTrue(any(n['field']=='materials' and n['text']=='Materials: 2 balls of Invented Cotton in Moss.' for n in metadata))
        self.assertTrue(any(n['field']=='gauge' and n['text']=='Gauge: 13 sts and 8 rows to 10 cm square.' for n in metadata))
        manual=[n for s in after['document']['sections'] for n in s['items'] if n['type']=='prose' and n['status']=='reviewed']
        self.assertEqual([n['text'] for n in manual],['Sew the side seams and weave in the ends.'])
        rows=[n for s in after['document']['sections'] for n in s['items'] if n['type']=='row']
        self.assertEqual(rows[0]['clauses'][1]['n'],{'n':5})
        self.assertEqual(rows[0]['clauses'][-1]['target'],{'kind':'join','where':'beginning_chain','chains':2})
        self.assertEqual([c['name'] for c in rows[1]['clauses']],['dc(tr)','ch','dc(tr)'])
        self.assertEqual(rows[1]['clauses'][-1]['target']['where'],'same')
        self.assertEqual(rows[2]['clauses'][0]['type'],'unknown')
        self.assertEqual(after['draft']['status'],'open')

    def test_chosen_as_written_work_is_native_but_does_not_hide_a_count_error_or_a_prior_review(self):
        self.source('Sizes: S (M)\nCast on 8 (10) sts.\nRow 1: k8 (10) (8 (10) sts).\n'
                    'Work in pattern until the piece measures 20 (24) cm.\n'
                    'Row 2: k2, place the remaining stitches on a holder (6 (8) sts).\nRow 3: k99 (99 sts).\n\n'
                    'Finished width 80 (90) cm.\n\nThis sample uses a smooth yarn so the stitches are easier to see.\n\n'
                    'SHOULDER STRIP\nCast on 8 (10) sts.\nRow 1: k8 (10) (8 (10) sts).\n\n'
                    '## Stitch Abbreviations\n\n• Ch Chain\n\n• Rep Repeat\n\n### Bind Off\n\n'
                    'Work in pattern until the edge fits.')
        connection=self.local('native-tools',response_mode='native_tools',thinking='off')
        shown=self.ok(self.preview(connection,passage_count=32)[0])
        self.assertEqual(shown['payload']['input']['library']['schema'],'stitch-import-library/8')
        attempt=self.ok(self.approve(shown)[0]);worker.run(attempt['id'])
        result=self.wait(lambda:(lambda v:v if v['result'] and v['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        entries=result['result']['entries'];self.assertEqual([e['action'] for e in entries],['keep_work','keep_work','keep_reference','keep_reference','keep_heading','keep_reference','keep_reference','keep_heading','keep_work'])
        self.assertIn('place the remaining',entries[1]['context'])
        review=__import__('copy').deepcopy(before['document']['review'])
        prose=next(i for s in before['document']['sections'] for i in s['items'] if i['type']=='prose')
        review['classifications'].append({'id':'my-choice','target':prose['id'],'target_sha256':entries[0]['target_sha256'],
            'as':'prose','reason':None,'note':'A choice I made before seeing this suggestion.'})
        self.ok(self.ana.post('/api/native-drafts/'+draft['id']+'/save',json={'operation_id':new_id(),'base_version':before['version'],
            'base_sha256':before['document_sha256'],'review':review}))
        current=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.refused(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json={'operation_id':new_id(),
            'base_version':current['version'],'base_sha256':current['document_sha256'],'selected':[entries[0]['target']],'confirm':True}),409,'ai_result_target')
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))['document_sha256'],current['document_sha256'])
        self.ok(self.ana.post('/api/native-drafts/'+draft['id']+'/save',json={'operation_id':new_id(),'base_version':current['version'],
            'base_sha256':current['document_sha256'],'review':before['document']['review']}))
        current=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        body={'operation_id':new_id(),'base_version':current['version'],'base_sha256':current['document_sha256'],
              'selected':[e['target'] for e in entries],'confirm':True}
        for _ in range(2):self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=body))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertEqual(after['document']['source'],before['document']['source'])
        self.assertEqual([i['text'] for s in after['document']['sections'] for i in s['items'] if i['type']=='work'],[entries[0]['original'],entries[-1]['original']])
        definitions=next(s for s in after['document']['sections'] if s['title']=='Stitch Abbreviations')
        self.assertEqual([n['type'] for n in definitions['items']],['reference','reference'])
        self.assertEqual(next(s for s in after['document']['sections'] if s['title']=='Bind Off')['items'][0]['type'],'work')
        self.assertEqual([i['text'] for s in after['document']['sections'] for i in s['items'] if i['type']=='reference'],[e['original'] for e in entries if e['action']=='keep_reference'])
        self.assertEqual([e['placement'] for e in entries[2:5]],['reference','reference','heading'])
        part=next(s for s in after['document']['sections'] if s['title']=='SHOULDER STRIP')
        self.assertEqual([(n['type'],n.get('from')) for n in part['items']],[('setup',None),('row',1)])
        rows=[i for s in after['document']['sections'] for i in s['items'] if i['type']=='row']
        self.assertEqual(rows[1]['clauses'][-1]['type'],'work')
        self.assertEqual(rows[1]['computed'],[None,None])
        self.assertEqual([d['code'] for d in after['document']['diagnostics'] if d['severity']=='blocking'],['consumption_mismatch','consumption_mismatch'])
        self.assertFalse(after['document']['summary']['approvable'])
        self.assertEqual(after['draft']['status'],'open')

    def test_forged_output_keeps_usage_but_publishes_no_source(self):
        attempt=self.start(self.local('forged'));worker.run(attempt['id'])
        answer=self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))
        self.assertEqual(answer['attempt']['state'],'failed');self.assertIsNone(answer['result'])
        self.assertEqual(answer['attempt']['failure_code'],'provider_invalid');self.assertEqual(answer['attempt']['usage']['output_tokens'],6)
        with database() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_consents WHERE attempt_id=?',(attempt['id'],)).fetchone()[0],0)

    def test_keeping_structured_wording_adds_no_stale_prose_decisions(self):
        self.source(controls.TEXT+'\nWeave in all ends.')
        attempt=self.start(self.local('keep-all'));worker.run(attempt['id'])
        result=self.wait(lambda:(lambda value:value if value['result'] and value['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))))
        draft=result['result']['draft'];before=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        choice={'operation_id':new_id(),'base_version':before['version'],'base_sha256':before['document_sha256'],
                'selected':[item['target'] for item in result['result']['entries']],'confirm':True}
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/apply',json=choice))
        after=self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))
        self.assertGreater(before['document']['summary']['blocking'],0)
        self.assertEqual(after['document']['summary']['blocking'],0)
        self.assertTrue(after['document']['summary']['approvable']);self.assertEqual(len(after['document']['review']['classifications']),1)
        unchanged=self.start(self.local('no-changes'));worker.run(unchanged['id'])
        empty=self.wait(lambda:(lambda value:value if value['result'] and value['result']['draft']['status']=='open' else None)(self.ok(self.ana.get('/api/import-ai/attempts/'+unchanged['id']))))
        self.assertEqual(empty['attempt']['state'],'succeeded');self.assertEqual(empty['attempt']['usage']['output_tokens'],6)
        self.assertEqual(empty['result']['entries'],[])
        self.assertEqual(self.ok(self.ana.get('/api/native-drafts/'+draft['id']+'/document'))['document_sha256'],after['document_sha256'])
        self.refused(self.ana.post('/api/import-ai/attempts/'+unchanged['id']+'/apply',json={**choice,'operation_id':new_id(),'selected':[]}),400,'ai_result_selection')

    def test_cancel_and_deadline_end_process_without_publishing_or_retry(self):
        for mode in ('cancel','timeout'):
            with self.subTest(mode=mode):
                attempt=self.start(self.local('stall',provider='ollama'))
                with mock.patch.object(worker,'SECONDS',2):
                    thread=threading.Thread(target=worker.run,args=(attempt['id'],));thread.start()
                    self.wait(lambda:'ai:'+attempt['id'] in worker.extraction.running_child)
                    if mode=='cancel':self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/cancel'))
                    thread.join(5);self.assertFalse(thread.is_alive())
                self.assertNotIn('ai:'+attempt['id'],worker.extraction.running_child)
                answer=self.ok(self.ana.get('/api/import-ai/attempts/'+attempt['id']))
                self.assertIsNone(answer['result']);self.assertEqual(answer['attempt']['state'],'cancelled' if mode=='cancel' else 'failed')
                self.assertEqual(answer['attempt']['failure_code'],'provider_cancelled' if mode=='cancel' else 'provider_timeout')


if __name__=='__main__':unittest.main()
