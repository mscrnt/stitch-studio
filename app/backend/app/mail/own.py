"""The address of one's own account, and getting back in with it.

An address counts as somebody's own once the message that went to it was answered by the same account. Until then the one
before stays in force, and a forgotten password only ever goes to an address that counts.
"""
from datetime import datetime

from fastapi import Body, Depends, HTTPException, Request

from app.auth import attempts, passwords
from app.auth.service import MAY_SIGN_IN, _given, _try, get_current_user, new_password_hash
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _auth_fail, _log_user_action
from app.mail import addresses, grants, letters, post
from app.projects.service import _fields

RECOVERY = "recovery"   # counted apart from sign-ins


def _now() -> str:
    return datetime.utcnow().isoformat()


# ── Signed in ────────────────────────────────────────────────────────────────

def _state(conn, user_id: str) -> dict:
    entered = conn.execute("SELECT email FROM users WHERE id=?", (user_id,)).fetchone()[0]
    proven = conn.execute("SELECT address FROM mail_identities WHERE user_id=?", (user_id,)).fetchone()
    waits = conn.execute("SELECT address, expires_at FROM mail_grants WHERE user_id=? AND purpose='address' AND delivered=1 AND expires_at>? ORDER BY number DESC LIMIT 1", (user_id, _now())).fetchone()
    return {"entered": entered, "verified": proven["address"] if proven else "", "waiting": dict(waits) if waits else None, "available": post.ready(conn)}


def show(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return _state(conn, current_user["id"])


def _still(conn, user: dict):
    """The account as it is now, if nothing happened to it since its password was looked at."""
    row = conn.execute(f"SELECT * FROM users WHERE id=? AND password_hash=? AND temporary_until IS NULL AND {MAY_SIGN_IN}", (user["id"], user["password_hash"])).fetchone()
    if not row:
        fail(401, "session_ended", "This sign-in has ended")
    return row


def change(request: Request, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: password, email. Sends a link to the new address and changes nothing yet. An empty email takes the address away at once."""
    _fields(body, {"password", "email"})
    wanted = _given(body, "email", 1024).strip()
    address = addresses.given(wanted) if wanted else None
    place = _try(request, current_user["username"])
    if not passwords.matches(_given(body, "password"), current_user["password_hash"]):
        _auth_fail(request, reason="bad_password", username=current_user["username"])
        fail(400, "wrong_password", "Current password is incorrect")
    attempts.succeeded(place, current_user["username"])
    if not address:
        with database(write=True) as conn:
            user = _still(conn, current_user)
            before = conn.execute("SELECT address FROM mail_identities WHERE user_id=?", (user["id"],)).fetchone()
            take_away(conn, user["id"])
            _log_user_action(conn, current_user, "recovery_address_removed", metadata={})
            state = _state(conn, user["id"])
        if before:
            post.notice(before["address"], letters.write("address_changed", user["language"], username=user["username"]), "notice")
        return state
    with database() as conn:
        post.settings_for_links(conn)
    post.count("address", address.key)
    with database(write=True) as conn:
        user, settings = _still(conn, current_user), post.settings_for_links(conn)
        owner = conn.execute("SELECT u.*, m.address FROM mail_identities m JOIN users u ON u.id=m.user_id WHERE m.address_key=? AND u.id<>?", (address.key, user["id"])).fetchone()
        number, link = grants.make(conn, "address", address, user["id"], user["language"])
    if owner:   # that somebody else here has this mailbox is told to them, and not to whoever tried
        to, letter = owner["address"], letters.write("already", owner["language"], username=owner["username"])
    else:
        to, letter = address.text, letters.write("address", user["language"], post.origin(settings), link)
    post.send_while_waiting(settings, to, letter, "address", address.key)
    with database(write=True) as conn:
        grants.delivered(conn, number)
        return _state(conn, current_user["id"])


def take_away(conn, user_id: str) -> None:
    """Also what an administrator does who empties the address of somebody."""
    conn.execute("DELETE FROM mail_identities WHERE user_id=?", (user_id,))
    conn.execute("UPDATE users SET email='' WHERE id=?", (user_id,))


def _asked_for(conn, current_user: dict, link: str):
    """The account and what the link is about. Whoever else has the link is not told the address."""
    user, grant = _still(conn, current_user), grants.find(conn, "address", link)
    if grant["user_id"] != user["id"]:
        fail(409, "link_other_account", "This link belongs to another account. Sign in with that one")
    if conn.execute("SELECT 1 FROM mail_identities WHERE address_key=? AND user_id<>?", (grant["address_key"], user["id"])).fetchone():
        fail(409, "email_taken", "This email address belongs to another account")
    return user, grant


def inspect(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: link. Says which address this very link confirms, which need not be the last one that was asked for. Uses nothing up."""
    _fields(body, {"link"})
    with database() as conn:
        return {"email": _asked_for(conn, current_user, _given(body, "link", 200).strip())[1]["address"]}


def _prove(conn, user, grant):
    """The address of the grant is this account's now. Answers with the one before, if there was one."""
    before = conn.execute("SELECT * FROM mail_identities WHERE user_id=?", (user["id"],)).fetchone()
    grants.redeem(conn, grant)
    conn.execute("INSERT INTO mail_identities VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET address=excluded.address, address_key=excluded.address_key, verified_at=excluded.verified_at",
                 (user["id"], grant["address"], grant["address_key"], _now()))
    conn.execute("UPDATE users SET email=? WHERE id=?", (grant["address"], user["id"]))
    _log_user_action(conn, dict(user), "recovery_address_confirmed", metadata={})
    return before


def _tell_the_one_before(user, before, grant) -> None:
    if before and before["address_key"] != grant["address_key"]:
        post.notice(before["address"], letters.write("address_changed", user["language"], username=user["username"]), "notice")


def confirm(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: link. Needs the mailbox and this account together."""
    _fields(body, {"link"})
    link = _given(body, "link", 200).strip()
    with database(write=True) as conn:
        user, grant = _asked_for(conn, current_user, link)
        before = _prove(conn, user, grant)
        state = _state(conn, user["id"])
    _tell_the_one_before(user, before, grant)
    return state


# ── The first password ───────────────────────────────────────────────────────

def welcomed(conn, user_id: str, link: str):
    """Whether a link that came with the first password proves an address of this very account: the grant, or why not.

    Asked in the transaction that replaces the password, before it does: the new password ends every link of the account.
    """
    try:
        grant = grants.find(conn, "address", link)
        if grant["user_id"] != user_id:
            fail(409, "link_other_account", "This link belongs to another account")
        if conn.execute("SELECT 1 FROM mail_identities WHERE address_key=? AND user_id<>?", (grant["address_key"], user_id)).fetchone():
            fail(409, "email_taken", "This email address belongs to another account")
    except HTTPException as refused:
        return None, refused.detail["code"]
    return grant, ""


def welcome(conn, user, grant):
    """In the same transaction, after the new password. Answers with what to send once that is committed."""
    before = _prove(conn, user, grant)
    return lambda: _tell_the_one_before(user, before, grant)


# ── A forgotten password ─────────────────────────────────────────────────────

# Whom a link may go to and who may use it.
_ELIGIBLE = f"SELECT u.*, m.address, m.address_key FROM mail_identities m JOIN users u ON u.id=m.user_id WHERE {MAY_SIGN_IN} AND "


def _answer(address_key: str) -> None:
    """In the background, so that neither the answer nor the time it takes says whether there is such an account."""
    with database(write=True) as conn:
        settings = post.effective(conn)[0]
        user = conn.execute(_ELIGIBLE + "m.address_key=?", (address_key,)).fetchone()
        if not user or post.problem(settings):
            return
        number, link = grants.make(conn, "reset", addresses.Address(user["address"], user["address_key"], ""), user["id"], user["language"])
    if post.persist(settings, user["address"], letters.write("reset", user["language"], post.origin(settings), link, user["username"]), "reset"):
        with database(write=True) as conn:
            grants.delivered(conn, number)


def forgot(request: Request, body: dict = Body(default={})):
    """Body: email. Says the same for every address, and changes nothing about any account."""
    _fields(body, {"email"})
    with database() as conn:
        ready = post.ready(conn)
    if not ready:
        return {"code": "ask_administrator", "message": (
            "An administrator of this Stitch Studio can give you a temporary password under Settings, Users. "
            "Administrators who cannot sign in themselves use the command on the server that the README describes.")}
    address = addresses.given(body.get("email"))
    _try(request, address.key, RECOVERY)
    post.count("reset", address.key, strangers=True)
    if not post.later(lambda: _answer(address.key)):
        fail(429, "mail_busy", "Too much is waiting to be sent. Try again in a few minutes")
    return {"code": "requested", "message": "If an account with this confirmed address can be reset, a message is on its way to it."}


def _account_of(conn, link: str):
    """Only as long as the link went to the address that still counts, and the account may sign in."""
    grant = grants.find(conn, "reset", link)
    user = conn.execute(_ELIGIBLE + "u.id=? AND m.address_key=?", (grant["user_id"], grant["address_key"])).fetchone()
    if not user:
        fail(403, "link_invalid", "This link does not work any more. It was used already, it expired, or a newer one was sent")
    return user


def check(request: Request, body: dict = Body(...)):
    """Body: link. Says for which account it is. Looking at it does not use it up."""
    _fields(body, {"link"})
    link = _given(body, "link", 200).strip()
    place = _try(request, grants.fingerprint(link), RECOVERY)
    with database() as conn:
        user = _account_of(conn, link)
    attempts.succeeded(place, grants.fingerprint(link), RECOVERY)
    return {"username": user["username"]}


def complete(request: Request, body: dict = Body(...)):
    """Body: link, password. Ends every sign-in, waiting ones too. The second factor stays, and nobody is signed in by this."""
    _fields(body, {"link", "password"})
    link = _given(body, "link", 200).strip()
    place = _try(request, grants.fingerprint(link), RECOVERY)
    try:
        with database() as conn:   # before the slow hash
            _account_of(conn, link)
        password_hash = new_password_hash(body.get("password"))
        with database(write=True) as conn:
            user = _account_of(conn, link)
            conn.execute("UPDATE users SET password_hash=?, temporary_until=NULL WHERE id=?", (password_hash, user["id"]))
            conn.execute("DELETE FROM mail_grants WHERE user_id=?", (user["id"],))   # this one and all others
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            _log_user_action(conn, dict(user), "password_updated", metadata={"method": "email"})
    except Exception:
        _auth_fail(request, reason="recovery_refused")
        raise
    attempts.succeeded(place, grants.fingerprint(link), RECOVERY)
    post.notice(user["address"], letters.write("password_changed", user["language"], username=user["username"]), "notice")
    return {"state": "password_set", "username": user["username"]}
