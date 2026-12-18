"""What the administrators decided about people without an account: what they may see, and how they become members.

Nothing is open unless an administrator opened it. A change counts from the next request on, for guests and for
new accounts. It never changes an account that exists, also not one that waits for approval.
"""
from datetime import datetime

from fastapi import Body, Depends

from app.admin.accounts import _change
from app.auth.service import require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.mail import post
from app.projects.service import _fields, _integer

MODES = ("invite_only", "approval_required", "open")
SWITCHES = ("allow_guest_browsing", "community_visible_to_guests")


def read(conn) -> dict:
    row = conn.execute("SELECT * FROM access_policy").fetchone()
    return {**{name: bool(row[name]) for name in SWITCHES}, "registration_mode": row["registration_mode"], "revision": row["revision"]}


def guests_see_community(conn) -> bool:
    """The one answer to this question. Ask it in the transaction that also reads what is shown."""
    policy = read(conn)
    return policy["allow_guest_browsing"] and policy["community_visible_to_guests"]


def for_everybody() -> dict:
    """What the pages before the sign-in have to know, and no more than that."""
    with database() as conn:
        mode, mail = read(conn)["registration_mode"], post.ready(conn)
        return {"registration_mode": mode, "community": guests_see_community(conn), "social": read(conn)["allow_guest_browsing"],
                "open_signup": mode == "open" and mail, "recovery": mail}


def _shown(conn) -> dict:
    return {**read(conn), "effective": {"community": guests_see_community(conn), "mail": post.ready(conn)}}


def show(admin: dict = Depends(require_admin)):
    with database() as conn:
        return _shown(conn)


def change(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: revision (of the settings that were looked at) and all three settings."""
    _fields(body, {"revision", "registration_mode", *SWITCHES})
    revision = _integer(body.get("revision"), "revision", 1, 2**53)
    if body.get("registration_mode") not in MODES or not all(isinstance(body.get(name), bool) for name in SWITCHES):
        fail(400, "invalid_request", "allow_guest_browsing and community_visible_to_guests must be true or false, and registration_mode one of " + ", ".join(MODES))
    with _change(admin, "policy_changed", None) as (conn, _):
        before = read(conn)
        wanted = {name: body[name] for name in (*SWITCHES, "registration_mode")}
        different = {name: value for name, value in wanted.items() if value != before[name]}
        if not different:   # nothing to do, or done already and the answer got lost
            return _shown(conn)
        if revision != before["revision"]:
            fail(409, "policy_stale", "Another administrator changed these settings in the meantime", current=_shown(conn))
        conn.execute("UPDATE access_policy SET allow_guest_browsing=?, community_visible_to_guests=?, registration_mode=?, revision=revision+1, updated_at=?",
                     (*map(int, (wanted[name] for name in SWITCHES)), wanted["registration_mode"], datetime.utcnow().isoformat()))
        _log_user_action(conn, admin, "policy_changed", metadata={"outcome": "done", "changed": {
            name: {"before": before[name], "now": value} for name, value in different.items()}})
        return _shown(conn)
