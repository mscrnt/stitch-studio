"""Attempt accounting without any transport. Minimal real SQLite and invented settings."""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.ai_import import accounting as ledger, accounting_store, values

VERSIONS = Path(__file__).resolve().parents[1] / 'app/db/versions'
SOURCE, PAYLOAD = '1'*64, '2'*64


class Accounting(unittest.TestCase):
    def setUp(self):
        enabled=mock.patch.dict(os.environ,{'STITCH_AI_ENABLED':'1'});enabled.start();self.addCleanup(enabled.stop)
        clock=mock.patch.object(ledger,'stamp',return_value='2026-12-18T12:00:00+00:00');clock.start();self.addCleanup(clock.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'ledger.db'
        with self.db() as conn:
            conn.execute("CREATE TABLE users (id TEXT PRIMARY KEY,disabled_at TEXT,admission TEXT DEFAULT 'active',temporary_until TEXT,is_admin INTEGER DEFAULT 0)")
            conn.execute('CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT)')
            conn.executemany('INSERT INTO users(id) VALUES (?)',[('ana',),('ben',)])
            for version in ('v0025_ai_import_controls','v0026_ai_import_accounting'):
                conn.executescript((VERSIONS/(version+'.sql')).read_text())
            conn.executemany('INSERT INTO ai_import_limits VALUES (?,?,?,?,?,?)',[(who,'USD',10_000_000,3_000_000,1,'now') for who in ('ana','ben')])
            self.add_connection(conn,'one')

    def db(self):
        conn = sqlite3.connect(self.path,timeout=5,isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        self.addCleanup(conn.close)
        return conn

    def add_connection(self, conn, name, server=False, **more):
        fields = {'name':'Invented connection','provider':'openai_compatible','base_url':'https://invented.example.test/v1',
                  'model':'invented-model','billing':'hosted','currency':'USD','input_rate':'1','output_rate':'1000',
                  'rate_date':'2026-12-18','output_limit':1000,'enabled':True,
                  **({'monthly_limit':'4','member_limit':'1.5','job_limit':'1.5'} if server else {}),**more}
        cfg = values.connection(fields,server=server);enabled = cfg.pop('enabled')
        conn.execute('INSERT INTO ai_import_connections (id,owner_id,scope,config_json,enabled,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                     (name,None if server else 'ana','server' if server else 'personal',ledger.encode(cfg),int(enabled),'now','now'))
        conn.execute('INSERT INTO ai_import_keys VALUES (?,?)',(name,'invented-key-never-in-a-snapshot'))

    def reserve(self,conn,operation='op',user='ana',connection='one',job='job'):
        snapshot, consent = ledger.plan(conn,user,connection,job,SOURCE,PAYLOAD,100)
        return ledger.reserve(conn,user,operation,snapshot,consent)

    def fail(self,code,call):
        with self.assertRaises(ledger.Refused) as found:
            call()
        self.assertEqual(found.exception.code,code)

    def row(self,conn,attempt_id):
        return conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()

    def test_exact_snapshot_replay_claim_and_changed_consent(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        snapshot, consent=ledger.plan(conn,'ana','one','job',SOURCE,PAYLOAD,100)
        row=ledger.reserve(conn,'ana','op',snapshot,consent)
        self.assertEqual(row['reserved_micro'],1_000_100)
        self.assertNotIn('invented-key-never',row['snapshot_json'])
        self.assertNotIn('Invented connection',row['snapshot_json'])
        self.assertEqual(ledger.reserve(conn,'ana','op',snapshot,consent)['id'],row['id'])
        with mock.patch.object(ledger,'stamp',return_value='2027-01-01T00:00:00+00:00'):
            self.fail('ai_consent_changed',lambda:ledger.reserve(conn,'ana','next-period',snapshot,consent))
        conn.execute("UPDATE ai_import_connections SET version=version+1 WHERE id='one'")
        self.fail('ai_consent_changed',lambda:ledger.reserve(conn,'ana','other',snapshot,consent))
        fresh,changed=ledger.plan(conn,'ana','one','job',SOURCE,PAYLOAD,100)
        self.fail('operation_reused',lambda:ledger.reserve(conn,'ana','op',fresh,changed))
        self.assertFalse(ledger.begin(conn,'ana',row['id'],lambda *a:True))
        self.assertEqual(self.row(conn,row['id'])['exposure_micro'],0)
        self.assertFalse(ledger.currency_in_use(conn,'EUR',user_id='ana'),'an unsent cancellation has no spending to carry across')
        row=self.reserve(conn,'new')
        self.assertTrue(ledger.begin(conn,'ana',row['id'],lambda *a:True))
        self.assertFalse(ledger.begin(conn,'ana',row['id'],lambda *a:True),'replay never authorizes another send')
        self.fail('ai_connection_unknown',lambda:ledger.plan(conn,'ben','one','job',SOURCE,PAYLOAD,100))
        conn.commit()

    def test_two_concurrent_reservations_cannot_both_spend_the_last_allowance(self):
        with self.db() as conn:
            conn.execute("UPDATE ai_import_limits SET monthly_micro=1500000,job_micro=1500000 WHERE user_id='ana'")
            snapshot,consent=ledger.plan(conn,'ana','one','job',SOURCE,PAYLOAD,100)
        barrier=threading.Barrier(2)
        def ask(operation):
            conn=sqlite3.connect(self.path,timeout=5,isolation_level=None);conn.row_factory=sqlite3.Row
            try:
                barrier.wait(timeout=5);conn.execute('BEGIN IMMEDIATE')
                try:
                    result=ledger.reserve(conn,'ana',operation,snapshot,consent)['id'];conn.commit();return result
                except ledger.Refused as error:
                    conn.rollback();return error.code
            finally:
                conn.close()
        with ThreadPoolExecutor(max_workers=2) as workers:
            results=list(workers.map(ask,('one','two')))
        self.assertEqual(results.count('ai_budget_exceeded'),1)
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*),SUM(exposure_micro) FROM ai_import_attempts').fetchone()[:],(1,1_000_100))

    def test_personal_connections_share_a_limit_and_server_member_allowances_are_separate(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        self.add_connection(conn,'two')
        conn.execute("UPDATE ai_import_limits SET monthly_micro=1500000,job_micro=1500000 WHERE user_id='ana'")
        personal=self.reserve(conn)
        self.fail('ai_budget_exceeded',lambda:self.reserve(conn,'two',connection='two',job='another'))
        ledger.cancel(conn,'ana',personal['id'])
        conn.execute("UPDATE ai_import_limits SET monthly_micro=10000000 WHERE user_id='ana'")
        personal=self.reserve(conn,'job-first')
        ledger.begin(conn,'ana',personal['id'],lambda *a:True)
        ledger.settle(conn,'ana',personal['id'],'succeeded',{'input_tokens':100,'output_tokens':600,'unpriced_units':{}})
        self.fail('ai_budget_exceeded',lambda:self.reserve(conn,'job-retry'))
        another=self.reserve(conn,'another-job',job='another')
        ledger.cancel(conn,'ana',another['id'])
        self.add_connection(conn,'funded',server=True)
        first=self.reserve(conn,'funded',connection='funded')
        self.fail('ai_consent_changed',lambda:ledger.reserve(conn,'ben','copied-consent',json.loads(first['snapshot_json']),first['consent_sha256']))
        self.fail('ai_budget_exceeded',lambda:self.reserve(conn,'member',connection='funded',job='another'))
        ben=self.reserve(conn,'ben',user='ben',connection='funded')
        self.assertEqual(ben['scope'],'server')
        self.assertEqual(ledger.cancel(conn,'ben',ben['id'])['exposure_micro'],0)
        self.assertEqual(self.row(conn,first['id'])['exposure_micro'],1_000_100)
        config=json.loads(conn.execute("SELECT config_json FROM ai_import_connections WHERE id='funded'").fetchone()[0])
        config['monthly_micro']=1_500_000
        conn.execute("UPDATE ai_import_connections SET config_json=?,version=version+1 WHERE id='funded'",(ledger.encode(config),))
        self.fail('ai_budget_exceeded',lambda:self.reserve(conn,'pool-full',user='ben',connection='funded'))
        conn.commit()

    def test_unknown_cost_stays_reserved_and_late_usage_does_not_undo_cancellation(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        row=self.reserve(conn);ledger.begin(conn,'ana',row['id'],lambda *a:True)
        unknown=ledger.settle(conn,'ana',row['id'],'failed',None)
        self.assertEqual((unknown['cost_state'],unknown['estimated_cost_micro'],unknown['exposure_micro']),('unknown',None,1_000_100))
        self.assertEqual(ledger.settle(conn,'ana',row['id'],'failed',None),unknown)
        self.fail('ai_attempt_settled',lambda:ledger.settle(conn,'ana',row['id'],'succeeded',None))
        retry=self.reserve(conn,'retry');ledger.begin(conn,'ana',retry['id'],lambda *a:True)
        cancelled=ledger.cancel(conn,'ana',retry['id']);self.assertEqual(cancelled['cost_state'],'unknown')
        usage={'input_tokens':101,'output_tokens':3,'unpriced_units':{}}
        done=ledger.settle(conn,'ana',retry['id'],'succeeded',usage)
        self.assertEqual((done['state'],done['cost_state'],done['estimated_cost_micro']),('cancelled','estimated',3101))
        self.assertEqual(conn.execute('SELECT SUM(exposure_micro) FROM ai_import_attempts WHERE user_id=?',('ana',)).fetchone()[0],1_003_201)
        larger=self.reserve(conn,'larger')
        ledger.begin(conn,'ana',larger['id'],lambda *a:True)
        charged=ledger.settle(conn,'ana',larger['id'],'succeeded',{'input_tokens':100,'output_tokens':2000,'unpriced_units':{}})
        self.assertGreater(charged['exposure_micro'],charged['reserved_micro'])
        self.fail('ai_budget_exceeded',lambda:self.reserve(conn,'over-limit'))
        conn.commit()

    def test_unpriced_and_malformed_usage_are_unknown_but_local_compute_has_no_api_invoice(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        first=self.reserve(conn);ledger.begin(conn,'ana',first['id'],lambda *a:True)
        unpriced=ledger.settle(conn,'ana',first['id'],'succeeded',{'input_tokens':10,'output_tokens':2,'unpriced_units':{'images':1}})
        self.assertEqual(unpriced['cost_state'],'unknown');self.assertIsNone(unpriced['estimated_cost_micro'])
        second=self.reserve(conn,'bad');ledger.begin(conn,'ana',second['id'],lambda *a:True)
        bad=ledger.settle(conn,'ana',second['id'],'failed',{'input_tokens':False,'output_tokens':2,'unpriced_units':{}})
        self.assertEqual(bad['cost_state'],'unknown');self.assertIsNone(bad['usage_json'])
        self.add_connection(conn,'zero-rate',input_rate='0',output_rate='0')
        zero=self.reserve(conn,'zero-rate',connection='zero-rate');ledger.begin(conn,'ana',zero['id'],lambda *a:True)
        zero=ledger.settle(conn,'ana',zero['id'],'succeeded',None)
        self.assertIsNone(zero['estimated_cost_micro'])
        self.fail('ai_usage_unresolved',lambda:self.reserve(conn,'zero-retry',connection='zero-rate'))
        self.add_connection(conn,'local',provider='ollama',base_url='http://local.example.test:11434',billing='local',input_rate=None,output_rate=None,rate_date=None)
        self.fail('ai_local_operator_only',lambda:self.reserve(conn,'member-local',connection='local'))
        conn.execute("UPDATE users SET is_admin=1 WHERE id='ana'")
        self.fail('ai_local_origin',lambda:self.reserve(conn,'local',connection='local'))
        conn.execute("INSERT INTO ai_import_policy VALUES (1,?,1,'now')",(json.dumps(['http://local.example.test:11434']),))
        local=self.reserve(conn,'local',connection='local');ledger.begin(conn,'ana',local['id'],lambda *a:True)
        done=ledger.settle(conn,'ana',local['id'],'succeeded',{'input_tokens':12,'output_tokens':4,'unpriced_units':{}})
        self.assertEqual((done['cost_state'],done['exposure_micro'],done['estimated_cost_micro']),('local',0,None))
        self.add_connection(conn,'shared-local',server=True,provider='ollama',base_url='http://local.example.test:11434',billing='local',input_rate=None,output_rate=None,rate_date=None)
        self.fail('ai_local_operator_only',lambda:self.reserve(conn,'member-shared-local',user='ben',connection='shared-local'))
        waiting=self.reserve(conn,'local-waiting',connection='local')
        conn.execute("UPDATE users SET is_admin=0 WHERE id='ana'")
        self.assertFalse(ledger.begin(conn,'ana',waiting['id'],lambda *a:True))
        self.assertEqual(self.row(conn,waiting['id'])['exposure_micro'],0)
        conn.commit()

    def test_restart_and_backup_release_unsent_only_and_preserve_live_attempts(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        sending=self.reserve(conn);ledger.begin(conn,'ana',sending['id'],lambda *a:True)
        waiting=self.reserve(conn,'waiting');conn.commit()
        copied=sqlite3.connect(':memory:');copied.row_factory=sqlite3.Row;self.addCleanup(copied.close)
        conn.backup(copied);accounting_store.interrupt(copied)
        self.assertEqual(self.row(copied,waiting['id'])['cost_state'],'not_sent')
        copied_sent=self.row(copied,sending['id'])
        self.assertEqual((copied_sent['state'],copied_sent['cost_state'],copied_sent['exposure_micro']),('unknown','unknown',1_000_100))
        self.assertEqual(self.row(conn,sending['id'])['state'],'sending')
        conn.execute('BEGIN IMMEDIATE');accounting_store.interrupt(conn);accounting_store.interrupt(conn);conn.commit()
        conn.execute('BEGIN IMMEDIATE')
        self.assertFalse(ledger.begin(conn,'ana',sending['id'],lambda *a:True))
        conn.commit()
        self.assertEqual(self.row(conn,waiting['id'])['exposure_micro'],0)

    def test_currency_cannot_hide_spending_and_account_deletion_detaches_funded_usage(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        personal=self.reserve(conn);ledger.begin(conn,'ana',personal['id'],lambda *a:True)
        self.assertTrue(ledger.currency_in_use(conn,'EUR',user_id='ana'))
        self.assertFalse(ledger.currency_in_use(conn,'USD',user_id='ana'))
        self.add_connection(conn,'funded',server=True)
        funded=self.reserve(conn,'funded',connection='funded');ledger.begin(conn,'ana',funded['id'],lambda *a:True)
        conn.execute("DELETE FROM users WHERE id='ana'")
        self.assertIsNone(conn.execute('SELECT 1 FROM ai_import_attempts WHERE id=?',(personal['id'],)).fetchone())
        kept=conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(funded['id'],)).fetchone()
        self.assertIsNone(kept['user_id']);self.assertIsNone(kept['operation_id'])
        self.assertEqual(kept['exposure_micro'],1_000_100)
        settled=ledger.settle(conn,'ana',funded['id'],'succeeded',{'input_tokens':100,'output_tokens':1,'unpriced_units':{}})
        self.assertEqual(settled['estimated_cost_micro'],1100)
        conn.commit()

    def test_source_or_membership_change_prevents_the_first_send(self):
        conn=self.db();conn.execute('BEGIN IMMEDIATE')
        first=self.reserve(conn)
        self.assertFalse(ledger.begin(conn,'ana',first['id'],lambda *a:False))
        second=self.reserve(conn,'second')
        conn.execute("UPDATE users SET temporary_until='later' WHERE id='ana'")
        self.assertFalse(ledger.begin(conn,'ana',second['id'],lambda *a:True))
        self.assertEqual(self.row(conn,second['id'])['exposure_micro'],0)
        conn.execute("UPDATE users SET temporary_until=NULL WHERE id='ana'")
        third=self.reserve(conn,'off')
        with mock.patch.dict(os.environ,{'STITCH_AI_ENABLED':'0'}):
            self.assertFalse(ledger.begin(conn,'ana',third['id'],lambda *a:True))
        self.assertEqual(self.row(conn,third['id'])['exposure_micro'],0)
        fourth=self.reserve(conn,'saved-off')
        conn.execute("INSERT INTO app_settings VALUES ('server_ai_enabled','false')")
        self.assertFalse(ledger.begin(conn,'ana',fourth['id'],lambda *a:True))
        self.assertEqual(self.row(conn,fourth['id'])['exposure_micro'],0)
        conn.commit()


if __name__=='__main__':
    unittest.main()
