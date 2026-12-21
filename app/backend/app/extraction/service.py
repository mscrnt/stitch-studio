"""Private source-text extraction (ADR-029, ST-101A): the owner of a pattern reads the text of one file of one saved version,
in a proposed reading order, without any model, OCR or outside service.

What is read is fixed when the extraction is asked for: the saved version, the file and its hash, and the extractor with its
settings. A retry is a new extraction of the same or another chosen file; it never turns into another source. Only the
owner of the pattern sees an extraction; everybody else, administrators too, hears that there is no such thing.

Every request that changes something carries its own id: the same id again answers what it did, the same id with anything
else is refused. The record of a request stays until the account is deleted, so an old request never brings back an
expired or deleted result and never starts new work. A finished extraction is kept for 30 days: from then on it is gone
for every route at once, whether or not it has been cleaned up yet. Deleting the pattern or the account removes its
extractions at once. The extraction itself runs in a separate process with hard limits (child.py), which this one stops
as a whole. Logs carry ids and codes, never text, names or paths."""
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Body, Depends, Query
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.extraction import manifest
from app.ocr import models as ocr_models
from app.ocr import readings
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier
from app.recipes import exporting
from app.sharing import access

_log = logging.getLogger("stitch.extraction")

DAYS = 30
MOST_OPEN_EACH, MOST_WAITING = 2, 16
MOST_LISTED, MOST_PAGES_AT_ONCE = 50, 10
OPEN = ("queued", "running")
FINISHED = ("complete", "partial", "needs_ocr")
FAILURES = ("asset_missing", "asset_changed", "not_utf8", "empty_source", "source_too_large", "too_many_pages", "too_many_words",
            "too_many_lines", "output_too_large", "unreadable_pdf", "timeout", "memory_limit", "manifest_invalid", "internal", "cancelled")
LANGUAGES = tuple(manifest.LABELS)
# Which recorded files can be read, by role and media type.
READABLE = {("pdf", "application/pdf"): "pdf", ("source", "application/pdf"): "pdf", ("source", "text/plain"): "text",
            ("source", "text/markdown"): "text", ("text", "text/plain"): "text", ("text", "text/markdown"): "text"}
_ROW_ID = re.compile(r"[A-Za-z0-9-]{8,64}")
_ROLE_ORDER = {"source": 0, "pdf": 1, "text": 2}


def ready(conn) -> bool:
    """False only for a database from before v0017."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='extraction_jobs'").fetchone() is not None


def _after(days: int = DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _unavailable():
    fail(404, "extraction_not_found", "Extraction not found")


# ── Who may see what ─────────────────────────────────────────────────────────

_JOB = """SELECT j.*, a.filename, a.role, r.number AS revision_number FROM extraction_jobs j
    LEFT JOIN pattern_revision_assets a ON a.id=j.asset_id LEFT JOIN pattern_revisions r ON r.id=j.revision_id """
KEPT = "(j.expires_at IS NULL OR j.expires_at > ?)"   # the one rule for what is still there, before any clean-up


def _job(conn, user: dict, extraction_id: str):
    """The extraction, only for the person who asked for it while the pattern is still theirs and in their library, and
    only until it expires."""
    row = conn.execute(_JOB + f"WHERE j.id=? AND j.owner_id=? AND {KEPT}", (extraction_id, user["id"], now())).fetchone()
    if not row or not visibility.has_pattern(conn, row["recipe_id"], user):
        _unavailable()
    return bind(conn, row)


def bind(conn, row):
    """The foreign key anchors the first frozen image; the manifest names the reading PDF."""
    item = dict(row)
    reading = readings.of(conn, item['revision_id'], item['source_sha256'])
    return {**item, 'reading_id': reading['id'] if reading else None,
            'filename': readings.FILENAME if reading else item['filename'], 'role': 'reading' if reading else item['role']}


def _view(row) -> dict:
    keys = ("id", "recipe_id", "revision_id", "revision_number", "asset_id", "filename", "role", "media_type", "source_sha256",
            "source_size", "kind", "status", "failure_code", "page_count", "word_count", "uncertain_pages", "needs_ocr_pages",
            "created_at", "started_at", "finished_at", "expires_at", "extractor_version")
    return {**{key: row[key] for key in keys},
            'asset_id': readings.PREFIX + row['reading_id'] if row['reading_id'] else row['asset_id'], "cancel_requested": bool(row["cancel_requested"]),
            "progress": {"done": row["progress_done"], "total": row["progress_total"]}, "has_result": row["result_sha256"] is not None}


def _requested(conn, user: dict, op_id: str, purpose: str, asked: str):
    row = conn.execute("SELECT * FROM extraction_requests WHERE user_id=? AND operation_id=?", (user["id"], op_id)).fetchone()
    if row and (row["purpose"] != purpose or row["request_sha256"] != asked):
        fail(409, "operation_reused", "This request was already used for something else")
    return row


def _record(conn, user: dict, op_id: str, purpose: str, asked: str, extraction_id: str) -> None:
    conn.execute("INSERT INTO extraction_requests (user_id, operation_id, purpose, request_sha256, extraction_id, created_at) "
                 "VALUES (?,?,?,?,?,?)", (user["id"], op_id, purpose, asked, extraction_id, now()))


def _again(conn, user: dict, prior) -> dict:
    """What a repeated request answers: the extraction as it is now, or that it is gone. Nothing is made again."""
    row = conn.execute(_JOB + f"WHERE j.id=? AND j.owner_id=? AND {KEPT}", (prior["extraction_id"], user["id"], now())).fetchone()
    if not row or not visibility.has_pattern(conn, row["recipe_id"], user):
        fail(410, "extraction_gone", "This extraction was deleted")
    return _view(bind(conn, row))


def _readable(assets: list[dict]) -> list[dict]:
    """The files of a version that can be read, each content once."""
    found, seen = [], set()
    for item in sorted(assets, key=lambda a: (_ROLE_ORDER.get(a["role"], 9), a["position"])):
        kind = READABLE.get((item["role"], item["media_type"]))
        if kind and item["sha256"] not in seen:
            seen.add(item["sha256"])
            found.append({"asset_id": item["id"], "role": item["role"], "position": item["position"], "filename": item["filename"],
                          "media_type": item["media_type"], "sha256": item["sha256"], "size": item["size"], "kind": kind,
                          "present": revisions.is_present(item)})
    return found


# ── Routes ───────────────────────────────────────────────────────────────────

def sources(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """The saved versions of an owned pattern with the files that can be read, newest first, and which one matches the pattern now."""
    with SOURCE_LOCK, database() as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        current = revisions.current_revision(conn, revisions.read_source(conn, recipe_id))
        rows = conn.execute("SELECT id, number, origin, captured_at FROM pattern_revisions WHERE recipe_id=? ORDER BY number DESC", (recipe_id,)).fetchall()
        return {"current_revision_id": current, 'ocr_languages': [item['language'] for item in ocr_models.describe()['languages'] if item['ready']],
                "revisions": [{**dict(row), "files": _readable(revisions.assets_of(conn, row["id"])) +
                               ([{**readings.file(reading), 'asset_id': readings.PREFIX + reading['id'], 'kind': 'pdf',
                                  'present': revisions.is_present(readings.file(reading))}] if (reading := readings.of(conn, row['id'])) else [])}
                              for row in rows]}


def listed(recipe_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        rows = conn.execute(_JOB + f"WHERE j.owner_id=? AND j.recipe_id=? AND {KEPT} ORDER BY j.created_at DESC LIMIT ?",
                            (current_user["id"], recipe_id, now(), MOST_LISTED)).fetchall()
        return {"items": [_view(bind(conn, row)) for row in rows], "days": DAYS}


def create(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "revision_id", "asset_id"}: read this file of this saved version of the pattern."""
    _fields(data, {"operation_id", "revision_id", "asset_id", 'profile'})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    revision_id, asset_id = (_identifier(data.get(name), name, _ROW_ID) for name in ("revision_id", "asset_id"))
    profile = data.get('profile')
    ocr_language = ocr_models.language(profile)
    if profile not in (None, manifest.LAYOUT_PROFILE, manifest.PREVIOUS_LAYOUT_PROFILE, manifest.CURRENT_LAYOUT_PROFILE) and ocr_language is None:
        fail(400, 'invalid_request', 'This page layout profile is not supported')
    if ocr_language:
        version = ('1.6-' if profile.startswith(ocr_models.CURRENT_PROFILE) else '1.4-' if profile.startswith(ocr_models.PREVIOUS_PROFILE) else '1.2-') + ocr_language
    else:
        version = '1.5' if profile == manifest.CURRENT_LAYOUT_PROFILE else '1.3' if profile == manifest.PREVIOUS_LAYOUT_PROFILE else '1.1' if profile is not None else manifest.EXTRACTOR_VERSION
    asked = _digest(["create", recipe_id, revision_id, asset_id] + ([profile] if profile is not None else []))
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "create", asked):
            return _again(conn, current_user, prior)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        asset = conn.execute("SELECT a.* FROM pattern_revision_assets a JOIN pattern_revisions r ON r.id=a.revision_id "
                             "WHERE a.id=? AND a.revision_id=? AND r.recipe_id=?", (asset_id, revision_id, recipe_id)).fetchone()
        if not asset and conn.execute('SELECT 1 FROM pattern_revisions WHERE id=? AND recipe_id=?', (revision_id, recipe_id)).fetchone():
            asset = readings.selected(conn, revision_id, asset_id)
        kind = asset and ('pdf' if asset['role'] == 'reading' else READABLE.get((asset["role"], asset["media_type"])))
        if not kind:
            fail(404, "source_not_found", "This file cannot be read here")
        if ocr_language and kind != 'pdf':
            fail(400, 'invalid_request', 'Choose a PDF for scanned-page recognition')
        if not revisions.is_present(dict(asset)):
            fail(410, "asset_missing", "The saved copy of this file is missing from storage")
        if conn.execute("SELECT COUNT(*) FROM extraction_jobs WHERE owner_id=? AND status IN ('queued','running')",
                        (current_user["id"],)).fetchone()[0] >= MOST_OPEN_EACH \
                or conn.execute("SELECT COUNT(*) FROM extraction_jobs WHERE status='queued'").fetchone()[0] >= MOST_WAITING:
            fail(429, "extraction_busy", "Other extractions are still running. Try again when they are done")
        extraction_id = str(uuid.uuid4())
        conn.execute("INSERT INTO extraction_jobs (id, owner_id, recipe_id, revision_id, asset_id, source_sha256, source_size, media_type, kind, "
                     "extractor_version, settings_sha256, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,'queued',?)",
                     (extraction_id, current_user["id"], recipe_id, revision_id,
                      asset['anchor_asset_id'] if asset['role'] == 'reading' else asset_id, asset["sha256"], asset["size"], asset["media_type"],
                      kind, version, manifest.settings_sha256(kind, version), now()))
        _record(conn, current_user, op_id, "create", asked, extraction_id)
        answer = _view(bind(conn, conn.execute(_JOB + "WHERE j.id=?", (extraction_id,)).fetchone()))
    _log.info("extraction %s queued", extraction_id)
    wake()
    return answer


def one(extraction_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        return _view(_job(conn, current_user, extraction_id))


def cancel(extraction_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id"}. A waiting extraction ends at once; a running one is stopped by its worker. A finished one stays as it is."""
    _fields(data, {"operation_id"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    asked = _digest(["cancel", extraction_id])
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "cancel", asked):
            return _again(conn, current_user, prior)
        row = _job(conn, current_user, extraction_id)
        if row["status"] == "queued":
            conn.execute("UPDATE extraction_jobs SET status='cancelled', cancel_requested=1, finished_at=?, expires_at=? WHERE id=?",
                         (now(), _after(), extraction_id))
        elif row["status"] == "running":
            conn.execute("UPDATE extraction_jobs SET cancel_requested=1 WHERE id=?", (extraction_id,))
        _record(conn, current_user, op_id, "cancel", asked, extraction_id)
        return _view(_job(conn, current_user, extraction_id))


def delete(extraction_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id"}. Removes the extraction and its result now; a running one is stopped."""
    _fields(data, {"operation_id"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    asked = _digest(["delete", extraction_id])
    with SOURCE_LOCK:
        with database(write=True) as conn:
            access.member_now(conn, current_user)
            if _requested(conn, current_user, op_id, "delete", asked):
                return {"deleted": True}
            row = _job(conn, current_user, extraction_id)
            gone = [row["result_sha256"]] if row["result_sha256"] else []
            conn.execute("DELETE FROM extraction_jobs WHERE id=?", (extraction_id,))
            _record(conn, current_user, op_id, "delete", asked, extraction_id)
        _discard(gone)
    _log.info("extraction %s deleted by its owner", extraction_id)
    return {"deleted": True}


def pages(extraction_id: str, first: int = Query(1), count: int = Query(5), current_user: dict = Depends(get_current_user)):
    """Some pages of the result at a time, without the word boxes (the manifest download has them)."""
    if not 1 <= count <= MOST_PAGES_AT_ONCE or not 1 <= first <= manifest.MOST_PAGES:
        fail(400, "invalid_request", f"Ask for 1 to {MOST_PAGES_AT_ONCE} pages from page 1 on")
    row, document = _result(extraction_id, current_user)
    total = len(document["pages"])
    shown = [{key: value for key, value in page.items() if key != "words"} | {"word_count": len(page.get("words", ()))}
             for page in document["pages"][first - 1:first - 1 + count]]
    return {"extraction": _view(row), "total": total, "first": first, "pages": shown, "status": document["status"],
            "diagnostics": document["diagnostics"], "conventions": document["conventions"]}


def picture(extraction_id: str, number: int, current_user: dict = Depends(get_current_user)):
    """The picture of one page as it was saved with the version, to compare with the text beside it."""
    with database() as conn:
        access.member_now(conn, current_user)
        row = _job(conn, current_user, extraction_id)
        asset = conn.execute("SELECT * FROM pattern_revision_assets WHERE revision_id=? AND role='page' AND position=?",
                             (row["revision_id"], number - 1)).fetchone() if row["kind"] == "pdf" else None
        if row['reading_id']:
            asset = readings.picture(conn, row['revision_id'], row['source_sha256'], number)
    if not asset:
        fail(404, "page_picture_unavailable", "There is no picture of this page")
    return Response(revisions.read_asset(dict(asset)), media_type=asset["media_type"], headers={"Cache-Control": "private, no-store"})


def text(extraction_id: str, language: str = Query("en"), order: str = Query("proposed"), current_user: dict = Depends(get_current_user)):
    if language not in LANGUAGES or order not in ("proposed", "original"):
        fail(400, "invalid_request", "Unknown language or order")
    row, document = _result(extraction_id, current_user)
    body = manifest.plain_text(document, row["filename"] or "", row["revision_number"] or 0, language, original=order == "original").encode("utf-8")
    name = exporting._titled({"title": _title(row)}, f" - source text v{row['revision_number']}.txt")
    return Response(body, media_type="text/plain; charset=utf-8", headers=exporting._headers(name, len(body)))


def download(extraction_id: str, current_user: dict = Depends(get_current_user)):
    row, _document = _result(extraction_id, current_user)
    data = _bytes(row)
    name = exporting._titled({"title": _title(row)}, f" - source v{row['revision_number']}.json")
    return Response(data, media_type="application/json", headers=exporting._headers(name, len(data)))


def _title(row) -> str:
    with database() as conn:
        found = conn.execute("SELECT title FROM recipes WHERE id=?", (row["recipe_id"],)).fetchone()
    return (found["title"] if found else "") or "pattern"


# ── Results ──────────────────────────────────────────────────────────────────

_parsed: "OrderedDict[str, dict]" = OrderedDict()   # by the hash of the stored manifest, which never changes
_parsed_lock = threading.Lock()


def _bytes(row) -> bytes:
    return revisions.read_asset({"sha256": row["result_sha256"], "size": row["result_size"]})


def _result(extraction_id: str, user: dict):
    """The extraction and its manifest, checked again before anything of it is shown: in the limited process, against the
    stored hash and the extraction it belongs to. Only checked manifests are kept, by their hash, and only handed out after
    the owner and the expiry were looked at again."""
    with database() as conn:
        access.member_now(conn, user)
        row = _job(conn, user, extraction_id)
    if row["result_sha256"] is None:
        fail(409, "extraction_not_finished", "This extraction has no result")
    with _parsed_lock:
        if row["result_sha256"] in _parsed:
            _parsed.move_to_end(row["result_sha256"])
            return row, _parsed[row["result_sha256"]]
    with _CHECKS:
        said, _none = _child({"mode": "check", "manifest": str(revisions.blob_path(row["result_sha256"])), "sha256": row["result_sha256"],
                                "size": row["result_size"], "identity": manifest.identity(dict(row)), "seconds": manifest.SECONDS_PER_RUN},
                               lambda: False, manifest.SECONDS_PER_RUN)
    if said.get("failure") == "asset_missing":
        fail(410, "asset_missing", "The saved result is missing from storage")
    if said.get("result") != row["result_sha256"]:
        fail(409, "asset_changed", "The saved result is damaged")
    document = json.loads(_bytes(row))
    with _parsed_lock:
        _parsed[row["result_sha256"]] = document
        while len(_parsed) > 2:
            _parsed.popitem(last=False)
    return row, document


def _discard(hashes: list[str]) -> None:
    """Hold SOURCE_LOCK, after the commit that let go of them."""
    if hashes:
        with database(write=True) as conn:
            revisions.discard_unused(conn, hashes)


# ── The worker ───────────────────────────────────────────────────────────────

_wake = threading.Event()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_paused = threading.Event()   # set only by tests, to look at a waiting extraction


def wake() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="extraction", daemon=True)
            _worker.start()
    _wake.set()


def _work() -> None:
    last_expiry = 0.0
    while True:
        try:
            if time.monotonic() - last_expiry > 3600:
                expire()
                last_expiry = time.monotonic()
            job = None if _paused.is_set() else _next()
            if job is None:
                _wake.wait(60)
                _wake.clear()
                continue
            _run(job)
        except Exception as exc:   # never with what it was about
            _log.error("extraction worker: %s", type(exc).__name__)
            time.sleep(1)


def _next():
    with database(write=True) as conn:
        row = conn.execute(_JOB + "WHERE j.status='queued' ORDER BY j.created_at, j.id LIMIT 1").fetchone()
        if row:
            conn.execute("UPDATE extraction_jobs SET status='running', started_at=? WHERE id=? AND status='queued'", (now(), row["id"]))
        return bind(conn, row) if row else None


def _still_wanted(extraction_id: str) -> bool:
    with database() as conn:
        row = conn.execute("SELECT status, cancel_requested FROM extraction_jobs WHERE id=?", (extraction_id,)).fetchone()
    return bool(row) and row["status"] == "running" and not row["cancel_requested"]


_ROOT = Path(__file__).resolve().parents[2]   # the folder with the app package
_CHECKS = threading.BoundedSemaphore(2)          # checks of stored results at the same time
KEEPS_FOLDER = ("extract", "image_pages", "native_parse", "native_guidance", "native_transfer", "native_source_readings", "native_interpreted_work", "chart_transfer", "chart_page", "chart_extract", "chart_derive", "ai_provider", "ai_images")   # results in the folder
running_child: dict[str, int] = {}               # extraction id -> process id of the one that extracts it (for tests)


def _child(request: dict, stop, seconds: float, progress=None, extraction_id: str | None = None) -> tuple[dict, Path | None]:
    """Runs child.py on one request and returns its last message, with the folder of its result (or None). stop(): True when
    it is no longer wanted. The whole process group ends when it is stopped or out of time; nothing of it is left running.
    The folder is kept only for a finished extraction or written draft, whose caller then owns it and removes it; every other
    folder (a check, a failure, a stop) is removed here."""
    folder = Path(tempfile.mkdtemp(prefix="native-" if request["mode"].startswith("native_") else "extraction-"))
    said_path = folder / "said"
    deadline = time.monotonic() + seconds
    message: dict = {"failure": "internal"}
    try:
        with said_path.open("wb") as said:
            process = subprocess.Popen([sys.executable, "-E", "-s", "-B", "-m", "app.extraction.child"], cwd=_ROOT, stdin=subprocess.PIPE,
                                       stdout=said, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True,
                                       env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"})
            if extraction_id:
                running_child[extraction_id] = process.pid
            try:
                process.stdin.write(json.dumps({**request, "folder": str(folder)}).encode())
                process.stdin.close()
                read, last = 0, None
                while process.poll() is None:
                    if stop():
                        message = {"failure": "cancelled"}
                        break
                    if time.monotonic() > deadline:
                        message = {"failure": "timeout"}
                        break
                    read, last = _heard(said_path, read, progress, last)
                    time.sleep(0.1)
                else:
                    message = _last(said_path) or ({"failure": "timeout"} if process.returncode in (-signal.SIGXCPU, -signal.SIGKILL) else {"failure": "internal"})
            finally:
                _end(process)
                running_child.pop(extraction_id or "", None)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    if "result" not in message or request["mode"] not in KEEPS_FOLDER:
        shutil.rmtree(folder, ignore_errors=True)
        return message, None
    return message, folder


def _end(process) -> None:
    """The process and everything it started: a PDF tool too."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    if process.poll() is None:
        process.kill()
    process.wait()


def _heard(path: Path, read: int, progress, last):
    """Progress lines that came since the last look."""
    if progress is None:
        return read, last
    with path.open("rb") as said:
        said.seek(read)
        chunk = said.read(64 * 1024)
    complete = chunk.rfind(b"\n") + 1
    for line in chunk[:complete].splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("done"), int) and isinstance(item.get("total"), int) and (item["done"], item["total"]) != last:
            last = (item["done"], item["total"])
            progress(*last)
    return read + complete, last


def _last(path: Path) -> dict | None:
    with path.open("rb") as said:
        said.seek(max(0, path.stat().st_size - 64 * 1024))
        lines = said.read().splitlines()
    try:
        item = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    return item if isinstance(item, dict) and ("failure" in item or "result" in item) else None


def _run(job: dict) -> None:
    checked = [0.0, True]

    def stop() -> bool:   # read at most twice a second, in its own short transaction
        if time.monotonic() - checked[0] >= 0.5:
            checked[0], checked[1] = time.monotonic(), _still_wanted(job["id"])
        return not checked[1]

    def progress(done: int, total: int) -> None:
        with database(write=True) as conn:
            conn.execute("UPDATE extraction_jobs SET progress_done=?, progress_total=? WHERE id=? AND status='running'", (done, total, job["id"]))

    folder, said, code = None, None, None
    try:
        identity = manifest.identity(job)
        limit = manifest.MOST_PDF_BYTES if job["kind"] == "pdf" else manifest.MOST_TEXT_BYTES
        if job["source_size"] > limit:
            code = "source_too_large"   # never read
        else:
            said, folder = _child({"mode": "extract", "identity": identity, "source": str(revisions.blob_path(job["source_sha256"])),
                                   "ocr_folder": str(ocr_models.ROOT),
                                   "seconds": manifest.SECONDS_PER_JOB}, stop, manifest.SECONDS_PER_JOB, progress, job["id"])
            if folder is None:
                code = said.get("failure") if said.get("failure") in FAILURES else "internal"
            else:   # checked again, as it will be stored, by a process of its own
                result = folder / "result.json"
                checked_said, _none = _child({"mode": "check", "manifest": str(result), "sha256": said["result"], "size": said["size"],
                                              "identity": identity, "seconds": manifest.SECONDS_PER_RUN}, stop, manifest.SECONDS_PER_RUN)
                if checked_said.get("failure"):
                    code = checked_said["failure"] if checked_said["failure"] in FAILURES else "manifest_invalid"
                elif checked_said.get("result") != said["result"] or checked_said.get("counts") != said.get("counts"):
                    code = "manifest_invalid"
        _publish(job, said, folder / "result.json" if folder and not code else None, code)
    except Exception as exc:
        _log.error("extraction %s failed: %s", job["id"], type(exc).__name__)
        _publish(job, None, None, "internal")
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _publish(job: dict, said: dict | None, result: Path | None, code: str | None) -> None:
    """said: the checked result's hash, status and counts; result: its file. Cancelling, deleting the pattern or the account,
    or losing the pattern wins over a result that arrives late."""
    with SOURCE_LOCK:
        stored = revisions.store(result) if result is not None else None
        if stored and stored[0] != said["result"]:
            code = "manifest_invalid"   # not the bytes that were checked
        kept = False
        with database(write=True) as conn:
            row = conn.execute("SELECT * FROM extraction_jobs WHERE id=?", (job["id"],)).fetchone()
            if row and row["status"] == "running":
                owner = {"id": row["owner_id"]}
                allowed = visibility.has_pattern(conn, row["recipe_id"], owner) and conn.execute(
                    f"SELECT 1 FROM users u WHERE u.id=? AND {access.ACTIVE}", (row["owner_id"],)).fetchone() is not None
                if row["cancel_requested"] or not allowed or code == "cancelled":
                    status, failure = "cancelled", None
                elif code:
                    status, failure = "failed", code
                else:
                    status, failure = said["status"], None
                fields = {"status": status, "failure_code": failure, "finished_at": now(), "expires_at": _after()}
                if status in FINISHED:
                    counts = said["counts"]
                    fields |= {"result_sha256": stored[0], "result_size": stored[1], "page_count": counts["pages"], "word_count": counts["words"],
                               "uncertain_pages": counts["uncertain_pages"], "needs_ocr_pages": counts["needs_ocr_pages"],
                               "progress_done": counts["pages"], "progress_total": counts["pages"]}
                    kept = True
                conn.execute(f"UPDATE extraction_jobs SET {', '.join(f'{key}=?' for key in fields)} WHERE id=?", (*fields.values(), job["id"]))
                _log.info("extraction %s %s%s", job["id"], status, f" ({failure})" if failure else "")
        if stored and not kept:
            _discard([stored[0]])


# ── Keeping and letting go ───────────────────────────────────────────────────

def recover() -> None:
    """At start, also of a restored copy: what was waiting or running is interrupted and never started again by itself."""
    with database(write=True) as conn:
        if ready(conn):
            interrupt(conn)
    expire()
    wake()   # its hourly clean-up runs also when nobody asks for an extraction


def forget_expired(conn) -> None:
    """In a copy of the data (a backup): only results that are still kept go along."""
    conn.execute("DELETE FROM extraction_jobs WHERE expires_at IS NOT NULL AND expires_at <= ? AND status NOT IN ('queued','running')", (now(),))


def interrupt(conn) -> None:
    conn.execute("UPDATE extraction_jobs SET status='interrupted', finished_at=?, expires_at=? WHERE status IN ('queued','running')", (now(), _after()))


def expire() -> None:
    with SOURCE_LOCK:
        with database(write=True) as conn:
            if not ready(conn):
                return
            stamp = now()
            gone = [row[0] for row in conn.execute("SELECT result_sha256 FROM extraction_jobs WHERE expires_at IS NOT NULL AND expires_at <= ? "
                                                   "AND status NOT IN ('queued','running') AND result_sha256 IS NOT NULL", (stamp,))]
            conn.execute("DELETE FROM extraction_jobs WHERE expires_at IS NOT NULL AND expires_at <= ? AND status NOT IN ('queued','running')", (stamp,))
            # The records of requests stay: they answer "gone" from now on.
        _discard(gone)


def pattern_gone(conn, recipe_id: str) -> list[str]:
    """In the transaction that deletes a pattern: its extractions go, a running one is stopped. Returns file hashes."""
    if not ready(conn):
        return []
    rows = conn.execute("SELECT id, result_sha256 FROM extraction_jobs WHERE recipe_id=?", (recipe_id,)).fetchall()
    conn.execute("DELETE FROM extraction_jobs WHERE recipe_id=?", (recipe_id,))
    return [row["result_sha256"] for row in rows if row["result_sha256"]]


def account_gone(conn, user_id: str) -> list[str]:
    """In the transaction that deletes an account. Returns file hashes."""
    if not ready(conn):
        return []
    gone = [row[0] for row in conn.execute("SELECT result_sha256 FROM extraction_jobs WHERE owner_id=? AND result_sha256 IS NOT NULL", (user_id,))]
    conn.execute("DELETE FROM extraction_jobs WHERE owner_id=?", (user_id,))
    conn.execute("DELETE FROM extraction_requests WHERE user_id=?", (user_id,))
    return gone

