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
import json
import logging
import math
import re
import threading
import time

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


def discover(user: dict = Depends(get_current_user)):
    """The Ravelry pattern metadata that Home and Community may show beside native Stitch Studio content.

    The same few seeded searches for everybody, named in the shared cache without anybody's account: nothing here
    depends on who is looking, so one request serves every member and every look until it falls out of date. When
    Ravelry is switched off or cannot be reached, this says so quietly and the pages carry on with their own."""
    row, mine = _way(user)
    if mine == 'reconnect':   # never the read-only app's answers in place of the member's own
        return {'enabled': True, 'items': [], 'cached': False, 'unavailable': 'ravelry_reconnect'}
    if not mine and not _app_ready(row):
        return {'enabled': False, 'items': [], 'cached': False, 'unavailable': ''}
    if mine:   # one connection for the whole list, and still that one when it is given (ST-153 R1)
        pin = {}
        try:
            answer = _discovered(_member(pin), user)
            _member_still(user, pin)
        except HTTPException as refusal:
            code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
            if code not in ('ravelry_reconnect', 'ravelry_connection_changed'):
                raise
            return {'enabled': True, 'items': [], 'cached': False, 'unavailable': code}   # nothing of what was found before
        return answer
    return _discovered(_bounded, user)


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
        answer = _member(pin)(user, ('friends activity', name, number, client.FRIENDS_PAGE),
                              lambda token, password, tag: client.friends_activity(name, number, token, tag))
        _member_still(user, pin)
    except HTTPException as refusal:
        code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
        if not code.startswith('ravelry'):
            raise
        wait = refusal.detail.get('retry_after') if code == 'ravelry_rate_limited' else None
        return {'enabled': True, 'activities': [], 'unavailable': code,
                **({'retry_after': wait} if isinstance(wait, int) and wait > 0 else {})}
    return {'enabled': True, 'activities': answer['activities'], 'page': answer['page'], 'pages': answer['pages'],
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
        answer = _member(pin)(user, ('favorites', name, number, client.FAVORITES_PAGE),
                              lambda token, password, tag: client.favorites(name, number, token, tag))
        _member_still(user, pin)
    except HTTPException as refusal:
        code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
        if not code.startswith('ravelry'):
            raise
        wait = refusal.detail.get('retry_after') if code == 'ravelry_rate_limited' else None
        return {'enabled': True, 'items': [], 'unavailable': code,
                **({'retry_after': wait} if isinstance(wait, int) and wait > 0 else {})}
    return {'enabled': True, 'items': answer['items'], 'page': answer['page'], 'pages': answer['pages'],
            'total': answer['total'], 'cached': bool(answer.get('cached')), 'unavailable': ''}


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
    try:
        body, kind = pictures.fetch(found['url'])
    except pictures.Refused as refusal:
        _refuse(refusal.code)
    _member_still(user, pin)
    if _bound(user, pin) != bound:
        from app.ravelry import member
        member._changed()
    return Response(body, media_type=kind, headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                                                     'Content-Security-Policy': "default-src 'none'", 'Referrer-Policy': 'no-referrer'})


def _discovered(asks, user):
    found, trouble, cached = {}, '', True
    for seed in SEEDS:
        page, refused = _seeded(asks, user, ('discover', seed['craft'], seed['sort'], SEED_SIZE),
                                lambda username, password, tag, seed=seed: client.fetch(
                                    'patterns', '', 1, username, password, tag, filters=seed, size=SEED_SIZE))
        trouble = trouble or refused
        if page is None:
            continue
        cached = cached and bool(page['cached'])
        for item in page['items']:
            if item['id'] not in found and len(found) < MOST_DISCOVERED:
                found[item['id']] = {**{key: item[key] for key in ('id', 'name', 'url', 'credit', 'free')},
                                     'craft': '', 'published': None, 'price': None, 'currency': None, 'favorites': None}
    if found:   # the days, crafts and prices, which a search does not carry: one request for all of them
        # ST-158: named anew, so that a kept answer from before, without prices, is never read again; it ages out.
        # ST-164: and again for Ravelry's favourites count, which answers kept before ST-164 do not carry.
        dates, refused = _seeded(asks, user, ('discover details 2', *sorted(found)),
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
    return {'enabled': True, 'items': days + rest, 'cached': cached, 'unavailable': '' if found else trouble}


def _member(pin=None):
    from app.ravelry import member   # member.py uses this module's bounds and words
    return lambda user, parts, ask: member.bounded(user, parts, ask, pin)


def _member_still(user, pin):
    from app.ravelry import member
    member.still(user, pin)


def _seeded(asks, user, parts, ask):
    """A seeded request, and what went wrong with Ravelry if it did. Anything else - a sign-in that ended, a member
    who was turned off, a key that is gone - stays a refusal. A member's own connection that has to be connected again
    is Ravelry's word too: the page says so and carries on. A member's connection that ended or changed while the list
    was put together is not: no part of that list is given (discover)."""
    try:
        return asks(user, parts, ask), ''
    except HTTPException as refusal:
        code = refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''
        if not code.startswith('ravelry') or code in ('ravelry_reconnect', 'ravelry_connection_changed'):
            raise
        return None, code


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
