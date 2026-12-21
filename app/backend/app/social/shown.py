"""What others are shown, named field by field. A column added later stays inside until somebody decides about it."""
import base64
import binascii
import json
import secrets

from app.core.errors import fail
from app.social import policy

# The account's username is the public identity (ST-135); the preferred name is optional. Never the address, id or role.
AUTHOR = ("sp.public_id AS a_id, sp.display_name AS a_name, (SELECT u_.username FROM users u_ WHERE u_.id=sp.user_id) AS a_user, "
          "sp.version AS a_version, sp.avatar_sha256 IS NOT NULL AS a_avatar")
PAGE, MOST_PAGE = 20, 50


def new_id() -> str:
    return secrets.token_urlsafe(16)   # 22 characters


def identity(row, prefix: str = "a_") -> dict:
    """Somebody's public identity: their username, the name they prefer if any, and their picture. Never their address or role."""
    # name is always text, as apps opened before schema 38 expect: the preferred name, else the username.
    return {"id": row[f"{prefix}id"], "username": row[f"{prefix}user"], "name": row[f"{prefix}name"] or row[f"{prefix}user"],
            "avatar": row[f"{prefix}version"] if row[f"{prefix}avatar"] else None}


def cursor(row) -> str:
    return base64.urlsafe_b64encode(json.dumps([row["created_at"], row["id"]]).encode()).decode().rstrip("=")


def after(value: str | None) -> tuple[str, str] | None:
    if not value:
        return None
    try:
        at, key = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        if isinstance(at, str) and isinstance(key, str) and len(at) < 64 and len(key) < 64:
            return at, key
    except (ValueError, binascii.Error, TypeError):
        pass
    fail(400, "invalid_request", "This is not a place in the list")


def size(value) -> int:
    try:
        number = int(value) if value not in (None, "") else PAGE
    except (TypeError, ValueError):
        number = 0
    if not 1 <= number <= MOST_PAGE:
        fail(400, "invalid_request", f"limit must be a whole number from 1 to {MOST_PAGE}")
    return number


# The post `p` with its author `sp`, and what may be counted of it.
POST_ROWS = f"""SELECT p.*, {AUTHOR}, {policy.likes_of()} AS likes, {policy.comments_of()} AS comment_count
FROM social_posts p JOIN social_profiles sp ON sp.user_id=p.author_id"""


def media_of(conn, post_id: str) -> list[dict]:
    return [{"id": row["id"], "width": row["width"], "height": row["height"], "alt": row["alt"]}
            for row in conn.execute("SELECT id, width, height, alt FROM social_media WHERE post_id=? ORDER BY position", (post_id,))]


def post(conn, row, seen: dict) -> dict:
    """A post as the one who asks may see it. Its author gets to know a little more about it."""
    mine = row["author_id"] == seen["viewer"]
    shown = {"id": row["id"], "author": identity(row), "body": row["body"], "audience": row["audience"], "created_at": row["created_at"], "edited_at": row["edited_at"],
             "media": media_of(conn, row["id"]), "likes": row["likes"], "comments": row["comment_count"], "mine": mine}
    from app.social import patterns
    if attached := patterns.attached(conn, row['id']):
        shown['patterns'] = attached
    if seen["viewer"]:
        shown["liked"] = bool(conn.execute("SELECT 1 FROM social_likes WHERE post_id=? AND user_id=?", (row["id"], seen["viewer"])).fetchone())
    if mine:
        people = conn.execute(f"SELECT {AUTHOR} FROM social_post_people x JOIN social_profiles sp ON sp.user_id=x.user_id WHERE x.post_id=? "
                              f"ORDER BY a_user",
                              (row["id"],)).fetchall()
        shown.update({"state": row["state"], "version": row["version"], "people": [identity(person) for person in people],
                      "broadened_from": row["broadened_from"],
                      "held": bool(conn.execute(f"SELECT {policy.held('post', '?')}", (row["id"],)).fetchone()[0])})
    return shown


def page(conn, where: str, params: dict, before: str | None, limit: int) -> dict:
    """Newest first, `limit` at a time. What cannot be seen is left out before counting, so a page is never short of it."""
    place = after(before)
    if place:
        where += " AND (p.created_at < :at OR (p.created_at = :at AND p.id < :key))"
        params = {**params, "at": place[0], "key": place[1]}
    rows = conn.execute(f"{POST_ROWS} WHERE {where} AND {policy.post_seen()} ORDER BY p.created_at DESC, p.id DESC LIMIT :limit",
                        {**params, "limit": limit + 1}).fetchall()
    return {"posts": [post(conn, row, params) for row in rows[:limit]], "next": cursor(rows[limit - 1]) if len(rows) > limit else None}
