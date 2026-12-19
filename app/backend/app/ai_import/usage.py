"""Own usage and operator-funded totals. Source bodies never enter these views."""
import base64
import json
import re

from fastapi import Body, Depends
from fastapi.responses import JSONResponse

from app.ai_import import accounting as ledger, requests, settings, values
from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects.service import _fields, _identifier
from app.sharing import access


def _period(value):
    value=value or ledger.stamp()[:7]
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])',value):
        fail(400,'ai_usage_filter','Choose a month for this report')
    return value


def _row_view(conn,row,own=False):
    snap=json.loads(row['snapshot_json']);cfg=snap['config']
    recorded=conn.execute('SELECT * FROM ai_import_reconciliations WHERE attempt_id=?',(row['id'],)).fetchone()
    result={key:row[key] for key in ('id','scope','billing','currency','period','state','created_at','started_at','finished_at')}
    result.update(provider=cfg['provider'],model=cfg['model'],cost_state='recorded' if recorded else row['cost_state'],
                  quoted_cost=values.amount(row['reserved_micro']),estimated_cost=values.amount(row['estimated_cost_micro']),
                  recorded_cost=values.amount(recorded['amount_micro']) if recorded else None,
                  exposure=values.amount(recorded['amount_micro'] if recorded else row['exposure_micro']),
                  input_rate=values.amount(cfg['input_micro']),output_rate=values.amount(cfg['output_micro']),rate_date=cfg['rate_date'],
                  usage=json.loads(row['usage_json']) if row['usage_json'] else None,
                  expected=ledger.digest([row['id'],row['state'],row['cost_state'],row['exposure_micro'],row['settlement_sha256']]))
    if own:
        result['job_id']=row['job_id']
        title=conn.execute('SELECT r.title FROM extraction_jobs e JOIN recipes r ON r.id=e.recipe_id '
                           'JOIN pattern_owners o ON o.recipe_id=r.id AND o.user_id=e.owner_id '
                           'WHERE e.id=? AND e.owner_id=? AND r.deleted_at IS NULL',(row['job_id'],row['user_id'])).fetchone()
        result['source_title']=title[0] if title else None
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_outcomes'").fetchone():
            outcome=conn.execute('SELECT code FROM ai_import_outcomes WHERE attempt_id=?',(row['id'],)).fetchone()
            result['failure_code']=outcome[0] if outcome else None
            result['result_available']=bool(conn.execute('SELECT 1 FROM ai_import_results r JOIN native_drafts d ON d.id=r.native_draft_id WHERE r.attempt_id=? '
                'AND r.expires_at>? AND (d.expires_at IS NULL OR d.expires_at>?)',(row['id'],ledger.stamp(),ledger.stamp())).fetchone())
    return result


def _groups(conn,where,args):
    rows=conn.execute("SELECT a.currency,a.billing,json_extract(a.snapshot_json,'$.config.provider') AS provider,"
                      "json_extract(a.snapshot_json,'$.config.model') AS model,COUNT(*) AS attempts,"
                      "SUM(CASE WHEN r.attempt_id IS NULL AND a.cost_state='estimated' THEN COALESCE(a.estimated_cost_micro,0) ELSE 0 END) AS estimated,"
                      "SUM(COALESCE(r.amount_micro,0)) AS recorded,"
                      "SUM(CASE WHEN r.attempt_id IS NULL AND a.cost_state='held' THEN a.exposure_micro ELSE 0 END) AS held,"
                      "SUM(CASE WHEN r.attempt_id IS NULL AND a.cost_state='unknown' THEN a.exposure_micro ELSE 0 END) AS unknown_exposure,"
                      "SUM(CASE WHEN r.attempt_id IS NULL AND a.cost_state='unknown' THEN 1 ELSE 0 END) AS unknown_count "
                      'FROM ai_import_attempts a LEFT JOIN ai_import_reconciliations r ON r.attempt_id=a.id WHERE '+where+
                      ' GROUP BY a.currency,a.billing,provider,model ORDER BY a.currency,a.billing,provider,model LIMIT 1001',args).fetchall()
    return [{**{k:row[k] for k in ('currency','billing','provider','model','attempts','unknown_count')},
             **{k:values.amount(row[k]) for k in ('estimated','recorded','held','unknown_exposure')}} for row in rows[:1000]],len(rows)>1000


def _cursor(value):
    if value is None:
        return None
    try:
        if not isinstance(value,str) or len(value)>256:
            raise ValueError()
        decoded=json.loads(base64.urlsafe_b64decode(value+'='*(-len(value)%4)))
        if not isinstance(decoded,list) or len(decoded)!=2 or not all(isinstance(x,str) for x in decoded) or len(decoded[0])>40 or len(decoded[1])>100:
            raise ValueError()
        return decoded
    except (ValueError,TypeError,UnicodeError):
        fail(400,'ai_usage_filter','Please refresh this usage report')


def mine(period:str|None=None,cursor:str|None=None,user:dict=Depends(get_current_user)):
    month=_period(period);after=_cursor(cursor)
    with database() as conn:
        access.member_now(conn,user)
        where,args='a.user_id=? AND a.period=?',[user['id'],month]
        groups,limited=_groups(conn,where,args)
        if after:
            where+=' AND (a.created_at<? OR (a.created_at=? AND a.id<?))';args.extend((after[0],after[0],after[1]))
        rows=conn.execute('SELECT a.* FROM ai_import_attempts a WHERE '+where+' ORDER BY a.created_at DESC,a.id DESC LIMIT 51',args).fetchall()
        next_cursor=base64.urlsafe_b64encode(ledger.encode([rows[49]['created_at'],rows[49]['id']]).encode()).decode().rstrip('=') if len(rows)>50 else None
        return {'period':month,'groups':groups,'groups_limited':limited,'attempts':[_row_view(conn,row,own=True) for row in rows[:50]],'next':next_cursor}


def funded(period:str|None=None,cursor:str|None=None,user:dict=Depends(get_current_user)):
    month=_period(period);after=_cursor(cursor)
    with database() as conn:
        settings._admin(conn,user,required=True)
        groups,limited=_groups(conn,"a.scope='server' AND a.period=?",(month,))
        where="a.scope='server' AND a.billing='hosted' AND a.cost_state='unknown' AND r.attempt_id IS NULL AND a.state NOT IN ('reserved','sending') AND a.period=?"
        args=[month]
        if after:
            where+=' AND (a.created_at<? OR (a.created_at=? AND a.id<?))';args.extend((after[0],after[0],after[1]))
        rows=conn.execute('SELECT a.* FROM ai_import_attempts a LEFT JOIN ai_import_reconciliations r ON r.attempt_id=a.id WHERE '+where+' ORDER BY a.created_at DESC,a.id DESC LIMIT 101',args).fetchall()
        next_cursor=base64.urlsafe_b64encode(ledger.encode([rows[99]['created_at'],rows[99]['id']]).encode()).decode().rstrip('=') if len(rows)>100 else None
        return {'period':month,'groups':groups,'groups_limited':limited,'unresolved':[_row_view(conn,row) for row in rows[:100]],'next':next_cursor}


def exported(period:str|None=None,user:dict=Depends(get_current_user)):
    month=_period(period)
    with database() as conn:
        access.member_now(conn,user)
        rows=conn.execute('SELECT * FROM ai_import_attempts WHERE user_id=? AND period=? ORDER BY created_at,id LIMIT 10001',(user['id'],month)).fetchall()
        if len(rows)>10000:
            fail(413,'ai_usage_export_large','This monthly report is too large to download at once')
        return JSONResponse({'schema':'stitch-ai-import-usage','version':1,'period':month,'attempts':[_row_view(conn,row,own=True) for row in rows]},
                            headers={'Content-Disposition':'attachment; filename="import-ai-usage.json"','Cache-Control':'no-store'})


def reconcile(attempt_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','expected','amount','confirm'})
    operation=_identifier(data.get('operation_id'),'operation_id')
    if data.get('confirm') is not True:
        fail(400,'ai_cost_confirm','Confirm the amount you checked with the provider')
    amount=settings._value(values.money,data.get('amount'),'amount')
    with database(write=True) as conn:
        access.member_now(conn,user)
        row=conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()
        if row is None or (row['scope']=='personal' and row['user_id']!=user['id']):
            fail(404,'ai_attempt_unknown','This usage record is not available')
        if row['scope']=='server':
            settings._admin(conn,user,required=True)
        before=_row_view(conn,row,own=row['user_id']==user['id'])
        old,sha=requests.previous(conn,user,operation,'reconcile',[attempt_id,data])
        if old:
            return before
        if before['cost_state']!='unknown' or row['billing']!='hosted' or row['state'] in ('reserved','sending') or data.get('expected')!=before['expected']:
            fail(409,'ai_cost_changed','This cost record changed. Please open it again')
        conn.execute('INSERT INTO ai_import_reconciliations VALUES (?,?,?,?,?)',(attempt_id,amount,row['currency'],user['id'],ledger.stamp()))
        requests.remember(conn,user,operation,'reconcile',sha,attempt_id)
        return _row_view(conn,row,own=row['user_id']==user['id'])
