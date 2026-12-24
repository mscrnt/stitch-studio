"""Members connect their own Ravelry accounts (ST-152): the operator's OAuth client, the authorization with its
callback, the member's connection, its refresh and its end.

The operator's client ID and secret make an authorization possible; they are never anybody's authorization, and
nothing here falls back to them or to the read-only search credentials. A connection belongs to one member and only
answers that member's own requests. Its tokens stay on this server, sealed (secrets.py), and leave it in no answer,
log, export or copy of the data (copies.py).

The authorization is bound to the member, their sign-in, its purpose, the generation of the OAuth settings and the
exact callback address. A callback chooses nothing by its parameters: it finds its waiting authorization by the hash
of the state, claims it once, and is refused for another sign-in, a changed setup or a member who may not sign in.
Ravelry's identity never changes the account here, its name or its email address.

The settings generation, each connection's own id and its version make every write after a request to Ravelry a
compare-and-set: a disconnect, another connection, a change of the client or a restored copy in between means the
late answer is dropped and nothing comes back.

Refreshes of one member's connection wait for each other (one process serves the app; serve.py has one worker).

ST-169: a member who imports PDFs from their own Ravelry library allows that in a second authorization, with the
library-pdf scope, kept in a row of its own (purpose 'library-pdf'). Ravelry says such tokens end sooner and may end at
a rate limit, so it never replaces or ends the ordinary connection: it can be made only while that one is connected,
it must be the very same Ravelry account, and a new ordinary connection, a disconnect or a changed client removes it."""
import hashlib
import hmac
import re
import secrets as random
import threading
import time
import uuid
from datetime import datetime, timedelta

from fastapi import Body, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.auth.service import get_current_user, require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import SESSION_COOKIE, _log_user_action
from app.core.mail import SettingsProblem, validate_origin
from app.moderation.review import admin_now
from app.projects.service import _fields, _integer, _text
from app.ravelry import oauth, secrets
from app.sharing.access import ACTIVE, member_now

NORMAL = 'normal'
PDF = 'library-pdf'
PURPOSES = (NORMAL, PDF)
PENDING_MINUTES = 10
EARLY = 60   # seconds before an access token ends when it is refreshed
CONTROL = re.compile(r'[\x00-\x1f\x7f]')
# What a callback can end in. Only one of these words goes back to the browser, never Ravelry's wording.
OUTCOMES = ('connected', 'cancelled', 'expired', 'other_session', 'setup_changed', 'failed', 'unavailable',
            'pdf_allowed', 'other_account', 'pdf_not_granted')   # ST-169: the PDF authorization's own
_locks = [threading.Lock() for _ in range(32)]
# As the read-only search (service.py): Ravelry's trouble is a 409 with its code. 502, 503 and 504 mean that this
# server could not be reached, and the app then checks its own connection instead of reading the code.
STATUS = {'ravelry_rate_limited': 429, 'ravelry_unavailable': 409, 'ravelry_response_invalid': 409}
WORDS = {'ravelry_rate_limited': 'Ravelry asked for a short break. Please try again later',
         'ravelry_unavailable': 'Ravelry could not be reached. Please try again later',
         'ravelry_response_invalid': 'Ravelry sent an answer that cannot be used. Please try again later'}


def _now() -> str:
    return datetime.utcnow().isoformat()


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _lock(user_id: str):
    return _locks[int(_sha(user_id)[:8], 16) % len(_locks)]


# ── The operator's client ────────────────────────────────────────────────────

def _settings(conn) -> dict:
    return dict(conn.execute('SELECT * FROM ravelry_oauth_settings WHERE singleton=1').fetchone())


def _client_secret(row) -> str:
    return secrets.open_for(b'oauth client', row['client_secret'], row['client_id'])


def _ready(row) -> bool:
    """Members can connect: a client ID, a secret that opens here, and this server's https address."""
    if not (row['client_id'] and row['client_secret'] and row['origin']):
        return False
    try:
        _client_secret(row)
    except secrets.Missing:
        return False
    return True


def _suggested(conn) -> str:
    """The address that email links use, when it is https: a starting point, never used until it is saved here."""
    from app.mail import post
    try:
        origin = validate_origin(post.effective(conn)[0].get('mail_origin'))
    except SettingsProblem:
        return ''
    return origin if origin.startswith('https://') else ''


def shown_setup(conn, row) -> dict:
    """What an administrator sees. The secret, sealed or not, never leaves the server."""
    readable = True
    if row['client_secret']:
        try:
            _client_secret(row)
        except secrets.Missing:
            readable = False
    return {'version': row['version'], 'client_id': row['client_id'], 'secret_set': bool(row['client_secret']),
            'secret_readable': readable, 'origin': row['origin'],
            'callback': oauth.callback(row['origin']) if row['origin'] else '',
            'suggested_origin': '' if row['origin'] else _suggested(conn), 'ready': _ready(row),
            'connected_members': conn.execute("SELECT COUNT(DISTINCT user_id) FROM ravelry_connections WHERE status='connected'").fetchone()[0]}


def _new_generation(conn, client_id: str, secret: str, origin: str) -> None:
    """Another client, secret or address: what was given under the earlier one is gone, and answers on their way to
    it are dropped by the generation check."""
    conn.execute('UPDATE ravelry_oauth_settings SET version=version+1,generation=generation+1,client_id=?,client_secret=?,'
                 'origin=?,updated_at=? WHERE singleton=1', (client_id, secret, origin, _now()))
    conn.execute('DELETE FROM ravelry_oauth_pending')
    conn.execute('DELETE FROM ravelry_connections')


def read_setup(admin: dict = Depends(require_admin)):
    with database() as conn:
        admin_now(conn, admin)
        return shown_setup(conn, _settings(conn))


def change_setup(data: dict = Body(...), admin: dict = Depends(require_admin)):
    _fields(data, {'version', 'client_id', 'client_secret', 'origin', 'remove'})
    version = _integer(data.get('version'), 'version', 1, 2**53 - 1)
    remove = data.get('remove', False)
    if type(remove) is not bool:
        fail(400, 'ravelry_setup_invalid', 'Please check the Ravelry account settings')
    with database(write=True) as conn:
        admin_now(conn, admin)
        old = _settings(conn)
        if old['version'] != version:
            fail(409, 'ravelry_setup_changed', 'Another administrator changed this setup', current=shown_setup(conn, old))
        if remove:
            _new_generation(conn, '', '', '')
            _log_user_action(conn, admin, 'ravelry_accounts_removed')
            return shown_setup(conn, _settings(conn))
        client_id = _text(data.get('client_id', ''), 'client_id', 256).strip()
        secret, address = data.get('client_secret', ''), data.get('origin', '')
        if not isinstance(secret, str) or len(secret) > 2048 or not isinstance(address, str) or CONTROL.search(client_id + secret):
            fail(400, 'ravelry_setup_invalid', 'Please check the Ravelry account settings')
        origin = ''
        if address.strip():
            try:
                origin = validate_origin(address)
            except SettingsProblem as problem:
                if problem.code == 'origin_needs_https':
                    fail(400, 'ravelry_origin_needs_https', 'Ravelry only returns to an https:// address')
                fail(400, 'ravelry_origin_invalid', 'The address must look like https://stitch.example.com, without a path')
            if not origin.startswith('https://'):   # a local http:// address, which email links may use
                fail(400, 'ravelry_origin_needs_https', 'Ravelry only returns to an https:// address')
        if secret and not client_id:
            fail(400, 'ravelry_setup_invalid', 'Enter the client ID with its secret')
        if secret and client_id == old['client_id'] and _same_secret(old, secret):
            sealed = old['client_secret']   # the same secret again: nothing changes, and nobody has to connect again
        elif secret:
            try:
                sealed = secrets.seal_for(b'oauth client', secret, client_id)
            except secrets.Unwritable:
                fail(409, 'ravelry_storage_failed', 'The secret could not be stored on this server')
        else:
            sealed = old['client_secret'] if client_id == old['client_id'] else ''   # a secret belongs to its client
        same = (client_id, sealed, origin) == (old['client_id'], old['client_secret'], old['origin'])
        if same:
            conn.execute('UPDATE ravelry_oauth_settings SET version=version+1,updated_at=? WHERE singleton=1', (_now(),))
        else:
            _new_generation(conn, client_id, sealed, origin)
        now = _settings(conn)
        _log_user_action(conn, admin, 'ravelry_accounts_changed', metadata={'client_changed': not same, 'ready': _ready(now)})
        return shown_setup(conn, now)


def _same_secret(row, secret: str) -> bool:
    try:
        return hmac.compare_digest(_client_secret(row).encode(), secret.encode())
    except secrets.Missing:
        return False


# ── A member's connection ────────────────────────────────────────────────────

def _connection(conn, user_id: str, purpose: str = NORMAL):
    row = conn.execute('SELECT * FROM ravelry_connections WHERE user_id=? AND purpose=?', (user_id, purpose)).fetchone()
    return dict(row) if row else None


def _status(conn, user_id: str, preview: bool = False) -> dict:
    """What the member sees. In an administrator's preview: whether there is a connection, not whose it is."""
    link, pdf = _connection(conn, user_id), _connection(conn, user_id, PDF)
    connected = bool(link and link['status'] == 'connected')
    return {'available': _ready(_settings(conn)), 'connected': connected,
            'reconnect': bool(link and link['status'] == 'reconnect'),
            'ravelry_username': link['ravelry_username'] if link and not preview else '',
            'connected_at': (link['connected_at'] + 'Z') if link and not preview else '',
            # ST-169: whether PDF downloads are allowed, as stored. It needs the ordinary connection too.
            'pdf': {'connected': bool(connected and pdf and state(conn, user_id, PDF) == 'connected'),
                    'reconnect': bool(pdf and not (connected and state(conn, user_id, PDF) == 'connected'))},
            'read_only': preview}


def status(user: dict = Depends(get_current_user)):
    """Reads what is stored. Never asks Ravelry and never refreshes."""
    with database() as conn:
        member_now(conn, user)
        return JSONResponse(_status(conn, user['id'], bool(user.get('preview'))), headers={'Cache-Control': 'no-store'})


def _not_in_preview(user: dict) -> None:
    if user.get('preview'):
        fail(403, 'preview_read_only', 'You are viewing a read-only preview. Return to your account to make changes')


def connect(request: Request, data: dict | None = Body(None), user: dict = Depends(get_current_user)):
    """A new authorization: its address, which the browser opens. A waiting one of this member is replaced.

    ST-169: {"purpose": "library-pdf"} asks Ravelry for PDF downloads as well, for a member whose ordinary connection is
    connected now; without a body it is the ordinary connection."""
    _not_in_preview(user)
    purpose = NORMAL
    if data is not None:
        _fields(data, {'purpose'})
        purpose = data.get('purpose', NORMAL)
        if purpose not in PURPOSES:
            fail(400, 'invalid_request', 'Unknown Ravelry permission')
    session = request.cookies.get(SESSION_COOKIE, '')
    given = request.headers.get('X-Session-Token', '')
    if not session or (given and not hmac.compare_digest(given, session)):
        # The callback comes back to the browser with its cookie: the authorization is bound to that sign-in, and it
        # has to be the one this request was made with.
        fail(409, 'ravelry_needs_browser', 'Open Stitch Studio in your browser to connect Ravelry')
    with database(write=True) as conn:
        member_now(conn, user)
        row = _settings(conn)
        if not _ready(row):
            fail(409, 'ravelry_setup_missing', 'Ravelry accounts are not set up on this server yet')
        if purpose == PDF:
            now = state(conn, user['id'])
            if now != 'connected':
                _reconnect() if now else fail(409, 'ravelry_not_connected', 'Connect your Ravelry account first')
        nonce = random.token_urlsafe(32)
        redirect = oauth.callback(row['origin'])
        address, verifier = oauth.begin(row['client_id'], redirect, nonce, purpose)
        try:
            sealed = secrets.seal_for(b'oauth pending', verifier, _sha(nonce), user['id'])
        except secrets.Unwritable:
            fail(409, 'ravelry_storage_failed', 'This server cannot store the authorization at the moment')
        stamp = datetime.utcnow()
        conn.execute('DELETE FROM ravelry_oauth_pending WHERE user_id=? OR expires_at<=?', (user['id'], stamp.isoformat()))
        conn.execute('INSERT INTO ravelry_oauth_pending (state_sha256,user_id,session_sha256,purpose,generation,redirect_uri,'
                     'verifier,created_at,expires_at) VALUES (?,?,?,?,?,?,?,?,?)',
                     (_sha(nonce), user['id'], _sha(session), purpose, row['generation'], redirect, sealed,
                      stamp.isoformat(), (stamp + timedelta(minutes=PENDING_MINUTES)).isoformat()))
    return JSONResponse({'address': address}, headers={'Cache-Control': 'no-store'})


def callback(request: Request):
    """Ravelry sends the browser back here. Whatever happened, it goes on to My Account, Connections, with one word."""
    params = request.query_params
    outcome = _returned(request, params.get('state', ''), params.get('code', ''), params.get('error', ''))
    # A 303 straight on: this address, with its code and state, never becomes a page. no-referrer (kept by the security
    # middleware, core/foundation.py) also keeps it out of the Referer of the page it leads to and of what that loads.
    answer = RedirectResponse('/#ravelry=' + outcome, status_code=303)
    answer.headers['Cache-Control'] = 'no-store'
    answer.headers['Referrer-Policy'] = 'no-referrer'
    return answer


def _still(conn, pending: dict, session: str, settings: dict):
    """Why this authorization may no longer finish, or None."""
    member = conn.execute(f'SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.user_id=? '
                          f'AND s.is_challenge=0 AND s.expires_at>? AND {ACTIVE}', (session, pending['user_id'], _now())).fetchone()
    if member is None:
        return 'other_session'
    if settings['generation'] != pending['generation'] or not _ready(settings) or oauth.callback(settings['origin']) != pending['redirect_uri']:
        return 'setup_changed'
    return None


def _returned(request: Request, given: str, code: str, error: str) -> str:
    if not isinstance(given, str) or not 20 <= len(given) <= 256:
        return 'expired'
    claimed = _now()
    with database(write=True) as conn:
        found = conn.execute('UPDATE ravelry_oauth_pending SET claimed_at=? WHERE state_sha256=? AND claimed_at IS NULL '
                             'RETURNING *', (claimed, _sha(given))).fetchone()
    if found is None:
        return 'expired'   # unknown, used already, replaced or removed
    pending = dict(found)
    session = request.cookies.get(SESSION_COOKIE, '')
    if pending['expires_at'] <= claimed:
        _drop(pending, claimed)
        return 'expired'
    if not session or not hmac.compare_digest(_sha(session), pending['session_sha256']):
        _drop(pending, claimed)
        return 'other_session'
    if error or not code:
        _drop(pending, claimed)
        return 'cancelled' if error == 'access_denied' else 'failed'
    if len(code) > 2048 or CONTROL.search(code):
        _drop(pending, claimed)
        return 'failed'
    with database() as conn:
        settings = _settings(conn)
        why = _still(conn, pending, session, settings)
    if why:
        _drop(pending, claimed)
        return why
    try:
        verifier = secrets.open_for(b'oauth pending', pending['verifier'], pending['state_sha256'], pending['user_id'])
        secret = _client_secret(settings)
    except secrets.Missing:
        _drop(pending, claimed)
        return 'failed'
    purpose = pending['purpose'] if pending['purpose'] in PURPOSES else NORMAL
    try:
        tokens = oauth.exchange(settings['client_id'], secret, code, verifier, pending['redirect_uri'])
        seconds = oauth.lifetime(tokens, purpose)   # a broken lifetime makes no connection
        who = oauth.identity(tokens['access_token'])
    except oauth.Failed as failure:
        _drop(pending, claimed)
        return 'failed' if failure.finished else 'unavailable'
    if not oauth.granted(tokens['scope'], purpose):   # the member allowed the account, not PDF downloads
        _drop(pending, claimed)
        return 'pdf_not_granted'
    with database(write=True) as conn:
        settings = _settings(conn)
        why = _still(conn, pending, session, settings)
        # The claimed authorization is still there: nobody disconnected, connected again or changed the client meanwhile.
        if why is None and not conn.execute('DELETE FROM ravelry_oauth_pending WHERE state_sha256=? AND claimed_at=?',
                                            (pending['state_sha256'], claimed)).rowcount:
            why = 'expired'
        if why is None and purpose == PDF:
            # ST-169: only beside the member's ordinary connection as it is now, and only for the very same Ravelry person.
            normal = _connection(conn, pending['user_id'])
            if normal is None or state(conn, pending['user_id']) != 'connected':
                why = 'failed'
            elif normal['ravelry_user_id'] != who['id']:
                why = 'other_account'
        if why:
            return why
        owner = (pending['user_id'], purpose, settings['generation'])
        try:
            access = secrets.seal_for(b'member tokens', tokens['access_token'], *owner)
            renewal = secrets.seal_for(b'member tokens', tokens['refresh_token'], *owner) if tokens['refresh_token'] else ''
        except secrets.Unwritable:
            return 'failed'
        had = conn.execute('DELETE FROM ravelry_connections WHERE user_id=? AND purpose=?', (pending['user_id'], purpose)).rowcount
        if purpose == NORMAL:   # ST-169: PDF downloads were allowed for the connection before, perhaps another person's
            conn.execute('DELETE FROM ravelry_connections WHERE user_id=? AND purpose=?', (pending['user_id'], PDF))
        stamp = _now()
        conn.execute('INSERT INTO ravelry_connections (user_id,purpose,connection_id,generation,version,status,ravelry_user_id,'
                     'ravelry_username,access_token,refresh_token,expires_at,scope,connected_at,refreshed_at) '
                     "VALUES (?,?,?,?,1,'connected',?,?,?,?,?,?,?,?)",
                     (pending['user_id'], purpose, str(uuid.uuid4()), settings['generation'], who['id'], who['username'],
                      access, renewal, int(time.time()) + seconds, tokens['scope'], stamp, stamp))
        member = conn.execute('SELECT id, username FROM users WHERE id=?', (pending['user_id'],)).fetchone()
        _log_user_action(conn, dict(member), 'ravelry_connected' if purpose == NORMAL else 'ravelry_pdf_allowed', metadata={'again': bool(had)})
    return 'connected' if purpose == NORMAL else 'pdf_allowed'


def _drop(pending: dict, claimed: str) -> None:
    with database(write=True) as conn:
        conn.execute('DELETE FROM ravelry_oauth_pending WHERE state_sha256=? AND claimed_at=?', (pending['state_sha256'], claimed))


def _over(link: dict) -> None:
    """Ravelry ended this authorization: the tokens go and the member is asked to connect again. Only this very
    connection, as it was read: a newer one is never touched by an older answer. What it was answered goes too."""
    with database(write=True) as conn:
        if conn.execute("UPDATE ravelry_connections SET status='reconnect',access_token='',refresh_token='',version=version+1 "
                        'WHERE connection_id=? AND version=?', (link['connection_id'], link['version'])).rowcount:
            conn.execute('DELETE FROM ravelry_member_cache WHERE connection_id=?', (link['connection_id'],))
            conn.execute('DELETE FROM ravelry_member_waits WHERE connection_id=?', (link['connection_id'],))


def state(conn, user_id: str, purpose: str = NORMAL) -> str:
    """'connected', 'reconnect' or '' for no connection: which way this member's Ravelry discovery goes (service.py).
    Reads what is stored and never asks Ravelry."""
    link = _connection(conn, user_id, purpose)
    if link is None:
        return ''
    settings = _settings(conn)
    usable = link['status'] == 'connected' and link['generation'] == settings['generation'] and _ready(settings)
    return 'connected' if usable else 'reconnect'


def _temporary(failure: oauth.Failed):
    extra = {'retry_after': failure.retry_after} if failure.code == 'ravelry_rate_limited' else {}
    fail(STATUS.get(failure.code, 409), failure.code, WORDS.get(failure.code, WORDS['ravelry_unavailable']), **extra)


def _reconnect():
    fail(409, 'ravelry_reconnect', 'Connect your Ravelry account again')


def _pdf_reconnect():
    fail(409, 'ravelry_pdf_reconnect', 'Allow PDF downloads from Ravelry again')


def fresh(user: dict, refused: str = '', purpose: str = NORMAL) -> tuple[str, dict]:
    """(access token, connection) for this member's own requests to Ravelry, refreshed first when it is about to end.
    Never anybody else's, and never the operator's or the read-only credentials instead.

    `refused` is an access token that Ravelry has just turned down (a 401): it is renewed once now, however long it
    was meant to last, unless another request renewed it meanwhile.

    ST-169: `purpose` PDF is the member's PDF-download authorization. Its trouble is its own: a refusal ends that
    row alone, and the member is asked to allow PDF downloads again (ravelry_pdf_reconnect), never to connect again."""
    reconnect = _reconnect if purpose == NORMAL else _pdf_reconnect
    with _lock(user['id']):
        with database() as conn:
            member_now(conn, user)
            settings, link = _settings(conn), _connection(conn, user['id'], purpose)
        if link is None:
            if purpose == PDF:
                fail(409, 'ravelry_pdf_needed', 'Allow PDF downloads from Ravelry first')
            fail(409, 'ravelry_not_connected', 'Connect your Ravelry account first')
        if link['status'] != 'connected' or link['generation'] != settings['generation']:
            reconnect()
        owner = (user['id'], purpose, link['generation'])
        try:
            access = secrets.open_for(b'member tokens', link['access_token'], *owner)
            renewal = secrets.open_for(b'member tokens', link['refresh_token'], *owner) if link['refresh_token'] else ''
        except secrets.Missing:   # the key was lost or replaced
            _over(link)
            reconnect()
        if link['expires_at'] - EARLY > time.time() and not (refused and hmac.compare_digest(access.encode(), refused.encode())):
            return access, link
        if not renewal or not _ready(settings):
            _over(link)
            reconnect()
        try:
            tokens = oauth.refresh(settings['client_id'], _client_secret(settings), renewal)
            seconds = oauth.lifetime(tokens, purpose)   # a broken answer leaves the stored connection as it is
            if not oauth.granted(tokens['scope'], purpose):
                # ST-169: a renewed PDF token that Ravelry says no longer allows PDF downloads. A scope left out of the
                # answer keeps the one it had; only this authorization ends, never the ordinary connection.
                raise oauth.Failed('ravelry_authorization_refused', finished=True)
        except oauth.Failed as failure:
            if failure.finished:
                _over(link)
                reconnect()
            _temporary(failure)   # the credentials stay: they may well still be good
        try:
            sealed = secrets.seal_for(b'member tokens', tokens['access_token'], *owner)
            # RFC 6749 section 6: without a new refresh token the old one stays.
            kept = secrets.seal_for(b'member tokens', tokens['refresh_token'], *owner) if tokens['refresh_token'] else link['refresh_token']
        except secrets.Unwritable:
            fail(409, 'ravelry_storage_failed', 'This server cannot store the Ravelry connection at the moment')
        with database(write=True) as conn:
            member_now(conn, user)
            written = conn.execute(
                'UPDATE ravelry_connections SET version=version+1,access_token=?,refresh_token=?,expires_at=?,scope=?,refreshed_at=? '
                "WHERE user_id=? AND purpose=? AND connection_id=? AND version=? AND status='connected' "
                'AND generation=(SELECT generation FROM ravelry_oauth_settings WHERE singleton=1)',
                (sealed, kept, int(time.time()) + seconds, tokens['scope'] or link['scope'], _now(),
                 user['id'], purpose, link['connection_id'], link['version'])).rowcount
            if not written:
                fail(409, 'ravelry_connection_changed', 'The Ravelry connection changed meanwhile. Please try again')
            return tokens['access_token'], _connection(conn, user['id'], purpose)


def check(user: dict = Depends(get_current_user)):
    """Asks Ravelry now who this connection belongs to, refreshing first when needed."""
    _not_in_preview(user)
    access, link = fresh(user)
    try:
        who = oauth.identity(access)
    except oauth.Failed as failure:
        if failure.finished:
            _over(link)
            _reconnect()
        _temporary(failure)
    if who['id'] != link['ravelry_user_id']:   # never another Ravelry account under this connection
        _over(link)
        _reconnect()
    with database(write=True) as conn:
        member_now(conn, user)
        conn.execute('UPDATE ravelry_connections SET ravelry_username=?,version=version+1 WHERE connection_id=? AND version=?',
                     (who['username'], link['connection_id'], link['version']))
        return JSONResponse(_status(conn, user['id']), headers={'Cache-Control': 'no-store'})


def disconnect(user: dict = Depends(get_current_user)):
    """Stitch Studio stops using the connection and erases it, with any authorization on its way. Ravelry documents
    no way to withdraw an authorization from here, so that is not claimed."""
    _not_in_preview(user)
    with database(write=True) as conn:
        member_now(conn, user)
        had = conn.execute('DELETE FROM ravelry_connections WHERE user_id=?', (user['id'],)).rowcount
        conn.execute('DELETE FROM ravelry_oauth_pending WHERE user_id=?', (user['id'],))
        if had:
            _log_user_action(conn, user, 'ravelry_disconnected')
        return JSONResponse(_status(conn, user['id']), headers={'Cache-Control': 'no-store'})


def forbid_pdf(user: dict = Depends(get_current_user)):
    """ST-169: Stitch Studio stops downloading PDFs for this member and erases that authorization alone. The ordinary
    connection, and every pattern already imported, stay as they are."""
    _not_in_preview(user)
    with database(write=True) as conn:
        member_now(conn, user)
        had = conn.execute('DELETE FROM ravelry_connections WHERE user_id=? AND purpose=?', (user['id'], PDF)).rowcount
        conn.execute('DELETE FROM ravelry_oauth_pending WHERE user_id=? AND purpose=?', (user['id'], PDF))
        if had:
            _log_user_action(conn, user, 'ravelry_pdf_removed')
        return JSONResponse(_status(conn, user['id']), headers={'Cache-Control': 'no-store'})
