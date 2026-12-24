"""Accounts, as an administrator manages them.

Nobody changes the role or the state of their own account here, and every change checks
under the write lock that whoever asks for it still is an administrator who can sign in.
Together that leaves at least one of them, also when two administrators act on each other
at the same moment. If that one loses their password, app/cli.py helps on the server.
"""
import uuid
from contextlib import contextmanager
from datetime import datetime

from fastapi import Body, Depends, HTTPException

from app.auth import identity, passwords
from app.auth.service import MAY_SIGN_IN, new_password_hash, new_username, require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.mail import addresses, own
from app.projects.service import _fields, _text

# What belongs to a person and is gone with the account. Everything else keeps the account from being deleted.
PERSONAL = ("sessions", "recipe_viewer_progress", "app_navigation_progress", "recipe_knitting_tools", "app_knitting_tools",
            "github_release_reads", "announcement_reads", "product_drafts", "community_requests", "community_adoptions", "user_preferences",
            "pattern_notes", "ravelry_oauth_pending", "ravelry_connections")


# With verified_email: the address that this person has shown to be theirs. It can be another one than an administrator typed in.
_LISTED = "SELECT u.*, COALESCE(m.address, '') AS verified_email FROM users u LEFT JOIN mail_identities m ON m.user_id=u.id "


def _public(row) -> dict:
    """A row of _LISTED. Says nothing about what the person keeps in here."""
    return {"id": row["id"], "username": row["username"], "email": row["email"], "verified_email": row["verified_email"], "is_admin": bool(row["is_admin"]),
            "created_date": row["created_date"], "active": row["disabled_at"] is None, "admission": row["admission"], "two_factor": bool(row["totp_enabled"]),
            "temporary_until": row["temporary_until"]}


def _audit(conn, admin: dict, action: str, target, outcome: str, **more) -> None:
    _log_user_action(conn, admin, action, metadata={
        "target_id": target["id"] if target else "", "target": target["username"] if target else "", "outcome": outcome, **more})


@contextmanager
def _change(admin: dict, action: str, user_id: str | None, own: bool = False, only_check: bool = False, applicant: bool = False, **more):
    """One change to one account, in one transaction, on record whether it was made or refused.

    Without `applicant` it is for members: somebody who was not let in has nothing yet that could be changed."""
    target = None
    try:
        with database(write=True) as conn:
            target = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone() if user_id else None
            if not conn.execute(f"SELECT 1 FROM users WHERE id=? AND is_admin=1 AND {MAY_SIGN_IN} AND temporary_until IS NULL", (admin["id"],)).fetchone():
                fail(403, "not_administrator", "Admin access required")
            if user_id and not target:
                fail(404, "user_not_found", "User not found")
            if user_id == admin["id"] and not own:
                fail(409, "own_account", "You cannot do this to your own account. Another administrator can.")
            if target and target["admission"] != "active" and not applicant:
                fail(409, "not_admitted", "This account has not been approved")
            yield conn, target
            if target and not only_check:
                _audit(conn, admin, action, target, "done", **more)
    except HTTPException as exc:
        with database(write=True) as conn:
            _audit(conn, admin, action, target, "refused", reason=exc.detail["code"] if isinstance(exc.detail, dict) else "", **more)
        raise


def _temporary(conn, user_id: str, password: str, password_hash: str) -> dict:
    """The only moment at which this password exists outside the hash."""
    until = passwords.temporary_until()
    conn.execute("UPDATE users SET password_hash=?, temporary_until=? WHERE id=?", (password_hash, until, user_id))
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    return {"temporary_password": password, "temporary_until": until}


def withdraw_invitations_of(conn, user_id: str) -> None:
    """An invitation is the word of an administrator. It does not outlast their right to give it."""
    conn.execute("UPDATE invitations SET grant_sha256=NULL, closed_at=?, closed_as='withdrawn' WHERE created_by=? AND closed_at IS NULL",
                 (datetime.utcnow().isoformat(), user_id))


def _address(body: dict) -> str:
    """What an administrator types in is where messages go. It does not show that the mailbox belongs to this person."""
    text = _text(body.get("email") or "", "email", 254).strip()
    return addresses.given(text).text if text else ""


def list_users(admin: dict = Depends(require_admin)):
    with database() as conn:
        return [_public(row) for row in conn.execute(_LISTED + "ORDER BY u.created_date, u.id")]


def create_user(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: username, email, is_admin. Answers with a temporary password, once.

    With a password in the body the account starts with that one, which then has to follow the same rule as any other."""
    _fields(body, {"username", "email", "is_admin", "password"})
    username, email = new_username(body.get("username")), _address(body)
    if not isinstance(body.get("is_admin", False), bool):
        fail(400, "invalid_request", "is_admin must be true or false")
    made = None if body.get("password") is not None else passwords.temporary()
    password_hash, uid = new_password_hash(made or body["password"]), str(uuid.uuid4())
    with _change(admin, "account_created", None) as (conn, _):
        identity.free(conn, username)   # Admin and admin are the same sign-in
        identity.add_user(conn, id=uid, username=username, password_hash=password_hash, is_admin=int(body.get("is_admin", False)),
                          email=email, created_date=datetime.utcnow().isoformat())
        secret = _temporary(conn, uid, made, password_hash) if made else {}
        row = conn.execute(_LISTED + "WHERE u.id=?", (uid,)).fetchone()
        _audit(conn, admin, "account_created", row, "done", role="administrator" if row["is_admin"] else "member")
    return {**_public(row), **secret}


def update_user(user_id: str, body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: is_admin, active. Turning an account off ends its sign-ins and leaves everything it owns in place."""
    _fields(body, {"is_admin", "active"})
    if not body or not all(isinstance(value, bool) for value in body.values()):
        fail(400, "invalid_request", "is_admin and active must be true or false")
    with _change(admin, "account_changed", user_id, **body) as (conn, target):
        if "is_admin" in body:
            conn.execute("UPDATE users SET is_admin=? WHERE id=?", (int(body["is_admin"]), user_id))
        if False in body.values():
            withdraw_invitations_of(conn, user_id)
        if body.get("active") is True:
            conn.execute("UPDATE users SET disabled_at=NULL WHERE id=?", (user_id,))
        elif "active" in body:
            conn.execute("UPDATE users SET disabled_at=COALESCE(disabled_at, ?) WHERE id=?", (datetime.utcnow().isoformat(), user_id))
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        return _public(conn.execute(_LISTED + "WHERE u.id=?", (user_id,)).fetchone())


def update_user_email(user_id: str, body: dict = Body(...), admin: dict = Depends(require_admin)):
    """An address that was confirmed before stays the one for a forgotten password until another is confirmed. Emptying it ends that too."""
    email = _address(_fields(body, {"email"}))
    with _change(admin, "account_email_changed", user_id, own=True) as (conn, _):
        if email:
            conn.execute("UPDATE users SET email=? WHERE id=?", (email, user_id))
        else:
            own.take_away(conn, user_id)
    return {"message": "Email updated"}


def reset_password(user_id: str, body: dict = Body(default={}), admin: dict = Depends(require_admin)):
    """Replaces the password with a temporary one that is answered once. Ends all sign-ins and older temporary passwords."""
    _fields(body, set())
    password = passwords.temporary()
    password_hash = new_password_hash(password)
    with _change(admin, "password_reset", user_id) as (conn, _):
        return _temporary(conn, user_id, password, password_hash)


def reset_two_factor(user_id: str, admin: dict = Depends(require_admin)):
    """For somebody who lost the device. Ends their sign-ins, so that the next one needs the password."""
    with _change(admin, "two_factor_reset", user_id) as (conn, _):
        conn.execute("UPDATE users SET totp_secret=NULL, totp_pending=NULL, totp_enabled=0 WHERE id=?", (user_id,))
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    return {"message": "2FA reset"}


def _keeps(conn, user_id: str) -> bool:
    """Whether something in the library still belongs to this person or tells what they did."""
    return any(conn.execute(f"SELECT 1 FROM {table} WHERE {column}=?", (user_id,)).fetchone() for table, column in (
        ("project_sessions", "user_id"), ("project_feedback", "user_id"), ("annotations", "user_id"), ("project_legacy_state", "user_id"), ("stock_movements", "actor_id"),
        ("stock_operations", "actor_id"), ("yarns", "owner_id"), ("inventory_items", "owner_id"), ("shopping_items", "owner_id"),
        # Imports that still wait go with the account.
        ("(SELECT * FROM pattern_owners WHERE recipe_id NOT IN (SELECT recipe_id FROM import_queue WHERE status='staged'))", "user_id")))


def delete_user(user_id: str, admin: dict = Depends(require_admin)):
    """Only an account that was turned off first or never let in, and only when no pattern, project, note or stock belongs to it."""
    from app.core import assets
    from app.recipes import importing, labels
    from app.catalog import service as product_catalog
    from app.extraction import service as extraction
    from app.native import service as native
    from app.charts import service as charts
    from app.publishing import submissions
    from app.social import media as social_media

    def check(conn, target):
        if target["disabled_at"] is None and target["admission"] == "active":
            fail(409, "still_active", "Turn this account off first")
        if _keeps(conn, user_id):
            fail(409, "has_history", "This account has patterns, projects, notes or stock of its own. Leave it turned off instead.")

    with _change(admin, "account_deleted", user_id, only_check=True, applicant=True) as (conn, target):
        check(conn, target)
    importing.discard_all(user_id)   # nobody else could see or finish their waiting imports
    with assets.LIBRARY:   # their posts and pictures go with the account, and the files after it
        with _change(admin, "account_deleted", user_id, applicant=True) as (conn, target):
            check(conn, target)
            gone = social_media.hashes_of_user(conn, user_id)
            gone += submissions.account_gone(conn, user_id)   # what waited for review is withdrawn and forgotten
            gone += product_catalog.account_gone(conn, user_id)   # so are their product suggestions and import previews
            gone += extraction.account_gone(conn, user_id)   # and their source extractions
            gone += native.account_gone(conn, user_id)   # and their written drafts
            gone += charts.account_gone(conn, user_id)   # and their chart drafts
            for table in PERSONAL:
                conn.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
            labels.forget(conn, user_id)
            conn.execute("DELETE FROM users WHERE id=?", (user_id,))
            from app.native import stored as native_stored

            gone += native_stored.sweep(conn)   # written patterns that only their shares passed on (version 20)
        social_media.discard(gone)
    from app.social import gravatar
    gravatar.forget(user_id)   # ST-172: a Gravatar picture kept in memory for them goes too, and one on its way is dropped
    return {"message": "User deleted"}
