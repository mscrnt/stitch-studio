"""Becoming a member after an administrator said yes, or with an invitation. Without either of them it starts with a mailbox: app/mail/join.py.

Whatever the page showed, the answer is decided inside the transaction that makes the account: whether the server is set
up, which way in is open now, whether the invitation still counts, and whether the name is free. A new account is an
ordinary member or a request. Nothing here can make an administrator.

Somebody who waits gets no sign-in of any kind. To hear how it stands they sign in with the name and the password that
they chose, and only after the right password the answer says that the request waits or was declined (auth/service.py).
So there is no second secret to keep, to lose, or to come back out of an old backup.
"""
import hashlib
import secrets
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timedelta

from fastapi import Body, Depends, Request
from fastapi.responses import JSONResponse

from app.access import policy
from app.admin.accounts import _LISTED, _audit, _change, _public
from app.auth import attempts
from app.auth.service import _given, _open_session, _signed_in, _try, new_password_hash, new_username, require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import LANGUAGE_CODE_RE, _auth_fail, _log_user_action
from app.projects.service import _fields, _integer, _text

MOST_WAITING = 200       # requests that nobody has decided about
MOST_INVITATIONS = 100   # that can still be used
LONGEST_DAYS = 30
JOINING = "joining"      # counted apart from sign-ins, so that nobody is locked out by it


def _now() -> str:
    return datetime.utcnow().isoformat()


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8", "surrogatepass")).hexdigest()


def _looks(name: str) -> str:
    """Names that people take for the same one have the same of these."""
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def _free(conn, username: str) -> None:
    """Who picks a name for themselves cannot pick one that is taken for another member's."""
    if _looks(username) in {_looks(row["username"]) for row in conn.execute("SELECT username FROM users")}:
        fail(400, "username_taken", "Username already exists")


def _open_invitation(conn, code: str):
    """Unknown, used, withdrawn and expired ones all get the same answer."""
    row = conn.execute("SELECT * FROM invitations WHERE grant_sha256=? AND expires_at>?", (_hash(code), _now())).fetchone()
    if not row:
        fail(403, "invitation_invalid", "This invitation does not work any more. Ask for a new one")
    return row


def _way_in(conn, code: str, username: str) -> tuple[str, sqlite3.Row | None]:
    """What an account with this name would be now, and the invitation that it uses up."""
    if not conn.execute("SELECT 1 FROM users WHERE is_admin=1").fetchone():
        fail(409, "setup_first", "This Stitch Studio is not set up yet")
    admission, invitation = "active", None
    if code:   # an administrator has already said yes
        invitation = _open_invitation(conn, code)
        if invitation["username"] and invitation["username"] != username:
            fail(409, "invitation_other_name", "This invitation is for another username")
    else:
        mode = policy.read(conn)["registration_mode"]
        if mode == "invite_only":
            fail(403, "registration_closed", "New accounts need an invitation")
        if mode == "open":   # an account only comes out of the link that goes to the mailbox, see app/mail/join.py
            fail(409, "email_proof_needed", "Ask for a link with your email address first")
        admission = "pending"
        if conn.execute("SELECT COUNT(*) FROM users WHERE admission='pending'").fetchone()[0] >= MOST_WAITING:
            fail(409, "registration_full", "Too many requests are waiting already. Try again later")
    _free(conn, username)
    return admission, invitation


def check_invitation(request: Request, body: dict = Body(...)):
    """Body: invitation. Says for whom it is. Looking at it does not use it up."""
    _fields(body, {"invitation"})
    code = _given(body, "invitation", 200).strip()
    place = _try(request, _hash(code), JOINING)
    try:
        with database() as conn:
            row = _open_invitation(conn, code)
    except Exception:
        _auth_fail(request, reason="invitation_invalid")
        raise
    attempts.succeeded(place, _hash(code), JOINING)
    return {"username": row["username"], "expires_at": row["expires_at"]}


def register(request: Request, body: dict = Body(...)):
    """Body: username, password, and if there are any, language and invitation. Any other field is refused, so nobody asks for more than that.

    Answers with a sign-in for a member, and with 202 and no sign-in for a request that waits."""
    _fields(body, {"username", "password", "language", "invitation"})
    username, code, language = new_username(body.get("username")), _given(body, "invitation", 200).strip(), _given(body, "language", 10) or "en"
    if not LANGUAGE_CODE_RE.fullmatch(language):
        fail(400, "invalid_request", "Unknown language")
    if "invitation" in body and not code:   # never taken for a request without one
        fail(400, "invalid_request", "invitation must not be empty")
    place = _try(request, username, JOINING)
    try:
        with database() as conn:   # before the slow hash
            _way_in(conn, code, username)
        password_hash, user_id, token = new_password_hash(body.get("password")), str(uuid.uuid4()), None
        with database(write=True) as conn:   # of two at the same time, one waits here and then finds what the other did
            admission, invitation = _way_in(conn, code, username)
            conn.execute("INSERT INTO users (id, username, password_hash, is_admin, language, created_date, admission) VALUES (?,?,?,0,?,?,?)",
                         (user_id, username, password_hash, language, _now(), admission))
            if invitation:
                conn.execute("UPDATE invitations SET grant_sha256=NULL, closed_at=?, closed_as='used', used_by=? WHERE id=?", (_now(), user_id, invitation["id"]))
            user = dict(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())
            _log_user_action(conn, user, "account_registered", metadata={
                "target_id": user_id, "target": username, "outcome": admission, **({"invitation": invitation["id"]} if invitation else {})})
            if admission == "active":
                token = _open_session(conn, user_id)
    except Exception:
        _auth_fail(request, reason="registration_refused", username=username)
        raise
    if invitation:   # that was no guess. Without one, every account counts, so that nobody makes them by the hundred
        attempts.succeeded(place, username, JOINING)
    return _signed_in(request, token, user) if token else JSONResponse({"state": admission}, status_code=202)


# ── Administrators ───────────────────────────────────────────────────────────

def decide(user_id: str, body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: decision ("active" or "rejected") and seen, the state that the administrator looked at."""
    _fields(body, {"decision", "seen"})
    decision, seen = body.get("decision"), body.get("seen")
    if decision not in ("active", "rejected") or seen not in ("pending", "rejected"):
        fail(400, "invalid_request", "decision must be active or rejected, and seen pending or rejected")
    action = "account_admitted" if decision == "active" else "account_declined"
    with _change(admin, action, user_id, only_check=True, applicant=True) as (conn, target):
        if target["admission"] != decision:   # otherwise it is so already: the answer got lost, or another administrator thought the same
            if target["admission"] == "active":
                fail(409, "already_member", "Another administrator has approved this account. It can be turned off")
            if target["admission"] != seen:
                fail(409, "admission_stale", "Another administrator has decided about this request in the meantime")
            conn.execute("UPDATE users SET admission=? WHERE id=?", (decision, user_id))
            _audit(conn, admin, action, target, "done")
        return _public(conn.execute(_LISTED + "WHERE u.id=?", (user_id,)).fetchone())


def _listed(row) -> dict:
    state = row["closed_as"] or ("open" if row["expires_at"] > _now() else "expired")
    return {**{key: row[key] for key in ("id", "username", "created_at", "expires_at", "closed_at")}, "state": state,
            "created_by": row["created_by_name"] or "", "used_by": row["used_by_name"] or ""}


_LIST = ("SELECT i.*, c.username AS created_by_name, u.username AS used_by_name FROM invitations i "
         "LEFT JOIN users c ON c.id=i.created_by LEFT JOIN users u ON u.id=i.used_by ")


def list_invitations(admin: dict = Depends(require_admin)):
    """Open ones first. None of them with its code, which is told only once."""
    with database() as conn:
        rows = conn.execute(_LIST + "ORDER BY i.closed_at IS NOT NULL, i.created_at DESC, i.id LIMIT 200").fetchall()
        return {"invitations": [_listed(row) for row in rows], "longest_days": LONGEST_DAYS}


def invite(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: days, and username if only an account with this name may use it. Answers with the code, once."""
    _fields(body, {"days", "username"})
    days = _integer(body.get("days"), "days", 1, LONGEST_DAYS)
    username = new_username(body["username"]) if _text(body.get("username") or "", "username", 80).strip() else ""
    code, invitation_id = secrets.token_urlsafe(32), str(uuid.uuid4())
    with _change(admin, "invitation_created", None) as (conn, _):
        if username:
            _free(conn, username)
        if conn.execute("SELECT COUNT(*) FROM invitations WHERE closed_at IS NULL AND expires_at>?", (_now(),)).fetchone()[0] >= MOST_INVITATIONS:
            fail(409, "invitations_full", f"At most {MOST_INVITATIONS} invitations can be open. Withdraw one first")
        conn.execute("INSERT INTO invitations (id, grant_sha256, username, created_by, created_at, expires_at) VALUES (?,?,?,?,?,?)",
                     (invitation_id, _hash(code), username, admin["id"], _now(), (datetime.utcnow() + timedelta(days=days)).isoformat()))
        _log_user_action(conn, admin, "invitation_created", metadata={"outcome": "done", "invitation": invitation_id, "for": username, "days": days})
        return {**_listed(conn.execute(_LIST + "WHERE i.id=?", (invitation_id,)).fetchone()), "invitation": code}


def withdraw(invitation_id: str, admin: dict = Depends(require_admin)):
    with _change(admin, "invitation_withdrawn", None) as (conn, _):
        row = conn.execute("SELECT * FROM invitations WHERE id=?", (invitation_id,)).fetchone()
        if not row:
            fail(404, "invitation_not_found", "There is no such invitation")
        if row["closed_as"] == "used":
            fail(409, "invitation_used", "This invitation was used already. Turn the account off instead")
        if row["closed_at"] is None:
            conn.execute("UPDATE invitations SET grant_sha256=NULL, closed_at=?, closed_as='withdrawn' WHERE id=?", (_now(), invitation_id))
            _log_user_action(conn, admin, "invitation_withdrawn", metadata={"outcome": "done", "invitation": invitation_id, "for": row["username"]})
        return _listed(conn.execute(_LIST + "WHERE i.id=?", (invitation_id,)).fetchone())
