"""Move existing projects onto pinned revisions and per-project progress.

Only facts the old database supports are carried over. A shared counter/notes
record goes to a project only when exactly one open project can own it.
"""
import json
import math
import sqlite3
from contextlib import closing

STANDARD_COUNTERS = ("row", "round", "stitch", "repeat")
MAX_VALUE = 999_999


def add_progress(conn, project_id: str) -> None:
    """Give a project its own empty counters, notes and reading position."""
    conn.executemany("INSERT INTO project_counters (project_id, key, position) VALUES (?,?,?)",
                     [(project_id, key, index) for index, key in enumerate(STANDARD_COUNTERS)])
    conn.execute("INSERT INTO project_notes (project_id) VALUES (?)", (project_id,))
    conn.execute("INSERT INTO project_positions (project_id) VALUES (?)", (project_id,))


def _count(value) -> int:
    """A usable whole number, or 0 for anything the old tools could not have shown."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return 0
    try:
        number = float(value)
    except ValueError:
        return 0
    return max(0, min(MAX_VALUE, int(number))) if math.isfinite(number) else 0


def read_tools(data_json: str) -> dict:
    """Translate one old shared tools record into project progress."""
    try:
        data = json.loads(data_json or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    extra = [(str(item.get("label") or "")[:120], _count(item.get("value")))
             for item in data.get("counters") or [] if isinstance(item, dict)][:100] \
        if isinstance(data.get("counters"), list) else []
    notes = data["noteSheet"] if isinstance(data.get("noteSheet"), str) else ""
    saves = [item for item in data.get("saves") or [] if isinstance(item, dict)] \
        if isinstance(data.get("saves"), list) else []
    if saves:
        lines = []
        for item in saves:
            name = " / ".join(str(item[key]) for key in ("name", "category") if item.get(key))
            note = f" ({item['note']})" if item.get("note") else ""
            lines.append(f"- {name or '?'}: {_count(item.get('count'))}, {_count(item.get('row'))}{note}")
        notes = "\n\n".join(part for part in (notes, "Saved counts (rounds, row):\n" + "\n".join(lines)) if part)
    return {"row": _count(data.get("currentRow", data.get("row"))), "round": _count(data.get("completedRounds")),
            "extra": extra, "notes": notes}


def has_progress(tools: dict) -> bool:
    return bool(tools["row"] or tools["round"] or tools["extra"] or tools["notes"].strip())


def fill_progress(conn, project_id: str, tools: dict) -> None:
    """Set the starting point of a project that has no counter events yet."""
    for key in ("row", "round"):
        conn.execute("UPDATE project_counters SET initial_value=?, value=? WHERE project_id=? AND key=?",
                     (tools[key], tools[key], project_id, key))
    for index, (label, value) in enumerate(tools["extra"]):
        conn.execute("INSERT INTO project_counters (project_id, key, label, position, initial_value, value) "
                     "VALUES (?,?,?,?,?,?)", (project_id, f"legacy-{index}", label, 10 + index, value, value))
    conn.execute("UPDATE project_notes SET body=?, revision=1 WHERE project_id=?", (tools["notes"], project_id))


def _ownerless_sessions(snapshots) -> set[str]:
    """Projects recorded before projects had owners. The inherited startup code
    assigns them to the first administrator, so ask the untouched snapshot."""
    found = set()
    for path in snapshots:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as old:
            columns = {row[1] for row in old.execute("PRAGMA table_info(project_sessions)")}
            if not columns:
                continue
            where = "WHERE TRIM(COALESCE(user_id, '')) = ''" if "user_id" in columns else ""
            found.update(row[0] for row in old.execute(f"SELECT id FROM project_sessions {where}"))
    return found


def apply(conn, snapshots) -> dict:
    # Imported here: these modules need the base schema that startup creates first.
    from app.projects import revisions

    ownerless = _ownerless_sessions(snapshots)
    sessions = conn.execute("""SELECT ps.id, ps.recipe_id, ps.user_id, ps.finished_at, r.title
                               FROM project_sessions ps JOIN recipes r ON r.id=ps.recipe_id
                               ORDER BY ps.started_at, ps.id""").fetchall()
    captured, missing, names = {}, [], {}
    for session in sessions:
        recipe_id = session["recipe_id"]
        if recipe_id not in captured:
            with revisions.SOURCE_LOCK:
                source = revisions.read_source(conn, recipe_id)
                captured[recipe_id] = revisions.record(conn, source, origin="migration")
            if not source["assets"]:
                missing.append(recipe_id)
        number = names[session["user_id"], recipe_id] = names.get((session["user_id"], recipe_id), 0) + 1
        conn.execute("UPDATE project_sessions SET revision_id=?, name=? WHERE id=?", (
            captured[recipe_id], session["title"] if number == 1 else f"{session['title']} ({number})", session["id"]))
        add_progress(conn, session["id"])

    attributed, unassigned = [], []
    owners = conn.execute("""SELECT recipe_id, user_id FROM recipe_knitting_tools
                             UNION SELECT recipe_id, user_id FROM recipe_viewer_progress""").fetchall()
    for recipe_id, user_id in owners:
        tools_row = conn.execute("SELECT data_json FROM recipe_knitting_tools WHERE recipe_id=? AND user_id=?",
                                 (recipe_id, user_id)).fetchone()
        tools = read_tools(tools_row["data_json"] if tools_row else "")
        active = [s["id"] for s in sessions
                  if (s["recipe_id"], s["user_id"], s["finished_at"]) == (recipe_id, user_id, None)]
        if len(active) == 1 and active[0] not in ownerless:
            project_id, reason = active[0], ""
            fill_progress(conn, project_id, tools)
            view = conn.execute("SELECT * FROM recipe_viewer_progress WHERE recipe_id=? AND user_id=?",
                                (recipe_id, user_id)).fetchone()
            if view:
                source = view["source_mode"] if view["source_mode"] in ("pdf", "images") else ""
                conn.execute("""UPDATE project_positions SET source=?, page=?, scroll_y=?, zoom=?, revision=1
                                WHERE project_id=?""",
                             (source, 0 if source == "pdf" else max(0, view["image_index"]), max(0, view["pdf_scroll_y"]),
                              max(0.5, min(4, view["zoom"] or 1)), project_id))
            attributed.append(project_id)
        else:
            project_id = None
            reason = ("owner_unknown" if any(item in ownerless for item in active)
                      else "several_open_projects" if active else "no_open_project")
            if not has_progress(tools):
                continue   # only a place in the library, which the library still remembers
            unassigned.append({"recipe_id": recipe_id, "user_id": user_id, "reason": reason})
        conn.execute("INSERT INTO project_legacy_state VALUES (?,?,?,?,?)",
                     (recipe_id, user_id, "attributed" if project_id else "unassigned", reason, project_id))
    return {
        "projects": len(sessions), "revisions_captured": len(captured),
        "patterns_without_files": missing, "progress_attributed_to": attributed,
        "progress_unassigned": unassigned,
        "owner_assumed_by_inherited_rule": sorted(ownerless & {session["id"] for session in sessions}),
        "note": "Pattern content before this upgrade was never recorded, so these revisions show it as found.",
    }
