"""Ravelry discovery with the installation's read-only app credentials, and the metadata cache that every member shares.

Which way a member's discovery and search go (_way): a member who connected their own Ravelry account asks with it
(member.py), and its answers are kept apart, in that connection's own cache. A member whose connection Ravelry ended
is asked to connect again, and never gets the read-only app's answers in its place. Only members without a
connection, and an administrator's preview, which never acts with a member's authorization, use the read-only app
credentials, when they are set up. Either way the same projected metadata comes back.

Only projected metadata (client.project) is kept. Responses that a member's own Ravelry authorization returns never
enter this cache.

The cache follows Ravelry's caching headers within the operator's TTL, asks again with the ETag once an entry is
out of date, and never answers with an expired entry because Ravelry failed. Each entry belongs to one version of
the settings: a change or a clear makes the older entries unusable, and an answer that arrives after it is not kept."""
import hashlib
import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import Body, Depends, HTTPException, Query, Response

from app.auth.service import get_current_user, require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.moderation.review import admin_now
from app.projects.service import _fields, _integer, _text
from app.ravelry import client, connections, pictures, secrets
from app.sharing.access import member_now

_locks = [threading.Lock() for _ in range(32)]   # one request per search at a time: the same search waits for its answer
_runs = threading.BoundedSemaphore(4)   # requests to Ravelry at the same time
MOST_ENTRIES = 1000
MOST_CACHE = 16 * 1024 * 1024   # bytes of all kept pages together
TEST_QUERY = 'scarf'
# The seeded discovery list: the newest patterns of each craft, in Ravelry's own search order. No member chooses
# these and no member is named in them, so the whole installation shares one answer per seed.
SEEDS = tuple({'craft': craft, 'sort': 'date'} for craft in client.CRAFTS)
SEED_SIZE = 6   # patterns per seed
# Patterns in one list, however many seeds there are: one bounded request covers all their days.
MOST_DISCOVERED = client.MOST_DETAILS
CONTROL = re.compile(r'[\x00-\x1f\x7f]')
STATUS = {'ravelry_rate_limited': 429, 'ravelry_credentials_refused': 400, 'ravelry_unavailable': 409, 'ravelry_response_invalid': 409,
          'ravelry_pattern_missing': 404, 'ravelry_photo_missing': 404, 'ravelry_busy': 429}
WORDS = {'ravelry_rate_limited': 'Ravelry asked for a short break. Please try again later',
         'ravelry_credentials_refused': 'Ravelry did not accept the read-only app credentials',
         'ravelry_unavailable': 'Ravelry could not be reached. Please try again later',
         'ravelry_response_invalid': 'Ravelry sent an answer that cannot be used',
         'ravelry_pattern_missing': 'Ravelry does not list this pattern',
         'ravelry_photo_missing': 'This photo is not one this pattern shows here',
         'ravelry_busy': 'Several photos are on their way. Please try again in a moment'}


def _settings(conn):
    return dict(conn.execute('SELECT * FROM ravelry_settings WHERE singleton=1').fetchone())


def shown(row):
    """What an administrator sees. The password, encrypted or not, never leaves the server."""
    return {'version': row['version'], 'enabled': bool(row['enabled']), 'username': row['username'],
            'credentials_set': bool(row['credentials']), 'ttl_minutes': row['ttl_seconds'] // 60}   # 0: no results are kept


def read(admin: dict = Depends(require_admin)):
    with database() as conn:
        admin_now(conn, admin)
        return shown(_settings(conn))


def _app_ready(row) -> bool:
    return bool(row['enabled'] and row['credentials'] and row['username'])


def _way(user):
    """(the read-only search settings, 'connected', 'reconnect' or '') for this member. Reads what is stored only."""
    with database() as conn:
        member_now(conn, user)
        row = _settings(conn)
        mine = '' if user.get('preview') else connections.state(conn, user['id'])
    return row, mine


def status(user: dict = Depends(get_current_user)):
    """Whether this member can search Ravelry here, and with what: their own account or the read-only app."""
    row, mine = _way(user)
    way = 'account' if mine else 'app' if _app_ready(row) else ''
    return {'enabled': bool(way), 'source': way, 'reconnect': mine == 'reconnect'}


def change(data: dict = Body(...), admin: dict = Depends(require_admin)):
    _fields(data, {'version', 'enabled', 'username', 'password', 'ttl_minutes', 'remove'})
    version = _integer(data.get('version'), 'version', 1, 2**53 - 1)
    remove = data.get('remove', False)
    if type(remove) is not bool:
        fail(400, 'ravelry_settings_invalid', 'Please check the connection details')
    with database(write=True) as conn:
        admin_now(conn, admin)
        old = _settings(conn)
        if old['version'] != version:
            fail(409, 'ravelry_settings_changed', 'Another administrator changed this connection', current=shown(old))
        if remove:
            conn.execute("UPDATE ravelry_settings SET version=version+1,enabled=0,username='',credentials='',retry_until=0 WHERE singleton=1")
            conn.execute('DELETE FROM ravelry_metadata_cache')
            conn.execute('DELETE FROM ravelry_member_cache')   # members' own answers follow the same TTL and clearing
            _log_user_action(conn, admin, 'ravelry_credentials_removed')
            return shown(_settings(conn))
        ttl = _integer(data.get('ttl_minutes'), 'ttl_minutes', 0, 1440) * 60
        if 0 < ttl < 300:
            fail(400, 'ravelry_settings_invalid', 'Please check the connection details')
        username = _text(data.get('username'), 'username', 256).strip()
        password = data.get('password', '')
        if type(data.get('enabled')) is not bool or not isinstance(password, str) or len(password) > 2048 \
                or ':' in username or CONTROL.search(username + password) or (password and not username):
            fail(400, 'ravelry_settings_invalid', 'Please check the connection details')
        if password and username == old['username'] and secrets.same_secret(old['credentials'], username, password):
            credentials = old['credentials']   # the same password again: the same credentials, and Ravelry's wait still holds
        elif password:
            try:
                credentials = secrets.seal(password, username)
            except secrets.Unwritable:
                fail(409, 'ravelry_storage_failed', 'The password could not be stored on this server')
        else:
            # A saved password belongs to its username.
            credentials = old['credentials'] if username == old['username'] else ''
        if data['enabled'] and not (username and credentials):
            fail(400, 'ravelry_credentials_missing', 'Enter the read-only app username and password')
        same = (username, credentials) == (old['username'], old['credentials'])
        conn.execute('UPDATE ravelry_settings SET version=version+1,enabled=?,username=?,credentials=?,ttl_seconds=?,'
                     'retry_until=CASE WHEN ? THEN retry_until ELSE 0 END WHERE singleton=1',
                     (int(data['enabled']), username, credentials, ttl, int(same)))
        conn.execute('DELETE FROM ravelry_metadata_cache')
        conn.execute('DELETE FROM ravelry_member_cache')
        _log_user_action(conn, admin, 'ravelry_settings_changed',
                         metadata={'enabled': data['enabled'], 'credentials_changed': not same, 'ttl_minutes': ttl // 60})
        return shown(_settings(conn))


def clear(admin: dict = Depends(require_admin)):
    with database(write=True) as conn:
        admin_now(conn, admin)
        conn.execute('UPDATE ravelry_settings SET version=version+1 WHERE singleton=1')   # also for answers still on their way
        conn.execute('DELETE FROM ravelry_metadata_cache')
        conn.execute('DELETE FROM ravelry_member_cache')
        _log_user_action(conn, admin, 'ravelry_cache_cleared')
        return shown(_settings(conn))


def test(admin: dict = Depends(require_admin)):
    """Asks Ravelry now, even when the cache has the answer, and before discovery is switched on."""
    with database() as conn:
        admin_now(conn, admin)
    result = _lookup(admin, 'patterns', TEST_QUERY, 1, fresh=True, switched_on=False, own=False)
    return {'connected': True, 'revalidated': result['cached']}


def search(data: dict = Body(...), user: dict = Depends(get_current_user)):
    """A POST, so that the words are in no address: not in logs, proxies or the browser's history."""
    _fields(data, {'kind', 'query', 'page'})
    kind, query, page = data.get('kind'), data.get('query'), data.get('page', 1)
    if not isinstance(kind, str) or type(page) is not int:
        fail(400, 'ravelry_search_invalid', 'Please enter a search of up to 200 characters')
    return _lookup(user, kind, query, page)


AFTER = re.compile(r'([0-9]{1,4})\.([0-9]{1,4})')   # ST-167: "<crochet page>.<knitting page>", 0 for a seed that ended


def _cursor(after):
    """The page each seed asks next. No cursor is the first page of both; a seed at 0 has ended."""
    if after in (None, ''):
        return {seed['craft']: 1 for seed in SEEDS}
    found = AFTER.fullmatch(after) if isinstance(after, str) and after.isascii() else None
    pages = [int(found[1]), int(found[2])] if found else []
    if not found or any(page > 1000 for page in pages) or not any(pages):
        fail(400, 'invalid_request', 'after must name the next page of each seeded list')
    return {seed['craft']: page for seed, page in zip(SEEDS, pages)}


def discover(after: str | None = Query(None), user: dict = Depends(get_current_user)):
    """The Ravelry pattern metadata that Home and Community may show beside native Stitch Studio content.

    The same few seeded searches for everybody, named in the shared cache without anybody's account: nothing here
    depends on who is looking, so one request serves every member and every look until it falls out of date. When
    Ravelry is switched off or cannot be reached, this says so quietly and the pages carry on with their own.

    ST-167: a page at a time. `after` is the cursor an earlier page gave (`next`): each seed has its own page, a seed
    that met trouble keeps its page so that it is asked again, and a page whose rows all projected out still leads on.
    When every seed of the page met trouble, the answer has no `next`, so whoever asked keeps their own cursor."""
    at = _cursor(after)
    row, mine = _way(user)
    if mine == 'reconnect':   # never the read-only app's answers in place of the member's own
        return {'enabled': True, 'items': [], 'cached': False, 'unavailable': 'ravelry_reconnect'}
    if not mine and not _app_ready(row):
        return {'enabled': False, 'items': [], 'cached': False, 'unavailable': ''}
    if mine:   # one connection for the whole list, and still that one when it is given (ST-153 R1)
        pin = {}
        try:
            answer = _discovered(_member(pin), user, at, own=True)
            _member_still(user, pin)
            source = source_of(user, pin)   # also with a page that met trouble: whose trouble it was
        except HTTPException as refusal:
            code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
            if code not in ('ravelry_reconnect', 'ravelry_connection_changed'):
                raise
            return {'enabled': True, 'items': [], 'cached': False, 'unavailable': code}   # nothing of what was found before
        return {**answer, 'connection': source} if source else answer
    return {**_discovered(_bounded, user, at), 'connection': source_of(user)}


def _together(calls):
    """ST-175: the seeds' searches of one page go to Ravelry at the same time, not one after another. Each search has its
    own kept answer and its own lock, and a member's token is renewed under that member's own lock (connections.fresh),
    so neither waits for the other. The answers come back in the order asked; when one is refused, that refusal is
    raised once all have finished, so nothing is left running."""
    if len(calls) < 2:
        return [call() for call in calls]
    with ThreadPoolExecutor(max_workers=len(calls), thread_name_prefix='ravelry-seed') as pool:
        running = [pool.submit(call) for call in calls]
    return [one.result() for one in running]


def _digest(*parts) -> str:
    return hashlib.sha256(' '.join(str(part) for part in parts).encode()).hexdigest()[:20]


def source_of(user, pin=None) -> str | None:
    """ST-167: the source a list's page came through, read live as the answer is given, so that a browser never adds a
    page of one source to a list of another (a disconnect and a new connection in another tab between two pages, or an
    administrator's new settings), also when that page met trouble of the moment: its trouble is the new source's.

    'account:' and a digest of the member's connection, its OAuth generation and the settings version, which stay while
    its tokens are renewed; 'app:' and a digest of the settings version for the read-only app (`pin` None). Never the
    connection's number, a token or a secret, and it selects nothing: every request is answered with this member's
    live connection alone. None when there is no live connection to name; a live connection other than the one the
    request was answered under (`pin`) is a change (ravelry_connection_changed)."""
    with database() as conn:
        version = _settings(conn)['version']
        if pin is None:
            return 'app:' + _digest('ravelry app', version)
        link = connections._connection(conn, user['id'])
    if not link or link['status'] != 'connected':
        return None
    if pin.get('connection_id') and pin['connection_id'] != link['connection_id']:
        from app.ravelry import member
        member._changed()
    return 'account:' + _digest('ravelry list', link['connection_id'], link['generation'], version)


def _troubled(user, pin, refusal, rows):
    """A page of the member's own list that met Ravelry's trouble of the moment: said quietly, with Ravelry's break and
    the source that met it (source_of), unless the connection ended or changed meanwhile, which keeps nothing.

    ST-167: the same live checks as an answer that came (member.still), also when the trouble came while the member
    disconnected, connected anew or has to connect again: that is said as it is (ravelry_connection_changed,
    ravelry_reconnect) and never as trouble of the moment, which a browser waits out with the cards it has. Anything
    else those checks refuse (a member who was turned off) stays a refusal."""
    code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
    if not code.startswith('ravelry'):
        raise refusal
    wait = refusal.detail.get('retry_after') if code == 'ravelry_rate_limited' else None
    source = None
    if code not in ('ravelry_reconnect', 'ravelry_connection_changed'):
        try:
            _member_still(user, pin)
            source = source_of(user, pin)
        except HTTPException as ended:
            code = ended.detail.get('code', '') if isinstance(ended.detail, dict) else ''
            if code not in ('ravelry_reconnect', 'ravelry_connection_changed'):
                raise
        else:
            if source is None:   # no live connection to name: it is not the one this page was asked through
                code = 'ravelry_connection_changed'
    return {'enabled': True, rows: [], 'unavailable': code,
            **({'retry_after': wait} if isinstance(wait, int) and wait > 0 and code == 'ravelry_rate_limited' else {}),
            **({'connection': source} if source else {})}


def shown_cover(found, source, page):
    """ST-167: what a browser learns of a cover: its number, credit and shape, and where to ask for it (cover). Never
    its address, which stays in the member's own cache on this server."""
    if not isinstance(found, dict) or type(found.get('id')) is not int:
        return None
    return {'id': found['id'], 'credit': found.get('credit') or '', 'ratio': found.get('ratio'), 'from': source, 'page': page}


def _shown(row, source, page):
    """A list row as it leaves the server: its cover, if it has one, without the address."""
    row = dict(row)
    if 'cover' in row:
        row['cover'] = shown_cover(row['cover'], source, page)
        if row['cover'] is None:
            del row['cover']
    return row


def friends(page: str | None = Query(None), user: dict = Depends(get_current_user)):
    """ST-164: what this member's own Ravelry friends did lately (client.activities), for their Following list.

    Only through their own connection, under the username Ravelry verified for it, and kept for that connection alone.
    Without a connection there is nothing: the read-only app key has no friends, and never stands in for the member's.
    Ravelry refusing this one list (403, 404) is said quietly and ends nothing. Trouble of the moment carries no page,
    so the page asked for stays the one to ask again, and Ravelry's own break (retry_after) is passed on."""
    number = int(page) if isinstance(page, str) and page.isascii() and page.isdigit() and 0 < len(page) <= 4 else 1 if page in (None, '') else 0
    if not 1 <= number <= 1000:
        fail(400, 'invalid_request', 'page must be a whole number from 1 to 1000')
    _row, mine = _way(user)
    if mine == 'reconnect':
        return {'enabled': True, 'activities': [], 'unavailable': 'ravelry_reconnect'}
    if mine != 'connected':
        return {'enabled': False, 'activities': [], 'unavailable': ''}
    with database() as conn:
        link = connections._connection(conn, user['id'])
    if not link or link['status'] != 'connected' or not link['ravelry_username']:
        return {'enabled': True, 'activities': [], 'unavailable': 'ravelry_connection_changed'}
    name, pin = link['ravelry_username'], {'connection_id': link['connection_id']}   # only that connection's friends
    try:
        answer = _member(pin)(user, _friends_parts(name, number),
                              lambda token, password, tag: client.friends_activity(name, number, token, tag))
        _member_still(user, pin)
        source = source_of(user, pin)
    except HTTPException as refusal:
        return _troubled(user, pin, refusal, 'activities')
    return {'enabled': True, 'activities': [_shown(row, 'friends', number) for row in answer['activities']],
            'page': answer['page'], 'pages': answer['pages'], **({'connection': source} if source else {}),
            'cached': bool(answer.get('cached')), 'unavailable': ''}


def favorites(page: str | None = Query(None), user: dict = Depends(get_current_user)):
    """The patterns this member saved as favourites on Ravelry (client.favorites), for My Library, a page at a time.

    Only through their own connection, under the username Ravelry verified for it, kept for that connection alone and
    gone with it, like the friends' activity. Nobody else's favourites, no browser-given username, and never the
    read-only app or an administrator's preview. Ravelry refusing this one list (403, 404) is said quietly and ends
    nothing; trouble of the moment carries no page, so the page asked for stays the one to ask again."""
    number = int(page) if isinstance(page, str) and page.isascii() and page.isdigit() and 0 < len(page) <= 4 else 1 if page in (None, '') else 0
    if not 1 <= number <= 1000:
        fail(400, 'invalid_request', 'page must be a whole number from 1 to 1000')
    _row, mine = _way(user)
    if mine == 'reconnect':
        return {'enabled': True, 'items': [], 'unavailable': 'ravelry_reconnect'}
    if mine != 'connected':
        return {'enabled': False, 'items': [], 'unavailable': ''}
    with database() as conn:
        link = connections._connection(conn, user['id'])
    if not link or link['status'] != 'connected' or not link['ravelry_username']:
        return {'enabled': True, 'items': [], 'unavailable': 'ravelry_connection_changed'}
    name, pin = link['ravelry_username'], {'connection_id': link['connection_id']}
    try:
        answer = _member(pin)(user, _favorites_parts(name, number),
                              lambda token, password, tag: client.favorites(name, number, token, tag))
        _member_still(user, pin)
        source = source_of(user, pin)
    except HTTPException as refusal:
        return _troubled(user, pin, refusal, 'items')
    return {'enabled': True, 'items': [_shown(row, 'favorites', number) for row in answer['items']],
            'page': answer['page'], 'pages': answer['pages'], 'total': answer['total'], **({'connection': source} if source else {}),
            'cached': bool(answer.get('cached')), 'unavailable': ''}


# ST-167: named anew where the kept shape gained covers, so an answer kept before is never read for one; it ages out.
def _friends_parts(name, number):
    return ('friends activity 2', name, number, client.FRIENDS_PAGE)


def _favorites_parts(name, number):
    return ('favorites 2', name, number, client.FAVORITES_PAGE)


def _seed_parts(seed, page):
    return ('discover 2', seed['craft'], seed['sort'], SEED_SIZE, page)


def _seed_ask(seed, page):
    """The seeded search; with a member's own token it brings covers along (client.fetch), with the app's never."""
    return lambda username, password, tag: client.fetch('patterns', '', page, username, password, tag, filters=seed, size=SEED_SIZE,
                                                        covers=isinstance(username, client.Bearer))


def _number(value, what):
    number = int(value) if isinstance(value, str) and value.isascii() and value.isdigit() and 0 < len(value) <= 10 else 0
    if not 1 <= number <= 2**53 - 1:
        fail(400, 'invalid_request', f'The {what} must be a whole number')
    return number


def pattern(pattern_id: str, user: dict = Depends(get_current_user)):
    """ST-165: one Ravelry pattern's details, when somebody opens them (client.pattern). One request, for this one
    pattern, never for every card of a list.

    A member with their own connection asks with it, and gets the description too; it is kept only in that connection's
    own cache. Anybody else gets the facts alone, through the read-only app when the operator set it up, from the
    shared cache that holds facts only. A connection that has to be made again is never stood in for by the app."""
    number = _number(pattern_id, 'pattern')
    row, mine = _way(user)
    if mine == 'reconnect':
        connections._reconnect()
    parts = ('pattern', number)
    if mine:
        pin = {}
        answer = _member(pin)(user, parts, lambda token, password, tag: client.pattern(number, token, password, tag))
        _member_still(user, pin)   # still this member's very connection when it is given
    elif _app_ready(row):
        answer = _bounded(user, parts, lambda username, password, tag: client.pattern(number, username, password, tag))
        answer = {**answer, 'pattern': {key: value for key, value in answer['pattern'].items() if key != 'description'}}
    else:
        fail(409, 'ravelry_not_connected', 'Ravelry is not set up yet')
    shown = dict(answer['pattern'])
    if 'photos' in shown:   # the photo's number and credit; its address stays here (photo)
        shown['photos'] = [{'id': one['id'], 'credit': one['credit']} for one in shown['photos']]
    return {'pattern': shown, 'source': 'account' if mine else 'app', 'cached': bool(answer.get('cached'))}


def _bound(user, pin):
    """(connection, its OAuth generation, the Ravelry settings version) that this request is answered under."""
    with database() as conn:
        row = conn.execute('SELECT generation FROM ravelry_connections WHERE connection_id=? AND user_id=?',
                           (pin.get('connection_id'), user['id'])).fetchone()
        return pin.get('connection_id'), row['generation'] if row else None, _settings(conn)['version']


def photo(pattern_id: str, photo_id: str, user: dict = Depends(get_current_user)):
    """ST-165: one photo of a pattern, for a member with their own live Ravelry connection only (pictures.py).

    The photo is found in that pattern's details as this member's own connection gives them now: an entry that is out
    of date is asked again first, with its ETag, as for the details themselves, and the photo's number must be in that
    very answer. Nobody else's view of the pattern, no copied address and no address from the browser count. The whole
    request belongs to one connection under one OAuth generation and one settings version, checked again once the
    photo has come; a connection that ended, changed or has to be made again meanwhile gets nothing of it."""
    number, wanted = _number(pattern_id, 'pattern'), _number(photo_id, 'photo')
    _row, mine = _way(user)
    if mine == 'reconnect':
        connections._reconnect()
    if mine != 'connected':
        fail(409, 'ravelry_not_connected', 'Photos are shown with your own Ravelry connection')
    pin = {}
    answer = _member(pin)(user, ('pattern', number), lambda token, password, tag: client.pattern(number, token, password, tag))
    _member_still(user, pin)
    bound = _bound(user, pin)
    found = next((one for one in answer['pattern'].get('photos', []) if one['id'] == wanted), None)
    if found is None:
        _refuse('ravelry_photo_missing')
    return _picture(user, pin, bound, found['url'])


def _picture(user, pin, bound, url):
    """The photo itself (pictures.py), given only while the request's connection, OAuth generation and settings version
    are still the ones it began under; nothing of it is kept."""
    try:
        body, kind = pictures.fetch(url)
    except pictures.Refused as refusal:
        _refuse(refusal.code)
    _member_still(user, pin)
    if _bound(user, pin) != bound:
        from app.ravelry import member
        member._changed()
    return Response(body, media_type=kind, headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                                                     'Content-Security-Policy': "default-src 'none'", 'Referrer-Policy': 'no-referrer'})


COVER_SOURCES = (*client.CRAFTS, 'favorites', 'friends', 'library')   # ST-169: the member's library PDFs
# ST-167: covers being worked on at once, for each member and for everybody. A browser that stops waiting does not stop
# the work here, so a cover holds its place until its own work ends, and one more is refused as busy at once, before
# anything is asked of Ravelry: there is no line of them to wait in.
COVERS_EACH, COVERS_ALL = 2, 4
_covering: dict[str, int] = {}
_covering_lock = threading.Lock()


def _cover_place(user_id: str) -> bool:
    with _covering_lock:
        if sum(_covering.values()) >= COVERS_ALL or _covering.get(user_id, 0) >= COVERS_EACH:
            return False
        _covering[user_id] = _covering.get(user_id, 0) + 1
        return True


def _cover_done(user_id: str) -> None:
    with _covering_lock:
        _covering[user_id] -= 1
        if not _covering[user_id]:
            del _covering[user_id]


def cover(source: str, page: str, item_id: str, photo_id: str, user: dict = Depends(get_current_user)):
    """ST-167: the one cover of a card in a list this member's own connection gave them: a seeded discovery page,
    their favourites or their friends' activity, named by the source and page the card came with.

    The server asks for that very list again as the page did, with its own parts (the fixed seeds, or the username the
    connection verified): a kept entry that is still fresh, or Ravelry once with its ETag. The card's row must be in
    that answer with this photo as its cover. No address, username or batch comes from the browser. The rest is the
    photo of service.photo: one connection under one OAuth generation and settings version, checked again after."""
    if source not in COVER_SOURCES:
        fail(400, 'invalid_request', 'Unknown list')
    number, item, wanted = _number(page, 'page'), _number(item_id, 'card'), _number(photo_id, 'photo')
    if number > 1000:
        fail(400, 'invalid_request', 'page must be a whole number from 1 to 1000')
    if not _cover_place(user['id']):
        _refuse('ravelry_busy')
    try:
        return _cover(source, number, item, wanted, user)
    finally:
        _cover_done(user['id'])


def _cover(source, number, item, wanted, user):
    _row, mine = _way(user)
    if mine == 'reconnect':
        connections._reconnect()
    if mine != 'connected':
        fail(409, 'ravelry_not_connected', 'Photos are shown with your own Ravelry connection')
    pin, rows = {}, 'items'
    if source in client.CRAFTS:
        seed = next(one for one in SEEDS if one['craft'] == source)
        parts, ask = _seed_parts(seed, number), _seed_ask(seed, number)
    else:
        with database() as conn:
            link = connections._connection(conn, user['id'])
        if not link or link['status'] != 'connected' or not link['ravelry_username']:
            from app.ravelry import member
            member._changed()
        name, pin = link['ravelry_username'], {'connection_id': link['connection_id']}
        if source == 'favorites':
            parts = _favorites_parts(name, number)
            ask = lambda token, password, tag: client.favorites(name, number, token, tag)
        elif source == 'library':
            from app.ravelry import library
            parts, ask = library._list_parts(name, number), library._list_ask(name, number)
        else:
            parts, rows = _friends_parts(name, number), 'activities'
            ask = lambda token, password, tag: client.friends_activity(name, number, token, tag)
    answer = _member(pin)(user, parts, ask)
    _member_still(user, pin)
    bound = _bound(user, pin)
    found = next((row['cover'] for row in answer.get(rows) or [] if isinstance(row, dict) and row.get('id') == item
                  and isinstance(row.get('cover'), dict) and row['cover'].get('id') == wanted), None)
    if found is None:
        _refuse('ravelry_photo_missing')
    return _picture(user, pin, bound, found['url'])


def _discovered(asks, user, at, own=False):
    """One page of the seeded list: each live seed's own page, then one request for all their days. `own`: through the
    member's own connection, so covers come along, shown without their addresses."""
    found, trouble, wait, cached, later, answered = {}, '', 0, True, {}, False
    live = [seed for seed in SEEDS if at[seed['craft']]]
    asked = _together([lambda seed=seed: _seeded(asks, user, _seed_parts(seed, at[seed['craft']]), _seed_ask(seed, at[seed['craft']]))
                       for seed in live])
    for seed in SEEDS:
        later[seed['craft']] = 0
    for seed, (page, refused, waited) in zip(live, asked):   # in the order of SEEDS, as before
        number = at[seed['craft']]
        if page is None:
            later[seed['craft']] = number   # asked again with the next page of the list
            trouble, wait = trouble or refused, wait or waited
            continue
        answered = True
        cached = cached and bool(page['cached'])
        later[seed['craft']] = number + 1 if number < min(page['pages'], 1000) else 0
        for item in page['items']:
            if item['id'] not in found and len(found) < MOST_DISCOVERED:
                found[item['id']] = {**{key: item[key] for key in ('id', 'name', 'url', 'credit', 'free')},
                                     'craft': '', 'published': None, 'price': None, 'currency': None, 'favorites': None}
                if own and (shown := shown_cover(item.get('cover'), seed['craft'], number)):
                    found[item['id']]['cover'] = shown
    if not answered and any(at.values()):   # nothing came: no cursor, so the page is asked again as it was
        return {'enabled': True, 'items': [], 'cached': False, 'unavailable': trouble,
                **({'retry_after': wait} if wait else {})}
    if found:   # the days, crafts and prices, which a search does not carry: one request for all of them
        # ST-158: named anew, so that a kept answer from before, without prices, is never read again; it ages out.
        # ST-164: and again for Ravelry's favourites count, which answers kept before ST-164 do not carry.
        dates, refused, _waited = _seeded(asks, user, ('discover details 2', *sorted(found)),
                                          lambda username, password, tag: client.details(sorted(found), username, password, tag))
        trouble = trouble or refused
        if dates is not None:
            cached = cached and bool(dates['cached'])
            for row in dates['dated']:
                if row['id'] in found:
                    found[row['id']].update({key: row.get(key) for key in ('published', 'craft', 'price', 'currency', 'favorites')})
                    found[row['id']]['craft'] = found[row['id']]['craft'] or ''
                    if found[row['id']]['free'] is True:   # free by the search itself: no price, whatever the details say
                        found[row['id']]['price'] = found[row['id']]['currency'] = None
    days = sorted((item for item in found.values() if item['published']), key=lambda item: (item['published'], item['id']), reverse=True)
    rest = sorted((item for item in found.values() if not item['published']), key=lambda item: (item['name'], item['id']))
    following = [later[seed['craft']] for seed in SEEDS]
    return {'enabled': True, 'items': days + rest, 'cached': cached, 'unavailable': '' if found else trouble,
            'next': '.'.join(str(page) for page in following) if any(following) else None}


def _member(pin=None):
    from app.ravelry import member   # member.py uses this module's bounds and words
    return lambda user, parts, ask: member.bounded(user, parts, ask, pin)


def _member_still(user, pin):
    from app.ravelry import member
    member.still(user, pin)


def _seeded(asks, user, parts, ask):   # (answer, code, Ravelry's break in seconds)
    """A seeded request, and what went wrong with Ravelry if it did. Anything else - a sign-in that ended, a member
    who was turned off, a key that is gone - stays a refusal. A member's own connection that has to be connected again
    is Ravelry's word too: the page says so and carries on. A member's connection that ended or changed while the list
    was put together is not: no part of that list is given (discover)."""
    try:
        return asks(user, parts, ask), '', 0
    except HTTPException as refusal:
        code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
        if not code.startswith('ravelry') or code in ('ravelry_reconnect', 'ravelry_connection_changed'):
            raise
        wait = refusal.detail.get('retry_after') if code == 'ravelry_rate_limited' else 0
        return None, code, wait if isinstance(wait, int) and wait > 0 else 0


def _ready(conn, user, switched_on=True):
    member_now(conn, user)
    row = _settings(conn)
    if (switched_on and not row['enabled']) or not row['credentials'] or not row['username']:
        fail(409, 'ravelry_not_connected', 'Ravelry discovery is not set up yet')
    return row


def _lookup(user, kind, query, page, fresh=False, switched_on=True, own=True):
    query = ' '.join(query.split()) if isinstance(query, str) else ''
    if kind not in client.KINDS or not 1 <= page <= 1000 or not query or len(query) > 200 or CONTROL.search(query):
        fail(400, 'ravelry_search_invalid', 'Please enter a search of up to 200 characters')
    mine = _way(user)[1] if own else ''   # the administrator's test is of the read-only app, whoever runs it
    if mine == 'reconnect':
        connections._reconnect()
    if mine:
        return _member()(user, (kind, query, page), lambda credentials, password, tag: client.fetch(kind, query, page, credentials, password, tag))
    return _bounded(user, (kind, query, page),
                    lambda username, password, tag: client.fetch(kind, query, page, username, password, tag),
                    fresh, switched_on)


def _bounded(user, parts, ask, fresh=False, switched_on=True):
    """One request to Ravelry for the same thing at a time, and one answer that everybody shares.

    `parts` name the kept answer; `ask` makes the request itself with the credentials of this installation."""
    try:
        key = secrets.entry_name(*parts)
    except secrets.Missing:
        key = None   # no key, so nothing is kept; the search itself is refused further on
    lock = _locks[int(key[:8], 16) % len(_locks) if key else 0]
    if not lock.acquire(timeout=client.TIMEOUT + 2):
        fail(429, 'ravelry_busy', 'A search is already on its way. Please try again in a moment')
    try:
        return _search(user, ask, key, fresh, switched_on)
    finally:
        lock.release()


def _search(user, ask, key, fresh, switched_on):
    now = time.time()
    with database() as conn:
        settings = _ready(conn, user, switched_on)
        cached = conn.execute('SELECT * FROM ravelry_metadata_cache WHERE key=? AND generation=?', (key, settings['version'])).fetchone()
        cached = dict(cached) if cached else None
    if cached:
        try:
            cached['page'] = json.loads(secrets.open_entry(cached['payload'], key, settings['version']))
        except (secrets.Missing, ValueError):
            cached = None   # sealed with a key that is gone: asked for again, and replaced below
    if cached and not fresh and cached['expires_at'] > now:
        return {**cached['page'], 'cached': True}
    if settings['retry_until'] > now:
        _refuse('ravelry_rate_limited', math.ceil(settings['retry_until'] - now))
    try:
        password = secrets.open_secret(settings['credentials'], settings['username'])
    except secrets.Missing:
        fail(400, 'ravelry_credentials_missing', 'Enter the read-only app password again')
    if not _runs.acquire(timeout=2):
        fail(429, 'ravelry_busy', 'Several searches are on their way. Please try again in a moment')
    try:
        answer, payload, headers = ask(settings['username'], password, cached['etag'] if cached else None)
    except client.Unavailable as error:
        if error.retry_after:
            with database(write=True) as conn:
                conn.execute('UPDATE ravelry_settings SET retry_until=MAX(retry_until,?) WHERE singleton=1 AND username=? AND credentials=?',
                             (time.time() + error.retry_after, settings['username'], settings['credentials']))
        _refuse(error.code, error.retry_after)
    finally:
        _runs.release()
    if answer == 304:
        if not cached:
            _refuse('ravelry_response_invalid')
        payload = cached['page']
    now = time.time()
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    ttl = client.lifetime(headers, settings['ttl_seconds'], cached['ttl_seconds'] if answer == 304 else None, now)
    tag = client.etag({name.lower(): value for name, value in headers.items()}.get('etag'))
    if settings['ttl_seconds']:   # an operator who keeps nothing needs no word on why
        _say_why_not_kept(answer, headers, ttl, tag)
    if answer == 304 and not tag:
        tag = cached['etag']
    with database(write=True) as conn:
        current = _ready(conn, user, switched_on)
        if current['version'] != settings['version']:
            if (current['username'], current['credentials']) != (settings['username'], settings['credentials']):
                fail(409, 'ravelry_settings_changed', 'The Ravelry connection changed. Please search again')
            return {**payload, 'cached': answer == 304}   # the same credentials, but settings or cache changed meanwhile: not kept
        conn.execute('DELETE FROM ravelry_metadata_cache WHERE key=?', (key,))
        size = len(encoded.encode())
        if key and settings['ttl_seconds'] and ttl is not None and size <= client.MOST_ITEM:
            sealed = secrets.seal_entry(encoded.encode(), key, settings['version'])
            size = len(sealed)
            while True:   # the number and the total size, expired entries that wait for their ETag included
                count, total = conn.execute('SELECT COUNT(*),COALESCE(SUM(length(payload)),0) FROM ravelry_metadata_cache').fetchone()
                if count < MOST_ENTRIES and total + size <= MOST_CACHE:
                    break
                conn.execute('DELETE FROM ravelry_metadata_cache WHERE key=(SELECT key FROM ravelry_metadata_cache '
                             'ORDER BY expires_at>? , checked_at, key LIMIT 1)', (now,))
            conn.execute('INSERT INTO ravelry_metadata_cache VALUES(?,?,?,?,?,?,?)',
                         (key, settings['version'], sealed, tag, ttl, now, now + ttl))
    return {**payload, 'cached': answer == 304}


_log = logging.getLogger('stitch.ravelry')
_said = set()


def _say_why_not_kept(answer, headers, ttl, tag):
    """Tells the operator, once for each kind of answer, when Ravelry's caching instructions keep an answer from being
    reused without asking again. Only those instructions are named: no address, search, credential or content."""
    if ttl:
        return
    lower = {name.lower(): value for name, value in headers.items()}
    facts = (answer, *(str(lower.get(name, '-'))[:120] for name in ('cache-control', 'age', 'vary')), 'yes' if tag else 'no',
             'not kept' if ttl is None else 'kept only to ask again')
    if facts in _said or len(_said) >= 32:
        return
    _said.add(facts)
    _log.warning('Ravelry answer %s: Cache-Control %s, Age %s, Vary %s, ETag %s: %s', *facts)


def _refuse(code, retry_after=0):
    extra = {'retry_after': retry_after} if retry_after else {}
    fail(STATUS.get(code, 409), code, WORDS.get(code, WORDS['ravelry_unavailable']), **extra)
