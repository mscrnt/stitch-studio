"""Patterns added to a project beside its own (ST-160, schema 41).

A project keeps its own pattern, its pinned version, steps, bookmarks, counts, notes and place exactly as they were. Other
patterns of the same person can be added to it. Each link is pinned to the version the pattern had when it was added and
never moves; it has its own reading place, keyed by the link, so two versions of a pattern never share one. Everything is
the project owner's alone, like the rest of the project: anyone else, administrators included, gets the same 404.
"""
import uuid

from fastapi import Body, Depends, Request, Response

from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.projects import revisions, service
from app.projects.revisions import SOURCE_LOCK, fail, now

PLACE = ("source", "page", "page_offset", "scroll_y", "zoom", "section", "native", "chart")
_BLANK = {"source": "", "page": 0, "page_offset": 0, "scroll_y": 0, "zoom": 1, "section": "", "native": "", "chart": ""}


def recipe_ids(conn, project_id: str) -> list[str]:
    if not revisions._linked(conn):
        return []
    return [row[0] for row in conn.execute("SELECT recipe_id FROM project_patterns WHERE project_id=? ORDER BY added_at, id", (project_id,))]


def _view(project, link) -> dict:
    """The project as the pinned readers see it, with this link's version in place of its own."""
    return {"id": project["id"], "user_id": project["user_id"], "recipe_id": link["recipe_id"], "revision_id": link["revision_id"]}


def described(conn, project, link) -> dict:
    revision = conn.execute("SELECT number, title FROM pattern_revisions WHERE id=?", (link["revision_id"],)).fetchone()
    has = visibility.has_pattern(conn, link["recipe_id"], {"id": project["user_id"]})
    deleted = conn.execute("SELECT deleted_at IS NOT NULL FROM recipes WHERE id=?", (link["recipe_id"],)).fetchone()[0]
    answer = {"id": link["id"], "recipe_id": link["recipe_id"], "revision_id": link["revision_id"], "number": revision["number"],
              "title": revision["title"], "added_at": link["added_at"], "pattern_deleted": bool(deleted)}
    if has:   # like a project's own: how new the pattern is now, only for whoever still has it
        answer["latest_number"] = conn.execute("SELECT MAX(number) FROM pattern_revisions WHERE recipe_id=?", (link["recipe_id"],)).fetchone()[0]
    return answer


def of_project(conn, project) -> list[dict]:
    if not revisions._linked(conn):
        return []
    rows = conn.execute("SELECT * FROM project_patterns WHERE project_id=? ORDER BY added_at, id", (project["id"],)).fetchall()
    return [described(conn, project, row) for row in rows]


def _link(conn, project, pattern_id: str):
    row = conn.execute("SELECT * FROM project_patterns WHERE id=? AND project_id=?", (pattern_id, project["id"])).fetchone()
    if not row:
        fail(404, "project_pattern_not_found", "This pattern is not in this project")
    return row


def place(conn, pattern_id: str) -> dict:
    """Where the person is in it. Nothing saved yet is the beginning: reading writes nothing."""
    from app.native import places

    row = conn.execute(f"SELECT {', '.join(PLACE)}, revision FROM project_pattern_positions WHERE pattern_id=?", (pattern_id,)).fetchone()
    found = dict(row) if row else {**_BLANK, "revision": 0}
    return {**found, "native": places.read(found["native"]), "chart": places.read(found["chart"])}


# ── Routes ───────────────────────────────────────────────────────────────────

def add_pattern(project_id: str, response: Response, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: recipe_id, and revision_id to add one saved version of it (omit it to add the pattern as it is now).
    201 with the new link, or 200 with the one that is there already.

    The same project and pattern always give the one link, so a second press or a retried request after a lost answer
    finds it, even if the pattern was changed or deleted since. A link keeps its version: asking for another version of
    a pattern the project has already is a 409 that names the version it has, and changes nothing. Only a new link
    needs the pattern itself: one's own and confirmed, ready, with its files, or with the version named, which must be a
    version of exactly that pattern. It is checked once more in the write transaction that adds it.
    """
    service._fields(data, {"recipe_id", "revision_id"})
    recipe_id = service._text(data.get("recipe_id"), "recipe_id", 200, required=True)
    wanted = data.get("revision_id")
    wanted = None if wanted is None else service._text(wanted, "revision_id", 64, required=True)

    def existing(conn):
        project = service._own(conn, project_id, current_user)
        row = conn.execute("SELECT * FROM project_patterns WHERE project_id=? AND recipe_id=?", (project_id, recipe_id)).fetchone()
        if row:
            if wanted is not None and row["revision_id"] != wanted:
                fail(409, "pattern_added_other_version", "This project has another version of this pattern",
                     project_id=project_id, pattern_id=row["id"], revision_id=row["revision_id"])
            return project, row
        if project["recipe_id"] == recipe_id:
            fail(409, "pattern_is_primary", "This is the project's own pattern", project_id=project_id)
        return project, None

    with database() as conn:
        project, row = existing(conn)
        if row:
            return {"pattern": described(conn, project, row), "created": False}

    def insert(conn, revision):
        """In the write transaction: the link there already, if another request added it meanwhile, or a new one.
        `revision(conn)` names the version to pin. It is asked only for a new link, after that check, so that a request
        that finds the link records no version and checks no pattern."""
        project, row = existing(conn)
        if row:
            return row["id"], False
        link_id = str(uuid.uuid4())
        conn.execute("INSERT INTO project_patterns (id, project_id, recipe_id, revision_id, added_at) VALUES (?,?,?,?,?)",
                     (link_id, project_id, recipe_id, revision(conn), now()))
        conn.execute("UPDATE project_sessions SET updated_at=? WHERE id=?", (now(), project_id))
        return link_id, True

    def named(conn):
        service._require_pattern(conn, recipe_id, current_user)   # one's own, confirmed: never the chooser's word
        if not conn.execute("SELECT 1 FROM pattern_revisions WHERE id=? AND recipe_id=?", (wanted, recipe_id)).fetchone():
            fail(404, "revision_not_found", "Pattern revision not found")
        return wanted

    if wanted is None:
        with SOURCE_LOCK:   # held again by the capture: a link added meanwhile is found before the pattern is read
            with database() as conn:
                row = existing(conn)[1]
            if row:
                link_id, created = row["id"], False
            else:
                link_id, created = service._capture(recipe_id, current_user, lambda conn, source: insert(
                    conn, lambda conn: revisions.record(conn, source, user_id=current_user["id"])))
    else:
        with database(write=True) as conn:
            link_id, created = insert(conn, named)
    response.status_code = 201 if created else 200
    with database() as conn:
        project = service._own(conn, project_id, current_user)
        return {"pattern": described(conn, project, _link(conn, project, link_id)), "created": created}


def get_pattern(project_id: str, pattern_id: str, current_user: dict = Depends(get_current_user)):
    """The pinned version of one added pattern, as the project's own is given, and the place in it."""
    with database() as conn:
        project = service._own(conn, project_id, current_user)
        link = _link(conn, project, pattern_id)
        return {"pattern": described(conn, project, link), "revision": service._revision(conn, _view(project, link)),
                "position": place(conn, pattern_id)}


def pattern_asset(project_id: str, pattern_id: str, asset_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        project = service._own(conn, project_id, current_user)
        from app.sharing import access
        access.member_now(conn, current_user)
        row = service.pinned_file(conn, _link(conn, project, pattern_id)["revision_id"], asset_id)
    return service.send_pinned(row, request)


def render_pattern_pages(project_id: str, pattern_id: str, current_user: dict = Depends(get_current_user)):
    with SOURCE_LOCK:
        with database() as conn:
            project = service._own(conn, project_id, current_user)
            revision_id = _link(conn, project, pattern_id)["revision_id"]
        service.render_pinned(revision_id)
    return get_pattern(project_id, pattern_id, current_user)


def save_pattern_position(project_id: str, pattern_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Like the project's own place, on top of the version last seen, but in this link's version and with no step in it."""
    from app.native import places
    from app.sharing import access

    service._fields(data, {"base_revision", *PLACE})
    if data.get("source", "") not in ("", "pdf", "images", "text"):
        fail(400, "invalid_request", "source must be pdf, images or text")
    base = data.get("base_revision", "")
    if base is not None:
        service._integer(base, "base_revision", 0, 2**53)
    values = {
        "source": data.get("source", ""),
        "page": service._integer(data.get("page", 0), "page", 0, 9999),
        "page_offset": round(service._number(data.get("page_offset", 0), "page_offset", 0, 1), 4),
        "scroll_y": service._integer(data.get("scroll_y", 0), "scroll_y", 0, 2**31),
        "zoom": round(service._number(data.get("zoom", 1), "zoom", 0.5, 4), 3),
        "section": service._text(data.get("section", ""), "section", 120),
    }
    with database(write=True) as conn:
        project = service._own(conn, project_id, current_user)
        access.member_now(conn, current_user)
        link = _link(conn, project, pattern_id)
        view = _view(project, link)
        if "native" in data:
            values["native"] = places.read(service.checked_place(conn, view, data["native"], "position"))
        if "chart" in data:
            values["chart"] = places.read(service.checked_chart_place(conn, view, data["chart"], "position"))
        current = place(conn, pattern_id)
        if all(current[key] == value for key, value in values.items()):
            return current   # already saved, for example by a retry whose answer was lost
        if base != current["revision"] and (base is not None or {key: current[key] for key in PLACE} != _BLANK):
            fail(409, "stale", "A newer version was saved somewhere else", current=current)
        stored = {**{key: current[key] for key in PLACE}, **values}
        conn.execute(f"INSERT INTO project_pattern_positions (pattern_id, {', '.join(PLACE)}, revision) VALUES (?{', ?' * len(PLACE)}, 1) "
                     f"ON CONFLICT(pattern_id) DO UPDATE SET {', '.join(f'{key}=excluded.{key}' for key in PLACE)}, revision=revision+1",
                     (pattern_id, *(service._STORED(stored[key]) for key in PLACE)))
        conn.execute("UPDATE project_sessions SET updated_at=? WHERE id=?", (now(), project_id))
        return place(conn, pattern_id)


def remove_pattern(project_id: str, pattern_id: str, current_user: dict = Depends(get_current_user)):
    """Take it out of the project, with its place. The pattern stays in the library; a deleted one that only this link
    still held goes now, with files that nothing else uses."""
    with SOURCE_LOCK:
        with database(write=True) as conn:
            project = service._own(conn, project_id, current_user)
            link = _link(conn, project, pattern_id)
            conn.execute("DELETE FROM project_patterns WHERE id=?", (pattern_id,))
            conn.execute("UPDATE project_sessions SET updated_at=? WHERE id=?", (now(), project_id))
            stored = revisions.forget_deleted_pattern(conn, link["recipe_id"])
        with database(write=True) as conn:
            revisions.discard_unused(conn, stored)
    return {"removed": pattern_id}
