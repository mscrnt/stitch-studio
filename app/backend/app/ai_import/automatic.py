"""Bounded background assistance for a newly confirmed import, using the existing import ledger."""
import json
import uuid
from decimal import Decimal
from fastapi import HTTPException
from app.ai_import import accounting as ledger, consent, preferences, proposals, results
from app.core import features
from app.core.database import database
from app.native import service as native
from app.projects import revisions


def ready(conn):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_import_assistance'").fetchone())


def enrol(conn, run_id, user):
    if not ready(conn):return
    chosen=preferences.read(conn,user['id']);identity=preferences.connection(conn,user)
    state='waiting' if identity else 'skipped'
    version=conn.execute('SELECT version FROM ai_import_connections WHERE id=?',(identity,)).fetchone() if identity else None
    conn.execute('INSERT INTO native_import_assistance (run_id,enabled,ocr_enabled,connection_id,state,connection_version,updated_at) VALUES (?,?,?,?,?,?,?)',
                 (run_id,int(chosen['enabled']),int(chosen['ocr_enabled']),identity,state,version[0] if version else None,ledger.stamp()))


def describe(conn, run_id):
    row=conn.execute('SELECT * FROM native_import_assistance WHERE run_id=?',(run_id,)).fetchone() if ready(conn) else None
    return {key:row[key] for key in ('state','attempt_id','first_passage','total','batches','failure_code')} if row else None


def allowed(conn, consent_id):
    if not ready(conn):return True
    row=conn.execute('SELECT a.*,n.owner_id,n.state AS import_state FROM native_import_assistance a '
                     'JOIN native_import_runs n ON n.id=a.run_id WHERE a.consent_id=?',(consent_id,)).fetchone()
    return row is None or (row['state'] in ('preparing','sending') and row['import_state']=='reading' and
                           preferences.read(conn,row['owner_id'])['enabled'])


def cancel(conn, run_id, user):
    if not ready(conn):return
    row=conn.execute('SELECT * FROM native_import_assistance WHERE run_id=?',(run_id,)).fetchone()
    if row and row['state'] in ('waiting','preparing','sending'):
        if row['attempt_id']:
            try:ledger.cancel(conn,user['id'],row['attempt_id'])
            except ledger.Refused:pass
        conn.execute("UPDATE native_import_assistance SET state='cancelled',updated_at=? WHERE run_id=?",(ledger.stamp(),run_id))


def _set(run_id, **change):
    with database(write=True) as conn:
        conn.execute('UPDATE native_import_assistance SET '+','.join(key+'=?' for key in change)+',updated_at=? WHERE run_id=?',
                     (*change.values(),ledger.stamp(),run_id))


def _operation(run_id, kind, first):
    return str(uuid.uuid5(uuid.UUID(run_id),f'auto:{kind}:{first}'))


def advance(run, user):
    """True while work remains. False always leaves an editable draft, never an approval."""
    with database() as conn:
        row=conn.execute('SELECT * FROM native_import_assistance WHERE run_id=?',(run['id'],)).fetchone() if ready(conn) else None
        if row is None or row['state'] not in ('waiting','preparing','sending'):return False
        row=dict(row)
        permitted=preferences.read(conn,user['id'])['enabled'] and features.ai_enabled(conn)
    if not permitted:
        with database(write=True) as conn:cancel(conn,run['id'],user)
        return False
    try:
        return _advance(run,user,row)
    except Exception as error:
        detail=error.detail if isinstance(error,HTTPException) else {'code':error.code if isinstance(error,ledger.Refused) else 'ai_import_unavailable'}
        code=detail.get('code','ai_import_unavailable') if isinstance(detail,dict) else 'ai_import_unavailable'
        with database(write=True) as conn:
            cancel(conn,run['id'],user)
            conn.execute("UPDATE native_import_assistance SET state='failed',failure_code=?,updated_at=? WHERE run_id=? AND state='cancelled'",(code,ledger.stamp(),run['id']))
        return False


def _advance(run,user,row):
    first=row['first_passage']
    if row['state']=='preparing':
        return True  # Another worker owns this preparation. Restart recovery never replays it.
    if row['state']=='waiting':
        with database(write=True) as conn:
            version=conn.execute('SELECT version FROM ai_import_connections WHERE id=? AND archived_at IS NULL',(row['connection_id'],)).fetchone()
            if version is None or version[0]!=row['connection_version']:
                conn.execute("UPDATE native_import_assistance SET state='failed',failure_code='ai_settings_changed',updated_at=? WHERE run_id=? AND state='waiting'",(ledger.stamp(),run['id']))
                return False
            claimed=conn.execute("UPDATE native_import_assistance SET state='preparing',updated_at=? WHERE run_id=? AND state='waiting'",
                                 (ledger.stamp(),run['id'])).rowcount
        if not claimed:return True
        base=json.loads(native.read_document(run['draft_id'],None,user).body)
        chosen=json.loads(run['settings_json'])
        shown=consent.preview(run['recipe_id'],{'operation_id':_operation(run['id'],'preview',first),
            'extraction_id':run['extraction_id'],'connection_id':row['connection_id'],'draft_id':run['draft_id'],
            'first_passage':first,'passage_count':proposals.DEFAULT_PASSAGES,**chosen},user)
        quote=int(Decimal(shown['quoted_cost'] or '0')*1_000_000)
        with database() as conn:
            saved=conn.execute('SELECT snapshot_json FROM ai_import_consents WHERE id=?',(shown['id'],)).fetchone()
            snapshot=json.loads(saved[0])
        budget=(snapshot['limits'] or {}).get('job_micro')
        if budget is not None and row['quoted_micro']+quote>budget:
            consent.remove(shown['id'],user)
            _set(run['id'],state='failed',failure_code='ai_budget_exceeded')
            return False
        passages=shown['source']['passages']
        with database(write=True) as conn:
            current=conn.execute("SELECT a.state,n.state AS import_state FROM native_import_assistance a JOIN native_import_runs n ON n.id=a.run_id WHERE a.run_id=?",(run['id'],)).fetchone()
            if current is None or current['state']!='preparing' or current['import_state']!='reading' or not preferences.read(conn,user['id'])['enabled']:
                return False
            conn.execute('UPDATE native_import_assistance SET consent_id=?,base_version=?,base_sha256=?,next_passage=?,total=?,quoted_micro=?,budget_micro=? WHERE run_id=?',
                (shown['id'],base['version'],base['document_sha256'],passages['last']+1,passages['total'],row['quoted_micro']+quote,budget,run['id']))
        attempt=consent.confirm(shown['id'],{'operation_id':_operation(run['id'],'confirm',first),'consent_sha256':shown['consent_sha256'],'confirm':True},user)
        with database(write=True) as conn:
            current=conn.execute('SELECT state FROM native_import_assistance WHERE run_id=?',(run['id'],)).fetchone()
            if current is None or current['state']!='preparing':
                ledger.cancel(conn,user['id'],attempt['id']);return False
            conn.execute("UPDATE native_import_assistance SET state='sending',attempt_id=?,batches=batches+1,updated_at=? WHERE run_id=?",
                         (attempt['id'],ledger.stamp(),run['id']))
        return True
    value=results.one(row['attempt_id'],user)
    if value['attempt']['state'] in ('reserved','sending'):return True
    if value['attempt']['state']!='succeeded' or not value['result']:
        _set(run['id'],state='failed',failure_code=value['attempt'].get('failure_code') or 'ai_import_unavailable');return False
    if value['result']['draft']['status'] in ('queued','running'):return True
    current=native.one(run['draft_id'],user)
    if current['version']!=row['base_version']:
        _set(run['id'],state='failed',failure_code='draft_changed');return False
    targets=[entry['target'] for entry in value['result']['entries']]
    # Serialize the automatic edit with stopping help or changing the standing preference.
    # The user's version still guards against edits made in another window.
    with revisions.SOURCE_LOCK:
        with database() as conn:
            current=conn.execute('SELECT a.state,n.state AS import_state FROM native_import_assistance a JOIN native_import_runs n ON n.id=a.run_id WHERE a.run_id=?',(run['id'],)).fetchone()
            if current is None or current['state']!='sending' or current['import_state']!='reading' or not preferences.read(conn,user['id'])['enabled'] or not features.ai_enabled(conn):
                return False
        if targets:
            results.apply(row['attempt_id'],{'operation_id':_operation(run['id'],'apply',first),'draft_id':run['draft_id'],
                'base_version':row['base_version'],'base_sha256':row['base_sha256'],'selected':targets,'confirm':True},user)
        if row['next_passage']>row['total']:
            _set(run['id'],state='review',failure_code=None)
            return False
        if row['batches']>=8:
            _set(run['id'],state='failed',failure_code='ai_import_partial')
            return False
        _set(run['id'],state='waiting',first_passage=row['next_passage'],attempt_id=None,consent_id=None)
    return True
