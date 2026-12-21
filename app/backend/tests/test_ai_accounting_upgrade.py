"""The additive accounting upgrade keeps configured v25 connections and keys."""
import hashlib
from contextlib import closing
import sqlite3

from test_projects import BACKEND, PRELUDE, REBUILT, StorageCase, as_upgraded


class Upgrade(StorageCase):
    def test_v25_configuration_survives_failure_crash_and_upgrade_with_no_attempts(self):
        prior=BACKEND/'app/db/versions/v0025_ai_import_controls'
        self.assertEqual(hashlib.sha256(prior.with_suffix('.sql').read_bytes()+b'\0'+prior.with_suffix('.py').read_bytes()).hexdigest(),
                         '1f85f18f998bdec857f30530f42cc7f88bd4786236d39403e976b238021cb5df')
        seeded=self.python('-c',"from app.db import upgrade\nreal=upgrade.available\nupgrade.available=lambda:real()[:25]\n"+PRELUDE+"""
owner=setup()
from ai_import_scenarios import config
assert owner.post('/api/import-ai/connections',json={'operation_id':'previous-connection','scope':'personal','config':config(),'api_key':'invented-prior-key'}).status_code==200
assert owner.put('/api/import-ai/limits',json={'operation_id':'previous-limits','version':0,'currency':'USD','monthly_limit':'4.123456','job_limit':'0.5'}).status_code==200
from app.core.database import database
with database(write=True) as conn:
    conn.execute('DELETE FROM sessions')
""",STITCH_AI_ENABLED='1')
        self.assertEqual(seeded.returncode,0,seeded.stdout+seeded.stderr)
        before,files=self.everything(),self.library_files()
        for failure in ('migration','crash'):
            self.fail_to_start(failure,'v0026_ai_import_accounting')
            self.assertEqual(self.everything(),before,failure)
        self.start()
        after=self.upgraded(before[1])
        for name,rows in before[1].items():
            if name!='schema_migrations':
                self.assertEqual(after[name],rows,name)
        self.assertEqual(after['schema_migrations'][:25],before[1]['schema_migrations'])
        self.assertEqual(after['ai_import_attempts'],[])
        self.assertEqual(self.library_files(),files)
        with closing(sqlite3.connect(self.db)) as conn:
            kept={row[1]:row for row in before[0]}
            for row in conn.execute('SELECT type,name,tbl_name,sql FROM sqlite_master'):
                if row[1] in kept and row[1] not in REBUILT:
                    self.assertEqual(row,(*kept[row[1]][:3],as_upgraded(row[1],kept[row[1]][3])),row[1])
