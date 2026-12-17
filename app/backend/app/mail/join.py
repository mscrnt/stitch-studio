"""Open registration: a mailbox first, and an account only after it.

Whoever asks gives an address and nothing else. The link in the message then asks for the username and the password, so
they are chosen by whoever reads that mailbox. Until that moment there is no account: nothing to sign in to, to approve,
to make an administrator of or to reset, and no name that is taken. That also means that somebody who enters the address
of another person leaves nothing behind that this person could turn into an account of theirs.
"""
import uuid

from fastapi import Body, Request

from app.access import policy, registration
from app.auth import attempts
from app.auth.service import _given, _try, new_password_hash, new_username
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import LANGUAGE_CODE_RE, _auth_fail, _log_user_action
from app.mail import addresses, grants, letters, post
from app.projects.service import _fields


def _is_open(conn) -> None:
    """Asked again in every transaction: a link from before does not open what an administrator has closed since."""
    if not conn.execute("SELECT 1 FROM users WHERE is_admin=1").fetchone():
        fail(409, "setup_first", "This Stitch Studio is not set up yet")
    if policy.read(conn)["registration_mode"] != "open":
        fail(403, "registration_closed", "New accounts need an invitation or an approval")


def _owner(conn, address_key: str):
    return conn.execute("SELECT u.*, m.address FROM mail_identities m JOIN users u ON u.id=m.user_id WHERE m.address_key=?", (address_key,)).fetchone()


def ask(request: Request, body: dict = Body(...)):
    """Body: email, language. The answer is the same for every address, also for one that belongs to a member, who is told so by mail."""
    _fields(body, {"email", "language"})
    address, language = addresses.given(body.get("email")), _given(body, "language", 10) or "en"
    if not LANGUAGE_CODE_RE.fullmatch(language):
        fail(400, "invalid_request", "Unknown language")
    _try(request, address.key, registration.JOINING)
    with database() as conn:
        _is_open(conn)
        post.settings_for_links(conn)
    post.count("join", address.key, strangers=True)
    with database(write=True) as conn:
        _is_open(conn)
        settings = post.settings_for_links(conn)
        owner = _owner(conn, address.key)
        number, link = grants.make(conn, "join", address, language=language)
    if owner:   # that link is told to nobody
        to, letter = owner["address"], letters.write("already", owner["language"], username=owner["username"])
    else:
        to, letter = address.text, letters.write("join", language, post.origin(settings), link)
    post.send_while_waiting(settings, to, letter, "join", address.key)
    with database(write=True) as conn:
        grants.delivered(conn, number)
    return {"state": "mail_sent"}


def _may_join(conn, link: str, username: str | None = None):
    _is_open(conn)
    grant = grants.find(conn, "join", link)
    if _owner(conn, grant["address_key"]):
        fail(409, "email_taken", "This email address belongs to an account already. Sign in with that one")
    if username is not None:
        registration._free(conn, username)
    return grant


def check(request: Request, body: dict = Body(...)):
    """Body: link. Says for which address it is. Looking at it does not use it up."""
    _fields(body, {"link"})
    link = _given(body, "link", 200).strip()
    place = _try(request, grants.fingerprint(link), registration.JOINING)
    with database() as conn:
        grant = _may_join(conn, link)
    attempts.succeeded(place, grants.fingerprint(link), registration.JOINING)
    return {"email": grant["address"], "expires_at": grant["expires_at"]}


def complete(request: Request, body: dict = Body(...)):
    """Body: link, username, password. Makes an ordinary member, who then signs in like everybody else. Needs no mail any more."""
    _fields(body, {"link", "username", "password"})
    link, username = _given(body, "link", 200).strip(), new_username(body.get("username"))
    place = _try(request, grants.fingerprint(link), registration.JOINING)
    try:
        with database() as conn:   # before the slow hash
            _may_join(conn, link, username)
        password_hash, user_id = new_password_hash(body.get("password")), str(uuid.uuid4())
        with database(write=True) as conn:   # of two at the same time, one waits here and then finds what the other did
            grant = _may_join(conn, link, username)
            grants.redeem(conn, grant)
            now = registration._now()
            conn.execute("INSERT INTO users (id, username, password_hash, is_admin, email, language, created_date) VALUES (?,?,?,0,?,?,?)",
                         (user_id, username, password_hash, grant["address"], grant["language"], now))
            conn.execute("INSERT INTO mail_identities VALUES (?,?,?,?)", (user_id, grant["address"], grant["address_key"], now))
            _log_user_action(conn, {"id": user_id, "username": username}, "account_registered",
                             metadata={"target_id": user_id, "target": username, "outcome": "active", "email_verified": True})
    except Exception:
        _auth_fail(request, reason="registration_refused", username=username)
        raise
    attempts.succeeded(place, grants.fingerprint(link), registration.JOINING)
    return {"state": "joined", "username": username}
