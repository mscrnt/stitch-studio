"""One's own social profile: what others see of oneself, pausing it and deleting one's social presence.

An account is its person's social identity (ST-135). Every account has a profile from the moment it is made (schema 38):
members can see it, it is on, and nothing is posted. Its public name is the account's username; a preferred name, a few
words about oneself and a picture are optional. The address, the internal id and the role are never shown.
Turning it off hides all of it at once, also posts, comments and likes, until it is turned on again. Deleting one's social
presence removes all of it and its pictures, and leaves the profile closed and empty, so nothing brings it back but the
person turning it on again. A person's patterns, stash and projects are never touched by either."""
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


def _own(row, username: str) -> dict:
    # name stays text for apps opened before schema 38, which draw its first letter: the preferred name, else the username.
    return {"id": row["public_id"], "username": username, "name": row["display_name"] or username, "preferred_name": row["display_name"],
            "bio": row["bio"], "visibility": row["visibility"], "state": row["state"],
            "avatar": row["version"] if row["avatar_sha256"] else None, "version": row["version"]}


def _preferred(body: dict, username: str):
    """The preferred name to keep: text, or null or empty for none. Today's app sends preferred_name; an app opened before
    schema 38 sends name, which it showed as the username when there was no preferred name, so the username means none."""
    if "preferred_name" in body and "name" in body:
        fail(400, "invalid_request", "Send preferred_name or name, not both")
    key = "preferred_name" if "preferred_name" in body else "name"
    value = body.get(key)
    if value is None or value == username:
        return None
    return _text(value, key, 60).strip() or None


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
    return {"profile": _own(row, user["username"]) if row else None, "counts": _counts(conn, user["id"]) if row else None, "held": held,
            "limits": {"body": 5000, "pictures": 8, "comment": 2000, "bio": 500, "name": 60}}


def mine(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        policy.member(conn, current_user)
        return _mine(conn, current_user)


def save(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version, preferred_name (text; empty or null for none; or name from an earlier app), bio, visibility."""
    _fields(body, {"version", "preferred_name", "name", "bio", "visibility"})
    version = _integer(body.get("version"), "version", 0, 2**53)
    name = _preferred(body, current_user["username"])
    bio = _text(body.get("bio", ""), "bio", 500).strip()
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
        if not row and body["state"] == "on":   # an account with no profile at all: turning it on is asking for the default one
            conn.execute("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, created_at, updated_at) "
                         "VALUES (?,?,NULL,'','members','off',?,?)", (current_user["id"], shown.new_id(), now(), now()))
            row = {"state": "off"}
        if not row:
            return _mine(conn, current_user)   # nothing to turn off
        if row["state"] != body["state"]:
            conn.execute("UPDATE social_profiles SET state=?, version=version+1, updated_at=? WHERE user_id=?", (body["state"], now(), current_user["id"]))
            _log_user_action(conn, current_user, "social_profile_" + body["state"], metadata={})
        return _mine(conn, current_user)


def leave(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: id, the profile's own, to be sure it is meant. Everything social of this person goes, and its pictures. The profile
    stays, closed and empty, with the same id: so this choice is never undone by itself, and the same request again is answered."""
    _fields(body, {"id"})
    with assets.LIBRARY:
        with database(write=True) as conn:
            policy.member(conn, current_user)
            row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
            if not row:
                return _mine(conn, current_user)   # gone with the account
            if body.get("id") != row["public_id"]:
                fail(409, "stale", "This is not your current profile")
            closed = (row["state"], row["visibility"], row["display_name"], row["bio"], row["avatar_sha256"]) == ("off", "private", None, "", None)
            if closed and not any(_counts(conn, current_user["id"]).values()):
                return _mine(conn, current_user)   # left already, and the answer got lost
            gone = media.hashes_of_user(conn, current_user["id"])
            forget(conn, current_user["id"])
            conn.execute("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, version, created_at, updated_at) "
                         "VALUES (?,?,NULL,'','private','off',?,?,?)", (current_user["id"], row["public_id"], row["version"] + 1, now(), now()))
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
