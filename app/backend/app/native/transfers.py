"""Passing on an approved written pattern (ADR-032, ST-101C2): choosing which one, making it, keeping it, and receiving it.

A person may pass on the written pattern of a revision of their own pattern: one they approved (pattern_revision_native)
or one passed on to them (pattern_revision_native_received). What goes is never that document itself but its projection
(app/native/transfer.py), made and checked in full in the limited child process before anything is written; the
transaction that keeps it reads everything again. In this release it goes only while the pattern's files are still the
ones it was read from, and only together with that very file: never with another file instead, and never by adding one.

What the person it goes to keeps is a revision of their own copy that carries those bytes (receive()): its fingerprint
includes their hash, so two different written patterns over the same files are two revisions, and editing the copy's
files makes a revision without one. Nothing here reads, converts or derives anything when a stored one is opened."""
import hashlib
import json
import shutil
import uuid

from app.core.errors import fail
from app.extraction import service as extraction
from app.native import stored, transfer, formats
from app.native.document import Invalid
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now

SECONDS = 60
ROLES = ("pdf", "image", "text")   # the files that a version passes on (recipes/making.revision_files)
SCHEMAS = {"approved": "stitch-native", "received": transfer.SCHEMA}

_APPROVED = ("SELECT 'approved' AS kind, n.native_sha256, n.native_size, n.file_sha256, n.source_revision_id, n.source_number, n.advisory, "
             "n.approved_at, NULL AS received_at, NULL AS came_from FROM pattern_revision_native n WHERE n.revision_id=?")
_RECEIVED = ("SELECT 'received' AS kind, x.transfer_sha256 AS native_sha256, p.size AS native_size, p.source_file_sha256 AS file_sha256, "
             "x.source_revision_id, s.number AS source_number, p.advisory, NULL AS approved_at, x.created_at AS received_at, x.came_from "
             "FROM pattern_revision_native_received x JOIN native_projections p ON p.sha256=x.transfer_sha256 "
             "JOIN pattern_revisions s ON s.id=x.source_revision_id WHERE x.revision_id=?")


ready = stored.passing_on


def native_of(conn, revision_id: str):
    """The written pattern of a revision, approved here or received, in one shape; None if it has none."""
    if not stored.ready(conn):
        return None
    row = conn.execute(_APPROVED, (revision_id,)).fetchone()
    if not row and ready(conn):
        row=conn.execute(_RECEIVED, (revision_id,)).fetchone()
    return {**dict(row), 'format_version': formats.version(conn,row['native_sha256'])} if row else None


def schema_of(row) -> str:
    return SCHEMAS[row["kind"]]


def public_fingerprint(source_fingerprint: str, transfer_sha256: str) -> str:
    """What others may know a passed-on version by: its files and the passed-on bytes. Never the private approval."""
    return hashlib.sha256(json.dumps([source_fingerprint, {"native-transfer": transfer_sha256}], ensure_ascii=False).encode()).hexdigest()


def outward(revision) -> str:
    """A source revision's fingerprint as everybody else sees it (publishing/rights._fingerprint)."""
    value = revision["fingerprint"]
    return value if len(value) == 64 else hashlib.sha256(value.encode()).hexdigest()


# ── Choosing one ─────────────────────────────────────────────────────────────

def explanations(value) -> dict:
    if value is None:
        return {}
    try:
        return transfer.explanations_of(value)
    except Invalid:
        fail(400, "invalid_request", "Each explanation is plain text of at most 500 characters, for a correction of this written pattern")


def chosen(body) -> dict | None:
    """{"revision": id, "explanations": {correction id: text}} from a request, or None for no written pattern."""
    if body is None:
        return None
    if not isinstance(body, dict) or set(body) - {"revision", "explanations"} or not isinstance(body.get("revision"), str) \
            or not 0 < len(body["revision"]) <= 64:
        fail(400, "invalid_request", "native: the version with the written pattern, and explanations if any")
    return {"revision": body["revision"], "explanations": explanations(body.get("explanations"))}


def select(conn, recipe_id: str, current_revision: str, choice: dict) -> dict:
    """The chosen written pattern of one's own pattern, if it may go now. The caller checked that the pattern is theirs and
    recorded its current version. Returns what the child is asked to make, and what the final transaction checks again."""
    revision = conn.execute("SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?", (choice["revision"], recipe_id)).fetchone()
    row = native_of(conn, choice["revision"]) if revision else None
    if not row:
        fail(404, "native_not_found", "This version has no written pattern")
    if row["source_revision_id"] != current_revision:
        fail(409, "native_source_changed", "This written pattern was made for the pattern's files as they were. Its files have changed "
             "since, so it cannot go with them. Approve a written pattern of the files as they are now")
    files = [item for item in revisions.assets_of(conn, revision["id"]) if item["role"] in ROLES and item["sha256"] == row["file_sha256"]]
    if not files:
        fail(409, "native_source_not_passed", "This written pattern was read from a file that does not go with the pattern. "
             "It can only go together with that file")
    source = conn.execute("SELECT * FROM pattern_revisions WHERE id=?", (row["source_revision_id"],)).fetchone()
    picked = {"revision_id": revision["id"], "kind": row["kind"], "native_sha256": row["native_sha256"], "native_size": row["native_size"],
              "file_sha256": row["file_sha256"], "file": {key: files[0][key] for key in ("sha256", "size", "media_type")},
              "source_revision_id": row["source_revision_id"], "source_fingerprint": outward(source), "explanations": choice["explanations"]}
    if row["kind"] == "approved":
        full = conn.execute("SELECT * FROM pattern_revision_native WHERE revision_id=?", (revision["id"],)).fetchone()
        picked["request"] = {"mode": "native_transfer", "seconds": SECONDS, "explanations": choice["explanations"],
                             "approved": {"path": str(revisions.blob_path(full["native_sha256"])), "sha256": full["native_sha256"], "size": full["native_size"]},
                             "source": {"manifest": str(revisions.blob_path(full["manifest_sha256"])), "manifest_sha256": full["manifest_sha256"],
                                        "manifest_size": full["manifest_size"], "file_sha256": full["file_sha256"], "recipe_id": recipe_id,
                                        "revision_id": full["source_revision_id"]}}
    else:
        picked["request"] = {"mode": "native_transfer", "seconds": SECONDS, "explanations": choice["explanations"],
                             "transfer": {"path": str(revisions.blob_path(row["native_sha256"])), "sha256": row["native_sha256"], "size": row["native_size"]}}
    return picked


def same(earlier: dict, now_: dict) -> None:
    """In the final transaction: what was chosen is still exactly what the child was asked about."""
    keys = ("revision_id", "kind", "native_sha256", "file_sha256", "file", "source_revision_id", "source_fingerprint", "explanations")
    if any(earlier[key] != now_[key] for key in keys):
        fail(409, "native_changed", "This written pattern changed while it was being prepared. Look at it again")


# ── Making one, in the child ─────────────────────────────────────────────────

def make(picked: dict) -> tuple[dict, object]:
    """Runs the child on the chosen written pattern: outside any transaction. Returns what it said and its folder (or None)."""
    from app.native import service

    with service._RUNS:
        said, folder = extraction._child(picked["request"], lambda: False, SECONDS)
    if "result" not in said:
        code = said.get("failure", "internal")
        if code == "explanations_invalid":
            fail(400, "invalid_request", "An explanation names no correction of this written pattern")
        if code in ("timeout", "memory_limit"):
            fail(422, f"check_{code}", "Preparing this written pattern took too long or too much memory")
        if code == "too_large":
            fail(413, "native_too_large", "This written pattern is too large to pass on")
        fail(409, "native_unavailable", "This written pattern cannot be passed on: its saved files are missing or not valid")
    if (said["file_sha256"], said["file_size"], said["media_type"]) != (picked["file"]["sha256"], picked["file"]["size"], picked["file"]["media_type"]) \
            or said["blocking"]:
        shutil.rmtree(folder, ignore_errors=True)
        fail(409, "native_source_not_passed", "This written pattern was read from a file that does not go with the pattern")
    return said, folder


def prepared(picked: dict) -> dict:
    """For a preview: the exact document that would go, and its hash. Nothing is kept."""
    said, folder = make(picked)
    try:
        return {"sha256": said["result"], "size": said["size"], "document": json.loads((folder / "result.json").read_bytes())}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class Kept:
    """The made bytes, kept as a file until the final transaction refers to them; let go of otherwise (discard())."""

    def __init__(self, picked: dict):
        self.picked = picked
        self.said, folder = make(picked)
        try:
            with SOURCE_LOCK:
                self.sha256, self.size = revisions.store(folder / "result.json")
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        if self.sha256 != self.said["result"]:
            self.discard()
            fail(409, "native_changed", "The prepared written pattern changed before it was kept")

    def register(self, conn) -> str:
        """In the final transaction, holding SOURCE_LOCK, after everything was checked again. The file is still there: an
        identical one that another request let go of in between is not referred to."""
        if not revisions.is_present({"sha256": self.sha256, "size": self.size}):
            fail(409, "native_changed", "The prepared written pattern changed before it was kept. Try again")
        conn.execute("INSERT OR IGNORE INTO native_projections (sha256, size, source_file_sha256, source_file_size, source_media_type, advisory, created_at) "
                     "VALUES (?,?,?,?,?,?,?)", (self.sha256, self.size, self.said["file_sha256"], self.said["file_size"], self.said["media_type"],
                                                self.said["advisory"], now()))
        formats.remember(conn,self.sha256,self.said.get('format_version',1))
        return self.sha256

    def discard(self) -> None:
        """After the transaction, kept or not: the file goes if nothing refers to it (a refusal, a late change)."""
        from app.core.database import database

        with SOURCE_LOCK, database(write=True) as conn:
            revisions.discard_unused(conn, [self.sha256])


def bound(picked: dict | None, sha256: str | None) -> dict | None:
    """What a preview's confirmation covers of the written pattern: the version, its source, the file, the bytes and the
    explanations. None without one."""
    if not picked:
        return None
    return {"revision": picked["revision_id"], "source_revision": picked["source_revision_id"], "source_fingerprint": picked["source_fingerprint"],
            "file": picked["file"], "sha256": sha256, "explanations": picked["explanations"]}


# ── Receiving one ────────────────────────────────────────────────────────────

def receive(conn, recipe_id: str, source_revision_id: str, transfer_sha256: str, came_from: str, user: dict) -> dict:
    """The revision of one's own copy that carries a passed-on written pattern: the files of its source-only revision, and a
    fingerprint that includes the passed-on bytes. The same bytes again give the same revision. The source-only revision
    is never changed."""
    source = conn.execute("SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?", (source_revision_id, recipe_id)).fetchone()
    projection = conn.execute("SELECT * FROM native_projections WHERE sha256=?", (transfer_sha256,)).fetchone()
    if not source or not projection:
        fail(409, "native_unavailable", "This written pattern is not available")
    if not any(item["sha256"] == projection["source_file_sha256"] and item["size"] == projection["source_file_size"]
               and item["role"] in ROLES for item in revisions.assets_of(conn, source_revision_id)):
        fail(409, "native_source_not_passed", "This written pattern was read from a file that did not come with it")
    marked = public_fingerprint(source["fingerprint"], transfer_sha256)
    existing = conn.execute("SELECT r.id, r.number FROM pattern_revisions r JOIN pattern_revision_native_received x ON x.revision_id=r.id "
                            "WHERE r.recipe_id=? AND r.fingerprint=?", (recipe_id, marked)).fetchone()
    if existing:
        return {"id": existing["id"], "number": existing["number"]}
    revision_id, stamp = str(uuid.uuid4()), now()
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM pattern_revisions WHERE recipe_id=?", (recipe_id,)).fetchone()[0]
    conn.execute("INSERT INTO pattern_revisions (id, recipe_id, number, fingerprint, title, description, file_type, origin, captured_by, captured_at, facts_json) "
                 "VALUES (?,?,?,?,?,?,?,'captured',?,?,?)", (revision_id, recipe_id, number, marked, source["title"], source["description"],
                                                             source["file_type"], user["id"], stamp, source["facts_json"]))
    conn.execute("INSERT INTO pattern_revision_assets (id, revision_id, role, position, filename, media_type, sha256, size) "
                 "SELECT lower(hex(randomblob(16))), ?, role, position, filename, media_type, sha256, size FROM pattern_revision_assets WHERE revision_id=?",
                 (revision_id, source_revision_id))
    conn.execute("INSERT INTO pattern_revision_native_received (revision_id, source_revision_id, transfer_sha256, came_from, created_by, created_at) "
                 "VALUES (?,?,?,?,?,?)", (revision_id, source_revision_id, transfer_sha256, came_from, user["id"], stamp))
    return {"id": revision_id, "number": number}


def described(conn, sha256: str) -> dict | None:
    """What anybody it was passed on to may know of a passed-on written pattern: its hash, size and the file it was read from."""
    row = conn.execute("SELECT * FROM native_projections WHERE sha256=?", (sha256,)).fetchone() if ready(conn) else None
    if not row:
        return None
    return {"schema": transfer.SCHEMA, "version": formats.version(conn,sha256), "sha256": row["sha256"], "size": row["size"],
            "source_file_sha256": row["source_file_sha256"], "advisory": row["advisory"]}


def answer(request, sha256: str, size: int, filename: str):
    """The bytes, after the caller checked who may have them now: also before saying that the copy they have is current."""
    from fastapi.responses import Response

    from app.recipes import exporting

    headers = {"ETag": f'"{sha256}"', "Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
    if request is not None and request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    data = revisions.read_asset({"sha256": sha256, "size": size})
    return Response(data, media_type="application/json", headers={**exporting._headers(filename, len(data)), **headers})
