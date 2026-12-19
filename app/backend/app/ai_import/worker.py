"""Two supervised attempts at a time; no automatic network retries or restart replay."""
import hashlib
import json
import logging
import queue
import shutil
import threading

from fastapi import HTTPException

from app.ai_import import accounting as ledger,consent,execution,proposals,results
from app.core import features
from app.core.database import database
from app.extraction import service as extraction
from app.native import service as native
from app.projects.revisions import SOURCE_LOCK

SECONDS=180
_workers=threading.BoundedSemaphore(2)


class Executor:
    def __init__(self):
        self.waiting=queue.Queue(maxsize=16);self.lock=threading.Lock();self.started=0
    def ready(self,config):return config['provider'] in ('openai','anthropic','openai_compatible','ollama')
    def enqueue(self,attempt_id):
        with self.lock:
            while self.started<2:
                threading.Thread(target=self._work,name='import-assistance',daemon=True).start()
                self.started+=1
            self.waiting.put_nowait(attempt_id)
    def _work(self):
        while True:
            attempt_id=self.waiting.get()
            try:run(attempt_id)
            except Exception as error:
                logging.getLogger('stitch.import-ai').error('AI attempt %s ended (%s)',attempt_id,type(error).__name__)
                try:
                    with database(write=True) as conn:
                        row=conn.execute('SELECT user_id FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()
                        if row:
                            ledger.cancel(conn,row['user_id'],attempt_id)
                            conn.execute('DELETE FROM ai_import_consents WHERE attempt_id=?',(attempt_id,))
                except Exception:pass  # restart/expiry retains the conservative receipt if storage is unavailable
            finally:self.waiting.task_done()


def install():execution.handler=Executor()


def wanted(attempt_id):
    if not features.ai_enabled():return False
    with database() as conn:
        row=conn.execute("SELECT * FROM ai_import_attempts WHERE id=? AND state='sending'",(attempt_id,)).fetchone()
        if row is None:return False
        body=conn.execute('SELECT id FROM ai_import_consents WHERE attempt_id=?',(attempt_id,)).fetchone()
        if body is None:return False
        try:consent._kept(conn,{'id':row['user_id']},body['id'])
        except HTTPException:return False
        return True


def run(attempt_id):
    folder=None
    with _workers:
        claimed=consent.claim(attempt_id)
        if claimed is None:return
        outcome={'code':'provider_unavailable','usage':None,'proposal':None}
        try:
            said,folder=extraction._child({'mode':'ai_provider','seconds':SECONDS,**claimed},lambda:not wanted(attempt_id),SECONDS,extraction_id='ai:'+attempt_id)
            if folder:
                path=folder/'result.json'
                if path.stat().st_size!=said['size'] or said['size']>proposals.MOST_REPLY+8192:raise ValueError()
                raw=path.read_bytes()
                if hashlib.sha256(raw).hexdigest()!=said['result']:raise ValueError()
                outcome=json.loads(raw)
                if set(outcome)!={'code','usage','proposal'}:raise ValueError()
            else:outcome['code']='provider_timeout' if said.get('failure')=='timeout' else 'provider_cancelled' if said.get('failure')=='cancelled' else 'provider_unavailable'
            if outcome['proposal'] is not None:proposals.validate(outcome['proposal'],claimed['payload']['input']['units'])
        except Exception:outcome={'code':'provider_invalid','usage':None,'proposal':None}
        finally:
            if folder:shutil.rmtree(folder,ignore_errors=True)
        published=False
        with SOURCE_LOCK:
            with database(write=True) as conn:
                row=conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()
                if row is None:return
                if outcome['proposal'] is not None and features.ai_enabled():
                    try:published=results.publish(conn,attempt_id,outcome['proposal'])
                    except (HTTPException,proposals.Invalid):outcome['code']='provider_result_unavailable'
                ledger.settle(conn,row['user_id'],attempt_id,'succeeded' if published else 'failed',outcome['usage'])
                conn.execute('INSERT OR IGNORE INTO ai_import_outcomes VALUES (?,?,?)',(attempt_id,outcome['code'],ledger.stamp()))
                conn.execute('DELETE FROM ai_import_consents WHERE attempt_id=?',(attempt_id,))
        if published:native.wake()
