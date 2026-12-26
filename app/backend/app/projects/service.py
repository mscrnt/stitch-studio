"""Project instances and their progress.

Every function here is owner-only: the owner is the signed-in user, and anyone
else, administrators included, gets the same 404 as for an unknown project.
The older /api/recipes/{id}/sessions routes follow the same rule.
"""
import hashlib
import json
import math
import re
import sqlite3
import uuid

from fastapi import Body, Depends, HTTPException, Request, Response

from app.auth.service import get_current_user
from app.core import visibility
from app.core.foundation import _log_user_action
from app.core.database import database
from app.db.versions.v0001_projects import (
    MAX_VALUE, STANDARD_COUNTERS, add_progress, fill_progress, has_progress, read_tools,
)
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, fail, now

OPEN_STATUSES = ("planned", "active", "paused")
ENDED_STATUSES = ("completed", "abandoned", "frogged")
MAX_NAME = 200
MAX_NOTES = 100_000
MAX_EXTRA_COUNTERS = 50
HISTORY = 25   # how many earlier changes a device can undo or redo without a connection
_EVENT_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
_COUNTER_KEY = re.compile(r"extra-[A-Za-z0-9-]{8,64}")


# ── Input checks ─────────────────────────────────────────────────────────────

def _fields(data, allowed: set[str]) -> dict:
    if not isinstance(data, dict):
        fail(400, "invalid_request", "Expected a JSON object")
    unknown = sorted(set(data) - allowed)
    if unknown:
        fail(400, "invalid_request", f"Unknown field: {', '.join(unknown)[:200]}")
    return data


def _integer(value, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        fail(400, "invalid_request", f"{name} must be a whole number from {low} to {high}")
    return value


def _number(value, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not low <= value <= high:
        fail(400, "invalid_request", f"{name} must be a number from {low} to {high}")
    return float(value)


def _text(value, name: str, limit: int, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        fail(400, "invalid_request", f"{name} must be text of at most {limit} characters")
    return value


def _identifier(value, name: str, pattern=_EVENT_ID) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        fail(400, "invalid_request", f"{name} is not a valid identifier")
    return value


# ── Reading ──────────────────────────────────────────────────────────────────

def _own(conn, project_id: str, user: dict) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM project_sessions WHERE id=? AND user_id=?", (project_id, user["id"])).fetchone()
    if not row:
        fail(404, "project_not_found", "Project not found")
    return row


def _counters(conn, project_id: str) -> dict:
    """Current values, plus the changes each counter could undo or redo, next one first."""
    items = []
    for row in conn.execute("SELECT key, label, value FROM project_counters WHERE project_id=? AND hidden=0 "
                            "ORDER BY position, key", (project_id,)).fetchall():
        undo, redo = _undo_targets(conn, project_id, row["key"]), _redo_targets(conn, project_id, row["key"])
        items.append({**dict(row), "undo": undo[0]["id"] if undo else None, "redo": redo[0]["id"] if redo else None,
                      "history": {"undo": undo, "redo": redo}})
    revision = conn.execute("SELECT counter_revision FROM project_sessions WHERE id=?", (project_id,)).fetchone()[0]
    return {"revision": revision, "items": items}


def _is_applied(conn, project_id: str, event_id: str) -> bool:
    last = conn.execute("SELECT kind FROM project_counter_events WHERE project_id=? AND target_event_id=? "
                        "ORDER BY id DESC LIMIT 1", (project_id, event_id)).fetchone()
    return last is None or last["kind"] == "redo"


def _undo_targets(conn, project_id: str, key: str, limit: int = HISTORY) -> list[dict]:
    """Changes that still count, newest first."""
    return [dict(row) for row in conn.execute("""
        SELECT change.event_id AS id, change.delta FROM project_counter_events change
        WHERE change.project_id=? AND change.counter_key=? AND change.kind='delta'
          AND COALESCE((SELECT later.kind FROM project_counter_events later
                        WHERE later.project_id=change.project_id AND later.target_event_id=change.event_id
                        ORDER BY later.id DESC LIMIT 1), 'redo') = 'redo'
        ORDER BY change.id DESC LIMIT ?""", (project_id, key, limit))]


def _redo_targets(conn, project_id: str, key: str, limit: int = HISTORY) -> list[dict]:
    """Undone changes, most recently undone first, unless counting has continued since."""
    return [dict(row) for row in conn.execute("""
        SELECT undo.target_event_id AS id, -undo.delta AS delta FROM project_counter_events undo
        WHERE undo.project_id=? AND undo.counter_key=? AND undo.kind='undo'
          AND NOT EXISTS (SELECT 1 FROM project_counter_events later
                          WHERE later.project_id=undo.project_id AND later.target_event_id=undo.target_event_id
                            AND later.id > undo.id)
          AND NOT EXISTS (SELECT 1 FROM project_counter_events change
                          WHERE change.project_id=undo.project_id AND change.counter_key=undo.counter_key
                            AND change.kind='delta' AND change.id > undo.id)
        ORDER BY undo.id DESC LIMIT ?""", (project_id, key, limit))]


def _notes(conn, project_id: str) -> dict:
    return dict(conn.execute("SELECT body, revision FROM project_notes WHERE project_id=?", (project_id,)).fetchone())


def _position(conn, project_id: str) -> dict:
    from app.native import places

    row = dict(conn.execute("SELECT source, page, page_offset, scroll_y, zoom, section, cue, native, chart, revision "
                            "FROM project_positions WHERE project_id=?", (project_id,)).fetchone())
    return {**row, "native": places.read(row["native"]), "chart": places.read(row["chart"])}


def _legacy_tools(conn, project) -> dict | None:
    """Old shared counts and notes that no project has claimed yet."""
    row = conn.execute("""SELECT tools.data_json FROM project_legacy_state state
                          JOIN recipe_knitting_tools tools
                            ON tools.recipe_id=state.recipe_id AND tools.user_id=state.user_id
                          WHERE state.recipe_id=? AND state.user_id=? AND state.status='unassigned'""",
                       (project["recipe_id"], project["user_id"])).fetchone()
    tools = read_tools(row["data_json"]) if row else None
    return tools if tools and has_progress(tools) else None


def _is_untouched(conn, project) -> bool:
    return project["counter_revision"] == 0 and not _notes(conn, project["id"])["body"].strip() \
        and not conn.execute("SELECT 1 FROM project_counters WHERE project_id=? AND initial_value>0",
                             (project["id"],)).fetchone()


def _revision(conn, project) -> dict:
    """latest_number is the pattern's, and only for whoever has the pattern."""
    revision_id = project["revision_id"]
    row = conn.execute("""SELECT id, recipe_id, number, title, description, file_type, origin, captured_at, facts_json,
                          CASE WHEN ? THEN (SELECT MAX(number) FROM pattern_revisions WHERE recipe_id=r.recipe_id) ELSE number END AS latest_number
                          FROM pattern_revisions r WHERE id=?""",
                       (visibility.has_pattern(conn, project["recipe_id"], {"id": project["user_id"]}), revision_id)).fetchone()
    assets = revisions.assets_of(conn, revision_id)

    def public(asset):
        return {key: asset[key] for key in ("id", "filename", "media_type", "sha256", "size")} \
            | {"available": revisions.is_present(asset)}

    sources = []
    pdf = next((item for item in assets if item["role"] == "pdf"), None)
    if pdf:
        sources.append({"source": "pdf", "original": public(pdf),
                        "pages": [public(item) for item in assets if item["role"] == "page"]})
    images = [public(item) for item in assets if item["role"] == "image"]
    if images:
        sources.append({"source": "images", "original": None, "pages": images})
    facts = json.loads(row["facts_json"])
    text = next((item for item in assets if item["role"] == "text"), None)
    if text:
        sources.append({"source": "text", "original": public(text), "pages": [], **facts["text"]})
    return {**{key: row[key] for key in row.keys() if key != "facts_json"}, "sources": sources, "details": facts.get("details", {}),
            "symbols_missing": bool(pdf) and _symbols_missing(conn, row, assets, pdf), "native": _native(conn, revision_id, assets, public),
            "charts": _charts(conn, revision_id, assets, public, project["user_id"])}


NATIVE_FILE = "native-"   # + its hash: the approved written pattern among the files of a project (ADR-031)
CHART_FILE, CHART_PREVIEW = "chart-", "chart-preview-"


def _charts(conn, revision_id, assets, public, user_id):
    from app.charts import service as charts

    result = []
    rows = charts.charts_of(conn, revision_id)
    if rows:
        from app.sharing import access
        access.member_now(conn, {"id": user_id})
    for row in rows:
        source = next((asset for asset in assets if asset["role"] in ("pdf", "image", "source", "text")
                       and asset["sha256"] == row["file_sha256"] and asset["size"] == row["file_size"]
                       and asset["media_type"] == row["media_type"]), None)
        def file(prefix, sha, size, name, media):
            return {"id": prefix + sha, "sha256": sha, "size": size, "filename": name, "media_type": media,
                    "available": revisions.is_present({"sha256": sha, "size": size})}
        name = 'chart.stitch-chart-transfer.json' if row['kind'] == 'received' else 'chart.stitch-chart.json'
        result.append({**charts.described(row), "file": file(CHART_FILE, row["chart_sha256"], row["chart_size"], name, "application/json"),
                       "preview": file(CHART_PREVIEW, row["preview_sha256"], row["preview_size"], "chart-source.png", "image/png"),
                       "source": public(source) if source else None})
    return result


def _native(conn, revision_id: str, assets: list[dict], public) -> dict | None:
    """The approved written pattern of this revision, if it has one, as a file of the project, and the file it was read from.

    The source is the file of this revision with the hash that the document was read from: the one picked for reading, which
    may be another PDF than the one whose pages are pictured. The pictures belong to it only if it is that PDF (`previews`).
    """
    from app.native import service as native

    row = native.native_of(conn, revision_id)
    if not row:
        return None
    present = revisions.is_present({"sha256": row["native_sha256"], "size": row["native_size"]})
    name = "pattern.stitch-native.json" if row["kind"] == "approved" else "pattern.stitch-native-transfer.json"
    file = {"id": NATIVE_FILE + row["native_sha256"], "filename": name, "media_type": "application/json",
            "sha256": row["native_sha256"], "size": row["native_size"], "available": present}
    rank = {"pdf": 0, "text": 1, "source": 2}   # the same bytes may be there twice: as the file shown and as the upload
    found = sorted((item for item in assets if item["sha256"] == row["file_sha256"] and item["role"] in rank), key=lambda item: rank[item["role"]])
    source = found[0] if found else None
    from app.native import transfers

    from app.recipes import authoring
    return {**authoring.presentation(conn,revision_id), "schema": transfers.schema_of(row), "version": row.get('format_version',1), "sha256": row["native_sha256"], "size": row["native_size"], "advisory": row["advisory"],
            "approved_at": row["approved_at"], "received_at": row["received_at"], "source_number": row["source_number"], "file": file,
            "source": {"file": public(source) if source else None, "role": source["role"] if source else None,
                       "sha256": row["file_sha256"], "previews": any(item["role"] == "pdf" for item in found)}}


def _symbols_missing(conn, revision, assets: list[dict], pdf: dict) -> bool:
    """Pages drawn before this server had the fonts for ZapfDingbats lack some marks. A revision keeps its pages, so say so."""
    from app.recipes import texts

    since = conn.execute("SELECT applied_at FROM schema_migrations WHERE version=4").fetchone()
    return any(item["role"] == "page" for item in assets) and bool(since) and revision["captured_at"] < since["applied_at"] \
        and texts.uses_dingbats(conn, pdf["sha256"])


def _summary(conn, project) -> dict:
    from app.projects import linked, records

    revision = conn.execute("""SELECT r.number, r.title,
        (SELECT a.id FROM pattern_revision_assets a WHERE a.revision_id=r.id AND a.role='thumbnail') AS thumbnail
        FROM pattern_revisions r WHERE r.id=?""", (project["revision_id"],)).fetchone()
    position = _position(conn, project["id"])
    return {
        **{key: project[key] for key in ("id", "name", "status", "version", "recipe_id", "revision_id", "started_at",
                                         "finished_at", "created_at", "updated_at")},
        # False: from the time when patterns were shared. The pattern is somebody else's now, or gone; this project keeps its revision.
        "pattern_available": visibility.has_pattern(conn, project["recipe_id"], {"id": project["user_id"]}),
        "pattern_title": revision["title"], "revision_number": revision["number"],
        "thumbnail_asset_id": revision["thumbnail"], "section": position["section"], "page": position["page"],
        "counters": [dict(row) for row in conn.execute(
            "SELECT key, label, value FROM project_counters WHERE project_id=? AND hidden=0 ORDER BY position, key",
            (project["id"],))],
        "parts": records.parts_done(conn, project["id"]),
        # ST-160: its own pattern first, then those added to it. Only this person's own project, so nobody else's ids.
        "pattern_ids": [project["recipe_id"], *linked.recipe_ids(conn, project["id"])],
    }


def _detail(conn, project_id: str, user: dict) -> dict:
    from app.projects import linked, records

    project = _own(conn, project_id, user)
    return {
        **_summary(conn, project),
        "revision": _revision(conn, project),
        "counters": _counters(conn, project_id), "notes": _notes(conn, project_id),
        "position": _position(conn, project_id), "records": records.state(conn, project_id),
        "earlier_progress": bool(_is_untouched(conn, project) and _legacy_tools(conn, project)),
        "patterns": linked.of_project(conn, project),   # ST-160: added beside its own, each pinned
    }


def list_projects(status: str = "", recipe_id: str = "", current_user: dict = Depends(get_current_user)):
    wanted = [item for item in status.split(",") if item]
    if set(wanted) - {*OPEN_STATUSES, *ENDED_STATUSES}:
        fail(400, "invalid_request", "Unknown project status")
    where, params = "user_id=?", [current_user["id"]]
    if wanted:
        where += f" AND status IN ({','.join('?' * len(wanted))})"
        params += wanted
    if recipe_id:
        where += " AND recipe_id=?"
        params.append(recipe_id)
    with database() as conn:
        rows = conn.execute(f"SELECT * FROM project_sessions WHERE {where} ORDER BY updated_at DESC, id", params).fetchall()
        return {"projects": [_summary(conn, row) for row in rows]}


def get_project(project_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return _detail(conn, project_id, current_user)


def get_project_asset(project_id: str, asset_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        project = _own(conn, project_id, current_user)
        from app.sharing import access
        access.member_now(conn, current_user)
        row = pinned_file(conn, project["revision_id"], asset_id)
    return send_pinned(row, request)


def pinned_file(conn, revision_id: str, asset_id: str):
    """A file of exactly this pinned revision, or None: one of its assets, or its approved written pattern or charts."""
    row = conn.execute("SELECT * FROM pattern_revision_assets WHERE id=? AND revision_id=?", (asset_id, revision_id)).fetchone()
    if not row and asset_id.startswith(NATIVE_FILE):   # the approved written pattern of exactly this revision
        from app.native import service as native

        found = native.native_of(conn, revision_id)
        if found and asset_id == NATIVE_FILE + found["native_sha256"]:
            row = {"sha256": found["native_sha256"], "size": found["native_size"], "media_type": "application/json"}
    if not row and asset_id.startswith(CHART_FILE):
        from app.charts import service as charts
        for chart in charts.charts_of(conn, revision_id):
            if asset_id == CHART_FILE + chart["chart_sha256"]:
                row = {"sha256": chart["chart_sha256"], "size": chart["chart_size"], "media_type": "application/json"}
            elif asset_id == CHART_PREVIEW + chart["preview_sha256"]:
                row = {"sha256": chart["preview_sha256"], "size": chart["preview_size"], "media_type": "image/png"}
    return row


def send_pinned(row, request: Request):
    if not row:
        fail(404, "asset_not_found", "File not found in this project")
    # ST-196: a pinned picture the app made or keeps (a page, a picture, a thumbnail, a chart's preview, which has no
    # role) is kept by the browser for a day without asking again: a pinned file never changes (its row by trigger, the
    # others by their SHA-256 in the address). A file exactly as it arrived ('source') is not. As with shared pictures
    # (sharing/received.py), a project deleted or an account stopped reaches a browser that kept them by the next day.
    # A sign-out that reaches the server over HTTPS also asks the browser to clear them (auth.service.logout); over
    # plain HTTP, offline or when a session runs out, they stay until the day is over. Everything else is asked for
    # again every time, which the ETag makes a fast 304.
    found = dict(row)
    kept = str(found["media_type"]).startswith("image/") and found.get("role") in (None, "image", "page", "thumbnail")
    headers = {"ETag": f'"{found["sha256"]}"', "Cache-Control": "private, max-age=86400" if kept else "private, no-cache"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(revisions.read_asset(found), media_type=found["media_type"], headers=headers)


# ── Creating and changing projects ───────────────────────────────────────────

def _free_name(conn, user_id: str, title: str) -> str:
    taken = {row[0] for row in conn.execute("SELECT name FROM project_sessions WHERE user_id=?", (user_id,))}
    title, number = title[:MAX_NAME - 8], 1
    name = title
    while name in taken:
        number += 1
        name = f"{title} ({number})"
    return name


def _require_pattern(conn, recipe_id: str, user: dict) -> sqlite3.Row:
    visibility.require_confirmed(conn, [recipe_id], user)
    return conn.execute("SELECT id, title FROM recipes WHERE id=?", (recipe_id,)).fetchone()


def _capture(recipe_id: str, user: dict, use):
    """Snapshot the current pattern files, then record them and whatever `use` adds in one transaction."""
    with SOURCE_LOCK:
        with database() as conn:
            _require_pattern(conn, recipe_id, user)
            source = revisions.read_source(conn, recipe_id)
        if not source["assets"]:
            fail(409, "pattern_files_missing", "This pattern has no files to work from")
        with database(write=True) as conn:
            return use(conn, source)


def start(user: dict, recipe_id: str, revision_id: str | None = None, name: str = "", status: str = "active",
          creation_key: str | None = None, yarn_id: str | None = None, yarn_colour_id: str | None = None) -> str:
    """Create a project and return its id. Never touches inventory."""
    def existing(conn):
        if not creation_key:
            return None
        row = conn.execute("SELECT id, recipe_id FROM project_sessions WHERE user_id=? AND creation_key=?",
                           (user["id"], creation_key)).fetchone()
        if row and row["recipe_id"] != recipe_id:
            fail(409, "creation_key_reused", "This request was already used for another project")
        return row["id"] if row else None

    def insert(conn, revision):
        found = existing(conn)
        if found:
            return found
        recipe = _require_pattern(conn, recipe_id, user)
        if yarn_colour_id and not yarn_id:
            raise HTTPException(status_code=400, detail="yarn_id required when yarn_colour_id is set")
        if yarn_id and not visibility.yarn(conn, user, yarn_id):
            raise HTTPException(status_code=400, detail="Yarn not found")
        if yarn_colour_id and not visibility.yarn_colour(conn, user, yarn_id, yarn_colour_id):
            raise HTTPException(status_code=400, detail="Yarn colour not found")
        project_id, stamp = str(uuid.uuid4()), now()
        conn.execute(
            "INSERT INTO project_sessions (id, recipe_id, user_id, username, started_at, yarn_id, yarn_colour_id, name, "
            "status, revision_id, created_at, updated_at, creation_key) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project_id, recipe_id, user["id"], user["username"], stamp, yarn_id, yarn_colour_id,
             name.strip() or _free_name(conn, user["id"], recipe["title"]), status, revision, stamp, stamp, creation_key))
        add_progress(conn, project_id)
        _log_user_action(conn, user, "project_started", recipe_id=recipe_id, recipe_title=recipe["title"],
                         metadata={"session_id": project_id})
        return project_id

    with database() as conn:   # a retried request needs no second copy of the files
        found = existing(conn)
    if found:
        return found
    if revision_id is None:
        return _capture(recipe_id, user, lambda conn, source: insert(
            conn, revisions.record(conn, source, user_id=user["id"])))
    with database(write=True) as conn:
        if not conn.execute("SELECT 1 FROM pattern_revisions WHERE id=? AND recipe_id=?",
                            (revision_id, recipe_id)).fetchone():
            fail(404, "revision_not_found", "Pattern revision not found")
        return insert(conn, revision_id)


def create_project(data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: recipe_id, revision_id (omit to capture the pattern as it is now), name, status, creation_key."""
    _fields(data, {"recipe_id", "revision_id", "name", "status", "creation_key"})
    status = data.get("status", "active")
    if status not in ("planned", "active"):
        fail(400, "invalid_request", "A new project is either planned or active")
    revision_id, creation_key = data.get("revision_id"), data.get("creation_key")
    recipe_id = _text(data.get("recipe_id"), "recipe_id", 200, required=True)
    with database() as conn:
        visibility.require_confirmed(conn, [recipe_id], current_user)
    project_id = start(
        current_user, recipe_id,
        revision_id=None if revision_id is None else _text(revision_id, "revision_id", 64),
        name=_text(data.get("name", ""), "name", MAX_NAME), status=status,
        creation_key=None if creation_key is None else _identifier(creation_key, "creation_key"))
    return get_project(project_id, current_user)


def update_project(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Rename or change status. The pinned revision cannot be changed."""
    _fields(data, {"version", "name", "status"})
    version = _integer(data.get("version"), "version", 1, 2**53)
    with database(write=True) as conn:
        project = _own(conn, project_id, current_user)
        name = _text(data.get("name", project["name"]), "name", MAX_NAME, required=True).strip()
        status = data.get("status", project["status"])
        if status not in (*OPEN_STATUSES, *ENDED_STATUSES):
            fail(400, "invalid_request", "Unknown project status")
        if (name, status) != (project["name"], project["status"]):
            if version != project["version"]:
                fail(409, "stale", "This project was changed somewhere else", current=_summary(conn, project))
            stamp = now()
            finished = (project["finished_at"] or stamp) if status in ENDED_STATUSES else None
            started = stamp if (project["status"], status) == ("planned", "active") else project["started_at"]
            conn.execute("UPDATE project_sessions SET name=?, status=?, finished_at=?, started_at=?, updated_at=?, "
                         "version=version+1 WHERE id=?", (name, status, finished, started, stamp, project_id))
            action = "project_finished" if status == "completed" != project["status"] else "project_session_updated"
            title = conn.execute("SELECT title FROM pattern_revisions WHERE id=?", (project["revision_id"],)).fetchone()["title"]
            _log_user_action(conn, current_user, action, recipe_id=project["recipe_id"], recipe_title=title,
                             metadata={"session_id": project_id, "status": status})
        return _detail(conn, project_id, current_user)


def delete_project(project_id: str, current_user: dict = Depends(get_current_user)):
    """The project with its counts, notes, parts, times and photos. Stock that it used stays used; what it held is free again."""
    from app.projects import photos

    with SOURCE_LOCK:
        with database(write=True) as conn:
            project = _own(conn, project_id, current_user)
            title = conn.execute("SELECT title FROM pattern_revisions WHERE id=?", (project["revision_id"],)).fetchone()["title"]
            stored = photos.hashes_of(conn, [project_id]) + delete_rows(conn, [project])
            _log_user_action(conn, current_user, "project_session_deleted", recipe_id=project["recipe_id"], recipe_title=title,
                             metadata={"session_id": project_id})
        with database(write=True) as conn:
            revisions.discard_unused(conn, stored)
    return {"deleted": project_id}


def delete_rows(conn, projects: list) -> list[str]:
    """Rows with id and recipe_id. Returns hashes for discard_unused() after the commit, without those of photos. Hold SOURCE_LOCK.

    The patterns added to them (ST-160) go with them: their recipes are read before the rows cascade away, so a deleted
    pattern that only they still held goes too."""
    recipes = {project["recipe_id"] for project in projects}
    if revisions._linked(conn):
        for project in projects:
            recipes.update(row[0] for row in conn.execute("SELECT recipe_id FROM project_patterns WHERE project_id=?", (project["id"],)))
    for project in projects:
        conn.execute("DELETE FROM project_feedback WHERE session_id=?", (project["id"],))
        conn.execute("UPDATE inventory_log SET session_id=NULL WHERE session_id=?", (project["id"],))
        conn.execute("DELETE FROM project_sessions WHERE id=?", (project["id"],))
    return [item for recipe_id in sorted(recipes) for item in revisions.forget_deleted_pattern(conn, recipe_id)]


def render_project_pages(project_id: str, current_user: dict = Depends(get_current_user)):
    """Create page images for a pinned PDF that was captured before it had any."""
    with SOURCE_LOCK:
        with database() as conn:
            revision_id = _own(conn, project_id, current_user)["revision_id"]
        render_pinned(revision_id)
    return get_project(project_id, current_user)


def render_pinned(revision_id: str) -> None:
    """Page images for a pinned PDF that has none yet. Hold SOURCE_LOCK; the caller checked whose revision it is."""
    with database() as conn:
        assets = revisions.assets_of(conn, revision_id)
    pdf = next((item for item in assets if item["role"] == "pdf"), None)
    if pdf and not any(item["role"] == "page" for item in assets):
        pages = revisions.render_pages(pdf)
        if not pages:
            fail(422, "pages_unavailable", "This PDF could not be shown as pages. Open the original file instead.")
        with database(write=True) as conn:
            revisions.add_pages(conn, revision_id, lambda: pages)


def adopt_earlier_progress(project_id: str, current_user: dict = Depends(get_current_user)):
    """Give unassigned counts and notes from before the upgrade to this new project, once."""
    with database(write=True) as conn:
        project = _own(conn, project_id, current_user)
        tools = _legacy_tools(conn, project)
        if not tools:
            fail(409, "nothing_to_adopt", "There are no earlier counts or notes waiting for a project")
        if not _is_untouched(conn, project):
            fail(409, "project_in_use", "This project already has its own counts or notes")
        fill_progress(conn, project_id, tools)
        conn.execute("UPDATE project_sessions SET counter_revision=counter_revision+1, updated_at=? WHERE id=?",
                     (now(), project_id))
        conn.execute("UPDATE project_legacy_state SET status='adopted', project_id=? WHERE recipe_id=? AND user_id=?",
                     (project_id, project["recipe_id"], current_user["id"]))
        return _detail(conn, project_id, current_user)


# ── Pattern revisions ────────────────────────────────────────────────────────

# Not who captured one: starting a project does that, and projects are private.
_REVISIONS = """SELECT r.id, r.number, r.title, r.origin, r.captured_at,
    EXISTS (SELECT 1 FROM pattern_revision_assets a WHERE a.revision_id=r.id AND a.role='text') AS has_text
    FROM pattern_revisions r """


def _with_native(conn, row) -> dict:
    """A revision that approval made says so: which version it was read from, and when it was approved (since v0018)."""
    from app.native import transfers

    found = transfers.native_of(conn, row["id"])
    from app.recipes import authoring
    native = {**authoring.presentation(conn,row['id']), "source_number": found["source_number"], "approved_at": found["approved_at"], "received_at": found["received_at"],
              "advisory": found["advisory"], "sha256": found["native_sha256"], "size": found["native_size"], "schema": transfers.schema_of(found)} if found else None
    from app.charts import service as charts
    count = len(charts.charts_of(conn, row['id']))
    return {**dict(row), "native": native, "charts": count}


def list_revisions(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """Saved revisions, newest first, and which one matches the pattern right now."""
    with SOURCE_LOCK, database() as conn:
        _require_pattern(conn, recipe_id, current_user)
        current = revisions.current_revision(conn, revisions.read_source(conn, recipe_id))
        rows = conn.execute(_REVISIONS + "WHERE r.recipe_id=? ORDER BY number DESC", (recipe_id,)).fetchall()
        return {"current_revision_id": current, "revisions": [_with_native(conn, row) for row in rows]}


def capture_revision(recipe_id: str, current_user: dict = Depends(get_current_user)):
    def save(conn, source):
        row = conn.execute(_REVISIONS + "WHERE r.id=?", (revisions.record(conn, source, user_id=current_user["id"]),)).fetchone()
        return _with_native(conn, row)
    return _capture(recipe_id, current_user, save)


# ── Counters ─────────────────────────────────────────────────────────────────

def add_counter_event(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Apply one change exactly once.

    {"event_id", "kind": "delta", "counter", "delta"} or
    {"event_id", "kind": "undo" | "redo", "target_event_id"}.
    Repeating a request is safe; reusing its event_id for anything else is a conflict.
    """
    _fields(data, {"event_id", "kind", "counter", "delta", "target_event_id"})
    event_id, kind = _identifier(data.get("event_id"), "event_id"), data.get("kind")
    if kind == "delta":
        _fields(data, {"event_id", "kind", "counter", "delta"})
        request = {"kind": kind, "counter": _text(data.get("counter"), "counter", 80, required=True),
                   "delta": _integer(data.get("delta"), "delta", -MAX_VALUE, MAX_VALUE)}
        if request["delta"] == 0:
            fail(400, "invalid_request", "delta must not be 0")
    elif kind in ("undo", "redo"):
        _fields(data, {"event_id", "kind", "target_event_id"})
        request = {"kind": kind, "target_event_id": _identifier(data.get("target_event_id"), "target_event_id")}
    else:
        fail(400, "invalid_request", "kind must be delta, undo or redo")
    fingerprint = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()

    with database(write=True) as conn:
        project = _own(conn, project_id, current_user)

        def conflict(code, message):
            fail(409, code, message, current=_counters(conn, project_id))

        def find(wanted):
            return conn.execute("SELECT * FROM project_counter_events WHERE project_id=? AND user_id=? AND event_id=?",
                                (project_id, current_user["id"], wanted)).fetchone()

        seen = find(event_id)
        if seen:
            if seen["fingerprint"] != fingerprint:
                conflict("event_id_reused", "This event id was already used for a different change")
            return {"replayed": True, "applied_revision": seen["revision"], "counters": _counters(conn, project_id)}
        if project["status"] in ENDED_STATUSES:
            conflict("project_ended", "Reopen this project before counting")

        if kind == "delta":
            key, change, target = request["counter"], request["delta"], None
        else:
            target = request["target_event_id"]
            original = find(target)
            if not original or original["kind"] != "delta":
                conflict(f"not_{kind}able", "That change does not exist in this project")
            key = original["counter_key"]
            if kind == "undo":
                if not _is_applied(conn, project_id, target):
                    conflict("not_undoable", "That change is already undone")
                change = -original["delta"]
            else:
                if [item["id"] for item in _redo_targets(conn, project_id, key, 1)] != [target]:
                    conflict("not_redoable", "That change can no longer be redone")
                change = original["delta"]

        counter = conn.execute("SELECT value FROM project_counters WHERE project_id=? AND key=? AND hidden=0",
                               (project_id, key)).fetchone()
        if not counter:
            conflict("unknown_counter", "That counter does not exist in this project")
        value = counter["value"] + change
        if not 0 <= value <= MAX_VALUE:
            conflict("out_of_range", f"A counter stays between 0 and {MAX_VALUE}")
        revision, stamp = project["counter_revision"] + 1, now()
        conn.execute(
            "INSERT INTO project_counter_events (project_id, user_id, event_id, kind, counter_key, delta, "
            "target_event_id, fingerprint, value_after, revision, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (project_id, current_user["id"], event_id, kind, key, change, target, fingerprint, value, revision, stamp))
        conn.execute("UPDATE project_counters SET value=? WHERE project_id=? AND key=?", (value, project_id, key))
        conn.execute("UPDATE project_sessions SET counter_revision=?, updated_at=? WHERE id=?",
                     (revision, stamp, project_id))
        return {"replayed": False, "applied_revision": revision, "counters": _counters(conn, project_id)}


def _touch_counters(conn, project_id: str) -> dict:
    conn.execute("UPDATE project_sessions SET counter_revision=counter_revision+1, updated_at=? WHERE id=?",
                 (now(), project_id))
    return {"counters": _counters(conn, project_id)}


def add_counter(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Add a named counter beside the four standard ones. The client picks the key, so a retry is safe."""
    _fields(data, {"key", "label"})
    key = _identifier(data.get("key"), "key", _COUNTER_KEY)
    label = _text(data.get("label"), "label", 120, required=True).strip()
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        seen = conn.execute("SELECT label FROM project_counters WHERE project_id=? AND key=?", (project_id, key)).fetchone()
        if seen:
            if seen["label"] != label:
                fail(409, "counter_key_reused", "This key was already used for a different counter",
                     current=_counters(conn, project_id))
            return {"counters": _counters(conn, project_id)}
        visible, position = conn.execute("SELECT SUM(hidden=0), MAX(position) + 1 FROM project_counters WHERE project_id=?",
                                         (project_id,)).fetchone()
        if visible >= len(STANDARD_COUNTERS) + MAX_EXTRA_COUNTERS:
            fail(409, "too_many_counters", f"A project can have {MAX_EXTRA_COUNTERS} extra counters")
        conn.execute("INSERT INTO project_counters (project_id, key, label, position) VALUES (?,?,?,?)",
                     (project_id, key, label, position))
        return _touch_counters(conn, project_id)


def remove_counter(project_id: str, key: str, current_user: dict = Depends(get_current_user)):
    """Hide an extra counter. Its history stays in the event log."""
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        if key in STANDARD_COUNTERS:
            fail(400, "invalid_request", "The standard counters cannot be removed")
        if conn.execute("UPDATE project_counters SET hidden=1 WHERE project_id=? AND key=? AND hidden=0",
                        (project_id, key)).rowcount:
            return _touch_counters(conn, project_id)
        return {"counters": _counters(conn, project_id)}


# ── Notes and reading position ───────────────────────────────────────────────

_BLANK = {"project_notes": {"body": ""}, "project_positions": {"source": "", "page": 0, "page_offset": 0, "scroll_y": 0, "zoom": 1, "section": "", "cue": "", "native": "", "chart": ""}}
_STORED = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) if isinstance(value, dict) else value


def _save_versioned(table: str, read, project_id: str, data: dict, values: dict, user: dict) -> dict:
    """Save only on top of the version the client last saw; otherwise return the newer one.

    base_revision null: written on a version from before a restore, so not on the one that is here now. It is still saved
    where nothing has been written yet: there is nothing to lose then, and nothing to ask about.
    """
    base = data.get("base_revision", "")
    if base is not None:
        _integer(base, "base_revision", 0, 2**53)
    with database(write=True) as conn:
        project = _own(conn, project_id, user)
        if table == "project_positions":
            from app.sharing import access
            from app.native import places
            access.member_now(conn, user)
            values = dict(values)
            if "native" in values:
                values["native"] = places.read(checked_place(conn, project, values["native"], "position"))
            if "chart" in values:
                values["chart"] = places.read(checked_chart_place(conn, project, values["chart"], "position"))
        current = read(conn, project_id)
        if all(current[key] == value for key, value in values.items()):
            return current   # already saved, for example by a retry whose answer was lost
        if base != current["revision"] and (base is not None or {key: value for key, value in current.items() if key != "revision"} != _BLANK[table]):
            fail(409, "stale", "A newer version was saved somewhere else", current=current)
        conn.execute(f"UPDATE {table} SET {', '.join(f'{key}=?' for key in values)}, revision=revision+1 "
                     "WHERE project_id=?", (*map(_STORED, values.values()), project_id))
        conn.execute("UPDATE project_sessions SET updated_at=? WHERE id=?", (now(), project_id))
        return read(conn, project_id)


def save_notes(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(data, {"base_revision", "body"})
    return _save_versioned("project_notes", _notes, project_id, data,
                           {"body": _text(data.get("body"), "body", MAX_NOTES)}, current_user)


def save_position(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    from app.native import places

    _fields(data, {"base_revision", "source", "page", "page_offset", "scroll_y", "zoom", "section", "cue", "native", "chart"})
    if data.get("source", "") not in ("", "pdf", "images", "text"):
        fail(400, "invalid_request", "source must be pdf, images or text")
    return _save_versioned("project_positions", _position, project_id, data, {
        "source": data.get("source", ""),
        "page": _integer(data.get("page", 0), "page", 0, 9999),
        "page_offset": round(_number(data.get("page_offset", 0), "page_offset", 0, 1), 4),
        "scroll_y": _integer(data.get("scroll_y", 0), "scroll_y", 0, 2**31),
        "zoom": round(_number(data.get("zoom", 1), "zoom", 0.5, 4), 3),
        "section": _text(data.get("section", ""), "section", 120),
        # The working step that the person is on: only its id, so a step that was removed since is simply not there.
        # A window of an earlier version does not send it, and leaves it as it is.
        **({"cue": "" if data["cue"] == "" else _identifier(data["cue"], "cue")} if "cue" in data else {}),
        **{key: data[key] for key in ("native", "chart") if key in data},
    }, current_user)


def checked_place(conn, project, value, kind: str) -> str:
    """A place in this project's own approved written pattern in canonical form, or a 400 that says why not."""
    from app.native import places

    try:
        return places.check(places.document_of(conn, project["revision_id"]) if value else None, value, kind)
    except places.Invalid as error:
        if error.code in ("native_unsupported", "native_damaged"):
            fail(409, "native_unavailable", "This project's written pattern cannot be read, so no place can be set in it")
        fail(400, error.code, "That place is not in this project's written pattern")


def checked_chart_place(conn, project, value, kind):
    from app.charts import places
    try:
        document = places.document_of(conn, project["revision_id"], value.get("document")) if isinstance(value, dict) and isinstance(value.get("document"), str) else None
        return places.check(document, value, kind)
    except places.Invalid as error:
        if str(error) in ("chart_unsupported", "chart_damaged"):
            fail(409, "chart_unavailable", "This project's chart cannot be read right now")
        fail(400, str(error), "That place is not in this project's approved chart")
