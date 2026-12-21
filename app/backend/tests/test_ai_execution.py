"""Real storage and process supervision for provider-assisted native importing."""
import hashlib
from test_projects import BACKEND,PRELUDE,StorageCase


class ExecutionTests(StorageCase):
    def test_provider_native_scenarios(self):
        result=self.python(str(BACKEND/'tests/ai_execution_scenarios.py'),STITCH_AI_ENABLED='1')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('Ran 0 tests',result.stderr)

    def test_v27_upgrade_keeps_old_rows_and_rolls_back_failure_and_crash(self):
        prior=BACKEND/'app/db/versions/v0027_ai_import_consent'
        self.assertEqual(hashlib.sha256(prior.with_suffix('.sql').read_bytes()+b'\0'+prior.with_suffix('.py').read_bytes()).hexdigest(),
                         '296fab17b6275b2f18e0e9fd60d9bfe2dea46841ac670931b162c87cb6be9993')
        seeded=self.python('-c',"from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:27]\n"+PRELUDE+"""
owner=setup()
from ai_import_scenarios import config
from app.core.database import database
made=owner.post('/api/import-ai/connections',json={'operation_id':'prior-connection','scope':'server',
    'config':config(monthly_limit='2',member_limit='1',job_limit='0.5'),'api_key':'invented-prior-key'})
assert made.status_code==200,made.text
assert owner.put('/api/import-ai/default',json={'operation_id':'prior-default','version':0,'connection_id':made.json()['id']}).status_code==200
with database(write=True) as conn:conn.execute('DELETE FROM sessions')
""",STITCH_AI_ENABLED='1')
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before=self.everything();files=self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0028_ai_import_results');self.assertEqual(self.everything(),before,failure)
        self.start();after=self.upgraded(before[1])
        for table,rows in before[1].items():
            if table!='schema_migrations':self.assertEqual(after[table],rows,table)
        for table in ('ai_import_outcomes','ai_import_results','ai_import_result_targets'):self.assertEqual(after[table],[])
        self.assertEqual(self.library_files(),files)
