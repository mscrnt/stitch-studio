"""Owned content consent, usage and cost authority. Controlled executor; no HTTP."""
import json
import time
import unittest
from datetime import datetime,timedelta
from unittest import mock
from fastapi.testclient import TestClient

from app.main import app
from app.ai_import import accounting as ledger, consent, execution
from app.core.database import database
from project_scenarios import Household,new_id
from ai_import_scenarios import config

TEXT='Cast on 4 sts.\nRow 1: k4 (4 sts).'


class FakeExecutor:
    def __init__(self): self.queued=[]
    def ready(self,cfg): return True
    def enqueue(self,identity): self.queued.append(identity)


class Consent(Household):
    def setUp(self):
        with database(write=True) as conn:
            for table in ('ai_import_consents','ai_import_reconciliations','ai_import_control_requests','ai_import_attempts',
                          'ai_import_defaults','ai_import_keys','ai_import_connections','ai_import_limits','ai_import_policy'):
                conn.execute('DELETE FROM '+table)
            conn.execute("DELETE FROM app_settings WHERE key='import_ai_allow_personal'")
            conn.execute('UPDATE users SET is_admin=0 WHERE id=?',(self.ana_user['id'],))
        self.fake=FakeExecutor();patch=mock.patch.object(execution,'handler',self.fake);patch.start();self.addCleanup(patch.stop)
        self.pattern_id=self.pattern(client=self.ana)
        self.ok(self.ana.put(f'/api/recipes/{self.pattern_id}/text-version',json={'content_markdown':TEXT}))
        self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/revisions'))
        source=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(item for item in source['files'] if item['kind']=='text')['asset_id']
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={'operation_id':new_id(),'revision_id':source['id'],'asset_id':asset}))['id']
        for _ in range(300):
            if self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete': break
            time.sleep(.025)
        else: self.fail('Invented extraction did not finish')
        self.connection=self.make_connection(self.ana)
        self.ok(self.ana.put('/api/import-ai/limits',json={'operation_id':new_id(),'version':0,'currency':'USD','monthly_limit':'1','job_limit':'0.5'}))

    def make_connection(self,client,server=False,**changes):
        cfg=config(**{**({'monthly_limit':'2','member_limit':'1','job_limit':'0.5'} if server else {}),**changes})
        return self.ok(client.post('/api/import-ai/connections',json={'operation_id':new_id(),'scope':'server' if server else 'personal',
                                                                   'config':cfg,'api_key':'invented-consent-key'}))

    def preview(self,connection=None,**changes):
        body={'operation_id':new_id(),'extraction_id':self.extraction,'connection_id':(connection or self.connection)['id'],
              'craft':'knitting','language':'en','terminology':'us',**changes}
        return self.ana.post(f'/api/recipes/{self.pattern_id}/import-ai/preview',json=body),body

    def approve(self,preview,**changes):
        body={'operation_id':new_id(),'consent_sha256':preview['consent_sha256'],'confirm':True,**changes}
        return self.ana.post('/api/import-ai/consents/'+preview['id']+'/confirm',json=body),body

    def test_repeated_pdf_furniture_is_not_in_context_or_claim_and_source_is_kept(self):
        import extraction_fixtures as fx
        def page(c,number,total):
            c.setFont('Helvetica',8);c.drawString(60,fx.HEIGHT-28,'Invented Page Header')
            c.drawString(60,35,'Repeated invented footer');c.drawString(280,18,str(number))
            if number<3:
                c.drawString(60,55,'Repeat row 1 once.')
                c.setFont('Helvetica',11);c.drawString(60,fx.HEIGHT-150,f'Row {number}: k4 (4 sts).')
        self.pattern_id=self.pattern(('furniture.pdf',fx.pdf(page,page,page),'application/pdf'),client=self.ana)
        self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/revisions'))
        revision=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(f for f in revision['files'] if f['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={'operation_id':new_id(),'revision_id':revision['id'],'asset_id':asset['asset_id']}))['id']
        for _ in range(300):
            if self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete':break
            time.sleep(.025)
        else:self.fail('Invented PDF extraction did not finish')
        original=self.ana.get('/api/extractions/'+self.extraction+'/manifest').content
        shown=self.ok(self.preview()[0])
        body=json.dumps(shown['payload']);self.assertNotIn('Invented Page Header',body);self.assertNotIn('Repeated invented footer',body)
        self.assertEqual(shown['source']['omitted_page_furniture'],9)
        self.assertIn('Repeat row 1 once.',body);self.assertIn('Row 2:',body)
        pending=self.ok(self.approve(shown)[0]);claimed=consent.claim(pending['id'])
        self.assertEqual(claimed['payload'],shown['payload'])
        consent.finish(pending['id'],'succeeded',{'input_tokens':20,'output_tokens':3,'unpriced_units':{}})
        included=self.ok(self.preview(include_page_furniture=True)[0]);self.assertEqual(included['source']['omitted_page_furniture'],0)
        self.assertIn('Invented Page Header',json.dumps(included['payload']))
        self.assertEqual(self.ana.get('/api/extractions/'+self.extraction+'/manifest').content,original)
        self.refused(self.preview(pages=[3])[0],409,'ai_instruction_text_missing')

    def pdf_source(self):
        import extraction_fixtures as fx
        import random
        from PIL import Image
        from reportlab.lib.utils import ImageReader
        def draw(c,number,total):
            c.setFont('Helvetica',12);c.drawString(60,fx.HEIGHT-70,'Cast on 4 sts.')
            c.drawString(60,fx.HEIGHT-95,'Row 1: Knit four stitches (4 sts).')
            c.setFillColorRGB(1 if number==1 else 0,0,0 if number==1 else 1)
            c.rect(80,fx.HEIGHT-180,100,40,fill=1)
            noise=Image.frombytes('RGB',(200,80),random.Random(number).randbytes(200*80*3))
            c.drawImage(ImageReader(noise),80,fx.HEIGHT-180,100,40)
        self.pattern_id=self.pattern(('invented-images.pdf',fx.pdf(draw,draw),'application/pdf'),client=self.ana)
        self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/revisions'))
        revision=self.ok(self.ana.get(f'/api/recipes/{self.pattern_id}/extraction-sources'))['revisions'][0]
        asset=next(f for f in revision['files'] if f['kind']=='pdf')
        self.extraction=self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/extractions',json={
            'operation_id':new_id(),'revision_id':revision['id'],'asset_id':asset['asset_id']}))['id']
        for _ in range(300):
            if self.ok(self.ana.get('/api/extractions/'+self.extraction))['status']=='complete':break
            time.sleep(.025)
        else:self.fail('Invented source extraction did not finish')
        return asset

    def test_source_images_are_owned_previewed_bound_and_only_claimed_after_consent(self):
        import base64,hashlib
        asset=self.pdf_source()
        path=f'/api/import-ai/sources/{self.extraction}/pages/1'
        picture=self.ana.get(path);self.assertEqual(picture.status_code,200,picture.text[:100])
        self.assertIn('no-store',picture.headers['cache-control'])
        for client in (self.ben,self.admin,TestClient(app)):
            self.assertIn(client.get(path).status_code,(401,403,404))
        plain=self.ok(self.preview()[0]);self.assertTrue(plain['payload']['input']['scope']['text_only'])
        selected=[{'page':1,'crop':[.05,.05,.65,.25]},{'page':2,'crop':[.05,.05,.65,.25]}]
        shown,body=self.preview(pages=[1],image_views=selected);shown=self.ok(shown)
        self.assertFalse(shown['payload']['input']['scope']['text_only'])
        self.assertEqual(self.fake.queued,[])
        self.assertEqual(len(shown['payload']['images']),2)
        self.assertGreater(len(ledger.encode(shown['payload']['images']).encode()),65536,'keep a real image body beyond the old text-only storage cap')
        import sqlite3
        from app.ai_import import copies
        with sqlite3.connect(':memory:') as copied:
            with database() as conn:conn.backup(copied)
            self.assertEqual(copied.execute('PRAGMA foreign_keys').fetchone()[0],0)
            copies.forget(copied)
            self.assertEqual(copied.execute('SELECT COUNT(*) FROM ai_import_consent_images').fetchone()[0],0)
            self.assertEqual(copied.execute('SELECT COUNT(*) FROM ai_import_consents').fetchone()[0],0)
        for record,view in zip(shown['payload']['images'],selected):
            self.assertEqual(record['page'],view['page']);self.assertEqual(record['crop'],view['crop'])
            self.assertEqual(record['source_sha256'],asset['sha256'])
            png=base64.b64decode(record['image']['base64'],validate=True)
            self.assertEqual(hashlib.sha256(png).hexdigest(),record['image']['sha256'])
            self.assertEqual(len(png),record['image']['size'])
            self.assertEqual(record['context']['status'],'text')
            text=' '.join(line['text'] for line in record['context']['lines'])
            self.assertIn('Knit four stitches',text)
        self.assertEqual(shown['payload']['input']['library']['schema'],'stitch-import-library/12')
        self.assertNotEqual(shown['payload']['images'][0]['image']['sha256'],shown['payload']['images'][1]['image']['sha256'])
        self.assertGreater(float(shown['quoted_cost']),float(plain['quoted_cost']))
        self.assertEqual(self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/import-ai/preview',json=body)),shown)
        self.refused(self.ana.post(f'/api/recipes/{self.pattern_id}/import-ai/preview',json={**body,'image_views':[selected[0]]}),409,'operation_reused')
        self.refused(self.preview(image_views=[{'page':3,'crop':[0,0,1,1]}])[0],400,'ai_image_choices')
        attempt=self.ok(self.approve(shown)[0]);self.assertEqual(self.fake.queued,[attempt['id']])
        claimed=consent.claim(attempt['id']);self.assertEqual(claimed['payload'],shown['payload'])
        consent.finish(attempt['id'],'succeeded',{'input_tokens':1234,'output_tokens':8,'unpriced_units':{}})
        with database() as conn:self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_consent_images').fetchone()[0],0)
        self.refused(self.ana.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')

    def test_exact_preview_single_use_claim_and_private_history(self):
        self.connection=self.ok(self.ana.put('/api/import-ai/connections/'+self.connection['id'],json={'operation_id':new_id(),
            'version':self.connection['version'],'config':{**self.connection['config'],'enabled':True,'response_mode':'json_schema','thinking':'off'}}))
        answer,asked=self.preview(first_passage=2,passage_count=1);shown=self.ok(answer)
        self.assertEqual(shown['source']['passages'],{'first':2,'last':2,'total':2})
        self.assertEqual(len(shown['payload']['input']['units']),1)
        self.assertTrue(shown['payload']['input']['units'][0]['text'].startswith('Row'))
        self.assertEqual(shown['destination']['response_mode'],'json_schema')
        self.assertEqual(shown['destination']['thinking'],'off')
        self.assertIn('output_schema',shown['payload'])
        self.assertEqual(self.ok(self.ana.post(f'/api/recipes/{self.pattern_id}/import-ai/preview',json=asked))['id'],shown['id'])
        text='\n'.join(r['text'] for r in shown['payload']['input']['regions'])
        self.assertIn('Cast on 4 sts.',text);self.assertIn('k4',text)
        self.assertNotIn(self.pattern_id,json.dumps(shown['payload']));self.assertNotIn('invented-consent-key',answer.text)
        self.assertEqual(shown['destination']['base_url'],self.connection['config']['base_url'])
        for client in (self.ben,self.admin):
            self.refused(client.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')
            self.refused(client.post('/api/import-ai/consents/'+shown['id']+'/confirm',json={'operation_id':new_id(),'consent_sha256':shown['consent_sha256'],'confirm':True}),404,'ai_consent_gone')
        with mock.patch.object(execution,'handler',None):
            self.refused(self.approve(shown)[0],503,'ai_import_unavailable')
        first,accept=self.approve(shown);receipt=self.ok(first)
        self.assertEqual(self.ok(self.ana.post('/api/import-ai/consents/'+shown['id']+'/confirm',json=accept))['id'],receipt['id'])
        self.assertEqual(self.ok(self.approve(shown)[0])['id'],receipt['id']);self.assertEqual(self.fake.queued,[receipt['id']])
        claimed=consent.claim(receipt['id']);self.assertEqual(claimed['payload'],shown['payload']);self.assertEqual(claimed['api_key'],'invented-consent-key')
        self.assertEqual(claimed['config']['thinking'],'off')
        self.assertEqual(claimed['config']['response_mode'],'json_schema')
        self.assertIsNone(consent.claim(receipt['id']))
        consent.finish(receipt['id'],'succeeded',{'input_tokens':20,'output_tokens':3,'unpriced_units':{}})
        self.refused(self.ana.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')
        self.assertEqual(self.ok(self.ana.post('/api/import-ai/consents/'+shown['id']+'/confirm',json=accept))['state'],'succeeded')
        report=self.ok(self.ana.get('/api/import-ai/usage'));self.assertEqual(report['groups'][0]['estimated'],'0.000039')
        self.assertEqual(report['attempts'][0]['cost_state'],'estimated')
        self.assertEqual(self.ok(self.ben.get('/api/import-ai/usage'))['attempts'],[])
        exported=self.ok(self.ana.get('/api/import-ai/usage/export'))
        self.assertNotIn(TEXT,json.dumps(exported));self.assertNotIn('invented-consent-key',json.dumps(exported))
        self.assertEqual(self.ok(self.admin.get('/api/admin/import-ai/usage'))['groups'],[])
        # A page boundary through equal timestamps must neither lose nor repeat a receipt.
        with mock.patch.object(ledger,'stamp',return_value=receipt['created_at']), database(write=True) as conn:
            for number in range(50):
                snap,sha=ledger.plan(conn,self.ana_user['id'],self.connection['id'],self.extraction,'1'*64,'2'*64,100)
                row=ledger.reserve(conn,self.ana_user['id'],'history-'+str(number),snap,sha)
                self.assertTrue(ledger.begin(conn,self.ana_user['id'],row['id'],lambda *args:True))
                ledger.settle(conn,self.ana_user['id'],row['id'],'succeeded',{'input_tokens':1,'output_tokens':1,'unpriced_units':{}})
        first=self.ok(self.ana.get('/api/import-ai/usage'));self.assertEqual(len(first['attempts']),50)
        second=self.ok(self.ana.get('/api/import-ai/usage',params={'cursor':first['next']}))
        self.assertIsNone(second['next']);self.assertEqual(len(second['attempts']),1)
        self.assertEqual(len({item['id'] for item in first['attempts']+second['attempts']}),51)
        self.assertEqual(second['groups'],first['groups'])
        self.assertEqual(len(self.ok(self.ana.get('/api/import-ai/usage/export'))['attempts']),51)

    def test_changed_settings_expiry_and_source_deletion_stop_unsent_work(self):
        shown=self.ok(self.preview()[0]);personal=self.ok(self.approve(shown)[0])
        stopped=self.ok(self.admin.put('/api/import-ai/local-policy',json={'operation_id':new_id(),'version':0,'origins':[],'allow_personal':False}))
        self.assertIsNone(consent.claim(personal['id']),'turning off personal providers stops queued requests before sending')
        self.ok(self.admin.put('/api/import-ai/local-policy',json={'operation_id':new_id(),'version':stopped['version'],'origins':[],'allow_personal':True}))
        shown=self.ok(self.preview()[0]);first=self.ok(self.approve(shown)[0])
        self.ok(self.ana.put('/api/import-ai/connections/'+self.connection['id'],json={'operation_id':new_id(),'version':self.connection['version'],
                 'config':{**self.connection['config'],'enabled':True,'model':'changed-model','response_mode':'json_schema'}}))
        self.assertIsNone(consent.claim(first['id']))
        self.assertEqual(self.ok(self.ana.get('/api/import-ai/usage'))['attempts'][0]['cost_state'],'not_sent')
        shown,asked=self.preview();shown=self.ok(shown);pending=self.ok(self.approve(shown)[0])
        future=(datetime.fromisoformat(ledger.stamp())+timedelta(minutes=20)).isoformat()
        with mock.patch.object(ledger,'stamp',return_value=future):
            self.refused(self.ana.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')
            self.refused(self.ana.post(f'/api/recipes/{self.pattern_id}/import-ai/preview',json=asked),410,'ai_consent_gone')
        with database() as conn:
            self.assertEqual(conn.execute('SELECT cost_state FROM ai_import_attempts WHERE id=?',(pending['id'],)).fetchone()[0],'not_sent')
        shown=self.ok(self.preview()[0]);pending=self.ok(self.approve(shown)[0])
        self.ok(self.ana.post('/api/extractions/'+self.extraction+'/delete',json={'operation_id':new_id()}))
        self.assertIsNone(consent.claim(pending['id']))
        with database() as conn:
            self.assertEqual(conn.execute('SELECT cost_state FROM ai_import_attempts WHERE id=?',(pending['id'],)).fetchone()[0],'not_sent')

    def test_funding_authority_recorded_cost_and_unknown_zero_are_counted(self):
        shared=self.make_connection(self.admin,server=True)
        shown=self.ok(self.preview(shared)[0]);attempt=self.ok(self.approve(shown)[0]);self.assertIsNotNone(consent.claim(attempt['id']))
        consent.finish(attempt['id'],'failed',None)
        mine=self.ok(self.ana.get('/api/import-ai/usage'))['attempts'][0]
        self.assertIsNone(mine['estimated_cost']);self.assertEqual(mine['cost_state'],'unknown')
        funded=self.ok(self.admin.get('/api/admin/import-ai/usage'))
        self.assertNotIn('source_title',funded['unresolved'][0]);self.assertNotIn('job_id',funded['unresolved'][0])
        self.assertEqual(self.ben.get('/api/admin/import-ai/usage').status_code,403)
        body={'operation_id':new_id(),'expected':mine['expected'],'amount':'1.5','confirm':True}
        self.assertEqual(self.ana.post('/api/import-ai/usage/'+attempt['id']+'/reconcile',json=body).status_code,403)
        for _ in range(2):
            recorded=self.ok(self.admin.post('/api/import-ai/usage/'+attempt['id']+'/reconcile',json=body))
            self.assertEqual(recorded['recorded_cost'],'1.500000')
        shown=self.ok(self.preview(shared)[0]);self.refused(self.approve(shown)[0],409,'ai_budget_exceeded')
        personal=self.connection
        self.ok(self.ana.put('/api/import-ai/connections/'+personal['id'],json={'operation_id':new_id(),'version':personal['version'],
                  'config':{**personal['config'],'enabled':True,'input_rate':'0','output_rate':'0'}}))
        shown=self.ok(self.preview()[0]);attempt=self.ok(self.approve(shown)[0]);consent.claim(attempt['id']);consent.finish(attempt['id'],'failed',None)
        zero=next(x for x in self.ok(self.ana.get('/api/import-ai/usage'))['attempts'] if x['id']==attempt['id'])
        shown=self.ok(self.preview()[0]);self.refused(self.approve(shown)[0],409,'ai_usage_unresolved')
        self.ok(self.ana.post('/api/import-ai/usage/'+attempt['id']+'/reconcile',json={'operation_id':new_id(),'expected':zero['expected'],'amount':'0','confirm':True}))
        self.ok(self.approve(shown)[0])

    def test_shared_default_and_local_role_are_checked_again_before_claim(self):
        shared=self.make_connection(self.admin,server=True)
        choice={'operation_id':new_id(),'version':0,'connection_id':shared['id']}
        self.assertEqual(self.ana.put('/api/import-ai/default',json=choice).status_code,403)
        self.ok(self.admin.put('/api/import-ai/default',json=choice))
        self.assertEqual(self.ok(self.ana.get('/api/import-ai/settings'))['default']['connection_id'],shared['id'])
        local=self.make_connection(self.admin,server=True,billing='local',provider='ollama',base_url='http://local.example.test:11434',input_rate=None,output_rate=None,rate_date=None)
        self.ok(self.admin.put('/api/import-ai/local-policy',json={'operation_id':new_id(),'version':0,'origins':['http://local.example.test:11434']}))
        self.ok(self.admin.put('/api/import-ai/default',json={'operation_id':new_id(),'version':1,'connection_id':local['id']}))
        self.assertEqual(self.ok(self.ana.get('/api/import-ai/settings'))['default']['connection_id'],local['id'])
        self.refused(self.ana.put('/api/import-ai/connections/'+local['id'],json={
            'operation_id':new_id(),'version':local['version'],'config':local['config']}),404,'ai_connection_unknown')
        shown=self.ok(self.preview(local)[0]);attempt=self.ok(self.approve(shown)[0])
        self.assertTrue(consent.claim(attempt['id'])['local_allowed'],'a member can use the operator-approved server default')
        self.ok(self.ana.post('/api/import-ai/attempts/'+attempt['id']+'/cancel'))
        shown=self.ok(self.preview(local)[0]);attempt=self.ok(self.approve(shown)[0])
        self.ok(self.admin.put('/api/import-ai/default',json={'operation_id':new_id(),'version':2,'connection_id':shared['id']}))
        self.assertIsNone(consent.claim(attempt['id']),'changing the local default stops an unsent member request')
        self.refused(self.ana.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')
        with database(write=True) as conn:
            conn.execute('UPDATE users SET is_admin=1 WHERE id=?',(self.ana_user['id'],))
        personal_local=self.make_connection(self.ana,billing='local',provider='ollama',base_url='http://local.example.test:11434',input_rate=None,output_rate=None,rate_date=None)
        shown=self.ok(self.preview(personal_local)[0]);attempt=self.ok(self.approve(shown)[0])
        with database(write=True) as conn:
            conn.execute('UPDATE users SET is_admin=0 WHERE id=?',(self.ana_user['id'],))
        self.assertIsNone(consent.claim(attempt['id']))
        self.refused(self.ana.get('/api/import-ai/consents/'+shown['id']),404,'ai_consent_gone')


if __name__=='__main__': unittest.main()
