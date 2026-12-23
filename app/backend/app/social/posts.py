"""Posts, likes and comments.

A post is its own snapshot: its words and its own references to pictures. It never points into the project or the upload
it came from, so changing or deleting those changes nothing here. Its audience is chosen every time, and can be narrowed
in place. A wider audience is a new post without the old comments and likes: those were written for the narrower one.

Every write checks who asks, and whether they may see the post, in its own transaction. Retries name an operation id:
the same request again gets the first answer, a different one under the same id is refused."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, Query

from app.auth.service import get_current_user
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.projects.revisions import now
from app.projects.service import _EVENT_ID, _fields, _identifier, _integer, _text
from app.social import media, policy, shown

AUDIENCES = ("private", "selected", "followers", "public")
MOST_PICTURES, MOST_PEOPLE, MOST_COMMENTS = 8, 50, 500


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _seen_post(conn, seen: dict, post_id: str):
    row = conn.execute(f"{shown.POST_ROWS} WHERE p.id=:post AND {policy.post_seen()}", {**seen, "post": post_id}).fetchone()
    if not row:
        fail(404, "social_post_not_found", "This post cannot be found")
    return row


def _comments(conn, seen: dict, post_id: str) -> list[dict]:
    rows = conn.execute(f"SELECT c.*, {shown.AUTHOR} FROM social_comments c JOIN social_profiles sp ON sp.user_id=c.author_id "
                        f"WHERE c.post_id=:post AND {policy.comment_seen()} ORDER BY c.created_at, c.id LIMIT {MOST_COMMENTS}",
                        {**seen, "post": post_id}).fetchall()
    return [{"id": row["id"], "author": shown.identity(row), "body": row["body"], "created_at": row["created_at"], "updated_at": row["updated_at"],
             "mine": row["author_id"] == seen["viewer"], **({"version": row["version"], "held": _held(conn, "comment", row["id"])} if row["author_id"] == seen["viewer"] else {})} for row in rows]


def _held(conn, kind: str, subject: str) -> bool:
    """Hidden by an administrator: only its author is told, and only about their own."""
    return bool(conn.execute(f"SELECT {policy.held(kind, '?')}", (subject,)).fetchone()[0])


def full(conn, seen: dict, post_id: str) -> dict:
    """A post with its comments, as the one who asks may see it now."""
    return {**shown.post(conn, _seen_post(conn, seen, post_id), seen), "thread": _comments(conn, seen, post_id)}


# ── Reading ──────────────────────────────────────────────────────────────────

# ST-164: what each view of the timeline holds. Following is only the people one follows, approved; one's own posts are
# in the Feed and My Posts, not here (owner, 2026-12-23). My Posts is what one wrote oneself.
VIEWS = {
    "all": "1",
    "following": ("p.author_id IS NOT :viewer AND EXISTS (SELECT 1 FROM social_follows f WHERE f.follower_id=:viewer "
                  "AND f.author_id=p.author_id AND f.state='approved')"),
    "mine": "p.author_id = :viewer",
}


def timeline(view: str = Query("all"), sort: str | None = Query(None), before: str | None = Query(None), limit: str | None = Query(None),
             current_user: dict = Depends(get_current_user)):
    """view: 'all', everything one may see; 'following', the people one follows; 'mine', one's own posts.
    sort: 'newest' (the default), 'liked' or 'oldest' (shown.page)."""
    if view not in VIEWS:
        fail(400, "invalid_request", "view must be all, following or mine")
    order = shown.sort_of(sort)
    with database() as conn:
        seen = policy.member(conn, current_user)
        return shown.page(conn, VIEWS[view], seen, before, shown.size(limit), order)


def since_trending() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=shown.TRENDING_DAYS)).isoformat()


def trending(current_user: dict = Depends(get_current_user)):
    """What people liked or answered most in the last days, of what this member may see (shown.trending)."""
    with database() as conn:
        return shown.trending(conn, policy.member(conn, current_user), since_trending())


def detail(post_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return full(conn, policy.member(conn, current_user), post_id)


# ── Writing ──────────────────────────────────────────────────────────────────

def _people(conn, author_id: str, ids) -> list[str]:
    """The accounts behind chosen people: present, and connected to the author or seen by them. Anybody else is unknown."""
    if not isinstance(ids, list) or not ids or len(ids) > MOST_PEOPLE or not all(isinstance(item, str) and len(item) == 22 for item in ids):
        fail(400, "invalid_request", f"people must name 1 to {MOST_PEOPLE} people")
    found = []
    for public_id in sorted(set(ids)):
        row = conn.execute(f"""SELECT sp.user_id FROM social_profiles sp WHERE sp.public_id=:person AND sp.user_id <> :viewer AND {policy.shown_person('sp.user_id')}
            AND {policy.not_blocked('sp.user_id')}
            AND (EXISTS (SELECT 1 FROM social_follows f WHERE f.state='approved' AND ((f.follower_id=sp.user_id AND f.author_id=:viewer)
                                                                                  OR (f.follower_id=:viewer AND f.author_id=sp.user_id)))
                 OR {policy.identity_seen('sp.user_id')})""", {"viewer": author_id, "guests": 0, "person": public_id}).fetchone()
        if not row:
            fail(404, "social_person_not_found", "Somebody chosen cannot be found")
        found.append(row["user_id"])
    return found


def _picture(conn, author_id: str, source) -> dict:
    """One of the author's own pictures, and nothing else of where it comes from."""
    if not isinstance(source, dict) or len({"upload", "project_photo", "post_media"} & set(source)) != 1 or not set(source) <= {"upload", "project_photo", "post_media", "alt"}:
        fail(400, "invalid_request", "Each picture is one of upload, project_photo or post_media, with an optional alt")
    alt = _text(source.get("alt", ""), "alt", 500).strip()
    if "upload" in source:
        row = conn.execute("SELECT * FROM social_uploads WHERE id=? AND owner_id=? AND expires_at > ?", (source["upload"], author_id, now())).fetchone()
        if not row:
            fail(410, "social_upload_not_found", "A picture is no longer waiting. Choose it again.")
    elif "project_photo" in source:
        pair = source["project_photo"]
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(item, str) for item in pair)):
            fail(400, "invalid_request", "project_photo is [project_id, photo_id]")
        row = conn.execute("SELECT ph.* FROM project_photos ph JOIN project_sessions s ON s.id=ph.project_id AND s.user_id=? "
                           "WHERE ph.project_id=? AND ph.id=?", (author_id, *pair)).fetchone()
        if not row:
            fail(404, "photo_not_found", "This photo is not in your projects")
    else:
        row = conn.execute("SELECT m.* FROM social_media m JOIN social_posts p ON p.id=m.post_id AND p.author_id=? WHERE m.id=?",
                           (author_id, source["post_media"])).fetchone()
        if not row:
            fail(404, "social_media_not_found", "Picture not found")
    return {"upload": source.get("upload"), "sha256": row["sha256"], "size": row["size"], "thumb_sha256": row["thumb_sha256"],
            "thumb_size": row["thumb_size"], "width": row["width"], "height": row["height"], "alt": alt}


def create(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, audience, people (for 'selected'), body, pictures, and broadened_from (one's own post this widens)."""
    _fields(body, {"op_id", "audience", "people", "body", "pictures", "broadened_from", "patterns", "pattern_preview"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    text = _text(body.get("body", ""), "body", 5000).strip()
    sources = body.get("pictures", [])
    if not isinstance(sources, list) or len(sources) > MOST_PICTURES:
        fail(400, "invalid_request", f"A post has at most {MOST_PICTURES} pictures")
    if body.get("audience") not in AUDIENCES:
        fail(400, "invalid_request", "audience must be chosen: " + ", ".join(AUDIENCES))
    if (body["audience"] == "selected") != ("people" in body):
        fail(400, "invalid_request", "people are chosen for the audience 'selected', and only for it")
    if not text and not sources and not body.get('patterns'):
        fail(400, "invalid_request", "A post needs words or a picture")
    asked = _hash({key: body.get(key) for key in ("audience", "people", "body", "pictures", "broadened_from")} | {"people": sorted(body.get("people") or [])}
                  | ({'patterns': body['patterns'], 'pattern_preview': body.get('pattern_preview')} if 'patterns' in body else {}))
    with assets.LIBRARY:   # the pictures that it takes over must not be cleaned up in the meantime
        with database(write=True) as conn:
            seen = policy.taking_part(conn, current_user)
            done = conn.execute("SELECT id, request_sha256 FROM social_posts WHERE author_id=? AND op_id=?", (current_user["id"], op_id)).fetchone()
            if done:
                if done["request_sha256"] != asked:
                    fail(409, "operation_reused", "This operation id was used for another post")
                return full(conn, seen, done["id"])
            people = _people(conn, current_user["id"], body["people"]) if body["audience"] == "selected" else []
            pictures = [_picture(conn, current_user["id"], source) for source in sources]
            from app.social import patterns
            picked = []
            if body.get('patterns'):
                picked, token = patterns.prepare(conn, current_user, body['patterns'], body['audience'], people)
                if token != body.get('pattern_preview'):
                    fail(409, 'post_patterns_changed', 'The patterns changed. Preview this post again')
                if len(picked)+len(pictures)>12 or sum(asset['size'] for item in picked for asset in item['files'])+sum(item['size'] for item in pictures)>45*1024*1024:
                    fail(413, 'post_pattern_limit', 'Choose fewer patterns or pictures for this post')
            widened = body.get("broadened_from")
            if widened is not None and not conn.execute("SELECT 1 FROM social_posts WHERE id=? AND author_id=?", (widened, current_user["id"])).fetchone():
                fail(404, "social_post_not_found", "This post cannot be found")
            # What an administrator hid cannot come back as a new post: not by widening it, not by taking its pictures.
            from_posts = {widened} | {row["post_id"] for row in (conn.execute("SELECT post_id FROM social_media WHERE id=?", (source["post_media"],)).fetchone()
                                                                  for source in sources if isinstance(source, dict) and "post_media" in source) if row}
            if any(conn.execute(f"SELECT {policy.held('post', '?')}", (post,)).fetchone()[0] for post in from_posts if post):
                fail(409, "social_post_held", "An administrator hid this post. It cannot be published again")
            post_id, moment = shown.new_id(), now()
            conn.execute("INSERT INTO social_posts (id, author_id, op_id, request_sha256, body, audience, broadened_from, created_at, updated_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (post_id, current_user["id"], op_id, asked, text, body["audience"], widened, moment, moment))
            conn.executemany("INSERT INTO social_post_people (post_id, user_id) VALUES (?,?)", [(post_id, person) for person in people])
            for position, picture in enumerate(pictures):
                conn.execute("INSERT INTO social_media (id, post_id, position, sha256, size, thumb_sha256, thumb_size, width, height, alt) VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (shown.new_id(), post_id, position, *(picture[key] for key in ("sha256", "size", "thumb_sha256", "thumb_size", "width", "height", "alt"))))
            conn.executemany("DELETE FROM social_uploads WHERE id=? AND owner_id=?", [(picture["upload"], current_user["id"]) for picture in pictures if picture["upload"]])
            patterns.save(conn, post_id, picked)
            _log_user_action(conn, current_user, "social_post_published", metadata={"post": post_id})
            return full(conn, seen, post_id)


def _own_post(conn, user: dict, post_id: str):
    row = conn.execute("SELECT * FROM social_posts WHERE id=? AND author_id=?", (post_id, user["id"])).fetchone()
    if not row:
        fail(404, "social_post_not_found", "This post cannot be found")
    return row


def _narrower(conn, row, audience: str, people: list[str]) -> bool:
    """Whether everybody who could see the post with this audience could see it already. Then its comments stay where they were written."""
    before = {person for [person] in conn.execute("SELECT user_id FROM social_post_people WHERE post_id=?", (row["id"],))}
    if audience == "private" or row["audience"] == "public":
        return True
    if audience == "selected" and row["audience"] == "selected":
        return set(people) <= before
    if audience == "selected" and row["audience"] == "followers":
        followers = {person for [person] in conn.execute("SELECT follower_id FROM social_follows WHERE author_id=? AND state='approved'", (row["author_id"],))}
        return set(people) <= followers
    return audience == row["audience"]


def change_audience(post_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version, audience, people. Only narrower; a wider audience is a new post (create with broadened_from)."""
    _fields(body, {"version", "audience", "people"})
    version = _integer(body.get("version"), "version", 1, 2**53)
    if body.get("audience") not in AUDIENCES or (body["audience"] == "selected") != ("people" in body):
        fail(400, "invalid_request", "audience must be one of " + ", ".join(AUDIENCES) + ", with people for 'selected' only")
    with database(write=True) as conn:
        seen = policy.member(conn, current_user)
        row = _own_post(conn, current_user, post_id)
        people = _people(conn, current_user["id"], body["people"]) if body["audience"] == "selected" else []
        before = sorted(person for [person] in conn.execute("SELECT user_id FROM social_post_people WHERE post_id=?", (post_id,)))
        if (row["audience"], before) == (body["audience"], sorted(people)):
            return full(conn, seen, post_id)   # done already
        if row["version"] != version:
            fail(409, "stale", "This post was changed somewhere else", current=full(conn, seen, post_id))
        if row["state"] != "published":
            fail(409, "social_post_withdrawn", "This post was withdrawn")
        if not _narrower(conn, row, body["audience"], people):
            fail(409, "audience_broader", "A wider audience needs a new post. Its comments and likes were for the people who could see it.")
        conn.execute("UPDATE social_posts SET audience=?, version=version+1, updated_at=? WHERE id=?", (body["audience"], now(), post_id))
        conn.execute("DELETE FROM social_post_people WHERE post_id=?", (post_id,))
        conn.executemany("INSERT INTO social_post_people (post_id, user_id) VALUES (?,?)", [(post_id, person) for person in people])
        _log_user_action(conn, current_user, "social_post_narrowed", metadata={"post": post_id})
        return full(conn, seen, post_id)


def change_body(post_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version, body. The words only, by the author: who sees the post, its pictures, likes and comments stay as they are."""
    _fields(body, {"version", "body"})
    version = _integer(body.get("version"), "version", 1, 2**53)
    text = _text(body.get("body", ""), "body", 5000).strip()
    with database(write=True) as conn:
        seen = policy.taking_part(conn, current_user)
        row = _own_post(conn, current_user, post_id)
        if row["body"] == text:
            return full(conn, seen, post_id)   # done already, also when the answer got lost
        if row["version"] != version:
            fail(409, "stale", "This post was changed somewhere else", current=full(conn, seen, post_id))
        if row["state"] != "published":
            fail(409, "social_post_withdrawn", "This post was withdrawn")
        if not text and not conn.execute("SELECT 1 FROM social_media WHERE post_id=?", (post_id,)).fetchone():
            fail(400, "invalid_request", "A post needs words or a picture")
        moment = now()
        conn.execute("UPDATE social_posts SET body=?, version=version+1, updated_at=?, edited_at=? WHERE id=?", (text, moment, moment, post_id))
        _log_user_action(conn, current_user, "social_post_edited", metadata={"post": post_id})
        return full(conn, seen, post_id)


def withdraw(post_id: str, current_user: dict = Depends(get_current_user)):
    """Nobody sees it any more but its author. What somebody saved before cannot be taken back."""
    with database(write=True) as conn:
        seen = policy.member(conn, current_user)
        row = _own_post(conn, current_user, post_id)
        if row["state"] == "published":
            conn.execute("UPDATE social_posts SET state='withdrawn', withdrawn_at=?, version=version+1, updated_at=? WHERE id=?", (now(), now(), post_id))
            _log_user_action(conn, current_user, "social_post_withdrawn", metadata={"post": post_id})
        return full(conn, seen, post_id)


def delete(post_id: str, current_user: dict = Depends(get_current_user)):
    """For good, with its comments, likes and pictures. Again: done already."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            policy.member(conn, current_user)
            gone = [sha for row in conn.execute("SELECT m.sha256, m.thumb_sha256 FROM social_media m JOIN social_posts p ON p.id=m.post_id "
                                                "WHERE p.id=? AND p.author_id=?", (post_id, current_user["id"])) for sha in row]
            if conn.execute("DELETE FROM social_posts WHERE id=? AND author_id=?", (post_id, current_user["id"])).rowcount:
                _log_user_action(conn, current_user, "social_post_deleted", metadata={"post": post_id})
        media.discard(gone)
    return {"removed": post_id}


def like(post_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: liked, true or false. What is wanted, not a switch, so a retry changes nothing."""
    _fields(body, {"liked"})
    if not isinstance(body.get("liked"), bool):
        fail(400, "invalid_request", "liked must be true or false")
    with database(write=True) as conn:
        seen = policy.taking_part(conn, current_user)
        _seen_post(conn, seen, post_id)
        if body["liked"]:
            conn.execute("INSERT OR IGNORE INTO social_likes (post_id, user_id, created_at) VALUES (?,?,?)", (post_id, current_user["id"], now()))
        else:
            conn.execute("DELETE FROM social_likes WHERE post_id=? AND user_id=?", (post_id, current_user["id"]))
        return shown.post(conn, _seen_post(conn, seen, post_id), seen)


# ── Comments ─────────────────────────────────────────────────────────────────

def comment(post_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, body. Written for the people who can see the post now."""
    _fields(body, {"op_id", "body"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    text = _text(body.get("body"), "body", 2000, required=True).strip()
    asked = _hash({"post": post_id, "body": text})
    with database(write=True) as conn:
        seen = policy.taking_part(conn, current_user)
        done = conn.execute("SELECT request_sha256 FROM social_comments WHERE author_id=? AND op_id=?", (current_user["id"], op_id)).fetchone()
        if done and done["request_sha256"] != asked:
            fail(409, "operation_reused", "This operation id was used for another comment")
        _seen_post(conn, seen, post_id)
        if not done:
            if conn.execute("SELECT COUNT(*) FROM social_comments WHERE post_id=?", (post_id,)).fetchone()[0] >= MOST_COMMENTS:
                fail(409, "social_comments_full", f"A post can have {MOST_COMMENTS} comments")
            conn.execute("INSERT INTO social_comments (id, post_id, author_id, op_id, request_sha256, body, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                         (shown.new_id(), post_id, current_user["id"], op_id, asked, text, now(), now()))
        return full(conn, seen, post_id)


def change_comment(comment_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version, body. Only while its post can still be seen."""
    _fields(body, {"version", "body"})
    version = _integer(body.get("version"), "version", 1, 2**53)
    text = _text(body.get("body"), "body", 2000, required=True).strip()
    with database(write=True) as conn:
        seen = policy.taking_part(conn, current_user)
        row = conn.execute("SELECT * FROM social_comments WHERE id=? AND author_id=?", (comment_id, current_user["id"])).fetchone()
        if not row:
            fail(404, "social_comment_not_found", "This comment cannot be found")
        _seen_post(conn, seen, row["post_id"])
        if row["body"] != text:
            if row["version"] != version:
                fail(409, "stale", "This comment was changed somewhere else", current={"body": row["body"], "version": row["version"]})
            conn.execute("UPDATE social_comments SET body=?, version=version+1, updated_at=? WHERE id=?", (text, now(), comment_id))
        return full(conn, seen, row["post_id"])


def remove_comment(comment_id: str, current_user: dict = Depends(get_current_user)):
    """One's own, also from a post one cannot see any more. The answer says nothing about that post."""
    with database(write=True) as conn:
        policy.member(conn, current_user)
        conn.execute("DELETE FROM social_comments WHERE id=? AND author_id=?", (comment_id, current_user["id"]))
    return {"removed": comment_id}
