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
from app.social import gravatar, media, policy, shown

VISIBILITY = ("private", "members", "public")


def _own(row, username: str, verified: str | None = None) -> dict:
    # name stays text for apps opened before schema 38, which draw its first letter: the preferred name, else the username.
    # ST-172: gravatar says whether the member chose their Gravatar picture and what came of it, never the address.
    # ST-183: avatar_style is the kind of random picture Gravatar draws for a missing one, or the letter.
    fallback = not row["avatar_sha256"] and (gravatar.drawn(row["avatar_style"]) or gravatar.shown(row["user_id"], row["gravatar"], verified))
    return {"id": row["public_id"], "username": username, "name": row["display_name"] or username, "preferred_name": row["display_name"],
            "bio": row["bio"], "visibility": row["visibility"], "state": row["state"],
            "avatar": row["version"] if row["avatar_sha256"] or fallback else None, "version": row["version"],
            "own_avatar": bool(row["avatar_sha256"]), "avatar_style": row["avatar_style"],
            "gravatar": {"enabled": bool(row["gravatar"]), "available": bool(verified), "offered": gravatar.offered(),
                         "status": gravatar.status(row["user_id"], row["gravatar"], verified, bool(row["avatar_sha256"]))}}


def _verified(conn, user_id: str) -> str | None:
    found = conn.execute("SELECT verified_at FROM mail_identities WHERE user_id=?", (user_id,)).fetchone()
    return found["verified_at"] if found else None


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
    return {"profile": _own(row, user["username"], _verified(conn, user["id"])) if row else None,
            "counts": _counts(conn, user["id"]) if row else None, "held": held,
            "limits": {"body": 5000, "pictures": 8, "comment": 2000, "bio": 500, "name": 60}}


def mine(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        policy.member(conn, current_user)
        answer = _mine(conn, current_user)
        verified = _verified(conn, current_user["id"])
    profile = answer["profile"]
    # ST-172: the member's own page is the one request that asks Gravatar again, when their picture is due; never a
    # preview, which only looks. The answer does not wait: the picture shows from the next request on.
    if (profile and profile["gravatar"]["enabled"] and not profile["own_avatar"] and verified and not current_user.get("preview")
            and gravatar.due(current_user["id"], verified)):
        gravatar.refresh(current_user["id"])
    return answer


def set_gravatar(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: enabled (true or false), version. ST-172: whether the profile shows the Gravatar picture of the verified
    address until the member adds their own. Turning it on asks Gravatar once, here, and answers with what came of it."""
    _fields(body, {"enabled", "version"})
    if not isinstance(body.get("enabled"), bool):
        fail(400, "invalid_request", "enabled must be true or false")
    version, enabled = _integer(body.get("version"), "version", 0, 2**53), body["enabled"]
    with database(write=True) as conn:
        policy.member(conn, current_user)
        row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
        if not row:
            fail(409, "social_profile_needed", "Make your profile first")
        changed = bool(row["gravatar"]) != enabled
        if changed:
            if row["version"] != version:
                fail(409, "stale", "Your profile was changed somewhere else", current=_mine(conn, current_user))
            if enabled and not _verified(conn, current_user["id"]):
                fail(409, "verified_email_needed", "Confirm an email address for your account first")
            conn.execute("UPDATE social_profiles SET gravatar=?, version=version+1, updated_at=? WHERE user_id=?",
                         (int(enabled), now(), current_user["id"]))
            _log_user_action(conn, current_user, "social_gravatar_" + ("on" if enabled else "off"), metadata={})
    if changed:
        gravatar.forget(current_user["id"])   # after the commit: whatever was asked before does not count any more
    if enabled and (changed or gravatar.due(current_user["id"], _verified_now(current_user["id"]))):
        gravatar.refresh(current_user["id"], wait=True)
    with database() as conn:
        return _mine(conn, current_user)


def _verified_now(user_id: str) -> str | None:
    with database() as conn:
        return _verified(conn, user_id)


def save(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version, preferred_name (text; empty or null for none; or name from an earlier app), bio, visibility, and
    ST-183's avatar_style (one of gravatar.CHOICES; an app that does not send it keeps the one there is)."""
    _fields(body, {"version", "preferred_name", "name", "bio", "visibility", "avatar_style"})
    version = _integer(body.get("version"), "version", 0, 2**53)
    name = _preferred(body, current_user["username"])
    bio = _text(body.get("bio", ""), "bio", 500).strip()
    if body.get("visibility") not in VISIBILITY:
        fail(400, "invalid_request", "visibility must be one of " + ", ".join(VISIBILITY))
    style = body.get("avatar_style")
    if style is not None and style not in gravatar.CHOICES:
        fail(400, "invalid_request", "avatar_style must be one of " + ", ".join(gravatar.CHOICES))
    with database(write=True) as conn:
        policy.member(conn, current_user)
        row = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
        style = style or (row["avatar_style"] if row else gravatar.STYLES[0])
        wanted = (name, bio, body["visibility"], style)
        if row and (row["display_name"], row["bio"], row["visibility"], row["avatar_style"]) == wanted:
            return _mine(conn, current_user)   # done already, and the answer got lost
        if (row["version"] if row else 0) != version:
            fail(409, "stale", "Your profile was changed somewhere else", current=_mine(conn, current_user))
        if row:
            conn.execute("UPDATE social_profiles SET display_name=?, bio=?, visibility=?, avatar_style=?, version=version+1, updated_at=? WHERE user_id=?",
                         (*wanted, now(), current_user["id"]))
        else:
            conn.execute("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, avatar_style, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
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
    gravatar.forget(current_user["id"])   # ST-172: their own picture wins; one from Gravatar on its way is dropped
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
    if gone and answer["profile"] and answer["profile"]["gravatar"]["enabled"]:
        gravatar.refresh(current_user["id"])   # ST-172: their own request; the Gravatar picture they chose stands in again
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
            closed = (row["state"], row["visibility"], row["display_name"], row["bio"], row["avatar_sha256"], row["gravatar"], row["avatar_style"]) \
                == ("off", "private", None, "", None, 0, "letter")
            if closed and not any(_counts(conn, current_user["id"]).values()):
                return _mine(conn, current_user)   # left already, and the answer got lost
            gone = media.hashes_of_user(conn, current_user["id"])
            forget(conn, current_user["id"])
            # ST-183: a deleted profile holds nothing, a random picture neither: the letter, until its member chooses again.
            conn.execute("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, version, avatar_style, created_at, updated_at) "
                         "VALUES (?,?,NULL,'','private','off',?,'letter',?,?)", (current_user["id"], row["public_id"], row["version"] + 1, now(), now()))
            _log_user_action(conn, current_user, "social_profile_deleted", metadata={})
            answer = _mine(conn, current_user)
        media.discard(gone)
    gravatar.forget(current_user["id"])   # ST-172: the choice went with the profile, and so does what was kept of it
    return answer


def forget(conn, user_id: str) -> None:
    """Everything social of one person, in the caller's transaction. Hold LIBRARY, and discard the pictures after the commit."""
    for sql in ("DELETE FROM social_comments WHERE author_id=?", "DELETE FROM social_likes WHERE user_id=?",
                "DELETE FROM social_follows WHERE follower_id=? OR author_id=?", "DELETE FROM social_post_people WHERE user_id=?",
                "DELETE FROM social_posts WHERE author_id=?", "DELETE FROM social_uploads WHERE owner_id=?", "DELETE FROM social_profiles WHERE user_id=?"):
        conn.execute(sql, (user_id,) * sql.count("?"))
