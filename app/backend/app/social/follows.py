"""People: their page, following them, and the requests to follow oneself.

There is no list of everybody. A person is found through what one can already see of them: a post, a comment, a page.
Following is asked for and let in by the person who is followed; until then it shows nothing more. A request has its own
id, so letting in an old request that was taken back in the meantime does nothing. Following never opens anybody's
patterns, stash or projects."""
from fastapi import Body, Depends, Query, Response

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.projects.revisions import now
from app.projects.service import _fields
from app.social import policy, shown


def _state(conn, follower_id: str | None, author_id: str) -> str:
    row = conn.execute("SELECT state FROM social_follows WHERE follower_id=? AND author_id=?", (follower_id, author_id)).fetchone() if follower_id else None
    return row["state"] if row else "none"


def _person(conn, seen: dict, public_id: str, before: str | None, limit: int) -> dict:
    row = conn.execute(f"SELECT sp.*, {shown.AUTHOR}, {policy.profile_seen()} AS open FROM social_profiles sp WHERE sp.public_id=:person "
                       f"AND ({policy.profile_seen()} OR {policy.identity_seen('sp.user_id')})", {**seen, "person": public_id}).fetchone()
    if not row:
        fail(404, "social_person_not_found", "Nobody can be found here")
    answer = {"person": shown.identity(row), "open": bool(row["open"]), "mine": row["user_id"] == seen["viewer"],
              **shown.page(conn, "p.author_id=:author", {**seen, "author": row["user_id"]}, before, limit)}
    if row["open"]:
        answer["bio"] = row["bio"]
    if seen["viewer"]:
        answer["following"] = _state(conn, seen["viewer"], row["user_id"])
    return answer


def person(public_id: str, before: str | None = Query(None), limit: str | None = Query(None), current_user: dict = Depends(get_current_user)):
    """A person's name and picture, the posts of theirs one may see, and their page if they show it to one."""
    with database() as conn:
        return _person(conn, policy.member(conn, current_user), public_id, before, shown.size(limit))


def guest_person(public_id: str, response: Response, before: str | None = Query(None), limit: str | None = Query(None)):
    response.headers["Cache-Control"] = "no-store"
    with database() as conn:
        return _person(conn, policy.guest(conn), public_id, before, shown.size(limit))


def follow(public_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: following, true or false: what is wanted. True asks, and the answer is 'pending' until the person lets one in."""
    _fields(body, {"following"})
    if not isinstance(body.get("following"), bool):
        fail(400, "invalid_request", "following must be true or false")
    with database(write=True) as conn:
        seen = policy.member(conn, current_user)
        if not body["following"]:   # taking back a request or not following any more works whatever became of either profile
            conn.execute("DELETE FROM social_follows WHERE follower_id=? AND author_id=(SELECT user_id FROM social_profiles WHERE public_id=?)",
                         (current_user["id"], public_id))
            return {"following": "none"}
        seen = policy.taking_part(conn, current_user)
        row = conn.execute(f"SELECT sp.user_id FROM social_profiles sp WHERE sp.public_id=:person AND sp.user_id <> :viewer AND {policy.shown_person('sp.user_id')} "
                           f"AND {policy.not_blocked('sp.user_id')} "
                           f"AND ({policy.profile_seen()} OR EXISTS (SELECT 1 FROM social_posts p WHERE p.author_id=sp.user_id AND {policy.post_seen()}))",
                           {**seen, "person": public_id}).fetchone()
        if not row:
            fail(404, "social_person_not_found", "Nobody can be found here")
        if _state(conn, current_user["id"], row["user_id"]) == "none":
            conn.execute("INSERT INTO social_follows (follower_id, author_id, state, request_id, requested_at) VALUES (?,?,'pending',?,?)",
                         (current_user["id"], row["user_id"], shown.new_id(), now()))
            _log_user_action(conn, current_user, "social_follow_requested", metadata={})
        return {"following": _state(conn, current_user["id"], row["user_id"])}


def _people(conn, sql: str, user_id: str) -> list[dict]:
    rows = conn.execute(f"SELECT f.*, {shown.AUTHOR} FROM social_follows f JOIN social_profiles sp ON {sql} "
                        f"ORDER BY f.requested_at DESC, f.request_id", {"viewer": user_id, "guests": 0}).fetchall()
    return [{"request": row["request_id"], "state": row["state"], "person": shown.identity(row), "since": row["decided_at"] or row["requested_at"]} for row in rows]


def mine(current_user: dict = Depends(get_current_user)):
    """Who asks to follow one, who follows one, and whom one follows or asked to. Only people who are present now."""
    with database() as conn:
        policy.member(conn, current_user)
        present = f"{policy.shown_person('sp.user_id')} AND {policy.not_blocked('sp.user_id')}"
        theirs = _people(conn, f"sp.user_id=f.follower_id AND f.author_id=:viewer AND {present}", current_user["id"])
        return {"requests": [item for item in theirs if item["state"] == "pending"], "followers": [item for item in theirs if item["state"] == "approved"],
                "following": _people(conn, f"sp.user_id=f.author_id AND f.follower_id=:viewer AND {present}", current_user["id"])}


def decide(request_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: decision: 'approve' or 'decline' a request, or 'remove' a follower. A request that was taken back is not found."""
    _fields(body, {"decision"})
    decision = body.get("decision")
    if decision not in ("approve", "decline", "remove"):
        fail(400, "invalid_request", "decision must be approve, decline or remove")
    with database(write=True) as conn:
        policy.taking_part(conn, current_user) if decision == "approve" else policy.member(conn, current_user)
        row = conn.execute(f"SELECT f.* FROM social_follows f WHERE f.request_id=? AND f.author_id=? AND {policy.present('f.follower_id')}",
                           (request_id, current_user["id"])).fetchone()
        if decision == "approve":
            if not row:
                fail(404, "social_follow_not_found", "This request was taken back")
            if row["state"] == "pending":
                conn.execute("UPDATE social_follows SET state='approved', decided_at=? WHERE request_id=?", (now(), request_id))
                _log_user_action(conn, current_user, "social_follow_approved", metadata={})
        else:
            # Declining a request and removing a follower: done once, and again it is done already.
            conn.execute("DELETE FROM social_follows WHERE request_id=? AND author_id=? AND state=?",
                         (request_id, current_user["id"], "pending" if decision == "decline" else "approved"))
    return mine(current_user)
