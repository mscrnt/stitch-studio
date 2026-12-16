"""Who may see which pattern. The one place that decides it.

A pattern belongs to the household unless pattern_owners names a person. Then, and while an
import waits for its confirmation, it does not exist for anybody else, administrators
included: every answer is the one for a pattern that is not there.
"""
from fastapi import Request

from app.auth.service import _authenticate, _request_session_token
from app.core.database import database
from app.core.errors import fail

# What a route without a pattern in its address is about.
_THROUGH = {
    "session_id": "SELECT recipe_id FROM recipe_review_sessions WHERE id=?",
    "job_id": "SELECT recipe_id FROM ai_text_jobs WHERE id=?",
}


def in_library(column: str) -> str:
    """SQL: this column names a pattern that a person finds in the library. Its one parameter is that person's id."""
    return (f"({column} NOT IN (SELECT recipe_id FROM import_queue WHERE status='staged') "
            f"AND {column} NOT IN (SELECT recipe_id FROM pattern_owners WHERE user_id<>?))")


def owner(conn, recipe_id: str) -> str | None:
    """The person a pattern belongs to, or None for the household's."""
    row = conn.execute("SELECT user_id FROM pattern_owners WHERE recipe_id=?", (recipe_id,)).fetchone()
    return row["user_id"] if row else None


def private_owner(column: str) -> str:
    """SQL: the only person who may know of the pattern that this column names, or NULL. While an import waits, that is who brought it.
    The column needs the name of its table in front."""
    return (f"COALESCE((SELECT q.user_id FROM import_queue q WHERE q.recipe_id={column} AND q.status='staged' AND q.user_id<>''), "
            f"(SELECT o.user_id FROM pattern_owners o WHERE o.recipe_id={column}))")


def private_to(conn, recipe_id: str) -> str | None:
    """private_owner() of one pattern."""
    return conn.execute(f"SELECT {private_owner('r.id')} FROM (SELECT ? AS id) r", (recipe_id,)).fetchone()[0]


def _state(conn, recipe_id: str, user_id: str) -> str:
    """"there", "waiting" (the person's own import) or "gone", which is also what somebody else's is."""
    row = conn.execute("SELECT o.user_id AS owner, q.recipe_id AS staged, q.user_id AS importer FROM recipes r "
                       "LEFT JOIN pattern_owners o ON o.recipe_id=r.id "
                       "LEFT JOIN import_queue q ON q.recipe_id=r.id AND q.status='staged' WHERE r.id=?", (recipe_id,)).fetchone()
    if not row or row["owner"] not in (None, user_id) or row["importer"] not in (None, "", user_id):
        return "gone"
    return "waiting" if row["staged"] else "there"


def only_visible(request: Request) -> None:
    """For every route about one pattern, one review or one AI job."""
    if request.url.path.startswith("/api/import/"):   # those find only the person's own anyway
        return
    recipe_id, through = request.path_params.get("recipe_id"), None
    with database() as conn:
        if recipe_id is None:
            for name, query in _THROUGH.items():
                if name in request.path_params:
                    row = conn.execute(query, (request.path_params[name],)).fetchone()
                    recipe_id, through = (row["recipe_id"] if row else None), name
        if recipe_id is None or _state(conn, recipe_id, "") == "there":   # the household's: the route itself asks who it is
            return
        known = conn.execute("SELECT 1 FROM recipes WHERE id=?", (recipe_id,)).fetchone()
        if through and not known:   # a review or job of a pattern that was deleted says nothing about it
            return
    # Pictures and files are asked for with the sign-in in their address.
    user = _authenticate(request, request.query_params.get("token") or _request_session_token(request))
    with database() as conn:
        if _state(conn, recipe_id, user["id"]) != "gone":
            return
    if through:
        # These routes answer in many ways for something that is not there, and some ask for other rights first.
        # So the route gets a name that nothing has, and says itself what it always says.
        request.path_params[through] = "-"
        return
    fail(404, "pattern_not_found", "Pattern not found")


def require_confirmed(conn, recipe_ids: list[str], user: dict) -> None:
    """For patterns that a request names in its body. Call this before the first change, with all of them.

    What belongs to somebody else gets the answer of a pattern that does not exist. The person's own waiting
    import is refused as well: it can be changed where it waits, and has a place in the library once confirmed.
    """
    found = {recipe_id: _state(conn, recipe_id, user["id"]) for recipe_id in recipe_ids}
    if gone := [recipe_id for recipe_id, state in found.items() if state == "gone"]:
        fail(404, "pattern_not_found", "Pattern not found", recipe_ids=gone)
    if waiting := [recipe_id for recipe_id, state in found.items() if state == "waiting"]:
        fail(409, "pattern_not_ready", "Finish importing this pattern first", recipe_ids=waiting)
