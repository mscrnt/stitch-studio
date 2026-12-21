"""Charts (ADR-033, ST-101D1): the owner of a pattern chooses one region of one page of one file of one version, gets
what was read there as a stitch-chart/1 draft, reviews it beside the source, and may approve the exact reviewed document
into a new immutable revision. That revision is the version's files and every component the version already had, as its
own rows with their own approvers and times, plus this chart: a later written approval keeps the charts the same way. A
project stays pinned where it was.

Reading happens in the limited child process (app/extraction/child.py, app/charts/run.py), never in a transaction; what
was read or checked is committed only if the draft is still at the version it was read from. Only the owner sees a draft
or an approved chart, and only while the pattern is in their library; everybody else, administrators too, hears that
there is no such thing. Every request that changes something carries its own id. A draft is kept for 30 days after its
last change or end. Opening an approved chart reads stored bytes only. Logs carry ids and codes only."""
import hashlib
import json
import logging
import math
import shutil
import threading
import time
import uuid

from fastapi import Body, Depends, Query
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.charts import document
from app.charts import stored as keeping
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.extraction import service as extraction
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier
from app.recipes import exporting
from app.sharing import access

_log = logging.getLogger("stitch.charts")

DAYS = 30
MOST_OPEN_EACH, MOST_WAITING, MOST_KEPT_EACH = 2, 16, 50
MOST_VERSIONS, MOST_LISTED, MOST_CHARTS = 100, 20, 12
EXTRACT_SECONDS, CHECK_SECONDS, PAGE_SECONDS = 60, 60, 30
OPEN = ("queued", "running")
MEDIA = ("application/pdf", "image/png", "image/jpeg", "image/webp")
ROLES = ("pdf", "image", "source")   # the files a chart can be read from: never the stored page pictures
CHOICES = ("auto", "vector", "glyph", "raster")
FAILURES = ("source_missing", "source_changed", "document_invalid", "too_large", "timeout", "memory_limit", "internal", "no_lattice",
            "irregular_lattice", "several_lattices", "curves", "raster_content", "too_many_cells", "too_many_kinds", "too_many_texts",
            "region_outside", "page_outside", "unreadable")
_RUNS = threading.BoundedSemaphore(2)   # saves, approvals and page pictures checked at the same time

ready, _after = keeping.ready, keeping.after


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _unavailable():
    fail(404, "chart_draft_not_found", "Draft not found")


# ── Who may see what ─────────────────────────────────────────────────────────

_DRAFT = """SELECT d.*, a.filename, r.number AS revision_number, ar.number AS approved_number FROM chart_drafts d
    LEFT JOIN pattern_revision_assets a ON a.id=d.asset_id LEFT JOIN pattern_revisions r ON r.id=d.revision_id
    LEFT JOIN pattern_revisions ar ON ar.id=d.approved_revision_id """
KEPT = "(d.expires_at IS NULL OR d.expires_at > ?)"


def _draft(conn, user: dict, draft_id: str):
    row = conn.execute(_DRAFT + f"WHERE d.id=? AND d.owner_id=? AND {KEPT}", (draft_id, user["id"], now())).fetchone()
    if not row or not visibility.has_pattern(conn, row["recipe_id"], user):
        _unavailable()
    return row


def _view(row) -> dict:
    keys = ("id", "recipe_id", "revision_id", "revision_number", "asset_id", "filename", "media_type", "file_sha256", "file_size", "status",
            "failure_code", "version", "document_sha256", "blocking", "advisory", "approved_revision_id", "approved_number", "created_at",
            "started_at", "finished_at", "updated_at", "expires_at")
    return {**{key: row[key] for key in keys}, "cancel_requested": bool(row["cancel_requested"]), "selection": json.loads(row["selection_json"])}


def _requested(conn, user: dict, op_id: str, purpose: str, asked: str):
    row = conn.execute("SELECT * FROM chart_requests WHERE user_id=? AND operation_id=?", (user["id"], op_id)).fetchone()
    if row and (row["purpose"] != purpose or row["request_sha256"] != asked):
        fail(409, "operation_reused", "This request was already used for something else")
    return row


def _record(conn, user: dict, op_id: str, purpose: str, asked: str, draft_id: str, outcome: str | None = None) -> None:
    conn.execute("INSERT INTO chart_requests (user_id, operation_id, purpose, request_sha256, draft_id, outcome, created_at) VALUES (?,?,?,?,?,?,?)",
                 (user["id"], op_id, purpose, asked, draft_id, outcome, now()))


def _again(conn, user: dict, prior) -> dict:
    """What a repeated request answers: what it did, read now, or that the draft is gone. Nothing is made again."""
    if prior["purpose"] == "approve":
        revision = conn.execute("SELECT r.id, r.number, r.recipe_id FROM pattern_revisions r WHERE r.id=?", (prior["outcome"],)).fetchone()
        if not revision or not visibility.has_pattern(conn, revision["recipe_id"], user):
            fail(410, "chart_draft_gone", "This approval's pattern or version is gone")
        row = conn.execute(_DRAFT + f"WHERE d.id=? AND d.owner_id=? AND {KEPT}", (prior["draft_id"], user["id"], now())).fetchone()
        return {"draft": _view(row) if row else None, "revision": {"id": revision["id"], "number": revision["number"]}}
    if prior["purpose"] == "delete":
        return {"deleted": True}
    row = conn.execute(_DRAFT + f"WHERE d.id=? AND d.owner_id=? AND {KEPT}", (prior["draft_id"], user["id"], now())).fetchone()
    if not row or not visibility.has_pattern(conn, row["recipe_id"], user):
        fail(410, "chart_draft_gone", "This draft was deleted")
    answer = _view(row)
    if prior["purpose"] == "save":
        answer["saved_version"] = int(prior["outcome"])
    return answer


def _revision(conn, user: dict, recipe_id: str, revision_id: str):
    visibility.require_confirmed(conn, [recipe_id], user)
    row = conn.execute("SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?", (revision_id, recipe_id)).fetchone()
    if not row:
        fail(404, "revision_not_found", "Pattern revision not found")
    return row


def _sources(conn, revision_id: str) -> list[dict]:
    return [item for item in revisions.assets_of(conn, revision_id) if item["role"] in ROLES and item["media_type"] in MEDIA]


def _selection(value, media_type: str) -> dict:
    """{"page", "region": [x0, y0, x1, y1], "legend_region", "kind"}: where on the page, in its own units (points of the page
    as it is shown, or pixels of the picture as it is shown)."""
    box = lambda v: isinstance(v, list) and len(v) == 4 and all(isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)
                                                                 and 0 <= n <= document.MOST_FRAME for n in v) and v[0] < v[2] and v[1] < v[3]
    pdf = media_type == "application/pdf"
    if not isinstance(value, dict) or set(value) != {"page", "region", "legend_region", "kind"} or not box(value["region"]) \
            or value["kind"] not in CHOICES or not (value["legend_region"] is None or (pdf and box(value["legend_region"]))):
        fail(400, "invalid_selection", "Choose the page and the region of the chart")
    page = value["page"]
    if pdf != (isinstance(page, int) and not isinstance(page, bool) and 1 <= page <= 500) or (not pdf and page is not None) \
            or (not pdf and value["kind"] not in ("auto", "raster")):
        fail(400, "invalid_selection", "Choose the page and the region of the chart")
    return {"page": page, "region": [round(float(v), 2) for v in value["region"]],
            "legend_region": [round(float(v), 2) for v in value["legend_region"]] if value["legend_region"] else None, "kind": value["kind"]}


# ── Choosing what to read ────────────────────────────────────────────────────

def sources(recipe_id: str, revision_id: str, current_user: dict = Depends(get_current_user)):
    """The files of one of the person's own versions that a chart can be read from."""
    with database() as conn:
        access.member_now(conn, current_user)
        _revision(conn, current_user, recipe_id, revision_id)
        return {"items": [{key: item[key] for key in ("id", "role", "position", "filename", "media_type", "sha256", "size")}
                          for item in _sources(conn, revision_id)], "charts": len(charts_of(conn, revision_id)), "most_charts": MOST_CHARTS}


def _picture(asset: dict, page: int | None) -> Response:
    request = {"mode": "chart_page", "seconds": PAGE_SECONDS, "page": page or 1,
               "source": {"path": str(revisions.blob_path(asset["sha256"])), "sha256": asset["sha256"], "size": asset["size"],
                          "media_type": asset["media_type"]}}
    with _RUNS:
        said, folder = extraction._child(request, lambda: False, PAGE_SECONDS)
    if "result" not in said:
        code = said.get("failure", "internal")
        if code in ("source_missing", "source_changed"):
            fail(409, code, "The saved file of this version is missing or damaged")
        if code == "page_outside":
            fail(404, "page_not_found", "This file has no such page")
        fail(422, "page_unreadable", "This page could not be drawn", code=code if code in FAILURES else "internal")
    try:
        data = (folder / "result.png").read_bytes()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if hashlib.sha256(data).hexdigest() != said["result"]:
        fail(500, "page_unreadable", "This page could not be drawn")
    about = json.dumps(said["about"], separators=(",", ":"))
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, no-store", "X-Chart-About": about})


def page_picture(recipe_id: str, revision_id: str, asset_id: str, page: int = Query(1, ge=1, le=500),
                 current_user: dict = Depends(get_current_user)):
    """One page of one of the person's own files, drawn from its exact bytes, to choose a chart's region on."""
    with database() as conn:
        access.member_now(conn, current_user)
        _revision(conn, current_user, recipe_id, revision_id)
        asset = next((item for item in _sources(conn, revision_id) if item["id"] == asset_id), None)
    if not asset:
        fail(404, "asset_not_found", "File not found in this version")
    return _picture(asset, page if asset["media_type"] == "application/pdf" else None)


# ── Drafts ───────────────────────────────────────────────────────────────────

def listed(recipe_id: str, before: str = Query(""), current_user: dict = Depends(get_current_user)):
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
        return {"items": [_view(row) for row in rows], "days": DAYS, "next": f"{rows[-1]['created_at']}|{rows[-1]['id']}" if more else None}


def _room(conn, user: dict) -> None:
    if conn.execute(f"SELECT COUNT(*) FROM chart_drafts WHERE owner_id=? AND status IN {OPEN}", (user["id"],)).fetchone()[0] >= MOST_OPEN_EACH \
            or conn.execute("SELECT COUNT(*) FROM chart_drafts WHERE status='queued'").fetchone()[0] >= MOST_WAITING:
        fail(429, "charts_busy", "Other charts are still being read. Try again when they are done")


def create(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "revision_id", "asset_id", "selection"}: read this region of this file of this version."""
    _fields(data, {"operation_id", "revision_id", "asset_id", "selection"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    revision_id = _identifier(data.get("revision_id"), "revision_id")
    asset_id = _identifier(data.get("asset_id"), "asset_id")
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        prior = conn.execute("SELECT * FROM chart_requests WHERE user_id=? AND operation_id=?", (current_user["id"], op_id)).fetchone()
        if prior:   # answered before anything is looked up again
            asked = _digest(["create", recipe_id, revision_id, asset_id, data.get("selection")])
            return _again(conn, current_user, _requested(conn, current_user, op_id, "create", asked))
        _revision(conn, current_user, recipe_id, revision_id)
        asset = next((item for item in _sources(conn, revision_id) if item["id"] == asset_id), None)
        if not asset:
            fail(404, "asset_not_found", "File not found in this version")
        selection = _selection(data.get("selection"), asset["media_type"])
        asked = _digest(["create", recipe_id, revision_id, asset_id, data.get("selection")])
        _room(conn, current_user)
        if conn.execute(f"SELECT COUNT(*) FROM chart_drafts d WHERE d.owner_id=? AND {KEPT}", (current_user["id"], now())).fetchone()[0] >= MOST_KEPT_EACH:
            fail(429, "too_many_drafts", "Delete some drafts first")
        draft_id, stamp = str(uuid.uuid4()), now()
        conn.execute("INSERT INTO chart_drafts (id, owner_id, recipe_id, revision_id, asset_id, file_sha256, file_size, media_type, selection_json, "
                     "status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,'queued',?,?)",
                     (draft_id, current_user["id"], recipe_id, revision_id, asset_id, asset["sha256"], asset["size"], asset["media_type"],
                      json.dumps(selection, sort_keys=True), stamp, stamp))
        _record(conn, current_user, op_id, "create", asked, draft_id)
        answer = _view(conn.execute(_DRAFT + "WHERE d.id=?", (draft_id,)).fetchone())
    _log.info("chart draft %s queued", draft_id)
    wake()
    return answer


def one(chart_draft_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        return _view(_draft(conn, current_user, chart_draft_id))


def versions(chart_draft_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        _draft(conn, current_user, chart_draft_id)
        rows = conn.execute("SELECT version, document_sha256, document_size, blocking, advisory, origin, created_at FROM chart_draft_versions "
                            "WHERE draft_id=? ORDER BY version DESC", (chart_draft_id,)).fetchall()
        return {"items": [dict(row) for row in rows]}


def _stored(conn, draft_id: str, version: int):
    return conn.execute("SELECT * FROM chart_draft_versions WHERE draft_id=? AND version=?", (draft_id, version)).fetchone()


def _version_of(conn, user: dict, draft_id: str, version: int):
    row = _draft(conn, user, draft_id)
    stored = _stored(conn, draft_id, version or row["version"]) if row["version"] else None
    if not stored:
        fail(404, "version_not_found", "This version of the draft does not exist")
    return row, stored


def _json_with(meta: dict, data: bytes) -> Response:
    body = json.dumps(meta, ensure_ascii=False)[:-1] + ',"document":' + data.decode("utf-8") + "}"
    return Response(body.encode("utf-8"), media_type="application/json", headers={"Cache-Control": "private, no-store"})


def read_document(chart_draft_id: str, version: int = Query(0, ge=0), current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        row, stored = _version_of(conn, current_user, chart_draft_id, version)
        view = _view(row)
    data = revisions.read_asset({"sha256": stored["document_sha256"], "size": stored["document_size"]})
    return _json_with({"draft": view, "version": stored["version"], "document_sha256": stored["document_sha256"]}, data)


def preview(chart_draft_id: str, version: int = Query(0, ge=0), current_user: dict = Depends(get_current_user)):
    """The picture of the region that one version was read from, as it was made then."""
    with database() as conn:
        access.member_now(conn, current_user)
        _row, stored = _version_of(conn, current_user, chart_draft_id, version)
    data = revisions.read_asset({"sha256": stored["preview_sha256"], "size": stored["preview_size"]})
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, no-store"})


def draft_page(chart_draft_id: str, page: int = Query(1, ge=1, le=500), current_user: dict = Depends(get_current_user)):
    """A page of the very file the draft reads, to choose another region on."""
    with database() as conn:
        access.member_now(conn, current_user)
        row = _draft(conn, current_user, chart_draft_id)
        asset = conn.execute("SELECT * FROM pattern_revision_assets WHERE id=? AND revision_id=?", (row["asset_id"], row["revision_id"])).fetchone()
    if not asset or asset["sha256"] != row["file_sha256"]:
        fail(409, "source_missing", "The file this draft reads is gone")
    return _picture(dict(asset), page if asset["media_type"] == "application/pdf" else None)


def download(chart_draft_id: str, version: int = Query(0, ge=0), current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        row, stored = _version_of(conn, current_user, chart_draft_id, version)
        title = _title(conn, row["recipe_id"])
    data = revisions.read_asset({"sha256": stored["document_sha256"], "size": stored["document_size"]})
    name = exporting._titled({"title": title}, f" - chart draft {stored['version']} (v{row['revision_number']}).stitch-chart.json")
    return Response(data, media_type="application/json", headers=exporting._headers(name, len(data)))


def _title(conn, recipe_id: str) -> str:
    found = conn.execute("SELECT title FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    return (found["title"] if found else "") or "pattern"


def cancel(chart_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id"}. Waiting reading ends at once; running reading is stopped by its worker. Anything else stays."""
    _fields(data, {"operation_id"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    asked = _digest(["cancel", chart_draft_id])
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "cancel", asked):
            return _again(conn, current_user, prior)
        row = _draft(conn, current_user, chart_draft_id)
        if row["status"] == "queued":
            stamp = now()
            status = "open" if row["version"] else "cancelled"   # a new region that was not read leaves the version that was
            conn.execute("UPDATE chart_drafts SET status=?, cancel_requested=0, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                         (status, stamp, stamp, _after(), chart_draft_id))
        elif row["status"] == "running":
            conn.execute("UPDATE chart_drafts SET cancel_requested=1 WHERE id=?", (chart_draft_id,))
        _record(conn, current_user, op_id, "cancel", asked, chart_draft_id)
        return _view(_draft(conn, current_user, chart_draft_id))


def delete(chart_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id"}. Removes the draft and its versions now; reading in progress is stopped. Approved charts stay."""
    _fields(data, {"operation_id"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    asked = _digest(["delete", chart_draft_id])
    with SOURCE_LOCK:
        with database(write=True) as conn:
            access.member_now(conn, current_user)
            if _requested(conn, current_user, op_id, "delete", asked):
                return {"deleted": True}
            _draft(conn, current_user, chart_draft_id)
            gone = keeping.forget(conn, "d.id=?", (chart_draft_id,))
            _record(conn, current_user, op_id, "delete", asked, chart_draft_id)
        _discard(gone)
    _log.info("chart draft %s deleted by its owner", chart_draft_id)
    return {"deleted": True}


# ── Saving, choosing again and approving: checked outside, committed only at the version that was checked ──

def _base(data: dict) -> tuple[int, str | None]:
    base_version, base_sha = data.get("base_version"), data.get("base_sha256")
    if not isinstance(base_version, int) or isinstance(base_version, bool) or base_version < 0 \
            or not (base_sha is None or (isinstance(base_sha, str) and len(base_sha) == 64)) or (base_version > 0) != (base_sha is not None):
        fail(400, "invalid_request", "Say which version this changes")
    return base_version, base_sha


def _current(conn, user: dict, draft_id: str, version: int, sha256: str | None, statuses=("open",)):
    """The draft, at exactly this version and document, in one of these states; anything else is refused with what it is now."""
    row = _draft(conn, user, draft_id)
    if row["status"] == "approved":
        fail(409, "draft_approved", "This draft was already approved", revision_id=row["approved_revision_id"], current=_view(row))
    if row["status"] not in statuses:
        fail(409, "draft_not_open", "This draft cannot be changed now", current=_view(row))
    if row["version"] != version or row["document_sha256"] != sha256:
        fail(409, "stale_draft", "This draft was changed somewhere else", current=_view(row))
    return row


def _document_of(stored) -> dict:
    return {"path": str(revisions.blob_path(stored["document_sha256"])), "sha256": stored["document_sha256"], "size": stored["document_size"]}


def _refused(said: dict):
    code = said.get("failure", "internal")
    if code == "review_invalid":
        fail(400, "invalid_review", "These review entries are not valid", path=said.get("path", ""))
    if code == "too_large":
        fail(413, "draft_too_large", "This draft is too large")
    if code in ("source_missing", "source_changed"):
        fail(409, code, "The saved document of this draft is missing or damaged")
    if code == "document_invalid":
        fail(409, "document_invalid", "The saved document of this draft is not valid")
    if code in ("timeout", "memory_limit"):
        fail(422, f"check_{code}", "Checking this draft took too long or too much memory")
    _log.error("chart check failed: %s", code)
    fail(500, "check_failed", "This draft could not be checked")


def _checked(request: dict) -> tuple[dict, object]:
    with _RUNS:
        said, folder = extraction._child(request, lambda: False, request["seconds"])
    if "result" not in said:
        _refused(said)
    return said, folder


def save(chart_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "base_version", "base_sha256", "review"}: the review of the next version."""
    _fields(data, {"operation_id", "base_version", "base_sha256", "review"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    base_version, base_sha = _base(data)
    review = data.get("review")
    try:
        document.check_review(review)
    except document.Invalid as exc:
        fail(400, "invalid_review", "These review entries are not valid", path=exc.path)
    asked = _digest(["save", chart_draft_id, base_version, base_sha, document.review_sha256(review)])
    with database() as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "save", asked):
            return _again(conn, current_user, prior)
        _current(conn, current_user, chart_draft_id, base_version, base_sha)
        if conn.execute("SELECT COUNT(*) FROM chart_draft_versions WHERE draft_id=?", (chart_draft_id,)).fetchone()[0] >= MOST_VERSIONS:
            fail(409, "draft_edit_limit", "This draft has as many versions as it can keep. Start a new draft from the source")
        stored = _stored(conn, chart_draft_id, base_version)
    said, folder = _checked({"mode": "chart_derive", "seconds": CHECK_SECONDS, "document": _document_of(stored), "review": review})
    kept, answer = None, None
    try:
        with SOURCE_LOCK:
            kept = revisions.store(folder / "result.json")
            with database(write=True) as conn:
                access.member_now(conn, current_user)
                if prior := _requested(conn, current_user, op_id, "save", asked):
                    return _again(conn, current_user, prior)
                _current(conn, current_user, chart_draft_id, base_version, base_sha)   # nothing came in between
                if kept[0] != said["result"]:
                    fail(409, "document_invalid", "The checked document changed before it was kept")
                version, stamp = base_version + 1, now()
                conn.execute("INSERT INTO chart_draft_versions (draft_id, version, document_sha256, document_size, preview_sha256, preview_size, "
                             "review_sha256, blocking, advisory, origin, created_at) VALUES (?,?,?,?,?,?,?,?,?,'edited',?)",
                             (chart_draft_id, version, kept[0], kept[1], stored["preview_sha256"], stored["preview_size"], said["review"],
                              said["blocking"], said["advisory"], stamp))
                conn.execute("UPDATE chart_drafts SET version=?, document_sha256=?, document_size=?, blocking=?, advisory=?, failure_code=NULL, "
                             "updated_at=?, expires_at=? WHERE id=?",
                             (version, kept[0], kept[1], said["blocking"], said["advisory"], stamp, _after(), chart_draft_id))
                _record(conn, current_user, op_id, "save", asked, chart_draft_id, str(version))
                answer = {**_view(_draft(conn, current_user, chart_draft_id)), "saved_version": version}
        return answer
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        if kept and answer is None:
            with SOURCE_LOCK:
                _discard([kept[0]])


def reselect(chart_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "base_version", "base_sha256", "selection"}: read another region (or page, or way of reading) of the
    same file. Decisions that depend on where cells are do not carry over to the new grid; they are counted as outdated."""
    _fields(data, {"operation_id", "base_version", "base_sha256", "selection"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    base_version, base_sha = _base(data)
    asked = _digest(["reselect", chart_draft_id, base_version, base_sha, data.get("selection")])
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "reselect", asked):
            return _again(conn, current_user, prior)
        row = _current(conn, current_user, chart_draft_id, base_version, base_sha, ("open", "failed", "cancelled", "interrupted"))
        selection = _selection(data.get("selection"), row["media_type"])
        _room(conn, current_user)
        if conn.execute("SELECT COUNT(*) FROM chart_draft_versions WHERE draft_id=?", (chart_draft_id,)).fetchone()[0] >= MOST_VERSIONS:
            fail(409, "draft_edit_limit", "This draft has as many versions as it can keep. Start a new draft from the source")
        conn.execute("UPDATE chart_drafts SET status='queued', selection_json=?, failure_code=NULL, cancel_requested=0, started_at=NULL, "
                     "finished_at=NULL, updated_at=?, expires_at=NULL WHERE id=?", (json.dumps(selection, sort_keys=True), now(), chart_draft_id))
        _record(conn, current_user, op_id, "reselect", asked, chart_draft_id)
        answer = _view(_draft(conn, current_user, chart_draft_id))
    wake()
    return answer


def approve(chart_draft_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """{"operation_id", "version", "document_sha256", "source_revision_id", "file_sha256", "source_reviewed": true}: make a
    new revision of the pattern with exactly this reviewed chart, from the files of the version it was read from."""
    _fields(data, {"operation_id", "version", "document_sha256", "source_revision_id", "file_sha256", "source_reviewed"})
    op_id = _identifier(data.get("operation_id"), "operation_id")
    version, sha256 = data.get("version"), data.get("document_sha256")
    source_revision, file_sha = data.get("source_revision_id"), data.get("file_sha256")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1 \
            or not all(isinstance(v, str) and 0 < len(v) <= 64 for v in (sha256, source_revision, file_sha)):
        fail(400, "invalid_request", "Say exactly what is approved")
    if data.get("source_reviewed") is not True:
        fail(400, "source_not_reviewed", "Compare the chart with its source before approving it")
    asked = _digest(["approve", chart_draft_id, version, sha256, source_revision, file_sha])

    def expected(row):
        if (row["revision_id"], row["file_sha256"]) != (source_revision, file_sha):
            fail(409, "stale_draft", "This draft was read from another source", current=_view(row))
        if row["blocking"]:
            fail(409, "not_approvable", "Resolve every blocking problem first", current=_view(row))

    with database() as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "approve", asked):
            return _again(conn, current_user, prior)
        row = _current(conn, current_user, chart_draft_id, version, sha256)
        expected(row)
        stored = _stored(conn, chart_draft_id, version)
    said, _folder = _checked({"mode": "chart_check", "seconds": CHECK_SECONDS, "document": _document_of(stored)})
    if said["result"] != sha256 or said["blocking"] or not said.get("approvable"):
        fail(409, "not_approvable", "This chart is not ready to approve")
    approved = json.loads(revisions.read_asset({"sha256": stored["document_sha256"], "size": stored["document_size"]}))
    about = {"title": approved["review"]["title"], "kind": approved["detection"]["source"]["kind"], "page": approved["detection"]["source"]["page"]}
    del approved
    with SOURCE_LOCK, database(write=True) as conn:
        access.member_now(conn, current_user)
        if prior := _requested(conn, current_user, op_id, "approve", asked):
            return _again(conn, current_user, prior)
        row = _current(conn, current_user, chart_draft_id, version, sha256)
        expected(row)
        revision = _approve(conn, row, stored, about, current_user)
        stamp = now()
        conn.execute("UPDATE chart_drafts SET status='approved', approved_revision_id=?, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                     (revision["id"], stamp, stamp, _after(), chart_draft_id))
        _record(conn, current_user, op_id, "approve", asked, chart_draft_id, revision["id"])
        answer = {"draft": _view(_draft(conn, current_user, chart_draft_id)), "revision": revision}
    _log.info("chart draft %s approved into revision %s", chart_draft_id, revision["id"])
    return answer


def fingerprint(source_fingerprint: str, chart_sha256: str) -> str:
    """A revision is told apart by each chart approved into it; a revision without keeps the fingerprint it always had."""
    return hashlib.sha256(json.dumps([source_fingerprint, {"chart": chart_sha256}], ensure_ascii=False).encode()).hexdigest()


def _approve(conn, row, stored, about: dict, user: dict) -> dict:
    """In the approving transaction: the new revision, or the identical one an earlier approval made."""
    source = conn.execute("SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?", (row["revision_id"], row["recipe_id"])).fetchone()
    if not source:
        fail(409, "source_missing", "The version this draft was read from is gone")
    if not any(item["sha256"] == row["file_sha256"] and item["size"] == row["file_size"] for item in _sources(conn, source["id"])):
        fail(409, "source_missing", "The file this draft was read from is not in that version any more")
    chart_sha = stored["document_sha256"]
    marked = fingerprint(source["fingerprint"], chart_sha)
    existing = conn.execute("SELECT r.id, r.number FROM pattern_revisions r JOIN pattern_revision_chart c ON c.revision_id=r.id "
                            "WHERE r.recipe_id=? AND r.fingerprint=? AND c.chart_sha256=?", (row["recipe_id"], marked, chart_sha)).fetchone()
    if existing:
        return {"id": existing["id"], "number": existing["number"], "source_number": source["number"]}
    had = charts_of(conn, source["id"])
    if any(item["chart_sha256"] == chart_sha for item in had):
        fail(409, "chart_already_there", "This version already has this chart", revision_id=source["id"])
    if len(had) >= MOST_CHARTS:
        fail(409, "too_many_charts", f"A version can have at most {MOST_CHARTS} charts")
    revision_id, stamp = str(uuid.uuid4()), now()
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM pattern_revisions WHERE recipe_id=?", (row["recipe_id"],)).fetchone()[0]
    conn.execute("INSERT INTO pattern_revisions (id, recipe_id, number, fingerprint, title, description, file_type, origin, captured_by, captured_at, facts_json) "
                 "VALUES (?,?,?,?,?,?,?,'captured',?,?,?)", (revision_id, row["recipe_id"], number, marked, source["title"], source["description"],
                                                             source["file_type"], user["id"], stamp, source["facts_json"]))
    conn.execute("INSERT INTO pattern_revision_assets (id, revision_id, role, position, filename, media_type, sha256, size) "
                 "SELECT lower(hex(randomblob(16))), ?, role, position, filename, media_type, sha256, size FROM pattern_revision_assets WHERE revision_id=?",
                 (revision_id, source["id"]))
    carry(conn, source["id"], revision_id)
    conn.execute("INSERT INTO pattern_revision_chart (revision_id, position, chart_sha256, chart_size, preview_sha256, preview_size, file_sha256, file_size, "
                 "media_type, source_kind, page, title, source_number, advisory, blocking, approved_by, approved_at, carried) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,0)",
                 (revision_id, len(had), chart_sha, stored["document_size"], stored["preview_sha256"], stored["preview_size"], row["file_sha256"],
                  row["file_size"], row["media_type"], about["kind"], about["page"], about["title"][:document.MOST_TITLE], source["number"], stored["advisory"],
                  user["id"], stamp))
    return {"id": revision_id, "number": number, "source_number": source["number"]}


_CHART_COLUMNS = ("position", "chart_sha256", "chart_size", "preview_sha256", "preview_size", "file_sha256", "file_size", "media_type",
                  "source_kind", "page", "title", "source_number", "advisory", "blocking", "approved_by", "approved_at")


def carry(conn, from_id: str, to_id: str, written: bool = True) -> None:
    """In the transaction that makes revision to_id from from_id (same pattern, same files): every component from_id has
    becomes to_id's own row with the same values, approver and time. Nothing points back, so nothing is lost when from_id
    goes, there is no chain to follow and nobody becomes a new approver. Each component's file must be among the files."""
    files = {item["sha256"] for item in revisions.assets_of(conn, to_id) if item["role"] in ("pdf", "image", "text", "source")}
    if written:
        native = conn.execute("SELECT * FROM pattern_revision_native WHERE revision_id=?", (from_id,)).fetchone() \
            if keeping_native_ready(conn) else None
        if native:
            if native["file_sha256"] not in files:
                fail(409, "component_source_missing", "A component of this version was read from a file it does not have")
            columns = [key for key in native.keys() if key != "revision_id"]
            conn.execute(f"INSERT INTO pattern_revision_native (revision_id, {', '.join(columns)}) VALUES (?{', ?' * len(columns)})",
                         (to_id, *(native[key] for key in columns)))
        received = conn.execute("SELECT x.*, p.source_file_sha256 FROM pattern_revision_native_received x JOIN native_projections p "
                                "ON p.sha256=x.transfer_sha256 WHERE x.revision_id=?", (from_id,)).fetchone() if received_ready(conn) else None
        if received:
            if received["source_file_sha256"] not in files:
                fail(409, "component_source_missing", "A component of this version was read from a file it does not have")
            conn.execute("INSERT INTO pattern_revision_native_received (revision_id, source_revision_id, transfer_sha256, came_from, created_by, created_at) "
                         "VALUES (?,?,?,?,?,?)", (to_id, received["source_revision_id"], received["transfer_sha256"], received["came_from"],
                                                  received["created_by"], received["created_at"]))
    if not ready(conn):
        return
    for item in charts_of(conn, from_id):
        if item["file_sha256"] not in files:
            fail(409, "component_source_missing", "A component of this version was read from a file it does not have")
        if item['kind'] == 'received':
            received = conn.execute('SELECT * FROM pattern_revision_chart_received WHERE revision_id=? AND position=?', (from_id, item['position'])).fetchone()
            conn.execute('INSERT INTO pattern_revision_chart_received (revision_id,position,transfer_sha256,source_number,came_from,created_by,created_at,carried) '
                         'VALUES (?,?,?,?,?,?,?,1)', (to_id, received['position'], received['transfer_sha256'], received['source_number'],
                                                    received['came_from'], received['created_by'], received['created_at']))
        else:
            conn.execute(f"INSERT INTO pattern_revision_chart (revision_id, {', '.join(_CHART_COLUMNS)}, carried) VALUES (?{', ?' * len(_CHART_COLUMNS)}, 1)",
                         (to_id, *(item[key] for key in _CHART_COLUMNS)))


def keeping_native_ready(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_revision_native'").fetchone() is not None


def received_ready(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_revision_native_received'").fetchone() is not None


# ── Approved charts ──────────────────────────────────────────────────────────

def charts_of(conn, revision_id: str) -> list:
    """The charts of a revision, in order; empty before version 21."""
    if not ready(conn):
        return []
    rows = [{**dict(row), 'kind': 'approved', 'received_at': None} for row in conn.execute("SELECT * FROM pattern_revision_chart WHERE revision_id=? ORDER BY position", (revision_id,))]
    if keeping.passing_on(conn):
        rows += [dict(row) for row in conn.execute("SELECT c.position,p.sha256 AS chart_sha256,p.size AS chart_size,p.preview_sha256,p.preview_size,"
                 "p.file_sha256,p.file_size,p.media_type,p.source_kind,p.page,p.title,c.source_number,p.advisory,0 AS blocking,'' AS approved_by,"
                 "NULL AS approved_at,c.carried,'received' AS kind,c.created_at AS received_at FROM pattern_revision_chart_received c "
                 "JOIN chart_projections p ON p.sha256=c.transfer_sha256 WHERE c.revision_id=?", (revision_id,))]
    return sorted(rows, key=lambda row: row['position'])


def described(row) -> dict:
    return {"position": row["position"], "schema": 'stitch-chart-transfer' if row.get('kind') == 'received' else document.SCHEMA, "version": document.VERSION, "sha256": row["chart_sha256"],
            "size": row["chart_size"], "title": row["title"], "source_kind": row["source_kind"], "page": row["page"],
            "media_type": row["media_type"], "file_sha256": row["file_sha256"], "source_number": row["source_number"],
            "advisory": row["advisory"], "approved_at": row["approved_at"], "received_at": row.get('received_at'), "carried": bool(row["carried"])}


def revision_charts(recipe_id: str, revision_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        _revision(conn, current_user, recipe_id, revision_id)
        return {"items": [described(row) for row in charts_of(conn, revision_id)]}


def _chart(conn, user: dict, recipe_id: str, revision_id: str, position: int):
    _revision(conn, user, recipe_id, revision_id)
    row = next((row for row in charts_of(conn, revision_id) if row['position'] == position), None)
    if not row:
        fail(404, "chart_not_found", "This version has no such chart")
    return row


def revision_chart(recipe_id: str, revision_id: str, position: int, current_user: dict = Depends(get_current_user)):
    """One approved chart, exactly as it was approved: stored bytes only, nothing is read or converted again."""
    with database() as conn:
        access.member_now(conn, current_user)
        row = _chart(conn, current_user, recipe_id, revision_id, position)
        number = conn.execute("SELECT number FROM pattern_revisions WHERE id=?", (revision_id,)).fetchone()["number"]
    data = revisions.read_asset({"sha256": row["chart_sha256"], "size": row["chart_size"]})
    return _json_with({"chart": described(row), "revision_number": number}, data)


def revision_chart_preview(recipe_id: str, revision_id: str, position: int, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        row = _chart(conn, current_user, recipe_id, revision_id, position)
    data = revisions.read_asset({"sha256": row["preview_sha256"], "size": row["preview_size"]})
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, no-store"})


def revision_chart_download(recipe_id: str, revision_id: str, position: int, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        row = _chart(conn, current_user, recipe_id, revision_id, position)
        number = conn.execute("SELECT number FROM pattern_revisions WHERE id=?", (revision_id,)).fetchone()["number"]
        title = _title(conn, recipe_id)
    data = revisions.read_asset({"sha256": row["chart_sha256"], "size": row["chart_size"]})
    schema = 'stitch-chart-transfer' if row['kind'] == 'received' else 'stitch-chart'
    name = exporting._titled({"title": title}, f" - v{number} chart {row['position'] + 1}.{schema}.json")
    return Response(data, media_type="application/json", headers=exporting._headers(name, len(data)))


# ── The worker that reads new regions ────────────────────────────────────────

_wake = threading.Event()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_paused = threading.Event()   # set only by tests, to look at a waiting draft


def wake() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="chart-drafts", daemon=True)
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
            _log.error("chart worker: %s", type(exc).__name__)
            time.sleep(1)


def _next():
    with database(write=True) as conn:
        if not ready(conn):
            return None
        row = conn.execute(_DRAFT + "WHERE d.status='queued' ORDER BY d.created_at, d.id LIMIT 1").fetchone()
        if row:
            conn.execute("UPDATE chart_drafts SET status='running', started_at=? WHERE id=? AND status='queued'", (now(), row["id"]))
            row = conn.execute(_DRAFT + "WHERE d.id=?", (row["id"],)).fetchone()
        return row


def _still_wanted(draft_id: str) -> bool:
    with database() as conn:
        row = conn.execute("SELECT status, cancel_requested FROM chart_drafts WHERE id=?", (draft_id,)).fetchone()
    return bool(row) and row["status"] == "running" and not row["cancel_requested"]


def _run(row) -> None:
    checked = [0.0, True]

    def stop() -> bool:
        if time.monotonic() - checked[0] >= 0.5:
            checked[0], checked[1] = time.monotonic(), _still_wanted(row["id"])
        return not checked[1]

    folder, said = None, {"failure": "internal"}
    try:
        review = None
        if row["version"]:
            with database() as conn:
                stored = _stored(conn, row["id"], row["version"])
            review = json.loads(revisions.read_asset({"sha256": stored["document_sha256"], "size": stored["document_size"]}))["review"]
        request = {"mode": "chart_extract", "seconds": EXTRACT_SECONDS, "selection": json.loads(row["selection_json"]), "review": review,
                   "source": {"path": str(revisions.blob_path(row["file_sha256"])), "sha256": row["file_sha256"], "size": row["file_size"],
                              "media_type": row["media_type"]}}
        said, folder = extraction._child(request, stop, EXTRACT_SECONDS)
        _publish(row, said, folder)
    except Exception as exc:
        _log.error("chart draft %s failed: %s", row["id"], type(exc).__name__)
        _publish(row, {"failure": "internal"}, None)
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _publish(row, said: dict, folder) -> None:
    """Cancelling, deleting the draft, the pattern or the account, or losing the pattern wins over a result that arrives late."""
    with SOURCE_LOCK:
        kept = []
        if folder is not None and "result" in said:
            kept = [revisions.store(folder / "result.json"), revisions.store(folder / "preview.png")]
        used = False
        with database(write=True) as conn:
            current = conn.execute("SELECT * FROM chart_drafts WHERE id=?", (row["id"],)).fetchone()
            if current and current["status"] == "running":
                owner = {"id": current["owner_id"]}
                allowed = visibility.has_pattern(conn, current["recipe_id"], owner) and conn.execute(
                    f"SELECT 1 FROM users u WHERE u.id=? AND {access.ACTIVE}", (current["owner_id"],)).fetchone() is not None
                code = said.get("failure")
                if kept and (kept[0][0] != said["result"] or kept[1][0] != said.get("preview")):
                    code = "document_invalid"
                stamp = now()
                earlier = "open" if current["version"] else None   # choosing again leaves the version that was, when it ends otherwise
                if current["cancel_requested"] or not allowed or code == "cancelled":
                    conn.execute("UPDATE chart_drafts SET status=?, cancel_requested=0, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                                 (earlier or "cancelled", stamp, stamp, _after(), row["id"]))
                elif code or not kept:
                    failure = code if code in FAILURES else "internal"
                    conn.execute("UPDATE chart_drafts SET status=?, failure_code=?, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                                 (earlier or "failed", failure, stamp, stamp, _after(), row["id"]))
                else:
                    version = current["version"] + 1
                    conn.execute("INSERT INTO chart_draft_versions (draft_id, version, document_sha256, document_size, preview_sha256, preview_size, "
                                 "review_sha256, blocking, advisory, origin, created_at) VALUES (?,?,?,?,?,?,?,?,?,'extracted',?)",
                                 (row["id"], version, kept[0][0], kept[0][1], kept[1][0], kept[1][1], said["review"], said["blocking"],
                                  said["advisory"], stamp))
                    conn.execute("UPDATE chart_drafts SET status='open', version=?, document_sha256=?, document_size=?, blocking=?, advisory=?, "
                                 "failure_code=NULL, finished_at=?, updated_at=?, expires_at=? WHERE id=?",
                                 (version, kept[0][0], kept[0][1], said["blocking"], said["advisory"], stamp, stamp, _after(), row["id"]))
                    used = True
                status = conn.execute("SELECT status, failure_code FROM chart_drafts WHERE id=?", (row["id"],)).fetchone()
                _log.info("chart draft %s %s%s", row["id"], status["status"], f" ({status['failure_code']})" if status["failure_code"] else "")
        if kept and not used:
            _discard([item[0] for item in kept])


# ── Keeping and letting go ───────────────────────────────────────────────────

def _discard(hashes: list[str]) -> None:
    """Hold SOURCE_LOCK, after the commit that let go of them."""
    if hashes:
        with database(write=True) as conn:
            revisions.discard_unused(conn, hashes)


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
    """In the transaction that deletes a pattern: its drafts go, reading in progress is stopped. Approved charts go with their
    revision, if that goes too. Returns file hashes."""
    if not ready(conn):
        return []
    return keeping.forget(conn, "d.recipe_id=?", (recipe_id,)) + keeping.of_pattern(conn, recipe_id)


def account_gone(conn, user_id: str) -> list[str]:
    if not ready(conn):
        return []
    hashes = keeping.forget(conn, "d.owner_id=?", (user_id,))
    conn.execute("DELETE FROM chart_requests WHERE user_id=?", (user_id,))
    return hashes
