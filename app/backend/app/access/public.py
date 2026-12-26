"""What somebody without an account may read: the Community patterns that are offered now, if the administrators let guests see them.

These routes do not look at who is asking. A sign-in, a waiting request or a disabled account makes no difference
to the answer, and there is no "guest account" that private routes could mistake for a person. Every answer is decided
anew, and none may be kept: what is withdrawn is gone with the next request.
"""
import json

from fastapi import Body, Request, Response

from app.access import policy
from app.community import catalog
from app.core.database import database
from app.core.errors import fail

# Named one by one, so that a new column of the catalog stays inside until somebody decides about it. The number of the
# version is not among them: from gaps in it a guest could tell that there are drafts.
IN_A_LIST = ("title", "summary", "craft", "language", "attribution", "terms_name", "tested", "difficulty", "terminology", "instructions", "remix_of",
             "cover", "cover_tag", "shared")   # ST-179; ST-193: the cover's mark, from a file a guest may already see
# The lineage is public by construction (publishing.rights.public); the files are those of the version offered now.
IN_FULL = (*IN_A_LIST, "content", "format", "permission", "terms", "lineage", "files", "allows", "native")   # native: version 20
DETAILS = ("designer", "source_name", "source_url", "difficulty", "terminology", "materials", "gauge", "hook_sizes", "dimensions")


def _allowed(conn) -> None:
    """Before anything is looked up, so that the answer is the same whatever was asked for."""
    if not policy.guests_see_community(conn):
        fail(403, "community_not_public", "Sign in to see the Community patterns of this Stitch Studio")


def browse(response: Response):
    response.headers["Cache-Control"] = "no-store"
    with database() as conn:
        _allowed(conn)
        found = [(row["entry_id"], catalog.public(dict(row), full=False, conn=conn)) for row in catalog.offered(conn)]
        return {"entries": [{"id": entry_id, **{name: shown[name] for name in IN_A_LIST}} for entry_id, shown in found]}


def browse_page(response: Response, body: dict = Body(...)):
    """ST-167: the same list a page at a time (catalog.paged), with the same fields, after the same policy."""
    response.headers["Cache-Control"] = "no-store"
    with database() as conn:
        _allowed(conn)
        def shown(row):
            entry = catalog.public(dict(row), full=False, conn=conn)
            return {"id": row["entry_id"], **{name: entry[name] for name in IN_A_LIST}}
        return catalog.paged(conn, body, shown)


def preview(entry_id: str, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with database() as conn:
        _allowed(conn)
        shown = catalog.public(catalog.offered_version(conn, entry_id), conn=conn)
        return {"id": entry_id, **{name: shown[name] for name in IN_FULL}, "details": {name: shown["details"][name] for name in DETAILS},
                **({'charts': shown['charts']} if shown.get('charts') else {})}


def file(entry_id: str, position: str, request: Request):
    """A file of a pattern offered now, if guests may see Community: decided before any byte or 304 is answered."""
    with database() as conn:
        _allowed(conn)
        row = catalog.media_row(conn, entry_id, position)
    return catalog.answer_file(request, row)


def cover(entry_id: str, request: Request):
    """ST-179: the picture of a card, if guests may see Community: decided before any byte or 304 is answered."""
    with database() as conn:
        _allowed(conn)
        row = catalog.cover_row(conn, entry_id)
    return catalog.answer_cover(request, row)


def native(entry_id: str, request: Request):
    """The written pattern of a pattern offered now, as it was published, if guests may see Community: decided before any
    byte or 304 is answered."""
    with database() as conn:
        _allowed(conn)
        return catalog.native_answer(request, conn, entry_id)


def chart(entry_id: str, chart_position: int, request: Request):
    with database() as conn:
        _allowed(conn)
        return catalog.chart_answer(request, conn, entry_id, chart_position)


def chart_preview(entry_id: str, chart_position: int, request: Request):
    with database() as conn:
        _allowed(conn)
        return catalog.chart_answer(request, conn, entry_id, chart_position, crop=True)
