"""What others are shown, named field by field. A column added later stays inside until somebody decides about it."""
import base64
import binascii
import json
import secrets

from app.core.errors import fail
from app.social import gravatar, policy

# The account's username is the public identity (ST-135); the preferred name is optional. Never the address, id or role.
AUTHOR = ("sp.public_id AS a_id, sp.display_name AS a_name, (SELECT u_.username FROM users u_ WHERE u_.id=sp.user_id) AS a_user, "
          "sp.version AS a_version, sp.avatar_sha256 IS NOT NULL AS a_avatar, "
          # ST-172: only to decide whether a Gravatar picture stands in for a missing one; none of these is ever shown.
          "sp.user_id AS a_uid, sp.gravatar AS a_gravatar, (SELECT m_.verified_at FROM mail_identities m_ WHERE m_.user_id=sp.user_id) AS a_verified, "
          # ST-183: the kind of random picture Gravatar draws for them, else their letter.
          "sp.avatar_style AS a_style")
PAGE, MOST_PAGE = 20, 50


def new_id() -> str:
    return secrets.token_urlsafe(16)   # 22 characters


def identity(row, prefix: str = "a_") -> dict:
    """Somebody's public identity: their username, the name they prefer if any, and their picture. Never their address or role."""
    # name is always text, as apps opened before schema 38 expect: the preferred name, else the username.
    return {"id": row[f"{prefix}id"], "username": row[f"{prefix}user"], "name": row[f"{prefix}name"] or row[f"{prefix}user"],
            "avatar": row[f"{prefix}version"] if row[f"{prefix}avatar"] or gravatar.drawn(row[f"{prefix}style"]) or gravatar.shown(
                row[f"{prefix}uid"], row[f"{prefix}gravatar"], row[f"{prefix}verified"]) else None}


# ST-164: the orders a list of posts can be read in. A place in the list names its order, so a place from one order is
# never taken for a place in another. Newest first keeps the two-part place apps opened before ST-164 hold.
SORTS = ("newest", "liked", "oldest")
_NOT_A_PLACE = "This is not a place in the list"


def cursor(row, sort: str = "newest") -> str:
    place = {"newest": [row["created_at"], row["id"]], "oldest": ["oldest", row["created_at"], row["id"]],
             "liked": ["liked", row["likes"], row["created_at"], row["id"]]}[sort]
    return base64.urlsafe_b64encode(json.dumps(place).encode()).decode().rstrip("=")


def _text(value) -> bool:
    return isinstance(value, str) and len(value) < 64


def after(value: str | None, sort: str = "newest") -> tuple | None:
    """The place `value` names in the list read in `sort` order: (at, key), or (likes, at, key) for the most liked."""
    if not value:
        return None
    try:
        place = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
    except (ValueError, binascii.Error, TypeError):
        place = None
    if isinstance(place, list):
        if sort == "newest" and len(place) == 2 and _text(place[0]) and _text(place[1]):
            return place[0], place[1]
        if sort == "oldest" and len(place) == 3 and place[0] == "oldest" and _text(place[1]) and _text(place[2]):
            return place[1], place[2]
        if (sort == "liked" and len(place) == 4 and place[0] == "liked" and type(place[1]) is int and 0 <= place[1] < 2 ** 53
                and _text(place[2]) and _text(place[3])):
            return place[1], place[2], place[3]
    fail(400, "invalid_request", _NOT_A_PLACE)


def sort_of(value) -> str:
    """One of SORTS, newest first when none is named, or 400."""
    if value in (None, ""):
        return "newest"
    if value not in SORTS:
        fail(400, "invalid_request", "sort must be newest, liked or oldest")
    return value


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


def page(conn, where: str, params: dict, before: str | None, limit: int, sort: str = "newest") -> dict:
    """`limit` at a time, in `sort` order: newest first, oldest first, or the most liked first (likes as the one who asks
    may count them: policy.likes_of), each with ties settled by date and then id, so the order is total. What cannot be
    seen is left out before counting, so a page is never short of it.

    The next page starts after the last post of this one by its keys, not by position. In the most-liked order a post
    whose likes change between two pages may therefore come again or be passed over; the app shows a post once."""
    place = after(before, sort)
    rows_sql = f"{POST_ROWS} WHERE {where} AND {policy.post_seen()}"
    if sort == "liked":
        keyset = ""
        if place:
            keyset = (" WHERE (q.likes < :likes OR (q.likes = :likes AND (q.created_at < :at OR (q.created_at = :at AND q.id < :key))))")
            params = {**params, "likes": place[0], "at": place[1], "key": place[2]}
        sql = f"SELECT * FROM ({rows_sql}) q{keyset} ORDER BY q.likes DESC, q.created_at DESC, q.id DESC LIMIT :limit"
    else:
        order, before_it = ("ASC", ">") if sort == "oldest" else ("DESC", "<")
        if place:
            rows_sql += f" AND (p.created_at {before_it} :at OR (p.created_at = :at AND p.id {before_it} :key))"
            params = {**params, "at": place[0], "key": place[1]}
        sql = f"{rows_sql} ORDER BY p.created_at {order}, p.id {order} LIMIT :limit"
    rows = conn.execute(sql, {**params, "limit": limit + 1}).fetchall()
    return {"posts": [post(conn, row, params) for row in rows[:limit]],
            "next": cursor(rows[limit - 1], sort) if len(rows) > limit else None}


# ST-164 Trending: posts of the last TRENDING_DAYS days that people actually liked or answered, as the one who asks may
# see them. Only the TRENDING_CANDIDATES newest such posts are weighed, so the work stays bounded on a busy server.
TRENDING_DAYS, TRENDING_CANDIDATES, TRENDING_SHOWN = 7, 200, 5


def trending(conn, params: dict, since: str) -> dict:
    """Most liked, then most answered, then newest, of the posts others can see. One's own withdrawn or hidden posts,
    which only their author sees, are not trending for anybody. No likes and no comments: not trending."""
    rows = conn.execute(
        f"SELECT * FROM ({POST_ROWS} WHERE p.created_at >= :since AND p.state='published' AND NOT {policy.held('post', 'p.id')} "
        f"AND {policy.post_seen()} ORDER BY p.created_at DESC, p.id DESC LIMIT {TRENDING_CANDIDATES}) q "
        f"WHERE q.likes + q.comment_count > 0 ORDER BY q.likes DESC, q.comment_count DESC, q.created_at DESC, q.id DESC "
        f"LIMIT {TRENDING_SHOWN}", {**params, "since": since}).fetchall()
    return {"posts": [post(conn, row, params) for row in rows], "days": TRENDING_DAYS}
