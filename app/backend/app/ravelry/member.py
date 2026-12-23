"""Ravelry discovery and search with a member's own connection (oauth-content-next.md).

A connected member's Home, Community and Ravelry search ask Ravelry with that member's own access token, and with
nobody else's: never the read-only app's credentials in its place, and never another member's. The answers are
projected exactly as the read-only app's are (client.project, client.dated). Connecting is no permission to show
photos, notes or anything else to other people, and nothing a member's request brings back is shown to anybody else.

What is kept lives in that connection's own partition (ravelry_member_cache), never in the shared cache of the
read-only app (service.py), and goes with the connection: disconnecting, connecting again, Ravelry ending the
authorization, a changed OAuth client, the member's removal and a restored copy each end it. An entry is sealed and
bound to the connection, its name, the OAuth setup's generation and the search settings' version, so the operator's
TTL (also 0: nothing kept) and the clearing of the cache hold for it as for the shared one; client.lifetime gives the
same caching rules, an ETag is asked with again, and an expired entry never answers because Ravelry failed.

Ravelry's limits for a member are not assumed to be the app's: a Retry-After waits for this connection only. The
number of requests to Ravelry at the same time is the one bound of the whole server (service._runs).

An answer is the member's only while this very connection still is (ST-153 R1). Before a kept entry is given and
before an answer from Ravelry is given, the member is read again and the connection too: the same connection_id,
theirs, connected, under the OAuth setup's current generation. A connection that ended, went or was replaced while
Ravelry answered gets nothing: neither the page nor a kept copy of it. A change of the search settings alone (TTL,
clearing) leaves the connection as it was: that answer is given and not kept. A key that cannot name or seal an entry
is the key loss of ST-152: the member connects again, and nothing is written."""
import json
import math
import threading
import time

from fastapi import HTTPException

from app.core.database import database
from app.core.errors import fail
from app.ravelry import client, connections, secrets
from app.ravelry import service
from app.sharing.access import member_now

_locks = [threading.Lock() for _ in range(32)]   # one request for the same answer of the same connection at a time
MOST_ENTRIES = 200                  # kept answers of one connection
MOST_CACHE = 2 * 1024 * 1024        # bytes of one connection's kept answers together
MOST_ALL_ENTRIES = 5000             # kept answers of all members together
MOST_ALL_CACHE = 64 * 1024 * 1024   # bytes of all members' kept answers together


ENDED = ('ravelry_reconnect', 'ravelry_connection_changed')   # what no answer outlives, nor a list put together from several


def bounded(user, parts, ask, pin=None):
    """One request to Ravelry for this member's answer, with their own token, and what is kept of it for them alone.

    `parts` name the answer; `ask(credentials, password, etag)` makes the request, as for the read-only app, with a
    client.Bearer and no password. `pin`, a dict, holds several requests to one connection (service.discover): the
    first names it, and any later one under another connection is refused."""
    try:
        access, link = connections.fresh(user)
    except HTTPException as refusal:
        if pin and _code(refusal) == 'ravelry_not_connected':   # it went after the first request of the list
            _changed()
        raise
    if pin is not None and pin.setdefault('connection_id', link['connection_id']) != link['connection_id']:
        _changed()
    try:
        key = secrets.member_entry_name(link['connection_id'], *parts)
    except secrets.Missing:   # the installation key went after the tokens opened
        _lost(link)
    lock = _locks[int(key[:8], 16) % len(_locks)]
    if not lock.acquire(timeout=client.TIMEOUT + 2):
        fail(429, 'ravelry_busy', 'A search is already on its way. Please try again in a moment')
    try:
        return _search(user, access, link, key, ask)
    finally:
        lock.release()


def _kept(conn, link, key, version):
    row = conn.execute('SELECT * FROM ravelry_member_cache WHERE connection_id=? AND key=? AND generation=? AND settings_version=?',
                       (link['connection_id'], key, link['generation'], version)).fetchone()
    if not row:
        return None
    row = dict(row)
    try:
        row['page'] = json.loads(secrets.open_member_entry(row['payload'], link['connection_id'], key, link['generation'], version))
    except (secrets.Missing, ValueError):
        return None   # sealed with a key that is gone: asked for again, and replaced below
    return row


def still(user, pin):
    """The connection that `pin` names is still this member's, connected, under the current setup: for a list put
    together from several answers, before it is given."""
    if pin and pin.get('connection_id'):
        with database() as conn:
            _live(conn, user, pin['connection_id'])


def _code(refusal):
    return refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''


def _changed():
    fail(409, 'ravelry_connection_changed', 'The Ravelry connection changed meanwhile. Please try again')


def _lost(link):
    """As when the tokens cannot be opened (connections.fresh): the connection ends and the member connects again."""
    connections._over(link)
    connections._reconnect()


def _live(conn, user, connection_id):
    """In the caller's transaction: the member is still active, and this very connection is still theirs, connected,
    under the OAuth setup's current generation, as connections.state counts it."""
    member_now(conn, user)
    row = conn.execute('SELECT status, generation FROM ravelry_connections WHERE connection_id=? AND user_id=? AND purpose=?',
                       (connection_id, user['id'], connections.NORMAL)).fetchone()
    if row is None:   # disconnected, replaced by another connection, set up anew or the account removed
        _changed()
    setup = connections._settings(conn)
    if row['status'] != 'connected' or row['generation'] != setup['generation'] or not connections._ready(setup):
        connections._reconnect()


def _search(user, access, link, key, ask):
    now = time.time()
    with database() as conn:   # one read: the kept entry and the connection it belongs to, as they are together
        settings = service._settings(conn)
        cached = _kept(conn, link, key, settings['version'])
        waiting = conn.execute('SELECT retry_until FROM ravelry_member_waits WHERE connection_id=?', (link['connection_id'],)).fetchone()
        _live(conn, user, link['connection_id'])
    if cached and cached['expires_at'] > now:
        return {**cached['page'], 'cached': True}
    if waiting and waiting[0] > now:
        service._refuse('ravelry_rate_limited', math.ceil(waiting[0] - now))
    for attempt in (0, 1):
        if not service._runs.acquire(timeout=2):
            fail(429, 'ravelry_busy', 'Several searches are on their way. Please try again in a moment')
        try:
            answer, payload, headers = ask(client.Bearer(access), None, cached['etag'] if cached else None)
            break
        except client.Unavailable as error:
            problem = error
        finally:
            service._runs.release()
        if problem.code != 'ravelry_token_refused':
            if problem.retry_after:
                _wait(link, problem.retry_after)
            service._refuse(problem.code, problem.retry_after)
        if attempt:   # renewed, and still refused: Ravelry no longer takes this authorization
            connections._over(link)
            connections._reconnect()
        access, renewed = connections.fresh(user, refused=access)
        if renewed['connection_id'] != link['connection_id']:
            fail(409, 'ravelry_connection_changed', 'The Ravelry connection changed meanwhile. Please try again')
        link = renewed
    if answer == 304:
        if not cached:
            service._refuse('ravelry_response_invalid')
        payload = cached['page']
    now = time.time()
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
    ttl = client.lifetime(headers, settings['ttl_seconds'], cached['ttl_seconds'] if answer == 304 else None, now)
    tag = client.etag({name.lower(): value for name, value in headers.items()}.get('etag'))
    if settings['ttl_seconds']:
        service._say_why_not_kept(answer, headers, ttl, tag)
    if answer == 304 and not tag:
        tag = cached['etag']
    result = {**payload, 'cached': answer == 304}
    try:
        with database(write=True) as conn:
            _live(conn, user, link['connection_id'])   # refused: the page is not given and nothing is kept
            if service._settings(conn)['version'] != settings['version']:
                return result   # the same connection, but the search settings changed or were cleared meanwhile: not kept
            conn.execute('DELETE FROM ravelry_member_cache WHERE connection_id=? AND key=?', (link['connection_id'], key))
            if not (settings['ttl_seconds'] and ttl is not None and len(encoded) <= client.MOST_ITEM):
                return result
            sealed = secrets.seal_member_entry(encoded, link['connection_id'], key, link['generation'], settings['version'])
            _make_room(conn, link['connection_id'], len(sealed), now)
            conn.execute('INSERT INTO ravelry_member_cache VALUES(?,?,?,?,?,?,?,?,?)',
                         (link['connection_id'], key, link['generation'], settings['version'], sealed, tag, ttl, now, now + ttl))
    except secrets.Missing:   # rolled back above: nothing written, and the page is not given unguarded
        _lost(link)
    return result


def _make_room(conn, connection_id, size, now):
    """Within this connection's bounds first, then within everybody's: the expired and the oldest go first, the
    entries waiting for their ETag included."""
    oldest = 'ORDER BY expires_at>?, checked_at, connection_id, key LIMIT 1'
    while True:
        count, total = conn.execute('SELECT COUNT(*),COALESCE(SUM(length(payload)),0) FROM ravelry_member_cache WHERE connection_id=?',
                                    (connection_id,)).fetchone()
        if count < MOST_ENTRIES and total + size <= MOST_CACHE:
            break
        conn.execute(f'DELETE FROM ravelry_member_cache WHERE rowid=(SELECT rowid FROM ravelry_member_cache WHERE connection_id=? {oldest})',
                     (connection_id, now))
    while True:
        count, total = conn.execute('SELECT COUNT(*),COALESCE(SUM(length(payload)),0) FROM ravelry_member_cache').fetchone()
        if count < MOST_ALL_ENTRIES and total + size <= MOST_ALL_CACHE:
            break
        conn.execute(f'DELETE FROM ravelry_member_cache WHERE rowid=(SELECT rowid FROM ravelry_member_cache {oldest})', (now,))


def _wait(link, seconds):
    """Ravelry asked this connection to wait: only while it is still this connection."""
    with database(write=True) as conn:
        conn.execute('INSERT INTO ravelry_member_waits (connection_id, retry_until) SELECT ?, ? '
                     'WHERE EXISTS (SELECT 1 FROM ravelry_connections WHERE connection_id=?) '
                     'ON CONFLICT(connection_id) DO UPDATE SET retry_until=MAX(retry_until, excluded.retry_until)',
                     (link['connection_id'], time.time() + seconds, link['connection_id']))
