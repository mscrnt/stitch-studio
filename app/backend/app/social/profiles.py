"""One's own social profile: taking part, what others see of oneself, pausing it and leaving for good.

Nobody has a profile until they make one, and nothing of the account goes into it by itself: not the login, the address or
a sharing name. Turning it off hides all of it at once, also posts, comments and likes, until it is turned on again.
Deleting it removes all of it and its pictures. A person's patterns, stash and projects are never touched by either."""
from fastapi import Body, Depends, File, UploadFile

from app.auth.service import get_current_user
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.projects import revisions
from app.projects.revisions import now
from app.projects.service import _fields, _integer, _text
from app.social import media, policy, shown

VISIBILITY = ("private", "members", "public")


def _own(row) -> dict:
    return {"id": row["public_id"], "name": row["display_name"], "bio": row["bio"], "visibility": row["visibility"], "state": row["state"],
            "avatar": row["version"] if row["avatar_sha256"] else None, "version": row["version"]}


def _counts(conn, user_id: str) -> dict:
    """What turning the profile off hides, and deleting it removes."""
    one = lambda sql: conn.execute(sql, (user_id,)).fetchone()[0]
    return {"posts": one("SELECT COUNT(*) FROM social_posts WHERE author_id=?"),
            "published": one("SELECT COUNT(*) FROM social_posts WHERE author_id=? AND state='published'"),
            "pictures": one("SELECT COUNT(*) FROM social_media m JOIN social_posts p ON p.id=m.post_id WHERE p.author_id=?"),
            "comments": one("SELECT COUNT(*) FROM social_comments WHERE author_id=?"),
            "likes": one("SELECT COUNT(*) FROM social_likes WHERE user_id=?"),
            "followers": one("SELECT COUNT(*) FROM social_follows WHERE author_id=? AND state='approved'"),
            "following": one("SELECT COUNT(*) FROM social_follows WHERE follower_id=? AND state='approved'"),
            "requests": one("SELECT COUNT(*) FROM social_follows WHERE author_id=? AND state='pending'"),
            "waiting": one("SELECT COUNT(*) FROM social_uploads WHERE owner_id=?")}


def _mine(conn, user: dict) -> dict:
    row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (user["id"],)).fetchone()
    held = bool(conn.execute(f"SELECT {policy.held('profile', '?')}", (user["id"],)).fetchone()[0])
    return {"profile": _own(row) if row else None, "counts": _counts(conn, user["id"]) if row else None, "held": held,
            "limits": {"body": 5000, "pictures": 8, "comment": 2000, "bio": 500, "name": 60}}


def mine(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        policy.member(conn, current_user)
        return _mine(conn, current_user)


def save(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version (0 to make it), name, bio, visibility. Everything is chosen here; nothing has a default."""
    _fields(body, {"version", "name", "bio", "visibility"})
    version = _integer(body.get("version"), "version", 0, 2**53)
    name, bio = _text(body.get("name"), "name", 60, required=True).strip(), _text(body.get("bio", ""), "bio", 500).strip()
    if body.get("visibility") not in VISIBILITY:
        fail(400, "invalid_request", "visibility must be one of " + ", ".join(VISIBILITY))
    with database(write=True) as conn:
        policy.member(conn, current_user)
        row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
        wanted = (name, bio, body["visibility"])
        if row and (row["display_name"], row["bio"], row["visibility"]) == wanted:
            return _mine(conn, current_user)   # done already, and the answer got lost
        if (row["version"] if row else 0) != version:
            fail(409, "stale", "Your profile was changed somewhere else", current=_mine(conn, current_user))
        if row:
            conn.execute("UPDATE social_profiles SET display_name=?, bio=?, visibility=?, version=version+1, updated_at=? WHERE user_id=?",
                         (*wanted, now(), current_user["id"]))
        else:
            conn.execute("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                         (current_user["id"], shown.new_id(), *wanted, now(), now()))
        _log_user_action(conn, current_user, "social_profile_saved", metadata={"made": not row})
        return _mine(conn, current_user)


def set_avatar(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    data, size = media.drawn_avatar(file)
    with assets.LIBRARY:
        sha, gone = "", []
        try:
            sha, _ = revisions.store(data)
            with database(write=True) as conn:
                policy.member(conn, current_user)
                row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
                if not row:
                    fail(409, "social_profile_needed", "Make your profile first")
                if row["avatar_sha256"] != sha:
                    gone = [row["avatar_sha256"]] if row["avatar_sha256"] else []
                    conn.execute("UPDATE social_profiles SET avatar_sha256=?, avatar_size=?, version=version+1, updated_at=? WHERE user_id=?",
                                 (sha, size, now(), current_user["id"]))
                answer = _mine(conn, current_user)
        finally:
            media.discard([*gone, sha] if sha else gone)
    return answer


def remove_avatar(current_user: dict = Depends(get_current_user)):
    with assets.LIBRARY:
        with database(write=True) as conn:
            policy.member(conn, current_user)
            row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
            gone = [row["avatar_sha256"]] if row and row["avatar_sha256"] else []
            if gone:
                conn.execute("UPDATE social_profiles SET avatar_sha256=NULL, avatar_size=NULL, version=version+1, updated_at=? WHERE user_id=?",
                             (now(), current_user["id"]))
            answer = _mine(conn, current_user)
        media.discard(gone)
    return answer


def set_state(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: state, 'on' or 'off'. The same again changes nothing."""
    _fields(body, {"state"})
    if body.get("state") not in ("on", "off"):
        fail(400, "invalid_request", "state must be on or off")
    with database(write=True) as conn:
        policy.member(conn, current_user)
        row = conn.execute("SELECT state FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
        if not row:
            fail(409, "social_profile_needed", "Make your profile first")
        if row["state"] != body["state"]:
            conn.execute("UPDATE social_profiles SET state=?, version=version+1, updated_at=? WHERE user_id=?", (body["state"], now(), current_user["id"]))
            _log_user_action(conn, current_user, "social_profile_" + body["state"], metadata={})
        return _mine(conn, current_user)


def leave(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: id, the profile's own, to be sure it is meant. Everything social of this person goes, and its pictures."""
    _fields(body, {"id"})
    with assets.LIBRARY:
        with database(write=True) as conn:
            policy.member(conn, current_user)
            row = conn.execute("SELECT public_id FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
            if not row:
                return _mine(conn, current_user)   # gone already
            if body.get("id") != row["public_id"]:
                fail(409, "stale", "This is not your current profile")
            gone = media.hashes_of_user(conn, current_user["id"])
            forget(conn, current_user["id"])
            _log_user_action(conn, current_user, "social_profile_deleted", metadata={})
            answer = _mine(conn, current_user)
        media.discard(gone)
    return answer


def forget(conn, user_id: str) -> None:
    """Everything social of one person, in the caller's transaction. Hold LIBRARY, and discard the pictures after the commit."""
    for sql in ("DELETE FROM social_comments WHERE author_id=?", "DELETE FROM social_likes WHERE user_id=?",
                "DELETE FROM social_follows WHERE follower_id=? OR author_id=?", "DELETE FROM social_post_people WHERE user_id=?",
                "DELETE FROM social_posts WHERE author_id=?", "DELETE FROM social_uploads WHERE owner_id=?", "DELETE FROM social_profiles WHERE user_id=?"):
        conn.execute(sql, (user_id,) * sql.count("?"))
