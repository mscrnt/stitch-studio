"""Import controls: closed values, private settings, upgrade and backup boundaries."""
import unittest
import hashlib
import json
from contextlib import closing
import sqlite3
from app.ai_import import values
from test_projects import BACKEND, PRELUDE, StorageCase
from test_admission import BACK_UP


class Values(unittest.TestCase):
    def test_structured_replies_are_explicit_and_old_connections_keep_their_shape(self):
        original={'name':'Invented','provider':'openai_compatible','base_url':'https://example.test/v1','model':'invented',
                  'billing':'hosted','currency':'USD','input_rate':None,'output_rate':None,'rate_date':None,'output_limit':512,'enabled':True}
        self.assertNotIn('response_mode',values.public(values.connection(original)))
        self.assertEqual(values.connection({**original,'response_mode':'json_schema'})['response_mode'],'json_schema')
        for change in ({'response_mode':'automatic'},{'response_mode':'json_schema','provider':'anthropic'}):
            with self.assertRaises(values.Invalid):values.connection({**original,**change})

    def test_money_is_exact_and_rates_are_not_inferred(self):
        self.assertEqual(values.money('1.000001','money'),1_000_001)
        self.assertEqual(values.amount(1_000_001),'1.000001')
        self.assertIsNone(values.money(None,'money',True))
        for bad in ('NaN','Infinity','-0.01','0.0000001',1,True):
            with self.assertRaises(values.Invalid):
                values.money(bad,'money')
        self.assertEqual(values.endpoint('HTTP://LOCAL.example.test:80/v1/'),'http://local.example.test/v1')


class Settings(StorageCase):
    def test_private_settings_scenarios(self):
        result=self.python(str(BACKEND/'tests/ai_import_scenarios.py'),STITCH_AI_ENABLED='1')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_upgrade_keeps_v24_data_and_legacy_ai_settings_with_empty_controls(self):
        previous=BACKEND/'app/db/versions/v0024_native_import'
        self.assertEqual(hashlib.sha256(previous.with_suffix('.sql').read_bytes()+b'\0'+previous.with_suffix('.py').read_bytes()).hexdigest(),
                         '77b8c730e3f3787825ae883f9eb42b6dfc49d52c68772c191345432bf59846c5')
        prefix='from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda: real()[:24]\n'
        seeded=self.python('-c',prefix+PRELUDE+"""
owner=setup()
from app.core.database import database
from app.main import app
from fastapi.testclient import TestClient
staged=owner.post('/api/import/text',json={'title':'Invented prior source','text':'Cast on 4 sts.\\nRow 1: k4 (4 sts).','format':'plain'}).json()
assert owner.post('/api/import/confirm/'+staged['recipe_id'],json={'title':'Invented prior source'}).status_code==200
with database(write=True) as conn:
    conn.execute("INSERT OR REPLACE INTO app_settings VALUES ('ai_api_key','invented-legacy-key')")
    conn.execute('DELETE FROM sessions')
""")
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before=self.everything();files=self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0025_ai_import_controls')
            self.assertEqual(self.everything(),before)
        self.start()
        after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':
                self.assertEqual(after[table],rows,table)
        self.assertEqual(after['schema_migrations'][:24],before[1]['schema_migrations'])
        for table in ('ai_import_connections','ai_import_keys','ai_import_limits','ai_import_requests','ai_import_policy'):
            self.assertEqual(after[table],[])
        self.assertEqual(self.library_files(),files)

    def test_backup_and_empty_root_cli_restore_keep_config_but_remove_keys(self):
        seeded=self.python('-c',PRELUDE+"""
owner=setup()
from ai_import_scenarios import config
from app.core.database import database
from test_stitch_foundation import tiny_pdf
import time
pattern=owner.post('/api/recipes',data={'title':'Invented backup file'},files=[('files',('sheet.pdf',tiny_pdf('Invented backup file'),'application/pdf'))])
assert pattern.status_code==200,pattern.text
answer=owner.post('/api/import-ai/connections',json={'operation_id':'backup-connection','scope':'personal','config':config(),'api_key':'invented-backup-key'})
assert answer.status_code==200,answer.text
assert owner.put('/api/import-ai/local-policy',json={'operation_id':'backup-policy','version':0,'origins':['http://local.example.test:11434']}).status_code==200
assert owner.put('/api/import-ai/limits',json={'operation_id':'backup-budget','version':0,'currency':'USD','monthly_limit':'1','job_limit':'0.1'}).status_code==200
from app.ai_import import accounting
user=owner.get('/api/auth/me').json()['id']
with database(write=True) as conn:
    snapshot,consent=accounting.plan(conn,user,answer.json()['id'],'recorded-job','1'*64,'2'*64,100)
    recorded=accounting.reserve(conn,user,'recorded-cost',snapshot,consent)
    assert accounting.begin(conn,user,recorded['id'],lambda *a:True)
    accounting.settle(conn,user,recorded['id'],'failed',None)
    for operation in ('sending','waiting'):
        snapshot,consent=accounting.plan(conn,user,answer.json()['id'],'invented-job','1'*64,'2'*64,100)
        attempt=accounting.reserve(conn,user,operation,snapshot,consent)
        if operation=='sending':
            assert accounting.begin(conn,user,attempt['id'],lambda *a:True)
currency_change=owner.put('/api/import-ai/limits',json={'operation_id':'wrong-currency','version':1,'currency':'EUR','monthly_limit':'1','job_limit':'0.1'})
assert currency_change.status_code==409 and currency_change.json()['detail']['code']=='ai_currency_in_use',currency_change.text
receipt=next(row for row in owner.get('/api/import-ai/usage').json()['attempts'] if row['id']==recorded['id'])
assert owner.post('/api/import-ai/usage/'+recorded['id']+'/reconcile',json={'operation_id':'checked-cost','expected':receipt['expected'],'amount':'0.000123','confirm':True}).status_code==200
recipe=pattern.json()['id']
source=owner.get('/api/recipes/'+recipe+'/extraction-sources').json()['revisions'][0]
extracted=owner.post('/api/recipes/'+recipe+'/extractions',json={'operation_id':'backup-extraction','revision_id':source['id'],'asset_id':source['files'][0]['asset_id']}).json()['id']
for _ in range(300):
    if owner.get('/api/extractions/'+extracted).json()['status']=='complete': break
    time.sleep(.025)
else: raise AssertionError('Invented backup extraction did not finish')
preview=owner.post('/api/recipes/'+recipe+'/import-ai/preview',json={'operation_id':'private-preview','extraction_id':extracted,
    'connection_id':answer.json()['id'],'craft':'knitting','language':'en','terminology':'us'})
assert preview.status_code==200,preview.text
policy=owner.get('/api/import-ai/settings').json()['local_policy']
assert owner.put('/api/import-ai/local-policy',json={'operation_id':'backup-personal-policy','version':policy['version'],
    'origins':policy['origins'],'allow_personal':False}).status_code==200
with database() as conn:
    assert conn.execute('SELECT COUNT(*) FROM ai_import_keys').fetchone()[0]==1
"""+BACK_UP,STITCH_AI_ENABLED='1')
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        files=self.library_files()
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_keys').fetchone()[0],1)
            self.assertEqual(sorted(row[0] for row in conn.execute('SELECT state FROM ai_import_attempts')),['failed','reserved','sending'])
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_consents').fetchone()[0],1)
        fresh=self.root/'empty-restore'
        self.data=fresh;self.db=fresh/'recipes.db'
        restored=self.python('-m','app.cli','restore-backup',str(self.root/'one.zip'))
        self.assertEqual(restored.returncode,0,restored.stdout+restored.stderr)
        self.assertEqual(self.library_files(),files)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_keys').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_requests').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT enabled FROM ai_import_connections').fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT local_origins_json FROM ai_import_policy').fetchone()[0],'[]')
            self.assertEqual(conn.execute("SELECT value FROM app_settings WHERE key='import_ai_allow_personal'").fetchone()[0],'false')
            rows=conn.execute('SELECT state,cost_state,exposure_micro,estimated_cost_micro FROM ai_import_attempts ORDER BY state').fetchall()
            self.assertEqual(rows[0],('cancelled','not_sent',0,0))
            self.assertEqual(rows[2][:2],('unknown','unknown'))
            self.assertGreater(rows[2][2],0)
            self.assertIsNone(rows[2][3])
            self.assertEqual(conn.execute('SELECT amount_micro FROM ai_import_reconciliations').fetchone()[0],123)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ai_import_consents').fetchone()[0],0)
            self.assertGreater(conn.execute('SELECT COUNT(*) FROM ai_import_control_requests').fetchone()[0],0)
