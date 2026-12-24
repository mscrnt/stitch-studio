"""Sharing uses the account username. Exact lookup reveals no other account fields."""
import threading
import time
from collections import defaultdict, deque

from fastapi import Body, Depends

from app.auth.identity import username_key
from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects.service import _fields
from app.sharing.access import ACTIVE, member_now, unblocked

LOOKUPS, PER = 30, 60.0   # names one person may try in a minute
_tried: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def _name(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 80 or not value.strip().isprintable():
        fail(400, "share_name_invalid", "Enter the person's account username")
    return value.strip()


def mine(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        member_now(conn, current_user)
        row = conn.execute("SELECT username AS name FROM users WHERE id=?", (current_user["id"],)).fetchone()
        counts = conn.execute("SELECT SUM(owner_id=?), SUM(recipient_id=?) FROM shares WHERE state='active' AND (owner_id=? OR recipient_id=?)",
                              (current_user["id"],) * 4).fetchone()
    return {"name": row["name"] if row else "", "sharing": counts[0] or 0, "shared_with_me": counts[1] or 0}


def choose(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Compatibility for older clients. Account names are no longer set separately."""
    _fields(body, {"name"})
    name = _name(body.get("name"))
    own = mine(current_user)
    if name != own['name']:
        fail(409, "share_account_username", "Sharing uses your account username. There is no separate name to choose")
    return own


def give_up(current_user: dict = Depends(get_current_user)):
    """An older client cannot turn off an account username or silently revoke shares."""
    mine(current_user)
    fail(409, "share_account_username", "Sharing uses your account username. End individual shares from Home")


def _count(user_id: str) -> None:
    with _lock:
        tries, moment = _tried[user_id], time.monotonic()
        while tries and tries[0] < moment - PER:
            tries.popleft()
        if len(tries) >= LOOKUPS:
            fail(429, "share_lookups", "Too many names tried. Wait a minute.")
        tries.append(moment)


def _named(conn, name: str):
    """The active account with this name in any case, as at sign-in (one at most for each key), also written as @name."""
    query = f"SELECT u.id, u.username AS name FROM users u WHERE u.username_key=? AND {ACTIVE}"
    row = conn.execute(query, (username_key(name),)).fetchone()
    if row is None and name.startswith('@') and name[1:]:
        row = conn.execute(query, (username_key(name[1:]),)).fetchone()
    return row


def recipient(conn, value, user: dict) -> dict:
    """The person with this name who can be shared with, or the same 404 for any other reason. Every lookup by name
    counts against the person's budget: finding, previewing and sharing alike. A replayed request looks up nothing."""
    _count(user["id"])
    row = _named(conn, _name(value))
    if row and row["id"] == user["id"]:
        fail(409, "share_self", "This is your own username")
    if row and not conn.execute(f"SELECT {unblocked('?', '?')}", (row["id"], user["id"], user["id"], row["id"])).fetchone()[0]:
        row = None   # blocked either way: the same answer as for a name that nobody has
    if not row:
        fail(404, "share_name_unknown", "No account is available under this username")
    return dict(row)


def still_there(conn, user_id: str, user: dict) -> dict:
    """The person a share already names, if they can still be shared with. No lookup by name, so nothing is counted."""
    row = conn.execute(f"SELECT u.id, u.username AS name FROM users u WHERE u.id=? AND {ACTIVE} AND {unblocked('u.id', '?')}",
                       (user_id, user["id"], user["id"])).fetchone()
    if not row:
        fail(404, "share_name_unknown", "Nobody can be found with this sharing name")
    return dict(row)


def find(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: name. Answers the name as it is written, and nothing more."""
    _fields(body, {"name"})
    with database() as conn:
        return {"name": recipient(conn, body.get("name"), current_user)["name"]}
