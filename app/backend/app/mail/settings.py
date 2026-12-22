"""Outgoing mail, as an administrator sets it up.

The password goes in and never comes out: the screen hears only that there is one. It also does not follow to another mail
server, because whoever may enter a server here could otherwise have it sent to one of their own.
"""
import re

from fastapi import Body, Depends

from app.admin.accounts import _change
from app.auth.service import require_admin
from app.core import mail
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.mail import addresses, grants, letters, post
from app.projects.service import _fields, _integer, _text

TRANSPORT = ("mail_enabled", "mail_host", "mail_port", "mail_username", "mail_password", "mail_from", "mail_security", "mail_origin", "mail_announcements_enabled")
TEMPLATES = {"mail_tmpl_welcome_subject": 200, "mail_tmpl_welcome_body": 10_000}
MASK = "••••••••"   # what older screens showed instead of a password. It is never one
WELCOME = ("Welcome to Stitch Studio!", (
    "Hi {USERNAME},\n\n"
    "Your Stitch Studio account is ready.\n\n"
    "────────────────────────────\n"
    "  Username: {USERNAME}\n"
    "  App URL:  {APP_URL}\n"
    "────────────────────────────\n\n"
    "Open this link and sign in. That also confirms that this email address is yours:\n\n"
    "{LINK}\n\n"
    "The link works for seven days and only once. If your administrator gave you a temporary password, "
    "you choose a password of your own when you sign in with it.\n\n"
    "Stitch Studio lets you store and organise your patterns, track your projects, "
    "and keep your yarn stash close by.\n\n"
    "Happy crocheting,\n"
    "Stitch Studio"))


def _shown(conn) -> dict:
    stored = post.stored(conn)
    settings, managed = mail.resolve_mail_settings(stored)
    shown = {key: settings.get(key, "") for key in (*TRANSPORT, *TEMPLATES) if key != "mail_password"}
    for key in ("mail_enabled", "mail_announcements_enabled"):
        try:
            shown[key] = "true" if mail.parse_mail_boolean(shown[key], key) else "false"
        except ValueError:
            shown[key] = "false"   # nothing is sent with it, and problem says so
    problem = post.problem(settings, links=False)
    return {**shown, "mail_password_set": bool(settings["mail_password"]), "environment_managed": [], "environment_defaults": sorted(managed), "revision": int(stored.get("mail_revision", 0)),
            # The first is why nothing can be sent at all, the second why nothing with a link in it.
            "problem": problem, "links_problem": problem or post.problem(settings), "last": post.last()}


def show(admin: dict = Depends(require_admin)):
    with database() as conn:
        return _shown(conn)


def _switch(value, name: str) -> str:
    try:
        return "true" if mail.parse_mail_boolean(value, name) else "false"
    except ValueError as exc:
        fail(400, "invalid_request", str(exc))


def _password(body: dict) -> str:
    """What somebody wants with the stored password. Everything that has to know asks here, so that no value means one thing in one place and another elsewhere."""
    value = body.get("mail_password", "")
    return "clear" if value is None else "keep" if value in ("", MASK) else "replace"


def _wanted(body: dict, stored: dict) -> dict:
    """What would be stored."""
    wanted = dict(stored)
    for key, value in body.items():
        if key in ("mail_enabled", "mail_announcements_enabled"):
            wanted[key] = _switch(value, key)
        elif key == "mail_password":
            what = _password(body)
            if what != "keep":
                wanted[key] = "" if what == "clear" else _text(value, key, 1024)
        elif key in TEMPLATES:
            wanted[key] = _text(value, key, TEMPLATES[key])
        else:
            wanted[key] = _text(str(value) if key == "mail_port" and not isinstance(value, bool) else value, key, 320).strip()
    if re.search(r"[\x00-\x1f\x7f]", wanted.get("mail_tmpl_welcome_subject", "")):
        fail(400, "invalid_request", "A subject is one line")
    return wanted


def _elsewhere(before: dict, now: dict) -> bool:
    """Whether somebody else could get what is sent: another server, or whoever listens or answers where nothing is encrypted and no certificate is shown."""
    if now["mail_host"].lower() != before["mail_host"].lower():
        return True
    return now["mail_security"] == "none" and (before["mail_security"], before["mail_port"]) != ("none", now["mail_port"])


def _allowed(body: dict, stored: dict, wanted: dict) -> None:
    before, managed = mail.resolve_mail_settings(stored)
    now = mail.resolve_mail_settings(wanted)[0]
    if _password(body) == "keep" and before["mail_password"] and before["mail_host"] and _elsewhere(before, now):
        fail(400, "mail_password_again", "Enter the password again for another mail server, or for one without encryption")
    if now["mail_enabled"] == "false" or not any(key in TRANSPORT for key in body):
        return   # switching it off always works, and a text has nothing to do with the server
    try:
        mail.validate_mail_settings(now)
        if now["mail_origin"]:
            mail.validate_origin(now["mail_origin"])
    except mail.SettingsProblem as exc:
        fail(400, f"mail_{exc.code}", str(exc))


def change(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: revision (of the settings that were looked at) and what should change."""
    _fields(body, {"revision", *TRANSPORT, *TEMPLATES})
    revision = _integer(body.get("revision"), "revision", 0, 2**53)
    body = {key: value for key, value in body.items() if key != "revision"}
    with _change(admin, "mail_changed", None) as (conn, _):
        stored = post.stored(conn)
        wanted = _wanted(body, stored)
        if revision != int(stored.get("mail_revision", 0)):
            if all(wanted.get(key) == stored.get(key) for key in body):   # done already, and the answer got lost
                return _shown(conn)
            fail(409, "mail_stale", "Another administrator changed these settings in the meantime", current=_shown(conn))
        _allowed(body, stored, wanted)
        if wanted.get("mail_origin"):
            try:
                wanted["mail_origin"] = mail.validate_origin(wanted["mail_origin"])
            except mail.SettingsProblem:   # only while it is switched off
                pass
        different = {key: value for key, value in wanted.items() if value != stored.get(key)}
        if different:
            different["mail_revision"] = str(revision + 1)
            conn.executemany("INSERT INTO app_settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", different.items())
            _log_user_action(conn, admin, "mail_changed", metadata={"outcome": "done", "changed": sorted(different.keys() - {"mail_revision"})})   # never what they are now
            if different.keys() & set(TRANSPORT):
                post.forget_last()   # that was with the settings before
        return _shown(conn)


# ── Trying it out ────────────────────────────────────────────────────────────

def _to_somebody(settings: dict, to: str, letter: tuple[str, str], kind: str) -> dict:
    """For an administrator, who hears what is wrong as a code, and never what the mail server said."""
    try:
        post.send(settings, to, letter, kind)
    except mail.NotSent as exc:
        fail(post.FAILED, f"mail_{exc.code}", "The message could not be sent: " + exc.code)
    return {"message": "Sent"}


def _ready(conn, links: bool) -> dict:
    settings = post.effective(conn)[0]
    problem = post.problem(settings, links)
    if problem:
        fail(409, f"mail_{problem}", "Mail is not set up: " + problem)
    return settings


def test(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: to. A fixed text, with the settings that are saved."""
    _fields(body, {"to"})
    address = addresses.given(body.get("to"))
    with database() as conn:
        settings = _ready(conn, links=False)
    post.count("test", admin["id"], most=10)
    return _to_somebody(settings, address.text, letters.write("test", admin["language"]), "test")


def test_template(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: subject, text. As it would look, and only to the administrator's own address: this writes to nobody else."""
    _fields(body, {"subject", "text"})
    subject, text = _text(body.get("subject"), "subject", 200, True), _text(body.get("text"), "text", 10_000)
    with database() as conn:
        settings = _ready(conn, links=True)
        own = conn.execute("SELECT email FROM users WHERE id=?", (admin["id"],)).fetchone()[0]
    if not own:
        fail(409, "own_address_needed", "Enter an email address for your own account first")
    post.count("test", admin["id"], most=10)
    return _to_somebody(settings, addresses.given(own).text, welcome(subject, text, admin["username"], settings, PREVIEW, admin["language"]), "test")


# What a preview has in place of the link. It looks like one and proves nothing: no grant has it.
PREVIEW = "welcome.preview"


def welcome(subject: str, text: str, username: str, settings: dict, link: str, language: str) -> tuple[str, str]:
    """Passwords are never sent by mail. Templates from before that still have a place for one, and some none for the link."""
    opened = letters.opening(post.origin(settings), link)
    tokens = {"USERNAME": username, "APP_URL": post.origin(settings), "PASSWORD": "(ask your administrator)", "LINK": opened}
    body = post.filled(text, tokens)
    if "{LINK}" not in text:
        body = f"{body.rstrip()}\n\n{post.filled(letters.WELCOME_LINK.get(language) or letters.WELCOME_LINK['en'], {'LINK': opened})}\n"
    return " ".join(post.filled(subject, tokens).split()), body


def _welcomed(conn, user_id: str):
    user = conn.execute("SELECT * FROM users WHERE id=? AND admission='active'", (user_id,)).fetchone()
    if not user or not user["email"]:
        fail(400, "no_address", "User has no email address")
    return user


def send_welcome(user_id: str, admin: dict = Depends(require_admin)):
    """To the address that stands in the account, with a link that only this account can use, and that proves the address
    when it does: see change_password in app/auth/service.py, and confirm in app/mail/own.py. Nothing else in it is secret.

    What an administrator typed in proves nothing by itself, so whose mailbox it already is decides nothing for anybody else.
    """
    with database() as conn:
        user = _welcomed(conn, user_id)
        settings = _ready(conn, links=True)
        stored = post.stored(conn)
    address = addresses.given(user["email"])
    post.count("welcome", address.key)
    with database(write=True) as conn:
        user = _welcomed(conn, user_id)   # as it is now
        address = addresses.given(user["email"])
        if conn.execute("SELECT 1 FROM mail_identities WHERE address_key=? AND user_id<>?", (address.key, user["id"])).fetchone():
            fail(409, "email_taken", "This email address belongs to another account")
        number, link = grants.make(conn, "address", address, user["id"], user["language"], kind="welcome")
    answer = _to_somebody(settings, user["email"], welcome(stored.get("mail_tmpl_welcome_subject") or WELCOME[0], stored.get("mail_tmpl_welcome_body") or WELCOME[1],
                                                          user["username"], settings, link, user["language"]), "welcome")
    with database(write=True) as conn:
        grants.delivered(conn, number)
    return answer


def announce(conn, title: str, text: str) -> None:
    """Tells the members about a note, if that is switched on. One after the other, in the background."""
    settings = post.effective(conn)[0]
    try:
        wanted = mail.parse_mail_boolean(settings["mail_announcements_enabled"], "Announcement email enabled")
    except ValueError:
        wanted = False
    if not wanted or post.problem(settings, links=False):
        return
    people = [row["email"] for row in conn.execute("SELECT email FROM users WHERE email<>'' AND admission='active' AND disabled_at IS NULL")]
    letter = " ".join(f"Stitch Studio: {title}".split()), f"{text or title}\n\nStitch Studio"

    def job():
        failures = 0
        for to in people:
            try:
                post.send(settings, to, letter, "announcement")
                failures = 0
            except mail.NotSent:
                failures += 1
            if failures == 3:   # then it is the mail server, and not the addresses
                return
    post.later(job)
