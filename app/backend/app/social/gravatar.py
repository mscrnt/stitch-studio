"""ST-172: the Gravatar picture of a member who chose it, shown until they upload a picture of their own.

Only a member who turned it on in My Account (social_profiles.gravatar) is ever looked up, and only for the address
this server verified for them (mail_identities), never one that was only typed in. A lookup is started by that member's
own requests alone: turning the choice on, or their own Social or My Account page when the picture is due again; never by
somebody who views them, a guest, an administrator or a preview. The member's own uploaded picture always wins.

The server asks Gravatar, never the browser: https://gravatar.com/avatar/<identifier>?s=256&r=g&d=404, where the
identifier is Gravatar's documented one (SHA-256 of the address, trimmed and in lower case). Host, path and query are
fixed here; nothing a person sends goes into the address, and no redirect is followed. The connection is the same checked
one as for Ravelry's photos (app/ravelry/pictures.py: one lookup of a public address, the peer checked again, verified TLS,
one deadline for everything), but its host list, its fetch and its caches are Ravelry's alone and stay untouched. A picture
is at most 1 MiB, read as JPEG, PNG or WebP of at most 2000 pixels a side, and drawn anew as a 256 pixel JPEG, so nothing
the file carried is passed on. 404 means Gravatar has no picture for the address; anything else is "not now".

What comes back is kept in this process's memory only, never in the database, a file, a backup or an export, and never
with the address or the identifier. A checked picture is shown for at most a day after Gravatar gave it, and asked for
again from the member's own visit after half a day; a failure never makes it last longer, and nothing is shown once its
day is over. A picture past its day is let go of when it is next looked at, by anybody, or when any answer comes; there
is no timer, and this is not a promise that memory is wiped. "No picture" holds for an hour, and a failure is tried
again after a quarter of an hour. At most 1000 entries and 16 MiB, the least recently shown going first. Every use
checks again that the member still has the choice on, the same verified address (its verified_at) and no picture of their own, so turning it off, losing or changing the
address, or an upload takes effect at the next display. One lookup at a time, for the whole server: while one is under
way, any other is skipped, not queued, and asked for again at that member's next visit. An answer is kept only if,
after it came, the database still says the same and nothing ended the choice meanwhile. A restart forgets everything:
until the member's own next visit their letter is shown. Gravatar sees this server's request and the identifier; this is
not a promise that it records nothing."""
import hashlib
import http.client
import logging
import threading
import time
from collections import OrderedDict

from app.core.database import database
from app.inventory import pictures
from app.ravelry import pictures as transport   # its checked connection only

HOST = "gravatar.com"
SIDE = 256
QUERY = f"s={SIDE}&r=g&d=404"
SECONDS = 5
MOST_BYTES = 1024 * 1024
FRESH = 24 * 3600          # a picture is shown for at most a day after Gravatar gave it
REFRESH = 12 * 3600        # and asked for again, from the member's own visit, after half a day
NONE = 3600                # "no picture" holds for an hour
RETRY = 15 * 60            # a failure is tried again after a quarter of an hour
MOST_ENTRIES = 1000
MOST_CACHED = 16 * 1024 * 1024
BACKGROUND = True          # a refresh from the member's own page runs beside it; tests run it inline

_now = time.monotonic
_lock = threading.Lock()
_entries: "OrderedDict[str, _Entry]" = OrderedDict()
_flight: dict = {"user": None, "ended": False}   # the one lookup under way, and whether its member's choice ended meanwhile
_log = logging.getLogger(__name__)
_told: set[str] = set()


class _Entry:
    __slots__ = ("stamp", "data", "etag", "fetched", "attempted", "failed", "none")

    def __init__(self, stamp):
        self.stamp, self.data, self.etag = stamp, None, None
        self.fetched = self.attempted = 0.0
        self.failed = self.none = False

    def picture(self) -> bool:
        return self.data is not None and _now() - self.fetched < FRESH

    def due(self) -> bool:
        if self.failed:
            return _now() - self.attempted >= RETRY
        if self.none:
            return _now() - self.attempted >= NONE
        return self.data is None or _now() - self.fetched >= REFRESH


def identifier(address: str) -> str:
    """Gravatar's documented identifier of an address. Used for the request alone; never stored or shown."""
    return hashlib.sha256(address.strip().lower().encode("utf-8")).hexdigest()


def _tell(code: str) -> None:
    """A failure of one kind, once per process, without anything that says whose picture it was."""
    with _lock:
        if code in _told:
            return
        _told.add(code)
    _log.warning("A Gravatar picture could not be fetched (%s); the letter is shown instead.", code)


# ── The request ──────────────────────────────────────────────────────────────

def _get(target: str) -> tuple[int, bytes]:
    """One GET of `target` on HOST: (status, body). The body only for 200; 0 when there was no answer in time."""
    deadline = transport._now() + SECONDS
    connection = transport._Connection(HOST, deadline)
    response = None
    try:
        connection.request("GET", target, headers={"User-Agent": "StitchStudio-Avatar/1", "Accept": "image/jpeg, image/png, image/webp"})
        transport._limit(connection, transport._left(deadline))
        response = connection.getresponse()
        if response.status != 200:   # 404: no picture. A redirect is not followed
            return response.status, b""
        length = (response.getheader("Content-Length") or "").strip()
        if length and (not length.isdigit() or int(length) > MOST_BYTES):
            return -1, b""
        if (response.getheader("Content-Encoding") or "identity").strip().lower() != "identity":
            return -1, b""
        body = bytearray()
        while True:
            transport._limit(connection, transport._left(deadline))
            chunk = response.read(min(65536, MOST_BYTES + 1 - len(body)))
            if not chunk:
                break
            body += chunk
            if len(body) > MOST_BYTES:
                return -1, b""
        watch = getattr(connection, "watch", None)
        if (watch is not None and watch.fired) or transport._now() >= deadline:
            return 0, b""
        return 200, bytes(body)
    except (OSError, http.client.HTTPException, ValueError, transport.Refused):
        return 0, b""
    finally:
        watch = getattr(connection, "watch", None)
        if watch is not None:
            watch.cancel()
        if response is not None:
            response.close()
        connection.close()
        wrapped = getattr(connection, "wrapped", None)
        if wrapped is not None:
            wrapped.close()


_fetch = _get   # tests put an invented Gravatar here


def _drawn(body: bytes) -> bytes | None:
    try:
        cleaned, _ = transport.clean(body)
        return pictures.redraw(cleaned, SIDE)[0]
    except (transport.Refused, ValueError):
        return None


# ── Who may be looked up, and what is kept ───────────────────────────────────

def _eligible(conn, user_id: str):
    """(address, verified_at) of a member who has the choice on, a verified address and no picture of their own."""
    return conn.execute("SELECT m.address, m.verified_at FROM social_profiles sp JOIN mail_identities m ON m.user_id=sp.user_id "
                        "WHERE sp.user_id=? AND sp.gravatar=1 AND sp.avatar_sha256 IS NULL", (user_id,)).fetchone()


def _settle(user_id: str, stamp: str, status: int, data: bytes | None) -> None:
    with database() as conn:   # committed now, after the answer came: never a transaction held over the request
        still = _eligible(conn, user_id)
    with _lock:
        if _flight["ended"] or not still or still["verified_at"] != stamp:
            _entries.pop(user_id, None)
            return   # turned off, another address, an upload or gone meanwhile: this answer is nobody's any more
        entry = _entries.get(user_id)
        if entry is None or entry.stamp != stamp:
            entry = _Entry(stamp)
        entry.attempted = _now()
        if status == 200 and data is not None:
            entry.data, entry.etag, entry.fetched = data, hashlib.sha256(data).hexdigest(), entry.attempted
            entry.failed = entry.none = False
        elif status == 404:
            entry.data = entry.etag = None
            entry.none, entry.failed = True, False
        else:
            entry.failed, entry.none = True, False   # this attempt failed: an earlier "no picture" no longer says anything
            # a picture checked before stays only until its own day is over: see below
        _entries[user_id] = entry
        _entries.move_to_end(user_id)
        for item in _entries.values():   # every answer also lets go of what is past its day, for anybody
            _expire(item)
        while len(_entries) > MOST_ENTRIES or sum(len(item.data or b"") for item in _entries.values()) > MOST_CACHED:
            _entries.popitem(last=False)


def _look_up(user_id: str) -> None:
    try:
        with database() as conn:
            found = _eligible(conn, user_id)
        if not found:
            return
        stamp, target = found["verified_at"], f"/avatar/{identifier(found['address'])}?{QUERY}"
        found = None
        status, body = _fetch(target)
        data = _drawn(body) if status == 200 else None
        if status == 200 and data is None:
            status = -1
        if status not in (200, 404):
            _tell("unreadable" if status == -1 else "unavailable" if status == 0 else "refused")
        _settle(user_id, stamp, status, data)
    finally:
        with _lock:
            _flight.update(user=None, ended=False)


def refresh(user_id: str, wait: bool = False) -> bool:
    """Asks Gravatar again for this member, if they are eligible, unless a lookup is under way already, for anybody: then
    nothing is asked and False is answered. Only from the member's own request: turning the choice on, removing their
    own picture, or their own page finding the picture due. With wait, the answer is there when this returns."""
    with _lock:
        if _flight["user"] is not None:
            return False
        _flight.update(user=user_id, ended=False)
    if wait or not BACKGROUND:
        _look_up(user_id)
        return True
    try:
        threading.Thread(target=_look_up, args=(user_id,), name="gravatar", daemon=True).start()
    except RuntimeError:   # no thread to be had: nothing is asked
        with _lock:
            _flight.update(user=None, ended=False)
        return False
    return True


def due(user_id: str, stamp: str | None) -> bool:
    with _lock:
        entry = _entries.get(user_id)
        return entry is None or entry.stamp != stamp or entry.due()


def forget(user_id: str) -> None:
    """Whatever was kept for this member goes, and an answer on its way for them is dropped when it comes."""
    with _lock:
        _entries.pop(user_id, None)
        if _flight["user"] == user_id:
            _flight["ended"] = True


def _current(user_id: str, on, stamp: str | None) -> "_Entry | None":
    """Hold _lock. What is kept for this member, if it still belongs to their choice and address as they are now; what
    no longer does goes."""
    entry = _entries.get(user_id)
    if entry is not None and (not on or entry.stamp != stamp):
        _entries.pop(user_id, None)
        return None
    if entry is not None:
        _expire(entry)
    return entry


def _expire(entry: "_Entry") -> None:
    """Hold _lock. A picture whose day is over is let go of when it is looked at, not kept until its member returns."""
    if entry.data is not None and not entry.picture():
        entry.data = entry.etag = None


def shown(user_id: str | None, on, stamp: str | None) -> "tuple[bytes, str] | None":
    """(JPEG, its tag) to show for this member now, or None. The caller has checked who may see them, and that they have
    no picture of their own; `on` and `stamp` are the member's choice and verified_at as the database says now."""
    if not user_id:
        return None
    with _lock:
        entry = _current(user_id, on and stamp, stamp)
        if entry is None or not entry.picture():
            return None
        _entries.move_to_end(user_id)
        return entry.data, entry.etag


def status(user_id: str, on, stamp: str | None, own_picture: bool) -> str:
    """What the member is told about their choice. Words, never the address or the identifier."""
    if not stamp:
        return "needs_address"
    if not on:
        return "off"
    if own_picture:
        return "own_picture"
    with _lock:
        entry = _current(user_id, on, stamp)
        if entry is None:
            return "pending"
        return "shown" if entry.picture() else "none" if entry.none else "unavailable" if entry.failed else "pending"


def reset() -> None:
    """For tests: nothing kept, nothing under way."""
    with _lock:
        _entries.clear()
        _flight.update(user=None, ended=False)
        _told.clear()
