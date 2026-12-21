"""Import settings on invented accounts/endpoints. No provider request is needed or permitted."""
import json
import asyncio
import unittest
from contextlib import closing
import sqlite3
from unittest import mock
from pathlib import Path

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app.ai_import import copies
from app.core.database import database
from app.core.paths import DB_PATH
from app.backups import archive
from project_scenarios import Household, new_id


def config(**more):
    return {'name':'Invented connection','provider':'openai_compatible','base_url':'https://model.example.test/v1',
            'model':'invented-text','billing':'hosted','currency':'USD','input_rate':'1.50','output_rate':'3',
            'rate_date':'2026-12-18','output_limit':4096,'enabled':True,**more}


class Controls(Household):
    def setUp(self):
        with database(write=True) as conn:
            for table in ('ai_import_keys','ai_import_connections','ai_import_requests','ai_import_limits','ai_import_policy'):
                conn.execute(f'DELETE FROM {table}')
            conn.execute("DELETE FROM app_settings WHERE key='import_ai_allow_personal'")
            conn.execute('UPDATE users SET disabled_at=NULL,is_admin=0 WHERE id=?',(self.ana_user['id'],))
        self.ana=self.sign_in('/api/auth/login','ana')

    def make(self,client=None,server=False,**more):
        cfg=config(**{**({'monthly_limit':'10','member_limit':'3','job_limit':'1'} if server else {}),**more})
        body={'operation_id':new_id(),'scope':'server' if server else 'personal','config':cfg,'api_key':'invented-test-key'}
        return (client or self.ana).post('/api/import-ai/connections',json=body),body

    def state(self,client=None):
        return self.ok((client or self.ana).get('/api/import-ai/settings'))

    def save(self,row,client=None,**more):
        return (client or self.ana).put('/api/import-ai/connections/'+row['id'],json={
            'operation_id':new_id(),'version':row['version'],'config':{**row['config'],'enabled':row['enabled']},**more})

    def test_personal_and_server_scopes_replay_stale_and_secret_destination(self):
        answer,asked=self.make()
        first=self.ok(answer)
        self.assertTrue(first['key_set'])
        self.assertEqual(first['needs'],'budget_missing')
        self.assertNotIn('invented-test-key',answer.text)
        self.assertEqual(self.ok(self.ana.post('/api/import-ai/connections',json=asked))['id'],first['id'])
        self.assertEqual(self.state(self.ben)['personal'],[])
        self.assertEqual(self.state(self.admin)['personal'],[])
        for other in (self.ben,self.admin):
            self.refused(self.save(first,other),404,'ai_connection_unknown')
        fresh=self.ok(self.save(first))
        self.refused(self.save(first),409,'ai_settings_changed')
        changed={**fresh['config'],'enabled':True,'base_url':'https://other.example.test/v1'}
        self.refused(self.save(fresh,config=changed),409,'ai_key_reenter')
        cleared=self.ok(self.save(fresh,config=changed,api_key=None))
        self.assertFalse(cleared['key_set'])
        self.refused(self.save(cleared,config={**cleared['config'],'enabled':True,'billing':'local',
                                             'input_rate':None,'output_rate':None,'rate_date':None}),403,'ai_local_operator_only')
        limits={'operation_id':new_id(),'version':0,'currency':'USD','monthly_limit':'9.123456','job_limit':'2.50'}
        self.assertEqual(self.ok(self.ana.put('/api/import-ai/limits',json=limits))['monthly_limit'],'9.123456')
        self.assertEqual(self.ok(self.ana.put('/api/import-ai/limits',json=limits))['version'],1)
        self.assertIsNone(next(row for row in self.state()['personal'] if row['id']==cleared['id'])['needs'])
        self.refused(self.ana.put('/api/import-ai/limits',json={**limits,'operation_id':new_id()}),409,'ai_settings_changed')
        self.refused(self.make(server=True)[0],403,'admin_required')
        funded,_=self.make(self.admin,server=True)
        shared=self.ok(funded)
        self.assertIn(shared['id'],[x['id'] for x in self.state()['server']])
        self.assertNotIn('monthly_limit',self.state()['server'][0]['config'])
        self.assertEqual(self.state()['server'][0]['config']['member_limit'],'3.000000')
        self.refused(self.save(shared),404,'ai_connection_unknown')
        self.assertNotIn('invented-test-key',json.dumps(self.state()))
        exported=self.ok(self.ana.get('/api/import-ai/export'))
        self.assertEqual(len(exported['connections']),1)
        self.assertEqual(exported['connections'][0]['id'],first['id'])
        self.assertNotIn('invented-test-key',json.dumps(exported))
        settings=self.state(self.admin)['local_policy']
        policy={'operation_id':new_id(),'version':settings['version'],'origins':settings['origins'],'allow_personal':False}
        self.refused(self.ana.put('/api/import-ai/local-policy',json=policy),403,'admin_required')
        self.refused(self.admin.put('/api/import-ai/local-policy',json={**policy,'allow_personal':'false'}),400,'ai_settings_invalid')
        stopped=self.ok(self.admin.put('/api/import-ai/local-policy',json=policy))
        self.assertFalse(self.state()['local_policy']['allow_personal'])
        self.assertEqual(self.state()['personal'][0]['needs'],'personal_not_allowed')
        self.refused(self.make()[0],403,'ai_personal_not_allowed')
        self.refused(self.save(cleared),403,'ai_personal_not_allowed')
        self.assertIn(shared['id'],[item['id'] for item in self.state()['server']])
        removal={'operation_id':new_id(),'version':cleared['version']}
        self.assertEqual(self.ok(self.ana.post(f"/api/import-ai/connections/{cleared['id']}/remove",json=removal)),{'removed':True})
        self.ok(self.admin.put('/api/import-ai/local-policy',json={**policy,'operation_id':new_id(),'version':stopped['version'],'allow_personal':True}))
        for _ in range(2):
            self.assertEqual(self.ok(self.ana.post(f"/api/import-ai/connections/{cleared['id']}/remove",json=removal)),{'removed':True})
        self.refused(self.ana.post('/api/import-ai/connections',json=asked),410,'ai_connection_gone')

    def test_local_origins_money_account_state_and_saving_sends_nothing(self):
        # TestClient uses its own in-process transport; any actual provider HTTP call
        # during configuration is a distinct product/privacy failure.
        async def no_send(*args,**kwargs):
            raise AssertionError('Saving configuration must not contact a provider')
        with mock.patch.object(httpx.AsyncClient,'send',no_send):
            local_config={'billing':'local','provider':'ollama','base_url':'http://local.example.test:11434',
                          'input_rate':None,'output_rate':None,'rate_date':None}
            self.refused(self.make(**local_config)[0],403,'ai_local_operator_only')
            local=self.ok(self.make(self.admin,**local_config)[0])
            self.assertEqual(local['needs'],'local_origin')
            state=self.state(self.admin)
            approval={'operation_id':new_id(),'version':state['local_policy']['version'],
                      'origins':['http://LOCAL.example.test:11434/','https://internal-ai.example.test']}
            self.refused(self.ana.put('/api/import-ai/local-policy',json=approval),403,'admin_required')
            self.ok(self.admin.put('/api/import-ai/local-policy',json=approval))
            self.assertIsNone(next(x for x in self.state(self.admin)['personal'] if x['id']==local['id'])['needs'])
            shared=self.ok(self.make(self.admin,server=True,**local_config)[0])
            self.assertNotIn(shared['id'],[x['id'] for x in self.state()['server']])
            self.assertEqual(self.state()['local_policy'],{'origins':[],'version':0,'allow_personal':True})
            for address in ('https://127.0.0.1/v1','https://[::1]/v1','https://llm.local/v1','https://internal-ai.example.test/v1'):
                self.refused(self.make(base_url=address)[0],403,'ai_local_operator_only')
            # A saved local connection stops being available when its owner loses the role.
            with database(write=True) as conn:
                conn.execute('UPDATE users SET is_admin=1 WHERE id=?',(self.ana_user['id'],))
            previous,asked=self.make(**local_config)
            previous=self.ok(previous)
            with database(write=True) as conn:
                conn.execute('UPDATE users SET is_admin=0 WHERE id=?',(self.ana_user['id'],))
            self.assertNotIn(previous['id'],[x['id'] for x in self.state()['personal']])
            self.assertNotIn(previous['id'],[x['id'] for x in self.ok(self.ana.get('/api/import-ai/export'))['connections']])
            self.refused(self.save(previous),404,'ai_connection_unknown')
            self.refused(self.ana.post('/api/import-ai/connections',json=asked),403,'ai_local_operator_only')
            for bad in ('0.0000001','-1','1e2','1,50',1.5,True):
                self.refused(self.make(input_rate=bad)[0],400,'ai_settings_invalid')
            for bad in ('https://user:secret@example.test','https://example.test?key=secret','https://example.test/#secret','http://example.test'):
                self.refused(self.make(base_url=bad)[0],400,'ai_settings_invalid')
            self.refused(self.make(output_limit=True)[0],400,'ai_settings_invalid')
            self.refused(self.make(rate_date='2026-02-30')[0],400,'ai_settings_invalid')
        with database(write=True) as conn:
            conn.execute('UPDATE users SET disabled_at=? WHERE id=?',('2026-12-18',self.ana_user['id']))
        self.assertIn(self.ana.get('/api/import-ai/settings').status_code,(401,403))
        self.assertIn(TestClient(app).get('/api/import-ai/settings').status_code,(401,403))

    def test_backup_copy_forgets_keys_and_disables_connections_without_changing_live_data(self):
        made,_=self.make()
        row=self.ok(made)
        with database() as conn:
            self.assertGreater(conn.execute('SELECT COUNT(*) FROM ai_import_keys').fetchone()[0],0)
        with closing(sqlite3.connect(DB_PATH)) as live,closing(sqlite3.connect(':memory:')) as copied:
            live.backup(copied)
            copies.forget(copied)
            self.assertEqual(copied.execute('SELECT COUNT(*) FROM ai_import_keys').fetchone()[0],0)
            self.assertEqual(copied.execute('SELECT COUNT(*) FROM ai_import_requests').fetchone()[0],0)
            self.assertEqual(copied.execute('SELECT enabled FROM ai_import_connections WHERE id=?',(row['id'],)).fetchone()[0],0)
            self.assertEqual(live.execute('SELECT enabled FROM ai_import_connections WHERE id=?',(row['id'],)).fetchone()[0],1)
        self.assertEqual(self.ana.get('/api/import-ai/settings').headers.get('cache-control'),'no-store')

    def test_older_recognition_routes_and_each_local_page_need_the_current_operator_role(self):
        from app.ai import jobs
        recipe=self.pattern(client=self.ana)
        cfg={'ai_enabled':'true','ai_provider':'openai_compatible','ai_base_url':'http://local.example.test:11434/v1','ai_model':'invented'}
        with database(write=True) as conn:
            previous=conn.execute("SELECT key,value FROM app_settings WHERE key LIKE 'ai_%'").fetchall()
            conn.executemany('INSERT OR REPLACE INTO app_settings VALUES (?,?)',cfg.items())
        async def no_send(*args,**kwargs):
            raise AssertionError('A denied local request must not reach a provider')
        try:
            with mock.patch.object(jobs,'_ensure_ai_queue_processor',lambda:None),mock.patch.object(httpx.AsyncClient,'send',no_send):
                for path in ('text-version/generate','text-version/jobs','review-session'):
                    answer=self.ana.post(f'/api/recipes/{recipe}/{path}',json={})
                    self.assertEqual(answer.status_code,403,answer.text)
                with database(write=True) as conn:
                    conn.execute('UPDATE users SET is_admin=1 WHERE id=?',(self.ana_user['id'],))
                jobs._require_local_ai_operator(cfg,self.ana_user['id'])
                waiting=self.ok(self.ana.post(f'/api/recipes/{recipe}/text-version/jobs',json={}))['job']['id']
                with database(write=True) as conn:
                    conn.execute('UPDATE users SET is_admin=0 WHERE id=?',(self.ana_user['id'],))
                for call in (lambda:jobs._call_ai_vision_page_scan(Path('/unread-source.png'),1,1,'en',cfg,5),
                             lambda:jobs._call_ai_page_cleanup('Invented source',1,1,'en',cfg,5)):
                    with self.assertRaises(HTTPException) as refused:
                        asyncio.run(call())
                    self.assertEqual(refused.exception.status_code,403)
                asyncio.run(jobs._run_ai_text_job(waiting))
                with database() as conn:
                    self.assertEqual(conn.execute('SELECT status FROM ai_text_jobs WHERE id=?',(waiting,)).fetchone()[0],'failed')
        finally:
            with database(write=True) as conn:
                conn.execute("DELETE FROM app_settings WHERE key LIKE 'ai_%'")
                conn.executemany('INSERT INTO app_settings VALUES (?,?)',[(row['key'],row['value']) for row in previous])
                conn.execute('UPDATE users SET is_admin=0 WHERE id=?',(self.ana_user['id'],))


if __name__=='__main__':
    unittest.main()
