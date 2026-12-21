"""Progress photos of a project. Only its owner ever gets one, or hears that there is one.

Each is drawn again by the server in two sizes, which leaves out whatever else the file carried, such as the
place where it was taken. The bytes are in the revision store, named after their content. They are written before
the record that needs them and deleted after that record is gone, both under the lock of that store.
"""
import hashlib
import re
from datetime import date

from fastapi import Body, Depends, File, Form, Request, Response, UploadFile

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.inventory import pictures
from app.projects import records, revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier, _integer, _own, _text

MOST = 200
FULL, SMALL = 2048, 480   # the longer side, in pixels
_COLUMNS = {"full": ("sha256", "size"), "small": ("thumb_sha256", "thumb_size")}
PUBLIC = ("id", "caption", "taken_on", "sha256", "size", "thumb_sha256", "thumb_size", "width", "height", "version", "created_at")


def _public(row) -> dict:
    return {key: row[key] for key in PUBLIC}


def listed(conn, project_id: str) -> list[dict]:
    """The latest first."""
    return [_public(row) for row in conn.execute("SELECT * FROM project_photos WHERE project_id=? ORDER BY taken_on DESC, created_at DESC, id", (project_id,))]


def hashes_of(conn, project_ids: list[str]) -> list[str]:
    """What to hand to revisions.discard_unused() once these projects are gone."""
    return [sha for project_id in project_ids
            for row in conn.execute("SELECT sha256, thumb_sha256 FROM project_photos WHERE project_id=?", (project_id,)) for sha in row]


def _words(caption, taken_on) -> tuple[str, str]:
    try:
        if taken_on != "":
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", taken_on):
                raise ValueError
            date.fromisoformat(taken_on)
    except (TypeError, ValueError):
        fail(400, "invalid_request", "taken_on must be empty or a date like 2026-12-16")
    return _text(caption, "caption", 500).strip(), taken_on


def _one(conn, project_id: str, photo_id: str):
    row = conn.execute("SELECT * FROM project_photos WHERE project_id=? AND id=?", (project_id, photo_id)).fetchone()
    if not row:
        fail(404, "photo_not_found", "This photo is not in this project")
    return row


def add(project_id: str, file: UploadFile = File(...), photo_id: str = Form(...), caption: str = Form(""), taken_on: str = Form(""),
        current_user: dict = Depends(get_current_user)):
    """The device picks photo_id, so sending the same photo again after a lost answer makes no second one."""
    photo_id, (caption, taken_on) = _identifier(photo_id, "photo_id"), _words(caption, taken_on)
    with database() as conn:
        _own(conn, project_id, current_user)
    data = file.file.read(pictures.MAX_BYTES + 1)
    if len(data) > pictures.MAX_BYTES:
        fail(413, "photo_too_large", "A photo can have 20 MB at most")
    content = records.fingerprint("photo", photo_id, hashlib.sha256(data).hexdigest(), caption, taken_on)
    with database() as conn:   # before the work of drawing it
        if records.seen(conn, project_id, photo_id, content):
            return records.state(conn, project_id)
    try:
        (full, (width, height)), (small, _) = pictures.redraw(data, FULL), pictures.redraw(data, SMALL)
    except ValueError:
        fail(400, "unreadable_photo", "This is not a photo that can be read")
    with SOURCE_LOCK:
        stored = []
        try:
            for picture_ in (full, small):
                stored.append(revisions.store(picture_))
            with database(write=True) as conn:
                _own(conn, project_id, current_user)
                if not records.seen(conn, project_id, photo_id, content):
                    if conn.execute("SELECT COUNT(*) FROM project_photos WHERE project_id=?", (project_id,)).fetchone()[0] >= MOST:
                        fail(409, "too_many_photos", f"A project can have {MOST} photos")
                    stamp = now()
                    conn.execute("INSERT INTO project_photos (project_id, id, caption, taken_on, sha256, size, thumb_sha256, thumb_size, width, height, "
                                 "version, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,1,?,?)",
                                 (project_id, photo_id, caption, taken_on, *stored[0], *stored[1], width, height, stamp, stamp))
                    records.write_down(conn, project_id, photo_id, "photo", photo_id, content, 1, {})
                return records.state(conn, project_id)
        finally:   # without a record that needs them, the files go again
            with database(write=True) as conn:
                revisions.discard_unused(conn, [sha for sha, _ in stored])


def change(project_id: str, photo_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, version, caption, taken_on. The picture itself never changes."""
    _fields(data, {"op_id", "version", "caption", "taken_on"})
    op_id, version = _identifier(data.get("op_id"), "op_id"), _integer(data.get("version"), "version", 1, 2**53)
    caption, taken_on = _words(data.get("caption"), data.get("taken_on"))
    content = records.fingerprint("photo", photo_id, caption, taken_on)
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        row = _one(conn, project_id, photo_id)
        if not records.seen(conn, project_id, op_id, content):
            if (caption, taken_on) != (row["caption"], row["taken_on"]):
                if version != row["version"]:
                    fail(409, "stale", "This photo was changed somewhere else", current=_public(row))
                conn.execute("UPDATE project_photos SET caption=?, taken_on=?, version=version+1, updated_at=? WHERE project_id=? AND id=?",
                             (caption, taken_on, now(), project_id, photo_id))
            records.write_down(conn, project_id, op_id, "photo", photo_id, content, _one(conn, project_id, photo_id)["version"], {})
        return records.state(conn, project_id)


def remove(project_id: str, photo_id: str, current_user: dict = Depends(get_current_user)):
    """For good. Repeating it is safe, and a late second upload of the same photo does not bring it back."""
    op_id, content = f"removed-{hashlib.sha256(photo_id.encode()).hexdigest()[:40]}", records.fingerprint("photo", photo_id, "removed")
    with SOURCE_LOCK:
        gone = []
        with database(write=True) as conn:
            _own(conn, project_id, current_user)
            if not records.seen(conn, project_id, op_id, content):
                row = _one(conn, project_id, photo_id)
                gone = [row["sha256"], row["thumb_sha256"]]
                conn.execute("DELETE FROM project_photos WHERE project_id=? AND id=?", (project_id, photo_id))
                records.write_down(conn, project_id, op_id, "photo", photo_id, content, row["version"], {})
            answer = records.state(conn, project_id)
        with database(write=True) as conn:
            revisions.discard_unused(conn, gone)
    return answer


def picture(project_id: str, photo_id: str, side: str, request: Request, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        _own(conn, project_id, current_user)
        row = _one(conn, project_id, photo_id)
    if side not in _COLUMNS:
        fail(404, "photo_not_found", "This photo is not in this project")
    sha256, size = (row[column] for column in _COLUMNS[side])
    # Asked for anew every time: a shared browser must not show it after the sign-out.
    headers = {"ETag": f'"{sha256}"', "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(revisions.read_asset({"sha256": sha256, "size": size}), media_type="image/jpeg", headers=headers)
