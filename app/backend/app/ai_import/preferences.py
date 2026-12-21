"""Standing choices for assistance on new imports; final pattern approval stays explicit."""
import json
from fastapi import Body, Depends
from app.ai_import import accounting, policy, settings
from app.auth.service import get_current_user
from app.core import features
from app.core.database import database
from app.core.errors import fail
from app.projects.revisions import now, SOURCE_LOCK
from app.projects.service import _fields, _integer
from app.sharing import access


def read(conn, user_id):
    row = conn.execute('SELECT * FROM import_assistance_preferences WHERE user_id=?', (user_id,)).fetchone() if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='import_assistance_preferences'").fetchone() else None
    return {'enabled':bool(row['enabled']) if row else True, 'ocr_enabled':bool(row['ocr_enabled']) if row else True,
            'connection_id':row['connection_id'] if row else None, 'version':row['version'] if row else 0}


def connection(conn, user):
    chosen = read(conn, user['id'])
    if not chosen['enabled'] or not features.ai_enabled(conn):
        return None
    preferred = chosen['connection_id']
    default = settings.default_value(conn)['connection_id']
    candidates = [preferred] if preferred else [default, *[row[0] for row in conn.execute(
        "SELECT id FROM ai_import_connections WHERE owner_id=? AND scope='personal' AND archived_at IS NULL ORDER BY created_at,id", (user['id'],))]]
    for identity in dict.fromkeys(candidates):
        if identity is None:
            continue
        try:
            row, _ = accounting._connection(conn, user['id'], identity)
            if settings._view(conn, row)['needs'] is None:
                return identity
        except accounting.Refused:
            pass
    return None


def save(data:dict=Body(...), user:dict=Depends(get_current_user)):
    _fields(data, {'version','enabled','ocr_enabled','connection_id'})
    version = _integer(data.get('version'), 'version', 0, 2**53)
    if any(type(data.get(key)) is not bool for key in ('enabled','ocr_enabled')):
        fail(400, 'ai_settings_invalid', 'Choose your import assistance settings')
    identity = data.get('connection_id')
    with SOURCE_LOCK, database(write=True) as conn:
        access.member_now(conn,user)
        old=read(conn,user['id'])
        if identity is not None and (data['enabled'] or identity!=old['connection_id']):
            row=conn.execute('SELECT * FROM ai_import_connections WHERE id=? AND archived_at IS NULL',(identity,)).fetchone() if isinstance(identity,str) else None
            if row is None or (row['scope']=='personal' and (row['owner_id']!=user['id'] or not policy.personal_allowed(conn))) or (
                    policy.local(conn,json.loads(row['config_json'])) and not policy.use_local(conn,user['id'],row)):
                fail(404,'ai_connection_unknown','This connection is not available')
        old=read(conn,user['id']);wanted={key:data[key] for key in ('enabled','ocr_enabled','connection_id')}
        if all(old[key]==value for key,value in wanted.items()):
            return old
        if old['version']!=version:
            fail(409,'ai_settings_changed','These settings changed. Please open them again')
        conn.execute('INSERT INTO import_assistance_preferences VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET '
            'enabled=excluded.enabled,ocr_enabled=excluded.ocr_enabled,connection_id=excluded.connection_id,version=excluded.version,updated_at=excluded.updated_at',
            (user['id'],int(data['enabled']),int(data['ocr_enabled']),identity,version+1,now()))
        if not data['enabled']:
            from app.ai_import import automatic
            for row in conn.execute("SELECT a.run_id FROM native_import_assistance a JOIN native_import_runs n ON n.id=a.run_id WHERE n.owner_id=? AND a.state IN ('waiting','preparing','sending')",(user['id'],)).fetchall():
                automatic.cancel(conn,row[0],user)
        return read(conn,user['id'])
