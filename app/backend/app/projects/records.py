"""Parts, reminders and working time of a project (ARCHITECTURE.md, ADR-013).

Owner-only like everything in app/projects/service.py. A request names the fields that it sets, with the
values they are to have, the version of the record it was written on, and an id of its own. So repeating one
changes nothing, "done" twice is still done, and nothing that was changed elsewhere is overwritten unseen.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects.revisions import now
from app.projects.service import _fields, _identifier, _integer, _number, _own, _text

TABLES = {"part": "project_parts", "reminder": "project_reminders", "work": "project_work"}
MOST = {"part": 200, "reminder": 200, "work": 5000}   # that are not removed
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


FIELDS = {
    "part": {"name": _words(120), "done": _flag, "position": lambda value, name: _number(value, name, -1e12, 1e12), "removed": _flag},
    "reminder": {"note": _words(500), "due_at": _time, "state": _one_of("open", "done", "dismissed"), "removed": _flag},
    "work": {"started_at": _time, "ended_at": _time, "note": _words(500, False), "source": _one_of("timer", "typed"), "removed": _flag},
}
NEEDED = {"part": {"name", "position"}, "reminder": {"note", "due_at"}, "work": {"started_at", "ended_at", "source"}}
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


# ── Reading ──────────────────────────────────────────────────────────────────

def _public(kind: str, row) -> dict:
    read = {"removed": lambda: bool(row["removed_at"]), "done": lambda: bool(row["done"])}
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
    return conn.execute("SELECT COALESCE(MAX(revision), 0) FROM project_record_ops WHERE project_id=?", (project_id,)).fetchone()[0]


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
    row = conn.execute("SELECT * FROM project_record_ops WHERE project_id=? AND op_id=?", (project_id, op_id)).fetchone()
    if row and row["fingerprint"] != content:
        fail(409, "op_id_reused", "This request id was already used for a different change")
    return row


def write_down(conn, project_id: str, op_id: str, kind: str, record_id: str, content: str, version: int, values: dict) -> None:
    stamp = now()
    conn.execute("INSERT INTO project_record_ops (project_id, op_id, kind, record_id, fingerprint, version, revision, values_json, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (project_id, op_id, kind, record_id, content, version, revision(conn, project_id) + 1,
                                                json.dumps(values, ensure_ascii=False), stamp))
    conn.execute("UPDATE project_sessions SET updated_at=? WHERE id=?", (stamp, project_id))


def change(project_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, kind (part, reminder, work), id, base_version and set, the fields with their new values.

    base_version 0 makes a new record. null is for a change from before a restore: nothing is known about the version
    that is here now, so it is only accepted when it changes nothing. 409 "stale" comes with the record as it is.
    """
    _fields(data, {"op_id", "kind", "id", "base_version", "set"})
    op_id, record_id, kind = _identifier(data.get("op_id"), "op_id"), _identifier(data.get("id"), "id"), data.get("kind")
    if not isinstance(kind, str) or kind not in TABLES:
        fail(400, "invalid_request", "kind must be part, reminder or work")
    base = data.get("base_version", "")
    if base is not None:
        _integer(base, "base_version", 0, 2**53)
    given = _fields(data.get("set"), set(FIELDS[kind]))
    if not given:
        fail(400, "invalid_request", "There is nothing to set")
    wanted = {name: FIELDS[kind][name](value, name) for name, value in given.items()}
    content, table = fingerprint(kind, record_id, wanted), TABLES[kind]

    with database(write=True) as conn:
        _own(conn, project_id, current_user)

        def answer(version: int, replayed: bool) -> dict:
            return {"replayed": replayed, "applied_version": version, "record": _record(conn, project_id, kind, record_id), "records": state(conn, project_id)}

        if earlier := seen(conn, project_id, op_id, content):
            return answer(earlier["version"], True)
        current, stamp = _record(conn, project_id, kind, record_id), now()
        if current is None and base != 0:
            fail(409, "record_missing", "This is no longer in the project")
        if current is None and (missing := NEEDED[kind] - wanted.keys()):
            fail(400, "invalid_request", f"A new {kind} needs {', '.join(sorted(missing))}")
        changed = {name: value for name, value in wanted.items() if current is None or current[name] != value}
        if current and changed and base != current["version"]:
            fail(409, "stale", "This was changed somewhere else", current=current)
        if current and "source" in changed:
            fail(400, "invalid_request", "source cannot be changed")
        if changed.keys() & {"started_at", "ended_at"}:
            _check_work({**(current or {}), **wanted})
        if current is None or (current["removed"] and wanted.get("removed") is False):
            kept, ever = conn.execute(f"SELECT COALESCE(SUM(removed_at IS NULL), 0), COUNT(*) FROM {table} WHERE project_id=?", (project_id,)).fetchone()
            if kept >= MOST[kind] or (current is None and ever >= MOST_EVER * MOST[kind]):
                fail(409, "too_many_records", f"A project can have {MOST[kind]} of these")
        if changed:
            columns = {name: value for name, value in changed.items() if name != "removed"}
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
