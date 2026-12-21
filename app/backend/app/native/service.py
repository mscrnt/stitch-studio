"""Written-pattern drafts (ADR-030, ST-101B): the owner of a pattern reads one finished source extraction of it into a
stitch-native/1 draft, reviews it beside the source, and may approve the exact reviewed document into a new revision.

A draft keeps its own snapshot of what it was read from: the manifest's hash and the file's hash, so the extraction may
expire or be deleted without breaking it, and it does not keep the extraction alive. The document is derived from the
snapshot and the person's review entries in the limited child process (app/extraction/child.py, app/native/run.py),
never inside a database transaction; what was checked is committed only if the draft is still at the version it was
checked from. Approval makes a new immutable revision with the files of the version that was read and the document beside
them (pattern_revision_native); it never changes a revision, a project or the library's files.

Only the owner sees a draft, and only while the pattern is theirs and in their library; everybody else, administrators
too, hears that there is no such thing. Every request that changes something carries its own id: the same id again
answers what it did, the same id with anything else is refused, and the record stays until the account is deleted. A
draft is kept for 30 days after its last change or end; reads hide it from then on. Logs carry ids and codes only."""
import hashlib
import json
import logging
import shutil
import threading
import time
import uuid

from fastapi import Body, Depends, Query
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.extraction import manifest
from app.extraction import service as extraction
from app.native import document
from app.native import stored as keeping
from app.ocr import readings
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier
from app.recipes import exporting
from app.sharing import access

_log = logging.getLogger("stitch.native")

DAYS = 30
MOST_OPEN_EACH, MOST_WAITING, MOST_KEPT_EACH = 2, 16, 50
MOST_VERSIONS, MOST_LISTED = 100, 20
PARSE_SECONDS, CHECK_SECONDS = 120, 60
OPEN = ("queued", "running")
FAILURES = ("source_missing", "source_changed", "manifest_invalid", "too_large", "timeout", "memory_limit", "internal")
_RUNS = threading.BoundedSemaphore(2)   # saves and approvals checked at the same time


ready, _after = keeping.ready, keeping.after


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _unavailable():
    fail(404, "native_draft_not_found", "Draft not found")


# ── Who may see what ─────────────────────────────────────────────────────────

_DRAFT = """SELECT d.*, a.filename, r.number AS revision_number, ar.number AS approved_number FROM native_drafts d
    LEFT JOIN pattern_revision_assets a ON a.id=d.asset_id LEFT JOIN pattern_revisions r ON r.id=d.revision_id
    LEFT JOIN pattern_revisions ar ON ar.id=d.approved_revision_id """
KEPT = "(d.expires_at IS NULL OR d.expires_at > ?)"   # the one rule for what is still there, before any clean-up


def _draft(conn, user: dict, draft_id: str):
    row = conn.execute(_DRAFT + f"WHERE d.id=? AND d.owner_id=? AND {KEPT}", (draft_id, user["id"], now())).fetchone()
    if not row or not visibility.has_pattern(conn, row["recipe_id"], user):
        _unavailable()
    return row


def _view(row) -> dict:
    keys = ("id", "recipe_id", "revision_id", "revision_number", "asset_id", "filename", "kind", "media_type", "file_sha256", "status",
            "failure_code", "version", "document_sha256", "blocking", "advisory", "approved_revision_id", "approved_number", "created_at",
            "started_at", "finished_at", "updated_at", "expires_at")
    snapshot = json.loads(row["settings_json"])
    return {**{key: row[key] for key in keys},
            'asset_id': snapshot['identity']['source']['asset_id'], 'filename': snapshot['identity']['source']['filename'],
            "cancel_requested": bool(row["cancel_requested"]), "settings": snapshot["settings"], 'profile':snapshot.get('profile'),
            "manifest_sha256": row["manifest_sha256"]}


def _requested(conn, user: dict, op_id: str, purpose: str, asked: str):
    row = conn.execute("SELECT * FROM native_requests WHERE user_id=? AND operation_id=?", (user["id"], op_id)).fetchone()
    if row and (row["purpose"] != purpose or row["request_sha256"] != asked):
        fail(409, "operation_reused", "This request was already used for something else")
    return row


def _record(conn, user: dict, op_id: str, purpose: str, asked: str, draft_id: str, outcome: str | None = None) -> None:
    conn.execute("INSERT INTO native_requests (user_id, operation_id, purpose, request_sha256, draft_id, outcome, created_at) VALUES (?,?,?,?,?,?,?)",
                 (user["id"], op_id, purpose, asked, draft_id, outcome, now()))


def _again(conn, user: dict, prior) -> dict:
    """What a repeated request answers: what it did, read now, or that the draft is gone. Nothing is made again."""
    if prior["purpose"] == "approve":   # the revision outlives the draft
        revision = conn.execute("SELECT r.id, r.number, r.recipe_id, n.source_number FROM pattern_revisions r "
                                "JOIN pattern_revision_native n ON n.revision_id=r.id WHERE r.id=?", (prior["outcome"],)).fetchone()
        if not revision or not visibility.has_pattern(conn, revision["recipe_id"], user):
            fail(410, "native_draft_gone", "This approval's pattern or version is gone")
        row = conn.execute(_DRAFT + f"WHERE d.id=? AND d.owner_id=? AND {KEPT}", (prior["draft_id"], user["id"], now())).fetchone()
        return {"draft": _view(row) if row else None, "revision": {key: revision[key] for key in ("id", "number", "source_number")}}
    if prior["purpose"] == "delete":
        return {"deleted": True}
    row = conn.execute(_DRAFT + f"WHERE d.id=? AND d.owner_id=? AND {KEPT}", (prior["draft_id"], user["id"], now())).fetchone()
    if not row or not visibility.has_pattern(conn, row["recipe_id"], user):
        fail(410, "native_draft_gone", "This draft was deleted")
    answer = _view(row)
    if prior["purpose"] == "save":
        answer["saved_version"] = int(prior["outcome"])
    return answer


# ── Routes ───────────────────────────────────────────────────────────────────

def listed(recipe_id: str, before: str = Query(""), current_user: dict = Depends(get_current_user)):
    """The person's drafts of one pattern, newest first, a page at a time: before is the last one's created_at|id."""
    if before and (len(before) > 120 or "|" not in before):
        fail(400, "invalid_request", "Unknown page")
    with database() as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        where, params = f"d.owner_id=? AND d.recipe_id=? AND {KEPT}", [current_user["id"], recipe_id, now()]
        if before:
            stamp, _bar, draft_id = before.partition("|")
            where += " AND (d.created_at < ? OR (d.created_at = ? AND d.id < ?))"
            params += [stamp, stamp, draft_id]
        rows = conn.execute(_DRAFT + f"WHERE {where} ORDER BY d.created_at DESC, d.id DESC LIMIT ?", (*params, MOST_LISTED + 1)).fetchall()
        more = len(rows) > MOST_LISTED
        rows = rows[:MOST_LISTED]
        return {"items": [_view(row) for row in rows], "days": DAYS,
                "next": f"{rows[-1]['created_at']}|{rows[-1]['id']}" if more else None}


def create(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "extraction_id", "craft", "language", "terminology"}: read this finished extraction into a draft."""
    _fields(data, {"operation_id", "extraction_id", "craft", "language", "terminology", 'profile'})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    extraction_id = _identifier(data.get("extraction_id"), "extraction_id", extraction._ROW_ID)
    craft, language, terminology = data.get("craft"), data.get("language", "en"), data.get("terminology", "unknown")
    if craft not in document.CRAFTS or language not in document.LANGUAGES or terminology not in document.TERMS:
        fail(400, "invalid_request", "Choose knitting or crochet, the language and the terms")
    from app.native import community, crochet_spaces, crochet_joins, crochet_groups, passages, crochet_loops, as_written, references, sections, illustrations, roles, crochet_foundations, cards
    profile = data.get('profile')
    if profile not in (None, community.PROFILE, crochet_spaces.PROFILE, crochet_joins.PROFILE, crochet_groups.PROFILE, passages.PROFILE, crochet_loops.PROFILE, as_written.PROFILE, references.PROFILE, sections.PROFILE, illustrations.PROFILE, roles.PROFILE, crochet_foundations.PROFILE, cards.PROFILE):
        fail(400, 'invalid_request', 'This parser profile is not supported')
    asked = _digest(["create", recipe_id, extraction_id, craft, language, terminology] + ([profile] if profile is not None else []))
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "create", asked):
            return _again(conn, current_user, prior)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        job = conn.execute(extraction._JOB + f"WHERE j.id=? AND j.owner_id=? AND j.recipe_id=? AND {extraction.KEPT}",
                           (extraction_id, current_user["id"], recipe_id, now())).fetchone()
        if not job or job["status"] not in extraction.FINISHED or job["result_sha256"] is None:
            fail(404, "source_not_found", "This source text cannot be read into a draft")
        job = extraction.bind(conn, job)
        if conn.execute(f"SELECT COUNT(*) FROM native_drafts WHERE owner_id=? AND status IN {OPEN}", (current_user["id"],)).fetchone()[0] >= MOST_OPEN_EACH \
                or conn.execute(f"SELECT COUNT(*) FROM native_drafts WHERE status='queued'").fetchone()[0] >= MOST_WAITING:
            fail(429, "native_busy", "Other drafts are still being read. Try again when they are done")
        if conn.execute(f"SELECT COUNT(*) FROM native_drafts d WHERE d.owner_id=? AND {KEPT}", (current_user["id"], now())).fetchone()[0] >= MOST_KEPT_EACH:
            fail(429, "too_many_drafts", "Delete some drafts first")
        snapshot = {"settings": {"craft": craft, "language": language, "terminology": terminology},
                    "identity": manifest.identity(dict(job)), "info": _info(conn, job)}
        if profile is not None:
            snapshot['profile'] = profile
        draft_id, stamp = str(uuid.uuid4()), now()
        conn.execute("INSERT INTO native_drafts (id, owner_id, recipe_id, revision_id, asset_id, extraction_id, manifest_sha256, manifest_size, "
                     "file_sha256, file_size, media_type, kind, settings_json, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'queued',?,?)",
                     (draft_id, current_user["id"], recipe_id, job["revision_id"], job["asset_id"], job["id"], job["result_sha256"], job["result_size"],
                      job["source_sha256"], job["source_size"], job["media_type"], job["kind"], json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
                      stamp, stamp))
        _record(conn, current_user, op_id, "create", asked, draft_id)
        answer = _view(conn.execute(_DRAFT + "WHERE d.id=?", (draft_id,)).fetchone())
    _log.info("native draft %s queued", draft_id)
    wake()
    return answer


def _info(conn, job) -> dict:
    """What the document says about where its source came from: hashes and kinds only, and the recorded origin."""
    assets = revisions.assets_of(conn, job["revision_id"])
    covered = readings.covered(conn, job['revision_id'], job['source_sha256'])
    others = {(item["role"], item["media_type"], item["sha256"]) for item in assets
              if item["role"] in ("pdf", "image", "text", "source") and item["sha256"] != job["source_sha256"]
              and item['sha256'] not in covered}
    known = next((item["origin"] for item in conn.execute("SELECT origin FROM pattern_originals WHERE recipe_id=? AND sha256=?",
                                                          (job["recipe_id"], job["source_sha256"]))), None)
    return {"file_sha256": job["source_sha256"], "file_size": job["source_size"], "media_type": job["media_type"],
            "manifest_sha256": job["result_sha256"], "other_files": [{"role": r, "media_type": m, "sha256": s} for r, m, s in sorted(others)],
            "origin": known if known in document.ORIGINS else "unknown"}


def one(native_draft_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        return _view(_draft(conn, current_user, native_draft_id))


def versions(native_draft_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        _draft(conn, current_user, native_draft_id)
        rows = conn.execute("SELECT version, document_sha256, document_size, blocking, advisory, origin, created_at FROM native_draft_versions "
                            "WHERE draft_id=? ORDER BY version DESC", (native_draft_id,)).fetchall()
        return {"items": [dict(row) for row in rows]}


def _stored(conn, draft_id: str, version: int):
    return conn.execute("SELECT * FROM native_draft_versions WHERE draft_id=? AND version=?", (draft_id, version)).fetchone()


def read_document(native_draft_id: str, version: int = Query(0), current_user: dict = Depends(get_current_user)):
    """One version of the draft's document (the current one with version 0), for reading and editing its review."""
    with database() as conn:
        access.member_now(conn, current_user)
        row = _draft(conn, current_user, native_draft_id)
        stored = _stored(conn, native_draft_id, version or row["version"]) if row["version"] else None
        if not stored:
            fail(404, "version_not_found", "This version of the draft does not exist")
        view = _view(row)
    data = revisions.read_asset({"sha256": stored["document_sha256"], "size": stored["document_size"]})
    body = json.dumps({"draft": view, "version": stored["version"], "document_sha256": stored["document_sha256"]}, ensure_ascii=False)[:-1] \
        + ',"document":' + data.decode("utf-8") + "}"
    return Response(body.encode("utf-8"), media_type="application/json", headers={"Cache-Control": "private, no-store"})


def download(native_draft_id: str, version: int = Query(0), current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        row = _draft(conn, current_user, native_draft_id)
        stored = _stored(conn, native_draft_id, version or row["version"]) if row["version"] else None
        if not stored:
            fail(404, "version_not_found", "This version of the draft does not exist")
        title = _title(conn, row["recipe_id"])
    data = revisions.read_asset({"sha256": stored["document_sha256"], "size": stored["document_size"]})
    name = exporting._titled({"title": title}, f" - draft {stored['version']} (v{row['revision_number']}).stitch-native.json")
    return Response(data, media_type="application/json", headers=exporting._headers(name, len(data)))


def _title(conn, recipe_id: str) -> str:
    found = conn.execute("SELECT title FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    return (found["title"] if found else "") or "pattern"


def picture(native_draft_id: str, number: int, current_user: dict = Depends(get_current_user)):
    """The picture of one page as it was saved with the version the draft was read from."""
    with database() as conn:
        access.member_now(conn, current_user)
        row = _draft(conn, current_user, native_draft_id)
        asset = conn.execute("SELECT * FROM pattern_revision_assets WHERE revision_id=? AND role='page' AND position=?",
                             (row["revision_id"], number - 1)).fetchone() if row["kind"] == "pdf" else None
        if json.loads(row['settings_json'])['identity']['source']['role'] == 'reading':
            asset = readings.picture(conn, row['revision_id'], row['file_sha256'], number)
    if not asset:
        fail(404, "page_picture_unavailable", "There is no picture of this page")
    return Response(revisions.read_asset(dict(asset)), media_type=asset["media_type"], headers={"Cache-Control": "private, no-store"})


def figure_picture(native_draft_id: str, number: int, current_user: dict = Depends(get_current_user)):
    """Render this exact source page with the cropper's displayed CropBox geometry."""
    with database() as conn:
        access.member_now(conn,current_user)
        row=_draft(conn,current_user,native_draft_id)
        if row['kind']!='pdf' or not 1<=number<=500:
            fail(404,'page_picture_unavailable','There is no picture of this page')
        asset={'sha256':row['file_sha256'],'size':row['file_size'],'media_type':row['media_type']}
    from app.charts.service import _picture
    answer=_picture(asset,number)
    with database() as conn:
        access.member_now(conn,current_user)
        current=_draft(conn,current_user,native_draft_id)
        if current['file_sha256']!=asset['sha256']:_unavailable()
    return answer


def cancel(native_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id"}. A waiting draft ends at once; one being read is stopped by its worker. Anything else stays."""
    _fields(data, {"operation_id"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    asked = _digest(["cancel", native_draft_id])
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "cancel", asked):
            return _again(conn, current_user, prior)
        row = _draft(conn, current_user, native_draft_id)
        if row["status"] == "queued":
            conn.execute("UPDATE native_drafts SET status='cancelled', cancel_requested=1, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                         (now(), now(), _after(), native_draft_id))
        elif row["status"] == "running":
            conn.execute("UPDATE native_drafts SET cancel_requested=1 WHERE id=?", (native_draft_id,))
        _record(conn, current_user, op_id, "cancel", asked, native_draft_id)
        return _view(_draft(conn, current_user, native_draft_id))


def delete(native_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id"}. Removes the draft and its versions now; one being read is stopped. Approved content stays."""
    _fields(data, {"operation_id"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    asked = _digest(["delete", native_draft_id])
    with SOURCE_LOCK:
        with database(write=True) as conn:
            access.member_now(conn, current_user)
            if _requested(conn, current_user, op_id, "delete", asked):
                return {"deleted": True}
            _draft(conn, current_user, native_draft_id)
            gone = _forget(conn, "d.id=?", (native_draft_id,))
            _record(conn, current_user, op_id, "delete", asked, native_draft_id)
        _discard(gone)
    _log.info("native draft %s deleted by its owner", native_draft_id)
    return {"deleted": True}


# ── Saving and approving: checked outside, committed only at the version that was checked ──

def _request(row, mode: str, review: dict | None = None, stored=None, *, organizing=False) -> dict:
    snapshot = json.loads(row["settings_json"])
    request = {"mode": mode, "seconds": PARSE_SECONDS if mode == "native_parse" else CHECK_SECONDS, "info": snapshot["info"],
               "source": {"manifest": str(revisions.blob_path(row["manifest_sha256"])), "manifest_sha256": row["manifest_sha256"],
                          "manifest_size": row["manifest_size"], "file_sha256": row["file_sha256"], "file_size": row["file_size"],
                          "recipe_id": row["recipe_id"], "revision_id": row["revision_id"],
                          "asset_id": snapshot['identity']['source']['asset_id']}}
    if snapshot.get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
        request['figure_source']={'path':str(revisions.blob_path(row['file_sha256'])),'sha256':row['file_sha256'],
                                  'size':row['file_size'],'media_type':row['media_type']}
        if mode=='native_parse' and row['document_sha256']:
            request['previous']={'path':str(revisions.blob_path(row['document_sha256'])),'sha256':row['document_sha256'],'size':row['document_size']}
    if review is not None:
        if review.get('profile') != snapshot.get('profile') and not (
                organizing and mode=='native_parse' and snapshot.get('profile')=='community-en/12' and review.get('profile')=='source-cards/1'):
            fail(400, 'invalid_review', 'Keep the parser profile this draft was read with')
        request["review"] = review
    if stored is not None:
        request["document"] = {"path": str(revisions.blob_path(stored["document_sha256"])), "sha256": stored["document_sha256"],
                               "size": stored["document_size"]}
    return request


def _refused(said: dict):
    code = said.get("failure", "internal")
    if code == "review_invalid":
        fail(400, "invalid_review", "These review entries are not valid", path=said.get("path", ""))
    if code == "too_large":
        fail(413, "draft_too_large", "This draft is too large")
    if code in ("source_missing", "source_changed", "manifest_invalid"):
        fail(409, code, "The saved source of this draft is missing or damaged")
    if code == "document_invalid":
        fail(409, "document_invalid", "The saved document of this draft is not valid")
    if code in ("timeout", "memory_limit"):
        fail(422, f"check_{code}", "Checking this draft took too long or too much memory")
    _log.error("native check failed: %s", code)
    fail(500, "check_failed", "This draft could not be checked")


def _checked(request: dict) -> tuple[dict, object]:
    with _RUNS:
        said, folder = extraction._child(request, lambda: False, request["seconds"])
    if "result" not in said:
        _refused(said)
    return said, folder


def _current(conn, user: dict, draft_id: str, version: int, sha256: str | None):
    """The draft, open, at exactly this version and document; anything else is refused with what it is now."""
    row = _draft(conn, user, draft_id)
    if row["status"] == "approved":
        fail(409, "draft_approved", "This draft was already approved", revision_id=row["approved_revision_id"], current=_view(row))
    if row["status"] != "open":
        fail(409, "draft_not_open", "This draft cannot be changed now", current=_view(row))
    if row["version"] != version or (sha256 is not None and row["document_sha256"] != sha256):
        fail(409, "stale_draft", "This draft was changed somewhere else", current=_view(row))
    return row


def save(native_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "base_version", "base_sha256", "review"}: the review entries of the next version."""
    _fields(data, {"operation_id", "base_version", "base_sha256", "review", "organize"})
    organizing=data.get('organize',False)
    if type(organizing) is not bool:
        fail(400,'invalid_request','Choose whether to organize these steps')
    op_id = _identifier(data.get("operation_id"), "operation_id")
    base_version, base_sha = data.get("base_version"), data.get("base_sha256")
    if not isinstance(base_version, int) or isinstance(base_version, bool) or not isinstance(base_sha, str) or len(base_sha) != 64:
        fail(400, "invalid_request", "Say which version this changes")
    review = data.get("review")
    try:
        document.check_review(review)
    except document.Invalid as exc:
        fail(400, "invalid_review", "These review entries are not valid", path=exc.path)
    asked = _digest(["save", native_draft_id, base_version, base_sha, document.review_sha256(review)]+(['source-cards/1'] if organizing else []))
    with database() as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "save", asked):
            return _again(conn, current_user, prior)
        row = _current(conn, current_user, native_draft_id, base_version, base_sha)
        if organizing and (json.loads(row['settings_json']).get('profile')!='community-en/12' or review.get('profile')!='source-cards/1'):
            fail(400,'invalid_review','Keep this draft or choose editable steps from its current version')
        if conn.execute("SELECT COUNT(*) FROM native_draft_versions WHERE draft_id=?", (native_draft_id,)).fetchone()[0] >= MOST_VERSIONS:
            fail(409, "draft_edit_limit", "This draft has as many versions as it can keep. Start a new draft from the source")
    said, folder = _checked(_request(row, "native_parse", review,organizing=organizing))
    stored, answer = None, None
    try:
        with SOURCE_LOCK:
            stored = revisions.store(folder / "result.json")
            with database(write=True) as conn:
                access.member_now(conn, current_user)
                if prior := _requested(conn, current_user, op_id, "save", asked):
                    return _again(conn, current_user, prior)
                _current(conn, current_user, native_draft_id, base_version, base_sha)   # nothing came in between
                if stored[0] != said["result"]:
                    fail(409, "document_invalid", "The checked document changed before it was kept")
                version, stamp = base_version + 1, now()
                if organizing:
                    snapshot=json.loads(row['settings_json']);snapshot['profile']='source-cards/1'
                    conn.execute('UPDATE native_drafts SET settings_json=? WHERE id=?',
                        (json.dumps(snapshot,ensure_ascii=False,sort_keys=True),native_draft_id))
                conn.execute("INSERT INTO native_draft_versions (draft_id, version, document_sha256, document_size, review_sha256, blocking, advisory, "
                             "origin, created_at) VALUES (?,?,?,?,?,?,?,'edited',?)",
                             (native_draft_id, version, stored[0], stored[1], said["review"], said["blocking"], said["advisory"], stamp))
                conn.execute("UPDATE native_drafts SET version=?, document_sha256=?, document_size=?, blocking=?, advisory=?, updated_at=?, expires_at=? "
                             "WHERE id=?", (version, stored[0], stored[1], said["blocking"], said["advisory"], stamp, _after(), native_draft_id))
                _record(conn, current_user, op_id, "save", asked, native_draft_id, str(version))
                answer = {**_view(_draft(conn, current_user, native_draft_id)), "saved_version": version}
        return answer
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        if stored and answer is None:   # not kept: let go of the file unless something else uses it
            with SOURCE_LOCK:
                _discard([stored[0]])


def approve(native_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "version", "document_sha256", "source_revision_id", "manifest_sha256", "source_reviewed": true}: make a
    new revision of the pattern with exactly this reviewed document, from the files of the version that was read."""
    _fields(data, {"operation_id", "version", "document_sha256", "source_revision_id", "manifest_sha256", "source_reviewed", "guide_version"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    version, sha256 = data.get("version"), data.get("document_sha256")
    source_revision, manifest_sha = data.get("source_revision_id"), data.get("manifest_sha256")
    if not isinstance(version, int) or isinstance(version, bool) or not all(isinstance(v, str) and 0 < len(v) <= 64 for v in (sha256, source_revision, manifest_sha)):
        fail(400, "invalid_request", "Say exactly what is approved")
    if data.get("source_reviewed") is not True:
        fail(400, "source_not_reviewed", "Compare the draft with its source before approving it")
    asked = _digest(["approve", native_draft_id, version, sha256, source_revision, manifest_sha]+([data['guide_version']] if 'guide_version' in data else []))

    def expected(row):
        if (row["revision_id"], row["manifest_sha256"]) != (source_revision, manifest_sha):
            fail(409, "stale_draft", "This draft was read from another source", current=_view(row))
        if row["blocking"]:
            fail(409, "not_approvable", "Resolve every blocking problem first", current=_view(row))

    with database() as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "approve", asked):
            return _again(conn, current_user, prior)
        row = _current(conn, current_user, native_draft_id, version, sha256)
        expected(row)
        stored = _stored(conn, native_draft_id, version)
    said, _folder = _checked(_request(row, "native_check", stored=stored))
    if said["result"] != sha256 or said["blocking"]:
        fail(409, "not_approvable", "This draft is not ready to approve")
    with SOURCE_LOCK, database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "approve", asked):
            return _again(conn, current_user, prior)
        row = _current(conn, current_user, native_draft_id, version, sha256)
        expected(row)
        if 'guide_version' in data:
            from app.native import guide
            row=guide.bind_source(conn,row,current_user,data['guide_version'])
        revision = _approve(conn, row, stored, current_user)
        stamp = now()
        conn.execute("UPDATE native_drafts SET status='approved', approved_revision_id=?, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                     (revision["id"], stamp, stamp, _after(), native_draft_id))
        _record(conn, current_user, op_id, "approve", asked, native_draft_id, revision["id"])
        answer = {"draft": _view(_draft(conn, current_user, native_draft_id)), "revision": revision}
    _log.info("native draft %s approved into revision %s", native_draft_id, revision["id"])
    return answer


def fingerprint(source_fingerprint: str, native_sha256: str) -> str:
    """A revision with native content is told apart by it; a revision without keeps the fingerprint it always had."""
    return hashlib.sha256(json.dumps([source_fingerprint, {"native": native_sha256}], ensure_ascii=False).encode()).hexdigest()


def _approve(conn, row, stored, user: dict) -> dict:
    """In the approving transaction: the new revision, or the identical one that an earlier approval made."""
    source = conn.execute("SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?", (row["revision_id"], row["recipe_id"])).fetchone()
    if not source:
        fail(409, "source_missing", "The version this draft was read from is gone")
    native_sha = stored["document_sha256"]
    from app.native import formats
    formats.remember(conn, native_sha, document.version_of(json.loads(row['settings_json'])))
    marked = fingerprint(source["fingerprint"], native_sha)
    existing = conn.execute("SELECT r.id, r.number FROM pattern_revisions r JOIN pattern_revision_native n ON n.revision_id=r.id "
                            "WHERE r.recipe_id=? AND r.fingerprint=?", (row["recipe_id"], marked)).fetchone()
    if existing:
        return {"id": existing["id"], "number": existing["number"], "source_number": source["number"]}
    revision_id, stamp = str(uuid.uuid4()), now()
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM pattern_revisions WHERE recipe_id=?", (row["recipe_id"],)).fetchone()[0]
    conn.execute("INSERT INTO pattern_revisions (id, recipe_id, number, fingerprint, title, description, file_type, origin, captured_by, captured_at, facts_json) "
                 "VALUES (?,?,?,?,?,?,?,'captured',?,?,?)", (revision_id, row["recipe_id"], number, marked, source["title"], source["description"],
                                                             source["file_type"], user["id"], stamp, source["facts_json"]))
    conn.execute("INSERT INTO pattern_revision_assets (id, revision_id, role, position, filename, media_type, sha256, size) "
                 "SELECT lower(hex(randomblob(16))), ?, role, position, filename, media_type, sha256, size FROM pattern_revision_assets WHERE revision_id=?",
                 (revision_id, source["id"]))
    readings.attach(conn, source['id'], revision_id, row['file_sha256'])
    conn.execute("INSERT INTO pattern_revision_native (revision_id, source_revision_id, source_number, native_sha256, native_size, manifest_sha256, "
                 "manifest_size, file_sha256, blocking, advisory, approved_by, approved_at) VALUES (?,?,?,?,?,?,?,?,0,?,?,?)",
                 (revision_id, source["id"], source["number"], native_sha, stored["document_size"], row["manifest_sha256"], row["manifest_size"],
                  row["file_sha256"], stored["advisory"], user["id"], stamp))
    from app.charts import service as charts

    component_source=row['component_revision_id'] if 'component_revision_id' in row.keys() else source['id']
    charts.carry(conn, component_source, revision_id, written=False)   # keep its charts and their original approvers
    return {"id": revision_id, "number": number, "source_number": source["number"]}


# ── Approved content ─────────────────────────────────────────────────────────

def native_of(conn, revision_id: str):
    """The written pattern of a revision: approved here, or passed on to its owner (app/native/transfers.py)."""
    from app.native import transfers

    return transfers.native_of(conn, revision_id)


def _native_answer(conn, recipe_id: str, revision_id: str) -> Response:
    native = native_of(conn, revision_id)
    revision = conn.execute("SELECT number FROM pattern_revisions WHERE id=? AND recipe_id=?", (revision_id, recipe_id)).fetchone()
    if not native or not revision:
        fail(404, "native_not_found", "This version has no approved written pattern")
    title = conn.execute("SELECT title FROM pattern_revisions WHERE id=?", (revision_id,)).fetchone()["title"] or "pattern"
    data = revisions.read_asset({"sha256": native["native_sha256"], "size": native["native_size"]})
    suffix = "stitch-native.json" if native["kind"] == "approved" else "stitch-native-transfer.json"
    name = exporting._titled({"title": title}, f" - v{revision['number']}.{suffix}")
    return Response(data, media_type="application/json", headers=exporting._headers(name, len(data)))


def revision_native(recipe_id: str, revision_id: str, current_user: dict = Depends(get_current_user)):
    """The approved document of one of the person's own pattern's revisions."""
    with database() as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        return _native_answer(conn, recipe_id, revision_id)


def project_native(project_id: str, current_user: dict = Depends(get_current_user)):
    """The approved document of the revision that the person's own project is pinned to."""
    from app.projects import service as projects

    with database() as conn:
        access.member_now(conn, current_user)
        project = projects._own(conn, project_id, current_user)
        return _native_answer(conn, project["recipe_id"], project["revision_id"])


# ── The worker that reads new drafts ─────────────────────────────────────────

_wake = threading.Event()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_paused = threading.Event()   # set only by tests, to look at a waiting draft


def wake() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="native-drafts", daemon=True)
            _worker.start()
    _wake.set()


def _work() -> None:
    last_expiry = 0.0
    while True:
        try:
            if time.monotonic() - last_expiry > 3600:
                expire()
                last_expiry = time.monotonic()
            row = None if _paused.is_set() else _next()
            if row is None:
                _wake.wait(60)
                _wake.clear()
                continue
            _run(row)
        except Exception as exc:   # never with what it was about
            _log.error("native worker: %s", type(exc).__name__)
            time.sleep(1)


def _next():
    with database(write=True) as conn:
        if not ready(conn):
            return None
        row = conn.execute(_DRAFT + "WHERE d.status='queued' ORDER BY d.created_at, d.id LIMIT 1").fetchone()
        if row:
            conn.execute("UPDATE native_drafts SET status='running', started_at=? WHERE id=? AND status='queued'", (now(), row["id"]))
        return row


def _still_wanted(draft_id: str) -> bool:
    with database() as conn:
        row = conn.execute("SELECT status, cancel_requested FROM native_drafts WHERE id=?", (draft_id,)).fetchone()
    return bool(row) and row["status"] == "running" and not row["cancel_requested"]


def _run(row) -> None:
    checked = [0.0, True]

    def stop() -> bool:
        if time.monotonic() - checked[0] >= 0.5:
            checked[0], checked[1] = time.monotonic(), _still_wanted(row["id"])
        return not checked[1]

    folder, said = None, {"failure": "internal"}
    try:
        snapshot = json.loads(row["settings_json"])
        settings = snapshot["settings"]
        request = _request(row, "native_parse", document.empty_review(settings["craft"], settings["language"], settings["terminology"], snapshot.get('profile')))
        request["source"]["identity"] = snapshot["identity"]
        said, folder = extraction._child(request, stop, PARSE_SECONDS)
        _publish(row, said, folder)
    except Exception as exc:
        _log.error("native draft %s failed: %s", row["id"], type(exc).__name__)
        _publish(row, {"failure": "internal"}, None)
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _publish(row, said: dict, folder) -> None:
    """Cancelling, deleting the draft, the pattern or the account, or losing the pattern wins over a result that arrives late."""
    with SOURCE_LOCK:
        stored = revisions.store(folder / "result.json") if folder is not None and "result" in said else None
        kept = False
        with database(write=True) as conn:
            current = conn.execute("SELECT * FROM native_drafts WHERE id=?", (row["id"],)).fetchone()
            if current and current["status"] == "running":
                owner = {"id": current["owner_id"]}
                allowed = visibility.has_pattern(conn, current["recipe_id"], owner) and conn.execute(
                    f"SELECT 1 FROM users u WHERE u.id=? AND {access.ACTIVE}", (current["owner_id"],)).fetchone() is not None
                code = said.get("failure")
                if stored and stored[0] != said["result"]:
                    code = "manifest_invalid"
                stamp = now()
                if current["cancel_requested"] or not allowed or code == "cancelled":
                    conn.execute("UPDATE native_drafts SET status='cancelled', finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                                 (stamp, stamp, _after(), row["id"]))
                elif code or not stored:
                    failure = code if code in FAILURES else ("too_large" if code == "too_large" else "internal")
                    conn.execute("UPDATE native_drafts SET status='failed', failure_code=?, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                                 (failure, stamp, stamp, _after(), row["id"]))
                else:
                    conn.execute("INSERT INTO native_draft_versions (draft_id, version, document_sha256, document_size, review_sha256, blocking, advisory, "
                                 "origin, created_at) VALUES (?,1,?,?,?,?,?,'parsed',?)",
                                 (row["id"], stored[0], stored[1], said["review"], said["blocking"], said["advisory"], stamp))
                    conn.execute("UPDATE native_drafts SET status='open', version=1, document_sha256=?, document_size=?, blocking=?, advisory=?, "
                                 "finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                                 (stored[0], stored[1], said["blocking"], said["advisory"], stamp, stamp, _after(), row["id"]))
                    kept = True
                status = conn.execute("SELECT status, failure_code FROM native_drafts WHERE id=?", (row["id"],)).fetchone()
                _log.info("native draft %s %s%s", row["id"], status["status"], f" ({status['failure_code']})" if status["failure_code"] else "")
        if stored and not kept:
            _discard([stored[0]])


# ── Keeping and letting go ───────────────────────────────────────────────────

def _discard(hashes: list[str]) -> None:
    """Hold SOURCE_LOCK, after the commit that let go of them."""
    if hashes:
        with database(write=True) as conn:
            revisions.discard_unused(conn, hashes)


_forget = keeping.forget


def recover() -> None:
    """At start, also of a restored copy: what was waiting or being read is interrupted and never started again by itself."""
    with database(write=True) as conn:
        keeping.interrupt(conn)
    expire()
    wake()


def expire() -> None:
    with SOURCE_LOCK:
        with database(write=True) as conn:
            gone = keeping.forget_expired(conn)
        _discard(gone)


def pattern_gone(conn, recipe_id: str) -> list[str]:
    """In the transaction that deletes a pattern: its drafts go, one being read is stopped. Approved content goes with its
    revision, if that goes too. Returns file hashes."""
    if not ready(conn):
        return []
    hashes = _forget(conn, "d.recipe_id=?", (recipe_id,))
    for row in conn.execute("SELECT n.native_sha256, n.manifest_sha256 FROM pattern_revision_native n JOIN pattern_revisions r ON r.id=n.revision_id "
                            "WHERE r.recipe_id=?", (recipe_id,)):
        hashes += [row[0], row[1]]
    return hashes


def account_gone(conn, user_id: str) -> list[str]:
    """In the transaction that deletes an account. Returns file hashes."""
    if not ready(conn):
        return []
    hashes = _forget(conn, "d.owner_id=?", (user_id,))
    conn.execute("DELETE FROM native_requests WHERE user_id=?", (user_id,))
    return hashes
