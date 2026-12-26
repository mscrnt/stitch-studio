"""ST-169: a member's own Ravelry library PDFs, and bringing one of them into My Library.

The list and a volume's files come through the member's ordinary connection only (member.bounded), under the username
Ravelry verified for it, kept in that connection's own sealed cache and gone with it, as the favourites are. Volume
(full) does not say whose a volume is, so its files are asked for only for a volume that this member's own library
page lists, read again through the same connection; no username, address or other member's library comes from the
browser.

Importing is the one deliberate step that asks Ravelry for a download (oauth.download_link). It needs the member's
separate PDF authorization (connections.PDF), for the very same Ravelry person as the ordinary connection. Ravelry
counts those requests, so nothing here asks for one by itself, for a card or for a list, none while Ravelry asked that
authorization to wait, and none twice for a lost answer: the device names each import (op_id), and asking again gives
the same import (ravelry_library_imports). An import is recorded before Ravelry is asked anything for it, so that its
state and a cancel find it from the start; whose the file is is checked after that, and before any download address.
The address Ravelry gives is a capability that expires. It is held in memory for that one download only: never
logged, kept, answered, cached or written into the pattern's provenance. Only reviewed download hosts are used, exactly
as written (DOWNLOAD_HOSTS), with the photo transport's checks (pictures.py): one lookup, a public address checked
before and after connecting, verified TLS, no redirect, no credentials, cookie or Referer, and one deadline for all of
it. The file is a PDF only when its bytes say so, and at most the upload limit.

What arrives goes through the library's own import (recipes/importing.py): it waits, private to the member, in their
import queue with its original kept, and becomes a pattern only when they confirm it there, with the choices that
review offers. Nothing makes a project, post, share or AI request by itself. Before it waits there, the member and both
connections are read again: a disconnect, a new connection, a changed OAuth client, a removed member or a cancel while it
was downloading means it is discarded. A pattern that already waits or is in the library is never removed by any of
those later."""
import logging
import math
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Body, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import MAX_PDF_BYTES, _log_user_action
from app.core.paths import DATA_DIR, DATA_ROOT
from app.projects.service import _fields
from app.ravelry import client, connections, oauth, origins, pictures, service
from app.sharing.access import member_now

# Hosts of the download addresses Ravelry makes, reviewed from evidence, each exactly as written (no suffix or wildcard).
# Ravelry does not document them: a member's deliberate import named its host in the log (never the address), and that
# exact name was reviewed (ST-169, 2026-12-24). Any other host is refused and named in the log for a later review.
DOWNLOAD_HOSTS: frozenset = frozenset({'pdf.ravelrycache.com'})
SECONDS = 120          # the one deadline of a download: lookup, every address tried, TLS, header and body
CHUNK = 64 * 1024
AT_ONCE = threading.BoundedSemaphore(2)   # downloads of the whole server at once
FOLDER = DATA_ROOT / 'ravelry-downloads'  # files on their way, removed when the download ends or the server starts
TYPES = ('application/pdf',)   # and the bytes must say so too (%PDF-, then the PDF reader); another type only from evidence
_OP = re.compile(r'[A-Za-z0-9_-]{8,64}')
_running: dict[str, int] = {}
_cancelled: set[tuple[str, str]] = set()
_lock = threading.Lock()
_log = logging.getLogger(__name__)
_heard: set[tuple[str, bool]] = set()


def _now() -> str:
    return datetime.utcnow().isoformat()


def _list_parts(name, number):
    # ST-197: named anew where the kept page gained covers, so a page kept before is never read for one; it ages out.
    # ST-198: and again for the smaller sizes of a PDF's own photo. ST-199: and for a photo without its own number.
    return ('library pdf 4', name, number, client.LIBRARY_PAGE)


def _volume_parts(volume_id):
    return ('library volume 1', volume_id)


def _list_ask(name, number):
    return lambda token, password, tag: client.library(name, number, token, tag)


def _volume_ask(volume_id):
    return lambda token, password, tag: client.volume(volume_id, token, tag)


def _page(value, default=None) -> int:
    if value in (None, '') and default:
        return default
    number = int(value) if isinstance(value, str) and value.isascii() and value.isdigit() and 0 < len(value) <= 4 else 0
    if not 1 <= number <= 1000:
        fail(400, 'invalid_request', 'page must be a whole number from 1 to 1000')
    return number


def _whole(value, what) -> int:
    if type(value) is not int or not 0 < value <= 2**53 - 1:
        fail(400, 'invalid_request', f'The {what} must be a whole number')
    return value


def _pdf(conn, user) -> str:
    """'allowed', 'renew' or 'none': whether this member allowed PDF downloads, as stored. Never asks Ravelry."""
    if user.get('preview'):
        return 'none'
    link = connections._connection(conn, user['id'], connections.PDF)
    if link is None:
        return 'none'
    normal = connections._connection(conn, user['id'])
    usable = connections.state(conn, user['id'], connections.PDF) == 'connected' and connections.state(conn, user['id']) == 'connected' \
        and normal is not None and normal['ravelry_user_id'] == link['ravelry_user_id']
    return 'allowed' if usable else 'renew'


def _pdf_state(user) -> str:
    with database() as conn:
        return _pdf(conn, user)


def _mine(user):
    """(connection, verified username) of this member's ordinary connection, or the quiet answer of the list."""
    _row, mine = service._way(user)
    if mine == 'reconnect':
        return None, {'enabled': True, 'items': [], 'unavailable': 'ravelry_reconnect', 'pdf': 'none'}
    if mine != 'connected':
        return None, {'enabled': False, 'items': [], 'unavailable': '', 'pdf': 'none'}
    with database() as conn:
        link = connections._connection(conn, user['id'])
    if not link or link['status'] != 'connected' or not link['ravelry_username']:
        return None, {'enabled': True, 'items': [], 'unavailable': 'ravelry_connection_changed', 'pdf': 'none'}
    return link, None


def listed(page: str | None = Query(None), user: dict = Depends(get_current_user)):
    """One page of the PDFs in this member's own Ravelry library, for My Library. Only through their own connection,
    and never in an administrator's preview. Ravelry refusing this one list is said quietly and ends nothing."""
    number = _page(page, 1)
    link, quiet = _mine(user)
    if quiet:
        return quiet
    name, pin = link['ravelry_username'], {'connection_id': link['connection_id']}
    try:
        answer = service._member(pin)(user, _list_parts(name, number), _list_ask(name, number))
        service._member_still(user, pin)
        source = service.source_of(user, pin)
    except HTTPException as refusal:
        return {**service._troubled(user, pin, refusal, 'items'), 'pdf': _pdf_state(user)}
    return {'enabled': True, 'items': [service._shown(row, 'library', number) for row in answer['items']],
            'page': answer['page'], 'pages': answer['pages'], 'total': answer['total'], **({'connection': source} if source else {}),
            'cached': bool(answer.get('cached')), 'unavailable': '', 'pdf': _pdf_state(user)}


def _owned(user, pin, name, number, volume_id) -> dict:
    """The volume's files, for a volume that this member's own library page lists (read again through this connection,
    normally from what it kept): never for a number the browser made up or one of somebody else's library."""
    page = service._member(pin)(user, _list_parts(name, number), _list_ask(name, number))
    if not any(item.get('id') == volume_id for item in page.get('items') or []):
        fail(404, 'ravelry_library_item_moved', 'This pattern is no longer on that page of your Ravelry library. Please look again')
    return service._member(pin)(user, _volume_parts(volume_id), _volume_ask(volume_id))['volume']


def files(page: str, volume_id: str, user: dict = Depends(get_current_user)):
    """The files of one volume of this member's own library: their names, sizes and whether they can be imported."""
    number, wanted = _page(page), service._number(volume_id, 'volume')
    link, quiet = _mine(user)
    if quiet:
        if quiet['unavailable'] == 'ravelry_reconnect':
            connections._reconnect()
        if quiet['unavailable']:
            fail(409, 'ravelry_connection_changed', 'The Ravelry connection changed meanwhile. Please try again')
        fail(409, 'ravelry_not_connected', 'Connect your Ravelry account first')
    pin = {'connection_id': link['connection_id']}
    found = _owned(user, pin, link['ravelry_username'], number, wanted)
    service._member_still(user, pin)
    shown = {key: value for key, value in found.items() if key != 'cover'}
    return JSONResponse({'volume': shown, 'pdf': _pdf_state(user)}, headers={'Cache-Control': 'no-store'})


# ── Importing one file ───────────────────────────────────────────────────────

def _answer(row) -> dict:
    """What the device learns of an import: its state, the waiting import or pattern, and why it ended. Nothing of
    Ravelry's: no address, no attachment or volume number beyond the ones it sent."""
    found = {'op_id': row['op_id'], 'status': row['state']}
    if row['state'] == 'staged' and row['recipe_id']:
        found['recipe_id'] = row['recipe_id']
    if row['failure_code']:
        found['code'] = row['failure_code']
    return found


def _row(conn, user_id, op_id):
    row = conn.execute('SELECT * FROM ravelry_library_imports WHERE user_id=? AND op_id=?', (user_id, op_id)).fetchone()
    return dict(row) if row else None


def _release(conn, user_id) -> None:
    """Imports whose pattern is gone (a waiting import given up, a pattern deleted): the same file may come again."""
    conn.execute("UPDATE ravelry_library_imports SET state='released',updated_at=? WHERE user_id=? AND state='staged' AND "
                 "(recipe_id IS NULL OR NOT EXISTS (SELECT 1 FROM recipes r WHERE r.id=recipe_id AND r.file_type<>'deleted'))",
                 (_now(), user_id))


def _end(user_id, op_id, state, code='') -> None:
    with database(write=True) as conn:
        conn.execute("UPDATE ravelry_library_imports SET state=?,failure_code=?,updated_at=? WHERE user_id=? AND op_id=? AND state='downloading'",
                     (state, code[:64], _now(), user_id, op_id))


def _code(refusal) -> str:
    return refusal.detail.get('code', '') if isinstance(refusal.detail, dict) else ''


@contextmanager
def _place(user_id):
    """One download of this member at a time, and two of the whole server; one more is refused at once as busy."""
    with _lock:
        if _running.get(user_id):
            fail(429, 'ravelry_busy', 'Another PDF is being imported. Please wait for it')
        _running[user_id] = 1
    try:
        if not AT_ONCE.acquire(timeout=2):
            fail(429, 'ravelry_busy', 'Other PDFs are being imported. Please try again in a moment')
        try:
            yield
        finally:
            AT_ONCE.release()
    finally:
        with _lock:
            _running.pop(user_id, None)


def _both(user) -> tuple[dict, dict]:
    """(ordinary connection, PDF connection) of this member: both connected under the current OAuth setup, for the
    same Ravelry person. Otherwise the refusal that says what to do: connect, connect again or allow PDFs (again)."""
    with database() as conn:
        member_now(conn, user)
        normal, pdf = connections._connection(conn, user['id']), connections._connection(conn, user['id'], connections.PDF)
        now, pdf_now = connections.state(conn, user['id']), connections.state(conn, user['id'], connections.PDF)
    if not normal:
        fail(409, 'ravelry_not_connected', 'Connect your Ravelry account first')
    if now != 'connected':
        connections._reconnect()
    if not pdf:
        fail(409, 'ravelry_pdf_needed', 'Allow PDF downloads from Ravelry first')
    if pdf_now != 'connected' or pdf['ravelry_user_id'] != normal['ravelry_user_id']:
        connections._pdf_reconnect()
    return normal, pdf


def _live(conn, user, normal, pdf) -> None:
    """In the caller's transaction: the member is active, and both connections are still these very ones, connected,
    under the OAuth setup's current generation (member._live, for each of them)."""
    from app.ravelry import member
    member._live(conn, user, normal['connection_id'])
    row = conn.execute('SELECT status, generation FROM ravelry_connections WHERE connection_id=? AND user_id=? AND purpose=?',
                       (pdf['connection_id'], user['id'], connections.PDF)).fetchone()
    if row is None:
        member._changed()
    if row['status'] != 'connected' or row['generation'] != connections._settings(conn)['generation']:
        connections._pdf_reconnect()


def start(data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Body: op_id (the device's name for this import), page and volume_id (where the member's own library listed
    it) and attachment_id (the file of it). The answer: staged with the waiting import to look through, already with
    the import of the same file that waits or is in the library, or why there is none. Asking again with the same
    op_id gives the same answer and asks Ravelry nothing."""
    connections._not_in_preview(user)
    _fields(data, {'op_id', 'page', 'volume_id', 'attachment_id'})
    op_id = data.get('op_id')
    if not isinstance(op_id, str) or not _OP.fullmatch(op_id):
        fail(400, 'invalid_request', 'op_id must be 8 to 64 letters, digits, - or _')
    number = _whole(data.get('page'), 'page')
    if number > 1000:
        fail(400, 'invalid_request', 'page must be a whole number from 1 to 1000')
    volume_id, attachment_id = _whole(data.get('volume_id'), 'volume'), _whole(data.get('attachment_id'), 'file')
    with database(write=True) as conn:
        member_now(conn, user)
        known = _row(conn, user['id'], op_id)
        if known:
            return _known(known, volume_id, attachment_id)
        _release(conn, user['id'])
    normal, pdf = _both(user)
    same = _same(user['id'], normal['ravelry_user_id'], attachment_id)
    if same:
        return same
    _waiting(pdf)
    with _place(user['id']):
        # Recorded before Ravelry is asked anything, so that its state and a cancel find it from the first moment;
        # what it names cannot change later. Nothing here holds a transaction while Ravelry answers.
        stamp = _now()
        try:
            with database(write=True) as conn:
                member_now(conn, user)
                known = _row(conn, user['id'], op_id)
                if known:
                    return _known(known, volume_id, attachment_id)
                conn.execute("INSERT INTO ravelry_library_imports (user_id,op_id,ravelry_user_id,volume_id,attachment_id,state,created_at,updated_at) "
                             "VALUES (?,?,?,?,?,'downloading',?,?)", (user['id'], op_id, normal['ravelry_user_id'], volume_id, attachment_id, stamp, stamp))
        except sqlite3.IntegrityError:   # the same file, asked for under another op_id at the same moment
            same = _same(user['id'], normal['ravelry_user_id'], attachment_id)
            if same:
                return same
            raise
        part = FOLDER / f'{uuid.uuid4().hex}.part'   # named here: never by the member's op_id or Ravelry's file name
        try:
            # Whose it is, before any download address: a file of a volume that this member's own library lists.
            pin = {'connection_id': normal['connection_id']}
            volume = _owned(user, pin, normal['ravelry_username'], number, volume_id)
            found = next((one for one in volume['attachments'] if one['id'] == attachment_id), None)
            if found is None:
                fail(404, 'ravelry_file_missing', 'This file is no longer part of that pattern on Ravelry')
            if not found['importable']:
                fail(409, 'ravelry_file_unsupported', 'Only PDF files up to 50 MB can be imported')
            source = _source(user, pin, volume)
            service._member_still(user, pin)
            recipe_id = _imported(user, op_id, normal, pdf, volume, found, source, part)
        except HTTPException as refusal:
            _end(user['id'], op_id, 'cancelled' if _code(refusal) == 'ravelry_import_cancelled' else 'failed', _code(refusal) or 'ravelry_import_failed')
            raise
        except BaseException:
            _end(user['id'], op_id, 'failed', 'ravelry_import_failed')
            raise
        finally:
            part.unlink(missing_ok=True)
            with _lock:
                _cancelled.discard((user['id'], op_id))
    from app.recipes import files as library_files
    library_files._convert_pdf_to_pages(DATA_DIR / recipe_id)   # the pages to look at in the review, as for an upload
    with database() as conn:
        return _answer(_row(conn, user['id'], op_id))


def _known(row, volume_id, attachment_id) -> dict:
    """The import this op_id already names: the same answer, and nothing asked of Ravelry. The same op_id for another
    file is a mistake of the device, never a way to change what it asked for."""
    if (row['volume_id'], row['attachment_id']) != (volume_id, attachment_id):
        fail(409, 'ravelry_import_changed', 'This import was asked for another file. Start a new one', op_id=row['op_id'])
    return _answer(row)


def _same(user_id, person, attachment_id):
    """The import of the same file for the same member and Ravelry person that is under way or waits or is in the
    library, as an answer: already (with its pattern) or running (with its op_id). None when there is none."""
    with database() as conn:
        row = conn.execute("SELECT * FROM ravelry_library_imports WHERE user_id=? AND ravelry_user_id=? AND attachment_id=? "
                           "AND state IN ('downloading','staged')", (user_id, person, attachment_id)).fetchone()
    if row is None:
        return None
    if row['state'] == 'staged':
        return {'op_id': row['op_id'], 'status': 'already', 'recipe_id': row['recipe_id']}
    fail(409, 'ravelry_import_running', 'This PDF is already being imported', op_id=row['op_id'])


def _source(user, pin, volume) -> dict:
    """What the pattern says of where it came from: Ravelry, the designer, and the pattern's own Ravelry page when this
    member's connection can name it. Never a download address."""
    stated = {'source_name': 'Ravelry', 'designer': volume.get('credit', '')[:200]}
    number = volume.get('pattern_id')
    if type(number) is int and number > 0:
        try:
            answer = service._member(pin)(user, ('pattern', number), lambda token, password, tag: client.pattern(number, token, password, tag))
            url = answer['pattern'].get('url')
            if isinstance(url, str) and url.startswith('https://www.ravelry.com/patterns/library/'):
                stated['source_url'] = url
        except HTTPException as refusal:
            if _code(refusal) in member_ended():
                raise
    return stated


def member_ended():
    from app.ravelry import member
    return member.ENDED


def _cancelled_now(user_id, op_id) -> bool:
    with _lock:
        return (user_id, op_id) in _cancelled


def _imported(user, op_id, normal, pdf, volume, found, source, part) -> str:
    """The download, the waiting import made of it, and the import's row: the recipe id of the waiting import."""
    if _cancelled_now(user['id'], op_id):   # cancelled while its pattern was looked up: no download address is asked for
        fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
    _waiting(pdf)
    access, link = connections.fresh(user, purpose=connections.PDF)
    if link['connection_id'] != pdf['connection_id']:
        from app.ravelry import member
        member._changed()
    stopped = lambda: _cancelled_now(user['id'], op_id)
    if stopped():   # cancelled while the PDF token was renewed: still no download address
        fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
    url = _link(user, access, link, found['id'], stopped)
    target = _usable(url)
    del url
    if _cancelled_now(user['id'], op_id):
        fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
    _download(target[0], target[1], part, lambda: _cancelled_now(user['id'], op_id))
    if _cancelled_now(user['id'], op_id):
        fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
    from app.recipes import importing
    name = found['name'] if found['name'].lower().endswith('.pdf') else f'{found["name"]}.pdf'
    try:
        file_type, incoming = importing.check([(name, part.read_bytes())])
    except HTTPException:
        fail(409, 'ravelry_download_invalid', 'Ravelry sent a file that is not a PDF that can be opened')
    if file_type != 'pdf':
        fail(409, 'ravelry_download_invalid', 'Ravelry sent a file that is not a PDF that can be opened')
    title = (volume.get('name') or importing._title_of(name))[:importing.MAX_TITLE]

    def within(conn, recipe_id):
        """In the transaction that makes the import wait: the member and both connections are still these very ones,
        the import was not cancelled, and it is recorded as waiting together with where it came from. Otherwise
        nothing of it waits."""
        _live(conn, user, normal, pdf)
        if _cancelled_now(user['id'], op_id):
            fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
        stamp = _now()
        written = conn.execute("UPDATE ravelry_library_imports SET state='staged',recipe_id=?,updated_at=? "
                               "WHERE user_id=? AND op_id=? AND state='downloading'", (recipe_id, stamp, user['id'], op_id)).rowcount
        if not written:
            fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
        origins.record(conn, recipe_id, title, source.get('designer', ''), source.get('source_url', ''), stamp)
        _log_user_action(conn, user, 'ravelry_pdf_imported', recipe_id=recipe_id, recipe_title=title, metadata={})

    try:
        return importing.stage(user, 'pdf', incoming, title, origin='website', source_url=source.get('source_url', ''),
                               group_name=title, stated=source, within=within)
    except HTTPException as refusal:
        if refusal.status_code == 400:   # a PDF that cannot be opened, damaged or with a password
            fail(409, 'ravelry_download_invalid', 'Ravelry sent a file that is not a PDF that can be opened')
        raise


def _link(user, access, link, attachment_id, stopped=lambda: False) -> str:
    """Ravelry's download address for this one file. A refused PDF token is renewed once and asked with again; any
    other refusal ends only the PDF authorization, never the ordinary connection. An import cancelled while its token
    was renewed asks for no address after that."""
    for attempt in (0, 1):
        try:
            return oauth.download_link(access, attachment_id)
        except oauth.Failed as failure:
            if not failure.finished:
                if failure.code == 'ravelry_download_refused':
                    fail(409, 'ravelry_download_refused', 'Ravelry did not give this file for download')
                if failure.code == 'ravelry_rate_limited' and failure.retry_after:
                    from app.ravelry import member
                    member._wait(link, failure.retry_after)   # kept for this PDF authorization alone; the tokens are kept
                connections._temporary(failure)
            if attempt:
                connections._over(link)
                connections._pdf_reconnect()
        access, renewed = connections.fresh(user, refused=access, purpose=connections.PDF)
        if renewed['connection_id'] != link['connection_id']:
            from app.ravelry import member
            member._changed()
        if stopped():
            fail(409, 'ravelry_import_cancelled', 'The import was cancelled')
        link = renewed


def _waiting(pdf) -> None:
    """Ravelry asked this PDF authorization to wait (a 429 to a download address): none is asked for until then. Its
    wait is that connection's own (ravelry_member_waits), gone with it, and never the ordinary connection's."""
    with database() as conn:
        row = conn.execute('SELECT retry_until FROM ravelry_member_waits WHERE connection_id=?', (pdf['connection_id'],)).fetchone()
    left = row[0] - time.time() if row else 0
    if left > 0:
        service._refuse('ravelry_rate_limited', math.ceil(left))


def _unknown(host, redirect=False) -> None:
    """A host that is not on the list: its validated name alone, once, for a review of the list; never an address, its
    path or query, or a redirect's Location."""
    name = host if re.fullmatch(r'[a-z0-9.-]{1,253}', host or '') else '(unreadable)'
    with _lock:
        if (name, redirect) in _heard or len(_heard) >= 16:
            return
        _heard.add((name, redirect))
    if redirect:
        _log.warning('A Ravelry PDF download redirected to a host, and the redirect was not followed: %s', name)
    else:
        _log.warning('A Ravelry PDF download on a host that is not on the reviewed list was refused: %s', name)


def _usable(url) -> tuple[str, str]:
    """(host, path and query) of Ravelry's download address when it is on a reviewed host, over HTTPS on port 443;
    otherwise refused, naming the host alone in the log."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        fail(409, 'ravelry_response_invalid', 'Ravelry sent an answer that cannot be used. Please try again later')
    host = parts.hostname or ''
    if not host or parts.scheme != 'https' or '@' in parts.netloc or port not in (None, 443) or not parts.path.startswith('/') or parts.fragment \
            or parts.netloc.lower() not in (host, f'{host}:443'):
        fail(409, 'ravelry_response_invalid', 'Ravelry sent an answer that cannot be used. Please try again later')
    if host not in DOWNLOAD_HOSTS:
        _unknown(host)
        fail(409, 'ravelry_download_host_unreviewed', 'Ravelry offered this file from a place this server does not download from yet')
    return host, parts.path + (f'?{parts.query}' if parts.query else '')


def _download(host, target, part: Path, cancelled) -> None:
    """The file, into `part` (only this server's user may read it), with the photo transport's checks (pictures.py)
    and this download's own deadline and size; refused as a whole otherwise, and `part` is removed by the caller."""
    deadline = pictures._now() + SECONDS
    FOLDER.mkdir(parents=True, exist_ok=True)
    connection = pictures._Connection(host, deadline)
    response = None
    try:
        connection.request('GET', target, headers={'User-Agent': 'StitchStudio-RavelryLibrary/1', 'Accept': 'application/pdf'})
        pictures._limit(connection, pictures._left(deadline))
        response = connection.getresponse()
        if 300 <= response.status < 400:   # a redirect is not followed; the host it pointed to is named for review
            try:
                pointed = urlsplit(response.getheader('Location') or '').hostname or ''
            except ValueError:
                pointed = ''
            _unknown(pointed, redirect=True)
            raise pictures.Refused('ravelry_download_refused')
        if response.status != 200:
            raise pictures.Refused('ravelry_download_refused' if response.status in (401, 403, 404, 410) else 'ravelry_unavailable')
        length = (response.getheader('Content-Length') or '').strip()
        if length and (not length.isdigit() or int(length) > MAX_PDF_BYTES):
            raise pictures.Refused('ravelry_download_too_large')
        if (response.getheader('Content-Encoding') or 'identity').strip().lower() != 'identity':
            raise pictures.Refused('ravelry_download_invalid')
        kind = (response.getheader('Content-Type') or '').split(';', 1)[0].strip().lower()
        if kind not in TYPES:
            raise pictures.Refused('ravelry_download_invalid')
        size = 0
        descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
        with os.fdopen(descriptor, 'wb') as out:
            first = True
            while True:
                if cancelled():
                    raise pictures.Refused('ravelry_import_cancelled')
                pictures._limit(connection, pictures._left(deadline))
                chunk = response.read(min(CHUNK, MAX_PDF_BYTES + 1 - size))
                if not chunk:
                    break
                if first and not chunk.startswith(b'%PDF-'):
                    raise pictures.Refused('ravelry_download_invalid')
                first = False
                size += len(chunk)
                if size > MAX_PDF_BYTES:
                    raise pictures.Refused('ravelry_download_too_large')
                out.write(chunk)
        watch = getattr(connection, 'watch', None)
        if (watch is not None and watch.fired) or pictures._now() >= deadline or not size:
            raise pictures.Refused()
        if length and int(length) != size:   # the answer broke off, or was longer than it said
            raise pictures.Refused('ravelry_unavailable')
    except pictures.Refused as refusal:
        _refused(refusal.code)
    except (OSError, ValueError) as problem:
        _refused('ravelry_unavailable' if not isinstance(problem, FileExistsError) else 'ravelry_import_running')
    except Exception:   # http.client's own errors
        _refused('ravelry_unavailable')
    finally:
        watch = getattr(connection, 'watch', None)
        if watch is not None:
            watch.cancel()
        if response is not None:
            response.close()
        connection.close()
        wrapped = getattr(connection, 'wrapped', None)
        if wrapped is not None:
            wrapped.close()


WORDS = {'ravelry_download_refused': 'Ravelry did not give this file for download',
         'ravelry_download_too_large': 'This PDF is larger than 50 MB',
         'ravelry_download_invalid': 'Ravelry sent a file that is not a PDF that can be opened',
         'ravelry_import_cancelled': 'The import was cancelled',
         'ravelry_import_running': 'This PDF is already being imported',
         'ravelry_busy': 'Other PDFs are being imported. Please try again in a moment',
         'ravelry_unavailable': 'Ravelry could not be reached. Please try again later'}


def _refused(code):
    fail(409 if code != 'ravelry_busy' else 429, code, WORDS.get(code, WORDS['ravelry_unavailable']))


def imported(op_id: str, user: dict = Depends(get_current_user)):
    """The state of one import of this member's, for a device whose answer was lost."""
    if not _OP.fullmatch(op_id or ''):
        fail(400, 'invalid_request', 'Unknown import')
    with database(write=True) as conn:
        member_now(conn, user)
        _release(conn, user['id'])
        row = _row(conn, user['id'], op_id)
    if row is None:
        fail(404, 'ravelry_import_missing', 'This import is not known')
    return JSONResponse(_answer(row), headers={'Cache-Control': 'no-store'})


def cancel(op_id: str, user: dict = Depends(get_current_user)):
    """Stops one import of this member's while it is downloading. One that already waits in the import queue is given
    up there, as any waiting import."""
    connections._not_in_preview(user)
    if not _OP.fullmatch(op_id or ''):
        fail(400, 'invalid_request', 'Unknown import')
    with database(write=True) as conn:
        member_now(conn, user)
        row = _row(conn, user['id'], op_id)
        if row is None:
            fail(404, 'ravelry_import_missing', 'This import is not known')
        if row['state'] == 'downloading':
            with _lock:
                _cancelled.add((user['id'], op_id))
            conn.execute("UPDATE ravelry_library_imports SET state='cancelled',failure_code='ravelry_import_cancelled',updated_at=? "
                         "WHERE user_id=? AND op_id=? AND state='downloading'", (_now(), user['id'], op_id))
        row = _row(conn, user['id'], op_id)
    return JSONResponse(_answer(row), headers={'Cache-Control': 'no-store'})


def recover() -> None:
    """At startup: an import that was downloading when the server stopped did not finish, and its file goes."""
    with database(write=True) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ravelry_library_imports'").fetchone():
            conn.execute("UPDATE ravelry_library_imports SET state='failed',failure_code='ravelry_import_interrupted',updated_at=? "
                         "WHERE state='downloading'", (_now(),))
    if FOLDER.is_dir():
        for leftover in FOLDER.glob('*.part'):
            leftover.unlink(missing_ok=True)
