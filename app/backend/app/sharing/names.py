"""A sharing name: what somebody chose so that others can share things with them.

Nobody has one at first. It is found only by typing it exactly, and finding it tells nothing else: not the
username, the address, whether the account is an administrator's, or anything that it has."""
import re
import threading
import time
from collections import defaultdict, deque

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.projects.revisions import now
from app.projects.service import _fields
from app.sharing.access import ACTIVE, unblocked

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,29}")
LOOKUPS, PER = 30, 60.0   # names one person may try in a minute
_tried: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def _name(value) -> str:
    if not isinstance(value, str) or not NAME.fullmatch(value.strip().lower()):
        fail(400, "share_name_invalid", "A sharing name has 3 to 30 letters a–z, digits, dots, dashes or underscores")
    return value.strip().lower()


def mine(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        row = conn.execute("SELECT name FROM share_names WHERE user_id=?", (current_user["id"],)).fetchone()
        counts = conn.execute("SELECT SUM(owner_id=?), SUM(recipient_id=?) FROM shares WHERE state='active' AND (owner_id=? OR recipient_id=?)",
                              (current_user["id"],) * 4).fetchone()
    return {"name": row["name"] if row else "", "sharing": counts[0] or 0, "shared_with_me": counts[1] or 0}


def choose(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: name. Taking a name or changing it; shares stay."""
    _fields(body, {"name"})
    name = _name(body.get("name"))
    with database(write=True) as conn:
        taken = conn.execute("SELECT user_id FROM share_names WHERE name=?", (name,)).fetchone()
        if taken and taken["user_id"] != current_user["id"]:
            fail(409, "share_name_taken", "Somebody else has this sharing name")
        conn.execute("INSERT INTO share_names (user_id, name, made_at) VALUES (?,?,?) ON CONFLICT (user_id) DO UPDATE SET name=excluded.name",
                     (current_user["id"], name, now()))
        _log_user_action(conn, current_user, "share_name_chosen", metadata={})
    return mine(current_user)


def give_up(current_user: dict = Depends(get_current_user)):
    """Without a name nothing is shared any more, either way."""
    with database(write=True) as conn:
        conn.execute("UPDATE shares SET state='ended', ended_by='name_off', ended_at=? WHERE state='active' AND (owner_id=? OR recipient_id=?)",
                     (now(), current_user["id"], current_user["id"]))
        conn.execute("DELETE FROM share_names WHERE user_id=?", (current_user["id"],))
        _log_user_action(conn, current_user, "share_name_given_up", metadata={})
    return mine(current_user)


def _count(user_id: str) -> None:
    with _lock:
        tries, moment = _tried[user_id], time.monotonic()
        while tries and tries[0] < moment - PER:
            tries.popleft()
        if len(tries) >= LOOKUPS:
            fail(429, "share_lookups", "Too many names tried. Wait a minute.")
        tries.append(moment)


def recipient(conn, value, user: dict) -> dict:
    """The person with this name who can be shared with, or the same 404 for any other reason. Every lookup by name
    counts against the person's budget: finding, previewing and sharing alike. A replayed request looks up nothing."""
    _count(user["id"])
    name = _name(value)
    row = conn.execute(f"SELECT u.id, n.name FROM share_names n JOIN users u ON u.id=n.user_id WHERE n.name=? AND {ACTIVE}", (name,)).fetchone()
    if row and row["id"] == user["id"]:
        fail(409, "share_self", "This is your own sharing name")
    if row and not conn.execute(f"SELECT {unblocked('?', '?')}", (row["id"], user["id"], user["id"], row["id"])).fetchone()[0]:
        row = None   # blocked either way: the same answer as for a name that nobody has
    if not row:
        fail(404, "share_name_unknown", "Nobody can be found with this sharing name")
    return dict(row)


def still_there(conn, user_id: str, user: dict) -> dict:
    """The person a share already names, if they can still be shared with. No lookup by name, so nothing is counted."""
    row = conn.execute(f"SELECT u.id, n.name FROM share_names n JOIN users u ON u.id=n.user_id WHERE u.id=? AND {ACTIVE} AND {unblocked('u.id', '?')}",
                       (user_id, user["id"], user["id"])).fetchone()
    if not row:
        fail(404, "share_name_unknown", "Nobody can be found with this sharing name")
    return dict(row)


def find(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: name. Answers the name as it is written, and nothing more."""
    _fields(body, {"name"})
    with database() as conn:
        return {"name": recipient(conn, body.get("name"), current_user)["name"]}
