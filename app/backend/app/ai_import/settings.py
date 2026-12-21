"""Private import connections and spending settings. Saving never contacts a provider."""
import hashlib
import json
import uuid
from datetime import datetime, timezone

from fastapi import Body, Depends
from fastapi.responses import JSONResponse

from app.ai_import import accounting, policy as local_policy, requests, values
from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects.service import _fields, _identifier, _integer
from app.sharing import access

MAX_PERSONAL, MAX_SERVER = 20, 10


def stamp():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',',':'), allow_nan=False)


def _admin(conn, user, required=False):
    access.member_now(conn,user)
    found = bool(conn.execute('SELECT is_admin FROM users WHERE id=?',(user['id'],)).fetchone()[0])
    if required and not found:
        fail(403,'admin_required','An administrator needs to change these server settings')
    return found


def _value(call, *args, **kwargs):
    try:
        return call(*args,**kwargs)
    except values.Invalid as problem:
        fail(400,'ai_settings_invalid','Please check this setting',field=problem.field)


def _asked(conn,user,operation,purpose,data,subject=None):
    digest=hashlib.sha256(encode(data).encode()).hexdigest()
    old=conn.execute('SELECT * FROM ai_import_requests WHERE user_id=? AND operation_id=?',(user['id'],operation)).fetchone()
    if old and (old['purpose']!=purpose or old['request_sha256']!=digest or (subject is not None and old['subject_id']!=subject)):
        fail(409,'operation_reused','Please try this change again with a new request')
    return old,digest


def _remember(conn,user,operation,purpose,digest,subject):
    conn.execute('INSERT INTO ai_import_requests VALUES (?,?,?,?,?,?)',(user['id'],operation,purpose,digest,subject,stamp()))


def _row(conn,user,connection_id,archived=False):
    admin=_admin(conn,user)
    row=conn.execute('SELECT * FROM ai_import_connections WHERE id=?',(connection_id,)).fetchone()
    if row is None or not (row['owner_id']==user['id'] or (row['scope']=='server' and admin)) or (not admin and local_policy.local(conn,json.loads(row['config_json']))):
        fail(404,'ai_connection_unknown','This connection is not available')
    if row['archived_at'] and not archived:
        fail(410,'ai_connection_gone','This connection was removed')
    return row


def _limits(conn,user_id):
    row=conn.execute('SELECT * FROM ai_import_limits WHERE user_id=?',(user_id,)).fetchone()
    return {'currency':row['currency'] if row else 'USD','monthly_limit':values.amount(row['monthly_micro'] if row else 0),
            'job_limit':values.amount(row['job_micro'] if row else 0),'version':row['version'] if row else 0}


def _policy(conn):
    row=conn.execute('SELECT * FROM ai_import_policy WHERE singleton=1').fetchone()
    return {'origins':json.loads(row['local_origins_json']) if row else [],'version':row['version'] if row else 0,'allow_personal':local_policy.personal_allowed(conn)}


def _view(conn,row):
    config=json.loads(row['config_json'])
    key_set=bool(conn.execute('SELECT 1 FROM ai_import_keys WHERE connection_id=?',(row['id'],)).fetchone())
    reason=None
    if row['scope']=='personal' and not local_policy.personal_allowed(conn):
        reason='personal_not_allowed'
    elif not row['enabled']:
        reason='disabled'
    elif local_policy.local(conn,config) and values.origin(config['base_url']) not in _policy(conn)['origins']:
        reason='local_origin'
    elif config['billing']=='hosted':
        if not key_set and config['provider']!='openai_compatible':
            reason='key_missing'
        elif config['input_micro'] is None or config['output_micro'] is None:
            reason='rates_missing'
        elif row['scope']=='server' and min(config['monthly_micro'],config['member_micro'],config['job_micro'])==0:
            reason='budget_missing'
        elif row['scope']=='personal':
            limits=_limits(conn,row['owner_id'])
            if limits['currency']!=config['currency']:
                reason='currency'
            elif limits['monthly_limit']=='0.000000' or limits['job_limit']=='0.000000':
                reason='budget_missing'
    tested=False
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_results'").fetchone():
        tested=bool(conn.execute("SELECT 1 FROM ai_import_attempts a JOIN ai_import_results r ON r.attempt_id=a.id WHERE a.connection_id=? "
            "AND a.state='succeeded' AND json_extract(a.snapshot_json,'$.connection_version')=? AND r.expires_at>? LIMIT 1",(row['id'],row['version'],stamp())).fetchone())
    return {'id':row['id'],'scope':row['scope'],'version':row['version'],'enabled':bool(row['enabled']),
            'config':values.public(config),'key_set':key_set,'needs':reason,'tested':tested}


def read(user:dict=Depends(get_current_user)):
    from app.ai_import import preferences
    with database() as conn:
        admin=_admin(conn,user)
        own=conn.execute("SELECT * FROM ai_import_connections WHERE owner_id=? AND archived_at IS NULL ORDER BY created_at,id",(user['id'],)).fetchall()
        shared=conn.execute("SELECT * FROM ai_import_connections WHERE scope='server' AND archived_at IS NULL "
                            + ('' if admin else 'AND enabled=1 ') + 'ORDER BY created_at,id').fetchall()
        offered=[_view(conn,row) for row in shared if not local_policy.local(conn,json.loads(row['config_json'])) or local_policy.use_local(conn,user['id'],row)]
        if not admin:
            for item in offered:
                item['config'].pop('monthly_limit',None)  # members see their allowance, not the operator's whole pool
        default=default_value(conn)
        if not admin and default['connection_id'] not in {item['id'] for item in offered}:
            default={'connection_id':None,'version':0}
        return {'personal':[_view(conn,row) for row in own if admin or not local_policy.local(conn,json.loads(row['config_json']))],'server':offered,'default':default,'preferences':preferences.read(conn,user['id']),
                'limits':_limits(conn,user['id']),'local_policy':_policy(conn) if admin else {'origins':[],'version':0,'allow_personal':local_policy.personal_allowed(conn)},'can_manage_server':admin}


def _secret(conn,connection_id,action,key):
    if action=='clear':
        conn.execute('DELETE FROM ai_import_keys WHERE connection_id=?',(connection_id,))
    elif action=='replace':
        conn.execute('INSERT INTO ai_import_keys VALUES (?,?) ON CONFLICT(connection_id) DO UPDATE SET api_key=excluded.api_key',(connection_id,key))


def create(data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','scope','config','api_key'})
    operation=_identifier(data.get('operation_id'),'operation_id')
    scope=data.get('scope')
    if scope not in ('personal','server'):
        fail(400,'ai_settings_invalid','Choose a personal or server connection',field='scope')
    config=_value(values.connection,data.get('config'),server=scope=='server')
    enabled=config.pop('enabled')
    action,key=_value(values.key_action,data)
    with database(write=True) as conn:
        admin=_admin(conn,user,required=scope=='server')
        if scope=='personal' and not local_policy.personal_allowed(conn):
            fail(403,'ai_personal_not_allowed','Personal AI connections are turned off for this studio')
        if not admin and local_policy.local(conn,config):
            fail(403,'ai_local_operator_only','Local AI connections are available to operators only')
        old,digest=_asked(conn,user,operation,'create',data)
        if old:
            return _view(conn,_row(conn,user,old['subject_id']))
        count=conn.execute("SELECT COUNT(*) FROM ai_import_connections WHERE archived_at IS NULL AND "
                           + ("scope='server'" if scope=='server' else 'owner_id=?'),() if scope=='server' else (user['id'],)).fetchone()[0]
        if count >= (MAX_SERVER if scope=='server' else MAX_PERSONAL):
            fail(429,'ai_connections_full','Remove a connection before adding another')
        connection_id=str(uuid.uuid4());now=stamp()
        conn.execute('INSERT INTO ai_import_connections (id,owner_id,scope,config_json,enabled,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                     (connection_id,None if scope=='server' else user['id'],scope,encode(config),int(enabled),now,now))
        _secret(conn,connection_id,action,key)
        _remember(conn,user,operation,'create',digest,connection_id)
        return _view(conn,_row(conn,user,connection_id))


def change(connection_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','version','config','api_key'})
    operation=_identifier(data.get('operation_id'),'operation_id')
    version=_integer(data.get('version'),'version',1,2**53)
    action,key=_value(values.key_action,data)
    with database(write=True) as conn:
        row=_row(conn,user,connection_id)
        if row['scope']=='personal' and not local_policy.personal_allowed(conn):
            fail(403,'ai_personal_not_allowed','Personal AI connections are turned off for this studio')
        old,digest=_asked(conn,user,operation,'update',data,connection_id)
        if old:
            return _view(conn,row)
        if row['version']!=version:
            fail(409,'ai_settings_changed','These settings changed. Please open them again')
        config=_value(values.connection,data.get('config'),server=row['scope']=='server')
        enabled=config.pop('enabled');before=json.loads(row['config_json'])
        if local_policy.local(conn,config) and not local_policy.operator(conn,user['id']):
            fail(403,'ai_local_operator_only','Local AI connections are available to operators only')
        if row['scope']=='server' and config['currency']!=before['currency'] and accounting.currency_in_use(conn,config['currency'],pool_id=connection_id):
            fail(409,'ai_currency_in_use','Keep this currency while its spending is still being counted')
        has_key=conn.execute('SELECT 1 FROM ai_import_keys WHERE connection_id=?',(connection_id,)).fetchone()
        if action=='keep' and has_key and (config['provider'],config['base_url']) != (before['provider'],before['base_url']):
            fail(409,'ai_key_reenter','Please enter the key again for this destination, or clear it')
        conn.execute('UPDATE ai_import_connections SET config_json=?,enabled=?,version=version+1,updated_at=? WHERE id=?',
                     (encode(config),int(enabled),stamp(),connection_id))
        _secret(conn,connection_id,action,key)
        _remember(conn,user,operation,'update',digest,connection_id)
        return _view(conn,_row(conn,user,connection_id))


def archive(connection_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','version'})
    operation=_identifier(data.get('operation_id'),'operation_id');version=_integer(data.get('version'),'version',1,2**53)
    with database(write=True) as conn:
        row=_row(conn,user,connection_id,archived=True)
        old,digest=_asked(conn,user,operation,'archive',data,connection_id)
        if old:
            return {'removed':True}
        if row['version']!=version or row['archived_at']:
            fail(409,'ai_settings_changed','These settings changed. Please open them again')
        conn.execute('UPDATE ai_import_connections SET enabled=0,archived_at=?,updated_at=?,version=version+1 WHERE id=?',(stamp(),stamp(),connection_id))
        _secret(conn,connection_id,'clear',None)
        _remember(conn,user,operation,'archive',digest,connection_id)
        return {'removed':True}


def limits(data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','version','currency','monthly_limit','job_limit'})
    operation=_identifier(data.get('operation_id'),'operation_id');version=_integer(data.get('version'),'version',0,2**53)
    denomination=_value(values.currency,data.get('currency'))
    monthly=_value(values.money,data.get('monthly_limit'),'monthly_limit');job=_value(values.money,data.get('job_limit'),'job_limit')
    if job>monthly:
        fail(400,'ai_settings_invalid','The import limit must fit within the monthly limit',field='job_limit')
    with database(write=True) as conn:
        access.member_now(conn,user)
        old,digest=_asked(conn,user,operation,'limits',data,user['id'])
        if old:
            return _limits(conn,user['id'])
        if _limits(conn,user['id'])['version']!=version:
            fail(409,'ai_settings_changed','These settings changed. Please open them again')
        if accounting.currency_in_use(conn,denomination,user_id=user['id']):
            fail(409,'ai_currency_in_use','Keep this currency while its spending is still being counted')
        conn.execute('INSERT INTO ai_import_limits VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET currency=excluded.currency,'
                     'monthly_micro=excluded.monthly_micro,job_micro=excluded.job_micro,version=excluded.version,updated_at=excluded.updated_at',
                     (user['id'],denomination,monthly,job,version+1,stamp()))
        _remember(conn,user,operation,'limits',digest,user['id'])
        return _limits(conn,user['id'])


def policy(data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','version','origins','allow_personal'})
    operation=_identifier(data.get('operation_id'),'operation_id');version=_integer(data.get('version'),'version',0,2**53)
    origins=data.get('origins')
    if 'allow_personal' in data and type(data['allow_personal']) is not bool:
        fail(400,'ai_settings_invalid','Choose whether personal connections are allowed',field='allow_personal')
    if not isinstance(origins,list) or len(origins)>16:
        fail(400,'ai_settings_invalid','Choose up to sixteen local server addresses',field='origins')
    normalized=sorted(set(_value(values.endpoint,origin,origin_only=True) for origin in origins))
    with database(write=True) as conn:
        _admin(conn,user,required=True)
        old,digest=_asked(conn,user,operation,'policy',data,'policy')
        if old:
            return _policy(conn)
        if _policy(conn)['version']!=version:
            fail(409,'ai_settings_changed','These settings changed. Please open them again')
        conn.execute('INSERT INTO ai_import_policy VALUES (1,?,?,?) ON CONFLICT(singleton) DO UPDATE SET '
                     'local_origins_json=excluded.local_origins_json,version=excluded.version,updated_at=excluded.updated_at',
                     (encode(normalized),version+1,stamp()))
        if 'allow_personal' in data:
            conn.execute("INSERT INTO app_settings(key,value) VALUES ('import_ai_allow_personal',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(encode(data['allow_personal']),))
        _remember(conn,user,operation,'policy',digest,'policy')
        return _policy(conn)


def export(user:dict=Depends(get_current_user)):
    from app.ai_import import preferences
    with database() as conn:
        admin=_admin(conn,user)
        own=conn.execute('SELECT * FROM ai_import_connections WHERE owner_id=? AND archived_at IS NULL ORDER BY created_at,id',(user['id'],)).fetchall()
        return JSONResponse({'schema':'stitch-ai-import-settings','version':1,'limits':_limits(conn,user['id']),'preferences':preferences.read(conn,user['id']),
                             'connections':[_view(conn,row) for row in own if admin or not local_policy.local(conn,json.loads(row['config_json']))]},headers={'Content-Disposition':'attachment; filename="import-ai-settings.json"','Cache-Control':'no-store'})


def default_value(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_defaults'").fetchone():
        return {'connection_id':None,'version':0}
    row=conn.execute('SELECT * FROM ai_import_defaults WHERE singleton=1').fetchone()
    return {'connection_id':row['connection_id'] if row else None,'version':row['version'] if row else 0}


def set_default(data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','version','connection_id'})
    operation=_identifier(data.get('operation_id'),'operation_id');version=_integer(data.get('version'),'version',0,2**53)
    target=data.get('connection_id')
    if target is not None:
        target=_identifier(target,'connection_id')
    with database(write=True) as conn:
        _admin(conn,user,required=True)
        old,sha=requests.previous(conn,user,operation,'default',data)
        if old:
            return default_value(conn)
        if default_value(conn)['version']!=version:
            fail(409,'ai_settings_changed','These settings changed. Please open them again')
        if target is not None and _row(conn,user,target)['scope']!='server':
            fail(400,'ai_default_shared','Choose a shared server connection as the default')
        conn.execute('INSERT INTO ai_import_defaults VALUES (1,?,?) ON CONFLICT(singleton) DO UPDATE SET connection_id=excluded.connection_id,version=excluded.version',(target,version+1))
        requests.remember(conn,user,operation,'default',sha,'default')
        return default_value(conn)
