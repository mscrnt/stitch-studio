"""Run consent and reporting scenarios against isolated real storage."""
from test_projects import BACKEND,StorageCase
from test_projects import PRELUDE
import hashlib


class ConsentTests(StorageCase):
    def test_private_consent_usage_and_recorded_cost_scenarios(self):
        result=self.python(str(BACKEND/'tests/ai_consent_scenarios.py'),STITCH_AI_ENABLED='1')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('Ran 0 tests',result.stderr)

    def test_v26_upgrade_keeps_accounting_and_starts_with_no_private_requests(self):
        prior=BACKEND/'app/db/versions/v0026_ai_import_accounting'
        self.assertEqual(hashlib.sha256(prior.with_suffix('.sql').read_bytes()+b'\0'+prior.with_suffix('.py').read_bytes()).hexdigest(),
                         '306d5a23f6e16e894c022ad0773d560946e442797ebf1028233de8babac21560')
        seeded=self.python('-c',"from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:26]\n"+PRELUDE+"""
owner=setup()
from ai_import_scenarios import config
from app.ai_import import accounting
from app.core.database import database
made=owner.post('/api/import-ai/connections',json={'operation_id':'prior-config','scope':'personal','config':config(),'api_key':'invented-prior-key'})
assert made.status_code==200,made.text
assert owner.put('/api/import-ai/limits',json={'operation_id':'prior-budget','version':0,'currency':'USD','monthly_limit':'1','job_limit':'0.5'}).status_code==200
actor=owner.get('/api/auth/me').json()['id']
with database(write=True) as conn:
    for op in ('known','unknown'):
        snapshot,sha=accounting.plan(conn,actor,made.json()['id'],'prior-job','1'*64,'2'*64,100)
        attempt=accounting.reserve(conn,actor,op,snapshot,sha)
        assert accounting.begin(conn,actor,attempt['id'],lambda *a:True)
        accounting.settle(conn,actor,attempt['id'],'succeeded',{'input_tokens':10,'output_tokens':2,'unpriced_units':{}} if op=='known' else None)
    conn.execute('DELETE FROM sessions')
""",STITCH_AI_ENABLED='1')
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before=self.everything();files=self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0027_ai_import_consent')
            self.assertEqual(self.everything(),before,failure)
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        self.assertEqual(after['schema_migrations'][:26],before[1]['schema_migrations'])
        for table in ('ai_import_consents','ai_import_control_requests','ai_import_defaults','ai_import_reconciliations'):
            self.assertEqual(after[table],[])
        self.assertEqual(self.library_files(),files)
