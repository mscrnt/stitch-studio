"""Blocking somebody: neither sees anything social of the other any more, and nothing is shared between them.

Anybody with a full account can block, also without a profile. Somebody is named by what one sees of them now: a name on
the timeline (their public id) or a share between the two. There is no way to block an account that one cannot see, so
this is no way to find out who has an account. One's list of blocks is one's own; it shows the name one saw then.

Blocking ends, both ways and for good: follows and requests, being chosen for each other's posts, and shares. Unblocking
brings none of them back; anything new needs a new yes. Copies of patterns that were made before stay their owner's,
and what was saved or downloaded cannot be taken back. Guests are nobody in particular: Public posts stay readable to
anybody who is not signed in, while the server lets guests browse."""
from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.projects.revisions import now
from app.projects.service import _fields
from app.sharing import access
from app.social import policy, shown

MOST_BLOCKS = 500


def _listed(conn, user_id: str) -> list[dict]:
    rows = conn.execute("SELECT handle, label, created_at FROM blocks WHERE blocker_id=? ORDER BY created_at DESC, handle", (user_id,)).fetchall()
    return [{"handle": row["handle"], "label": row["label"], "since": row["created_at"]} for row in rows]


def _known(conn, user: dict, target: dict):
    """A block that this person made already of this target: so that asking again, after a lost answer, answers the same."""
    if "person" in target:
        return conn.execute("SELECT b.* FROM blocks b JOIN social_profiles sp ON sp.user_id=b.blocked_id WHERE b.blocker_id=? AND sp.public_id=?",
                            (user["id"], target["person"])).fetchone()
    return conn.execute("SELECT b.* FROM blocks b JOIN shares s ON s.id=? AND b.blocked_id=(CASE WHEN s.owner_id=? THEN s.recipient_id ELSE s.owner_id END) "
                        "WHERE b.blocker_id=? AND ? IN (s.owner_id, s.recipient_id)", (target["share"], user["id"], user["id"], user["id"])).fetchone()


def _target(conn, user: dict, target: dict) -> tuple[str, str]:
    """The account behind what this person sees now, and the name they see; or the answer for nobody."""
    seen = {"viewer": user["id"], "guests": 0}
    if "person" in target:
        own = conn.execute("SELECT 1 FROM social_profiles WHERE user_id=? AND public_id=?", (user["id"], target["person"])).fetchone()
        if own:
            fail(409, "block_self", "You cannot block yourself")
        row = conn.execute(f"SELECT sp.user_id, COALESCE(sp.display_name, (SELECT username FROM users WHERE id=sp.user_id)) AS display_name FROM social_profiles sp WHERE sp.public_id=:person AND sp.user_id <> :viewer "
                           f"AND {policy.identity_seen('sp.user_id')}", {**seen, "person": target["person"]}).fetchone()
        if row:
            return row["user_id"], row["display_name"]
    else:
        row = conn.execute(f"SELECT s.owner_id, s.recipient_id FROM shares s WHERE s.id=? AND ? IN (s.owner_id, s.recipient_id) AND {access.LIVE}",
                           (target["share"], user["id"])).fetchone()
        if row:
            other = row["recipient_id"] if row["owner_id"] == user["id"] else row["owner_id"]
            return other, access.name_of(conn, other)
    fail(404, "social_person_not_found", "Nobody can be found here")


def cut(conn, blocker: str, blocked: str) -> None:
    """Everything between the two that a block ends, both ways. Nothing of it comes back with an unblock."""
    conn.execute("DELETE FROM social_follows WHERE (follower_id=? AND author_id=?) OR (follower_id=? AND author_id=?)", (blocker, blocked, blocked, blocker))
    conn.execute("DELETE FROM social_post_people WHERE (user_id=? AND post_id IN (SELECT id FROM social_posts WHERE author_id=?)) "
                 "OR (user_id=? AND post_id IN (SELECT id FROM social_posts WHERE author_id=?))", (blocked, blocker, blocker, blocked))
    moment = now()
    for share in conn.execute("SELECT id, owner_id FROM shares WHERE state='active' AND ((owner_id=? AND recipient_id=?) OR (owner_id=? AND recipient_id=?))",
                              (blocker, blocked, blocked, blocker)).fetchall():
        conn.execute("UPDATE shares SET state='ended', ended_by=?, ended_at=? WHERE id=?", ("owner" if share["owner_id"] == blocker else "recipient", moment, share["id"]))
        conn.execute("INSERT INTO share_endings (share_id, cause, at) VALUES (?, 'blocked', ?)", (share["id"], moment))


def _wanted(body: dict) -> dict:
    _fields(body, {"target"})
    target = body.get("target")
    if not isinstance(target, dict) or len(target) != 1 or not {"person", "share"} & set(target) or not isinstance(next(iter(target.values())), str):
        fail(400, "invalid_request", "target is {person: public id} or {share: share id}")
    if len(next(iter(target.values()))) > 64:
        fail(404, "social_person_not_found", "Nobody can be found here")
    return target


def listing(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        policy.member(conn, current_user)
        return {"blocks": _listed(conn, current_user["id"]), "most": MOST_BLOCKS}


def block(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: target. Blocking somebody who is blocked already answers the same."""
    target = _wanted(body)
    with database(write=True) as conn:
        policy.member(conn, current_user)
        done = _known(conn, current_user, target)
        if not done:
            other, label = _target(conn, current_user, target)
            done = conn.execute("SELECT * FROM blocks WHERE blocker_id=? AND blocked_id=?", (current_user["id"], other)).fetchone()
        if not done:
            if conn.execute("SELECT COUNT(*) FROM blocks WHERE blocker_id=?", (current_user["id"],)).fetchone()[0] >= MOST_BLOCKS:
                fail(409, "blocks_full", f"You can block at most {MOST_BLOCKS} people")
            handle = shown.new_id()
            conn.execute("INSERT INTO blocks (blocker_id, blocked_id, handle, label, created_at) VALUES (?,?,?,?,?)",
                         (current_user["id"], other, handle, (label or "")[:60], now()))
            cut(conn, current_user["id"], other)
            _log_user_action(conn, current_user, "social_blocked", metadata={"block": handle})
            done = conn.execute("SELECT * FROM blocks WHERE handle=?", (handle,)).fetchone()
        return {"block": {"handle": done["handle"], "label": done["label"], "since": done["created_at"]}, "blocks": _listed(conn, current_user["id"])}


def unblock(handle: str, current_user: dict = Depends(get_current_user)):
    """Unblocking what is not blocked any more answers the same. Nothing that the block ended comes back."""
    with database(write=True) as conn:
        policy.member(conn, current_user)
        if conn.execute("DELETE FROM blocks WHERE handle=? AND blocker_id=?", (handle, current_user["id"])).rowcount:
            _log_user_action(conn, current_user, "social_unblocked", metadata={"block": handle})
        return {"blocks": _listed(conn, current_user["id"])}
