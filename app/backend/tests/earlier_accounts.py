"""Accounts in a database of an earlier schema, for tests only.

A test that gives upgrade.available() fewer versions makes a database of an earlier schema and fills it through
today's API. Before v0046 it has no users.username_key, which this version's account writers, sign-in and sharing by
name need. In such a database, and only there, these make accounts, sign-ins and the name lookup of sharing the way
those versions did: a row of that shape, a session from the app's own _open_session, and the earlier lookup by exact
spelling and then ASCII case. With today's schema every helper that uses them goes through the API as ever. Nothing in
the app is changed for a real database, and no uniqueness rule is bypassed.
"""
import secrets
import uuid
from datetime import datetime

PASSWORD = "a-disposable-password"


def earlier() -> bool:
    from app.core.database import database
    with database() as conn:
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(users)")]
    return bool(columns) and "username_key" not in columns


def account(username: str, is_admin: bool = False) -> None:
    from app.auth import passwords
    from app.core.database import database
    with database(write=True) as conn:
        conn.execute("INSERT INTO users (id, username, password_hash, is_admin, created_date) VALUES (?,?,?,?,?)",
                     (str(uuid.uuid4()), username, passwords.make_hash(PASSWORD), int(is_admin), datetime.utcnow().isoformat()))


def signed_in(client, username: str):
    from app.auth.service import _open_session
    from app.core.database import database
    from app.core.foundation import CSRF_COOKIE, SESSION_COOKIE
    with database(write=True) as conn:
        [(user_id,)] = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchall()
        token = _open_session(conn, user_id)
    csrf = secrets.token_urlsafe(32)
    client.cookies.set(SESSION_COOKIE, token)
    client.cookies.set(CSRF_COOKIE, csrf)
    client.headers["X-CSRF-Token"] = csrf
    return client


def _named(conn, name):
    from app.sharing.access import ACTIVE
    row = conn.execute(f"SELECT u.id, u.username AS name FROM users u WHERE u.username=? AND {ACTIVE}", (name,)).fetchone()
    if row is None:
        candidate = name[1:] if name.startswith("@") else name
        matches = conn.execute(f"SELECT u.id, u.username AS name FROM users u WHERE u.username=? COLLATE NOCASE AND {ACTIVE} LIMIT 2", (candidate,)).fetchall()
        row = matches[0] if len(matches) == 1 else None
    return row


def readers() -> None:
    """Sharing by name as before v0046, while a test fills a database of then. Called once the app has opened it."""
    if earlier():
        from app.sharing import names
        names._named = _named
