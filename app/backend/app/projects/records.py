"""Parts, reminders and working time of a project (ARCHITECTURE.md, ADR-013).

Owner-only like everything in app/projects/service.py. A request names the fields that it sets, with the
values they are to have, the version of the record it was written on, and an id of its own. So repeating one
changes nothing, "done" twice is still done, and nothing that was changed elsewhere is overwritten unseen.
"""
import hashlib
import json
import math
import re
from functools import lru_cache
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects.revisions import now
from app.projects.service import _fields, _identifier, _integer, _number, _own, _text

TABLES = {"part": "project_parts", "reminder": "project_reminders", "work": "project_work",
          "cue": "project_cues", "bookmark": "project_bookmarks"}
# Working steps and bookmarks (ADR-026) have a log of their own beside the first one. Together they number the changes.
AIDS = ("cue", "bookmark")
OPS = {kind: "project_aid_ops" if kind in AIDS else "project_record_ops" for kind in (*TABLES, "photo")}
MOST = {"part": 200, "reminder": 200, "work": 5000, "cue": 500, "bookmark": 100}   # that are not removed
MOST_EVER = 4   # times as many, with the removed ones
LATEST_WORK = 100
LONGEST = timedelta(hours=24)
AHEAD = timedelta(minutes=10)   # how far a device's clock may be in front of this one
_TIME = re.compile(r"(?:19|20)\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")


# ── Input ────────────────────────────────────────────────────────────────────

def _moment(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def _time(value, name: str) -> str:
    try:
        if isinstance(value, str) and _TIME.fullmatch(value):
            _moment(value)
            return value
    except ValueError:
        pass
    fail(400, "invalid_request", f"{name} must be a UTC time like 2026-12-16T20:15:00.000Z")


def _flag(value, name: str) -> bool:
    if not isinstance(value, bool):
        fail(400, "invalid_request", f"{name} must be true or false")
    return value


def _one_of(*choices):
    def check(value, name):
        if value not in choices:
            fail(400, "invalid_request", f"{name} must be one of {', '.join(choices)}")
        return value
    return check


def _words(limit: int, required: bool = True):
    return lambda value, name: _text(value, name, limit, required).strip()


def _place_number(low, high, digits):
    return lambda value, name: round(_number(value, name, low, high), digits)


# A place in the project's pinned pattern. These fields always go together: _anchor() checks them as one.
ANCHOR = {"source": _one_of("", "pdf", "images", "text"), "asset": lambda value, name: _text(value, name, 64).strip(),
          "page": lambda value, name: _integer(value, name, 0, 9999), "page_offset": _place_number(0, 1, 4),
          "zoom": _place_number(0.5, 4, 3), "quote": lambda value, name: _text(value, name, 120)}
_ORDER = lambda value, name: _number(value, name, -1e12, 1e12)
# Or a place in the project's approved written pattern (ADR-031): checked with the others in _anchor(). With them it is one
# group: a request that sets some of these and not the rest sets the rest to nothing, so two places never mix.
NATIVE = {"native": lambda value, name: value, "chart": lambda value, name: value}
GROUP = (*ANCHOR, "native", "chart")

FIELDS = {
    "part": {"name": _words(120), "done": _flag, "position": _ORDER, "removed": _flag},
    "reminder": {"note": _words(500), "due_at": _time, "state": _one_of("open", "done", "dismissed"), "removed": _flag},
    "work": {"started_at": _time, "ended_at": _time, "note": _words(500, False), "source": _one_of("timer", "typed"), "removed": _flag},
    "cue": {"label": _words(80, False), "body": _words(2000), "position": _ORDER, "removed": _flag, **ANCHOR, **NATIVE},
    "bookmark": {"name": _words(80), "position": _ORDER, "removed": _flag, **ANCHOR, **NATIVE},
}
NEEDED = {"part": {"name", "position"}, "reminder": {"note", "due_at"}, "work": {"started_at", "ended_at", "source"},
          "cue": {"body", "position"}, "bookmark": {"name", "position", *ANCHOR}}
BLANK_ANCHOR = {"source": "", "asset": "", "page": 0, "page_offset": 0.0, "zoom": 1.0, "quote": "", "native": "", "chart": ""}
# Marks that Markdown shows differently, and all spacing: the screen and the source arrange both differently.
_MARKUP = re.compile(r"[*_`#>|\[\]()!~\\\s]+")
_MOST_PARTS = 2000   # as in PatternText.tsx
# When a field changes, these say since when.
_SINCE = {"done": "done_at", "state": "settled_at", "removed": "removed_at"}


def _check_work(values: dict) -> None:
    started, ended = _moment(values["started_at"]), _moment(values["ended_at"])
    if ended <= started:
        fail(422, "work_backwards", "The end has to be after the start")
    if ended - started > LONGEST:
        fail(422, "work_too_long", "One stretch of work can be 24 hours at most")
    if ended > datetime.now(timezone.utc) + AHEAD:
        fail(422, "work_in_future", "This time lies in the future by the server's clock")


def _plain(text: str) -> str:
    """The words of a text for comparing, as plainWords() in anchors.ts: what somebody chose on the screen is found."""
    return _MARKUP.sub("", text).lower()


@lru_cache(maxsize=16)
def _text_parts(sha256: str, plain: bool, content: str) -> tuple[str, ...]:
    """The parts of a pinned text that the reader shows (its paragraphs, headings, lists and tables), in plain words.

    A place in a text is one of these and its words have to be in it. Plain text is split exactly as PatternText.tsx
    splits it. Markdown is split by the same CommonMark rules that the reader follows, into its top-level blocks.
    """
    if plain:
        found = re.split(r"\n(?=\n+[^\n])", re.sub(r"\n+\Z", "", content))
        size = math.ceil(len(found) / _MOST_PARTS)
        if size > 1:
            found = ["\n".join(found[index:index + size]) for index in range(0, len(found), size)]
        return tuple(_plain(part) for part in found)
    from markdown_it import MarkdownIt

    parts: list[list[str]] = []
    for token in MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"]).parse(content):
        if token.level == 0 and token.nesting != -1:
            parts.append([])
        if not parts:
            continue
        if token.type == "inline":
            parts[-1].extend(child.content for child in token.children or () if child.type in ("text", "code_inline"))
        elif token.type in ("fence", "code_block"):
            parts[-1].append(token.content)
    return tuple(_plain("".join(words)) for words in parts)


def _anchor(conn, project, values: dict) -> None:
    """The place has to be in this project's own pattern revision, and nowhere else. Refused before anything is written.

    Never the pattern in the library: that may have changed since, or belong to somebody else by now.
    """
    from app.projects import revisions

    if values["chart"] != "":
        if values["native"] or values["source"] or values["asset"] or values["quote"] or values["page"]:
            fail(400, "anchor_unknown", "A chart place names no other file or written place")
        return
    if values["native"] != "":
        if values["source"] or values["asset"] or values["quote"] or values["page"]:
            fail(400, "anchor_unknown", "A place in the written pattern names no file")
        return
    if values["source"] == "":
        if values["asset"] or values["quote"] or values["page"]:
            fail(400, "anchor_unknown", "A step without a place in the pattern names no file")
        return
    role = {"pdf": "pdf", "images": "image", "text": "text"}[values["source"]]
    assets = revisions.assets_of(conn, project["revision_id"])
    asset = next((item for item in assets if item["id"] == values["asset"]), None)
    if asset is None or asset["role"] != role:
        fail(400, "anchor_unknown", "That place is not in the pattern revision of this project")
    if not revisions.is_present(asset):
        fail(409, "anchor_unavailable", "The saved copy of that pattern file is missing, so no place can be set in it")
    if role == "pdf":
        pages = sum(item["role"] == "page" for item in assets)
        if values["page"] >= max(pages, 1):
            fail(400, "anchor_unknown", "That page is not in this project's PDF")
    elif role == "image":
        if values["page"] != [item["id"] for item in assets if item["role"] == "image"].index(asset["id"]):
            fail(400, "anchor_unknown", "That picture is in another place of this pattern")
    else:
        content = revisions.read_asset(asset).decode("utf-8", "replace")
        parts = _text_parts(asset["sha256"], asset["filename"].endswith(".txt"), content)
        if values["page"] >= len(parts):
            fail(400, "anchor_unknown", "That part is not in this project's pattern text")
        if _plain(values["quote"]) not in parts[values["page"]]:
            fail(400, "anchor_unknown", "Those words are not in that part of this project's pattern text")
    if role != "text" and values["quote"]:
        fail(400, "anchor_unknown", "Only a place in the text has chosen words")


# ── Reading ──────────────────────────────────────────────────────────────────

def _public(kind: str, row) -> dict:
    from app.native import places

    read = {"removed": lambda: bool(row["removed_at"]), "done": lambda: bool(row["done"]), "native": lambda: places.read(row["native"]),
            "chart": lambda: places.read(row["chart"])}
    return {"id": row["id"], "version": row["version"], **{name: read.get(name, lambda: row[name])() for name in FIELDS[kind]},
            **{name: row[name] for name in ("done_at", "settled_at") if name in row.keys()}}


def _record(conn, project_id: str, kind: str, record_id: str) -> dict | None:
    row = conn.execute(f"SELECT * FROM {TABLES[kind]} WHERE project_id=? AND id=?", (project_id, record_id)).fetchone()
    return _public(kind, row) if row else None


def covered_seconds(stretches) -> tuple[int, int]:
    """How much time these stretches cover together, and how much of it is there more than once. Pairs of start and end, the earliest start first."""
    total = listed = timedelta()
    until = None
    for started, ended in ((_moment(start), _moment(end)) for start, end in stretches):
        listed += ended - started
        if until is None or ended > until:
            total += ended - (started if until is None else max(started, until))
            until = ended
    return int(total.total_seconds()), int((listed - total).total_seconds())


def revision(conn, project_id: str) -> int:
    """The latest change of the two logs. A write transaction takes the next one, and SQLite lets one writer in at a time."""
    return conn.execute("SELECT MAX((SELECT COALESCE(MAX(revision), 0) FROM project_record_ops WHERE project_id=?1), "
                        "(SELECT COALESCE(MAX(revision), 0) FROM project_aid_ops WHERE project_id=?1))", (project_id,)).fetchone()[0]


def work_from(conn, project_id: str, offset: int = 0) -> list[dict]:
    """The latest first. Removed ones are among them, because they can be brought back."""
    return [_public("work", row) for row in conn.execute(
        "SELECT * FROM project_work WHERE project_id=? ORDER BY started_at DESC, id LIMIT ? OFFSET ?", (project_id, LATEST_WORK, offset))]


def _work_count(conn, project_id: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM project_work WHERE project_id=?", (project_id,)).fetchone()[0]


def state(conn, project_id: str) -> dict:
    """Everything here that a device needs to show the project, also later without a connection."""
    from app.projects import photos

    def rows(kind, order):
        return [_public(kind, row) for row in conn.execute(
            f"SELECT * FROM {TABLES[kind]} WHERE project_id=? AND removed_at IS NULL ORDER BY {order}", (project_id,))]
    worked, twice = covered_seconds(conn.execute(
        "SELECT started_at, ended_at FROM project_work WHERE project_id=? AND removed_at IS NULL ORDER BY started_at", (project_id,)))
    return {"revision": revision(conn, project_id), "parts": rows("part", "position, created_at, id"), "reminders": rows("reminder", "due_at, id"),
            "cues": rows("cue", "position, created_at, id"), "bookmarks": rows("bookmark", "position, created_at, id"),
            "work": work_from(conn, project_id), "work_count": _work_count(conn, project_id),
            "worked_seconds": worked, "overlap_seconds": twice, "photos": photos.listed(conn, project_id)}


def parts_done(conn, project_id: str) -> dict:
    """Done, of those that the person defined. Without any there is no share to speak of, and 0 of 0 says so."""
    done, total = conn.execute("SELECT COALESCE(SUM(done), 0), COUNT(*) FROM project_parts WHERE project_id=? AND removed_at IS NULL",
                               (project_id,)).fetchone()
    return {"done": done, "total": total}


def get_records(project_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        _own(conn, project_id, current_user)
        return state(conn, project_id)


def list_work(project_id: str, offset: int = 0, current_user: dict = Depends(get_current_user)):
    """Earlier stretches of work than those in the project itself."""
    with database() as conn:
        _own(conn, project_id, current_user)
        return {"work": work_from(conn, project_id, _integer(offset, "offset", 0, 10**6)), "work_count": _work_count(conn, project_id)}


def work_history(project_id: str, record_id: str, current_user: dict = Depends(get_current_user)):
    """What one stretch of work said after each change, the latest first."""
    with database() as conn:
        _own(conn, project_id, current_user)
        rows = conn.execute("SELECT values_json, created_at FROM project_record_ops WHERE project_id=? AND kind='work' AND record_id=? ORDER BY id DESC",
                            (project_id, record_id)).fetchall()
        if not rows:
            fail(404, "record_not_found", "This is not in this project")
        return {"history": [{**json.loads(row["values_json"]), "saved_at": row["created_at"]} for row in rows]}


def upcoming(current_user: dict = Depends(get_current_user)):
    """The person's own open reminders in all their projects, the next one first. Nobody else's are read."""
    with database() as conn:
        return {"reminders": [{"project_id": row["project_id"], "project_name": row["project_name"], **_public("reminder", row)} for row in conn.execute(
            "SELECT r.*, p.name AS project_name FROM project_reminders r JOIN project_sessions p ON p.id=r.project_id "
            "WHERE p.user_id=? AND r.state='open' AND r.removed_at IS NULL ORDER BY r.due_at, r.id LIMIT 500", (current_user["id"],))]}


# ── Writing ──────────────────────────────────────────────────────────────────

def fingerprint(*content) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def seen(conn, project_id: str, op_id: str, content: str):
    """The record of this very request, if it was carried out before. The same id for anything else is refused."""
    row = next(filter(None, (conn.execute(f"SELECT * FROM {table} WHERE project_id=? AND op_id=?", (project_id, op_id)).fetchone()
                             for table in ("project_record_ops", "project_aid_ops"))), None)
    if row and row["fingerprint"] != content:
        fail(409, "op_id_reused", "This request id was already used for a different change")
    return row


def write_down(conn, project_id: str, op_id: str, kind: str, record_id: str, content: str, version: int, values: dict) -> None:
    stamp = now()
    conn.execute(f"INSERT INTO {OPS[kind]} (project_id, op_id, kind, record_id, fingerprint, version, revision, values_json, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (project_id, op_id, kind, record_id, content, version, revision(conn, project_id) + 1,
                                                json.dumps(values, ensure_ascii=False), stamp))
    conn.execute("UPDATE project_sessions SET updated_at=? WHERE id=?", (stamp, project_id))


def change(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, kind (part, reminder, work, cue, bookmark), id, base_version and set, the fields with their new values.

    base_version 0 makes a new record. null is for a change from before a restore: nothing is known about the version
    that is here now, so it is only accepted when it changes nothing. 409 "stale" comes with the record as it is.
    """
    _fields(data, {"op_id", "kind", "id", "base_version", "set"})
    op_id, record_id, kind = _identifier(data.get("op_id"), "op_id"), _identifier(data.get("id"), "id"), data.get("kind")
    if not isinstance(kind, str) or kind not in TABLES:
        fail(400, "invalid_request", "kind must be part, reminder, work, cue or bookmark")
    base = data.get("base_version", "")
    if base is not None:
        _integer(base, "base_version", 0, 2**53)
    given = _fields(data.get("set"), set(FIELDS[kind]))
    if not given:
        fail(400, "invalid_request", "There is nothing to set")
    wanted = {name: FIELDS[kind][name](value, name) for name, value in given.items()}
    if kind in AIDS and wanted.keys() & set(GROUP):
        wanted = {**BLANK_ANCHOR, **wanted}   # the whole place, always: what a request leaves out of it is nothing
    if kind == "bookmark" and wanted.get("source") == "" and wanted.get("native") == "" and wanted.get("chart") == "":
        fail(400, "anchor_unknown", "A bookmark is a place in the pattern")
    # Old queued requests and lost answers keep their original fingerprint across
    # the v22 boundary. The new blank still joins the atomic anchor validation.
    fingerprint_values = {key: value for key, value in wanted.items() if key != "chart" or "chart" in given}
    content, table = fingerprint(kind, record_id, fingerprint_values), TABLES[kind]

    with database(write=True) as conn:
        project = _own(conn, project_id, current_user)
        if kind in AIDS:
            from app.sharing import access
            access.member_now(conn, current_user)

        def answer(version: int, replayed: bool) -> dict:
            return {"replayed": replayed, "applied_version": version, "record": _record(conn, project_id, kind, record_id), "records": state(conn, project_id)}

        if earlier := seen(conn, project_id, op_id, content):
            return answer(earlier["version"], True)
        if kind in AIDS and "native" in wanted:
            from app.projects.service import checked_place
            from app.native import places

            wanted["native"] = places.read(checked_place(conn, project, wanted["native"], kind))
        if kind in AIDS and "chart" in wanted:
            from app.projects.service import checked_chart_place
            from app.charts import places as chart_places
            wanted["chart"] = chart_places.read(checked_chart_place(conn, project, wanted["chart"], kind))
        current, stamp = _record(conn, project_id, kind, record_id), now()
        if current is None and base != 0:
            fail(409, "record_missing", "This is no longer in the project")
        if current is None and (missing := NEEDED[kind] - wanted.keys()):
            fail(400, "invalid_request", f"A new {kind} needs {', '.join(sorted(missing))}")
        changed = {name: value for name, value in wanted.items() if current is None or current[name] != value}
        if current and changed and base != current["version"]:
            fail(409, "stale", "This was changed somewhere else", current=current)
        if kind == "work" and current and "source" in changed:
            fail(400, "invalid_request", "source cannot be changed")
        if kind in AIDS and (current is None or changed.keys() & set(GROUP)):
            _anchor(conn, project, {name: wanted.get(name, (current or BLANK_ANCHOR)[name]) for name in GROUP})
        if changed.keys() & {"started_at", "ended_at"}:
            _check_work({**(current or {}), **wanted})
        if current is None or (current["removed"] and wanted.get("removed") is False):
            kept, ever = conn.execute(f"SELECT COALESCE(SUM(removed_at IS NULL), 0), COUNT(*) FROM {table} WHERE project_id=?", (project_id,)).fetchone()
            if kept >= MOST[kind] or (current is None and ever >= MOST_EVER * MOST[kind]):
                fail(409, "too_many_records", f"A project can have {MOST[kind]} of these")
        if changed:
            columns = {name: value for name, value in changed.items() if name != "removed"}
            for key in ("native", "chart"):
                if isinstance(columns.get(key), dict):
                    columns[key] = json.dumps(columns[key], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            columns |= {_SINCE[name]: stamp if value and value != "open" else None for name, value in changed.items() if name in _SINCE}
            columns["updated_at"] = stamp
            if current is None:
                columns |= {"project_id": project_id, "id": record_id, "version": 1, "created_at": stamp}
                conn.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({','.join('?' * len(columns))})", tuple(columns.values()))
            else:
                conn.execute(f"UPDATE {table} SET {', '.join(f'{name}=?' for name in columns)}, version=version+1 WHERE project_id=? AND id=?",
                             (*columns.values(), project_id, record_id))
        record = _record(conn, project_id, kind, record_id)
        write_down(conn, project_id, op_id, kind, record_id, content, record["version"], record)
        return answer(record["version"], False)
