"""Who may see what. The one place that decides it, for patterns, yarns, stock and shopping.

Everything belongs to one person, and for everybody else, administrators included, it does
not exist: every answer is the one for something that is not there. What has no owner is from
the time when a household shared everything. Nobody sees it until the person who runs the
server says whose it is (app/ownership.py). Projects are older than this rule and always were
their person's own (app/projects).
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


# ── Yarns, lots and shopping entries ─────────────────────────────────────────

def in_stash(alias: str) -> str:
    """SQL: this row of yarns, inventory_items or shopping_items is one that a person sees. Its one parameter is that person's id."""
    return f"{alias}.owner_id=?"


def yarn(conn, user: dict, yarn_id):
    """The row, or None."""
    return conn.execute(f"SELECT y.* FROM yarns y WHERE y.id=? AND {in_stash('y')}", (yarn_id, user["id"])).fetchone()


def yarn_colour(conn, user: dict, yarn_id, colour_id):
    """The row, or None."""
    return conn.execute(f"SELECT c.* FROM yarn_colours c JOIN yarns y ON y.id=c.yarn_id WHERE c.id=? AND y.id=? AND {in_stash('y')}",
                        (colour_id, yarn_id, user["id"])).fetchone()


# ── Patterns ─────────────────────────────────────────────────────────────────

def in_library(column: str) -> str:
    """SQL: this column names a pattern that a person finds in the library. Its one parameter is that person's id."""
    return (f"({column} IN (SELECT recipe_id FROM pattern_owners WHERE user_id=?) "
            f"AND {column} NOT IN (SELECT recipe_id FROM import_queue WHERE status='staged'))")


def owner(conn, recipe_id: str) -> str | None:
    """The person a pattern belongs to, also while it is an import that waits. None: from before, and nobody has said."""
    row = conn.execute("SELECT user_id FROM pattern_owners WHERE recipe_id=?", (recipe_id,)).fetchone()
    return row["user_id"] if row else None


def own_pattern(conn, recipe_id: str, user: dict) -> None:
    """For a new pattern, in the transaction that makes it."""
    conn.execute("INSERT INTO pattern_owners (recipe_id, user_id) VALUES (?,?)", (recipe_id, user["id"]))


def _state(conn, recipe_id: str, user_id: str) -> str:
    """"there", "waiting" (the person's own import) or "gone", which is also what somebody else's is."""
    row = conn.execute("SELECT q.recipe_id AS staged FROM recipes r JOIN pattern_owners o ON o.recipe_id=r.id AND o.user_id=? "
                       "LEFT JOIN import_queue q ON q.recipe_id=r.id AND q.status='staged' WHERE r.id=?", (user_id, recipe_id)).fetchone()
    return "gone" if not row else "waiting" if row["staged"] else "there"


def has_pattern(conn, recipe_id: str, user: dict) -> bool:
    """Whether a person finds this pattern in the library."""
    return _state(conn, recipe_id, user["id"]) == "there"


def only_visible(request: Request) -> None:
    """For every route about one pattern, one review or one AI job."""
    if request.url.path.startswith("/api/import/"):   # those find only the person's own anyway
        return
    recipe_id, through = request.path_params.get("recipe_id"), None
    if recipe_id is None:
        through = next((name for name in _THROUGH if name in request.path_params), None)
        if through is None:
            return   # the route itself asks who it is
        with database() as conn:
            row = conn.execute(_THROUGH[through], (request.path_params[through],)).fetchone()
        if not row:
            return   # it answers for itself that there is no such thing
        recipe_id = row["recipe_id"]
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
