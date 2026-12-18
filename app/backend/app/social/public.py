"""Public posts for somebody without an account, while the administrators let guests browse.

These routes do not look at who asks: a sign-in makes no difference to them. They show what the author made Public, and
whose it is by the name they chose. Showing Community patterns to guests is a separate setting and changes nothing here.
Nothing may be kept: every answer is decided anew."""
from fastapi import Query, Response

from app.core.database import database
from app.social import policy, posts, shown


def timeline(response: Response, before: str | None = Query(None), limit: str | None = Query(None)):
    response.headers["Cache-Control"] = "no-store"
    with database() as conn:
        return shown.page(conn, "1", policy.guest(conn), before, shown.size(limit))


def post(post_id: str, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with database() as conn:
        return posts.full(conn, policy.guest(conn), post_id)
