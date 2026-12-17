"""Sending: what the settings allow right now, how often, and the one thread for what nobody waits for.

Messages are not kept anywhere, because what would be kept is a working link. If the server stops before one is sent, or
the mail server does not take it, the person asks again. Nothing here is sent because somebody opened a page.
"""
import logging
import queue
import re
import threading
import time
from datetime import datetime

from app.core.database import database
from app.core.errors import fail
from app.core.mail import NotSent, SettingsProblem, resolve_mail_settings, send_mail, validate_mail_settings, validate_origin

HOUR = 3600
MOST_FOR_AN_ADDRESS = 3     # in an hour, for one purpose
MOST_FROM_STRANGERS = 60    # in an hour, for one purpose: so that nobody without an account makes this server write to the whole world
MOST_QUEUED = 50
FAILED = 424                # the answer for a message that did not go out. With 502 a browser, or a proxy, would believe that this server is the one that does not answer
AGAIN_AFTER = 5             # seconds, once, if the mail server could not be reached

_log = logging.getLogger("stitch.mail")
_lock = threading.Lock()
_sent: dict[str, list[float]] = {}
_last: dict | None = None   # how it went the last time, for administrators; only since the start


# ── Settings ─────────────────────────────────────────────────────────────────

def stored(conn) -> dict:
    return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM app_settings WHERE key LIKE 'mail!_%' ESCAPE '!'")}


def effective(conn) -> tuple[dict, set[str]]:
    return resolve_mail_settings(stored(conn))


def problem(settings: dict, links: bool = True) -> str:
    """Why nothing can be sent, or with `links` nothing with a link to this server in it. Empty: it can be."""
    try:
        validate_mail_settings(settings)
        if links:
            validate_origin(settings["mail_origin"])
    except SettingsProblem as exc:
        return exc.code
    return ""


def ready(conn) -> bool:
    return not problem(effective(conn)[0])


def settings_for_links(conn) -> dict:
    settings = effective(conn)[0]
    if problem(settings):   # which one is for administrators, on their screen
        fail(409, "mail_unavailable", "This Stitch Studio cannot send email at the moment. Ask an administrator")
    return settings


def origin(settings: dict) -> str:
    return validate_origin(settings["mail_origin"])


# ── How often ────────────────────────────────────────────────────────────────

def count(purpose: str, address_key: str, strangers: bool = False, most: int = MOST_FOR_AN_ADDRESS) -> None:
    """Whether the address belongs to somebody here plays no part in it, so the answer does not tell."""
    now, limits = time.time(), [(f"{purpose} {address_key}", most)] + ([(purpose, MOST_FROM_STRANGERS)] if strangers else [])
    with _lock:
        for key in [key for key, times in _sent.items() if not times or times[-1] < now - HOUR]:
            del _sent[key]
        recent = {key: [moment for moment in _sent.get(key, []) if moment > now - HOUR] for key, _ in limits}
        if any(len(recent[key]) >= enough for key, enough in limits):
            fail(429, "too_many_mails", "Too many messages were asked for. Wait an hour, and look for the last one")
        for key, _ in limits:
            _sent[key] = [*recent[key], now]


# ── Sending ──────────────────────────────────────────────────────────────────

def last() -> dict | None:
    return _last


def forget_last() -> None:
    global _last
    _last = None


def send(settings: dict, to: str, letter: tuple[str, str], kind: str) -> None:
    """Returns when the mail server has taken it. `kind` is for the log and for administrators, who see nothing else about it."""
    global _last
    code = ""
    try:
        send_mail(settings, to, *letter)
    except NotSent as exc:
        code = exc.code
        raise
    except ValueError:   # the settings, or an address from long ago
        code = "settings"
        raise NotSent("rejected") from None
    finally:
        _last = {"at": datetime.utcnow().isoformat(), "kind": kind, "problem": code}
        (_log.warning if code else _log.info)("mail kind=%s result=%s", kind, code or "sent")


def send_while_waiting(settings: dict, to: str, letter: tuple[str, str], purpose: str, address_key: str) -> None:
    """For somebody without any rights, who only hears that it did not work."""
    try:
        send(settings, to, letter, purpose)
    except NotSent as exc:
        if exc.code != "timeout":   # then it has surely not arrived, and does not count for this address
            with _lock:
                _sent.get(f"{purpose} {address_key}", [0]).pop()
        fail(FAILED, "mail_failed", "The message could not be sent. Nothing has changed. Try again later")


_waiting: queue.Queue = queue.Queue(MOST_QUEUED)
_worker: threading.Thread | None = None


def _work() -> None:
    while True:
        job = _waiting.get()
        try:
            job()
        except Exception as exc:   # never with what it says, which could have an address in it
            _log.error("mail in the background failed: %s", type(exc).__name__)
        finally:
            _waiting.task_done()


def later(job) -> bool:
    """Runs after what was asked for before. False: there is too much waiting already."""
    global _worker
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="mail-later", daemon=True)
            _worker.start()
    try:
        _waiting.put_nowait(job)
        return True
    except queue.Full:
        return False


def persist(settings: dict, to: str, letter: tuple[str, str], kind: str) -> bool:
    """In the background: once more if the mail server was not there."""
    for again in (True, False):
        try:
            send(settings, to, letter, kind)
            return True
        except NotSent as exc:
            if not again or exc.code not in ("unreachable", "timeout", "busy"):
                return False
        time.sleep(AGAIN_AFTER)
    return False


def notice(to: str, letter: tuple[str, str], kind: str) -> None:
    """Good to know, and nothing depends on it."""
    def job():
        with database() as conn:
            settings = effective(conn)[0]
        if not problem(settings, links=False):
            persist(settings, to, letter, kind)
    later(job)


_TOKEN = re.compile(r"\{([A-Z_]+)\}")


def filled(text: str, tokens: dict) -> str:
    """Only the places that are known, and what is put there is not looked at again."""
    return _TOKEN.sub(lambda found: tokens.get(found[1], found[0]), text)
