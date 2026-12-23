"""Short-lived read-only views, bound to the administrator's existing sign-in."""
import hashlib
import secrets
import uuid
from datetime import datetime,timedelta

from fastapi import Depends,Request
from fastapi.responses import JSONResponse
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.auth.service import require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _request_session_token,_apply_security_headers

PREFIX='preview.'


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def token_of(request):
    given=request.headers.get('X-Session-Token','')
    query=request.query_params.get('token','')
    return given if given.startswith(PREFIX) else query if query.startswith(PREFIX) else None


def _allowed(request):
    # 2FA setup writes a pending secret despite being a GET in the legacy API.
    # OAuth endpoints and credentials are outside a visual preview as well, Ravelry's member authorization too:
    # a preview sees whether the person is connected, never acts as their Ravelry connection.
    path=request.url.path
    return request.method in ('GET','HEAD','OPTIONS') and not (
        path.startswith(('/api/auth/2fa/','/api/chatgpt/','/api/admin/ai/chatgpt','/api/admin/backups/',
                         '/api/integrations/ravelry/callback','/api/admin/integrations/ravelry/accounts')))


def authenticate(request,token):
    stamp=datetime.utcnow().isoformat()
    with database() as conn:
        row=conn.execute('SELECT p.id AS preview_id,p.expires_at AS preview_expires,a.username AS actor_name,t.* FROM admin_previews p '
          'JOIN sessions s ON s.token=p.parent_token AND s.user_id=p.actor_id '
          'JOIN users a ON a.id=p.actor_id JOIN users t ON t.id=p.target_id '
          "WHERE p.token_sha256=? AND p.expires_at>? AND s.expires_at>? AND s.is_challenge=0 "
          "AND a.is_admin=1 AND a.disabled_at IS NULL AND a.admission='active' AND a.temporary_until IS NULL "
          "AND t.disabled_at IS NULL AND t.admission='active' AND t.temporary_until IS NULL",
          (_digest(token),stamp,stamp)).fetchone()
        if row is None:
            fail(401,'preview_ended','This preview has ended. Open a new one from User management')
        result={key:row[key] for key in row.keys() if key not in ('preview_id','preview_expires','actor_name')}
        result['preview']={'id':row['preview_id'],'actor':row['actor_name'],'expires_at':row['preview_expires']+'Z'}
        return result


def start(user_id:str,request:Request,current_user:dict=Depends(require_admin)):
    parent=_request_session_token(request)
    token=PREFIX+secrets.token_urlsafe(32)
    stamp=datetime.utcnow();ends=(stamp+timedelta(minutes=20)).isoformat()
    with database(write=True) as conn:
        actor=conn.execute("SELECT 1 FROM users u JOIN sessions s ON s.user_id=u.id WHERE u.id=? AND s.token=? "
          "AND s.expires_at>? AND s.is_challenge=0 AND u.is_admin=1 AND u.disabled_at IS NULL "
          "AND u.admission='active' AND u.temporary_until IS NULL",(current_user['id'],parent,stamp.isoformat())).fetchone()
        if actor is None:fail(403,'admin_required','Please sign in again as an administrator')
        target=conn.execute("SELECT id,username FROM users WHERE id=? AND disabled_at IS NULL AND admission='active' AND temporary_until IS NULL",(user_id,)).fetchone()
        if target is None:fail(409,'preview_unavailable','Preview is available after this person has an active sign-in')
        conn.execute('DELETE FROM admin_previews WHERE expires_at<=?',(stamp.isoformat(),))
        if conn.execute('SELECT COUNT(*) FROM admin_previews WHERE actor_id=?',(current_user['id'],)).fetchone()[0]>=8:
            fail(409,'preview_limit','Close an earlier preview or try again in a few minutes')
        ident=str(uuid.uuid4())
        conn.execute('INSERT INTO admin_previews VALUES (?,?,?,?,?,?,?)',(ident,_digest(token),current_user['id'],user_id,parent,stamp.isoformat(),ends))
        from app.admin.accounts import _audit
        _audit(conn,current_user,'admin_preview',target,'opened',expires_at=ends)
    return JSONResponse({'token':token,'id':ident,'username':target['username'],'expires_at':ends},headers={'Cache-Control':'no-store'})


async def guard(request,call_next):
    token=token_of(request)
    if token and request.url.path.startswith(('/api/','/data/')):
        try:
            user=await run_in_threadpool(authenticate,request,token)
            if request.url.path=='/api/auth/end-preview' and request.method=='POST':
                def end():
                    with database(write=True) as conn:conn.execute('DELETE FROM admin_previews WHERE token_sha256=?',(_digest(token),))
                await run_in_threadpool(end)
                return _apply_security_headers(JSONResponse({'ended':True},headers={'Cache-Control':'no-store'}))
            if not _allowed(request):
                fail(403,'preview_read_only','You are viewing a read-only preview. Return to your account to make changes')
            request.state.preview_token=token
        except HTTPException as error:
            return _apply_security_headers(JSONResponse({'detail':error.detail},status_code=error.status_code,headers={'Cache-Control':'no-store'}))
        response=await call_next(request)
        response.headers['Cache-Control']='no-store'
        response.headers['Referrer-Policy']='no-referrer'
        return response
    return await call_next(request)
