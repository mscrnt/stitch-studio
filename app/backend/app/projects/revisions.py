"""Immutable pattern revisions: what a pattern looked like when a project began.

Asset bytes are copied (never linked) into files named by their SHA-256 under
/data/revisions, so editing or replacing a library file cannot reach them.
"""
import hashlib
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from app.core.paths import DATA_DIR, DATA_ROOT
from app.recipes import files as library

REVISION_DIR = DATA_ROOT / "revisions"
_STAGING = REVISION_DIR / "staging"
MEDIA_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".png": "image/png", ".webp": "image/webp"}

# The library takes this lock for every change to a pattern's files. Holding it
# while copying gives one consistent snapshot, and keeps cleanup away from files
# that are stored but not yet recorded.
SOURCE_LOCK = library.IMAGE_PDF_CONVERSION_LOCK


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fail(status: int, code: str, message: str, **extra):
    raise HTTPException(status_code=status, detail={"code": code, "message": message, **extra})


def blob_path(sha256: str) -> Path:
    return REVISION_DIR / "blobs" / sha256[:2] / sha256


def _store(source: Path) -> tuple[str, int]:
    _STAGING.mkdir(parents=True, exist_ok=True)
    staged = _STAGING / uuid.uuid4().hex
    digest, size = hashlib.sha256(), 0
    try:
        with source.open("rb") as reader, staged.open("xb") as writer:
            while chunk := reader.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        os.chmod(staged, 0o440)
        final = blob_path(digest.hexdigest())
        final.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged, final)   # the same name always means the same bytes
        return digest.hexdigest(), size
    finally:
        staged.unlink(missing_ok=True)


def _asset(role: str, position: int, path: Path) -> dict:
    sha256, size = _store(path)
    return {"role": role, "position": position, "filename": path.name, "sha256": sha256, "size": size,
            "media_type": MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")}


def read_source(conn, recipe_id: str) -> dict:
    """Copy a pattern's current originals into storage. Hold SOURCE_LOCK."""
    recipe = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if not recipe:
        fail(404, "pattern_not_found", "Pattern not found")
    folder = DATA_DIR / recipe_id
    assets = []
    if recipe["file_type"] == "images":
        names = library._source_image_names(folder, recipe["image_order"] or "")
        assets += [_asset("image", index, folder / name) for index, name in enumerate(names)]
    pdf = folder / "recipe.pdf"
    # A PDF the app built from the images is not an original; the images are.
    if pdf.is_file() and not library._pdf_is_app_generated(folder):
        assets.append(_asset("pdf", 0, pdf))
    identity = [recipe["title"], recipe["description"], recipe["file_type"],
                [[item["role"], item["position"], item["filename"], item["sha256"]] for item in assets]]
    return {
        "recipe_id": recipe_id, "title": recipe["title"] or "", "description": recipe["description"] or "",
        "file_type": recipe["file_type"] or "", "assets": assets,
        "fingerprint": hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest(),
    }


def current_revision(conn, source: dict) -> str | None:
    row = conn.execute("SELECT id FROM pattern_revisions WHERE recipe_id=? AND fingerprint=?",
                       (source["recipe_id"], source["fingerprint"])).fetchone()
    return row["id"] if row else None


def record(conn, source: dict, origin: str = "captured", user_id: str = "") -> str:
    """Save a source snapshot as a revision, or return the identical one. Hold SOURCE_LOCK."""
    existing = current_revision(conn, source)
    if existing:
        return existing
    revision_id = str(uuid.uuid4())
    recipe_id = source["recipe_id"]
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM pattern_revisions WHERE recipe_id=?",
                          (recipe_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO pattern_revisions (id, recipe_id, number, fingerprint, title, description, file_type, origin, "
        "captured_by, captured_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (revision_id, recipe_id, number, source["fingerprint"], source["title"], source["description"],
         source["file_type"], origin, user_id, now()))
    assets = list(source["assets"])
    folder = DATA_DIR / recipe_id
    if any(item["role"] == "pdf" for item in assets):
        pages = library._discover_pdf_pages(folder)
        assets += [_asset("page", index, page) for index, page in enumerate(pages)]
    if (folder / "thumbnail.jpg").is_file():
        assets.append(_asset("thumbnail", 0, folder / "thumbnail.jpg"))
    _insert_assets(conn, revision_id, assets)
    return revision_id


def _insert_assets(conn, revision_id: str, assets: list[dict]) -> None:
    conn.executemany(
        "INSERT INTO pattern_revision_assets (id, revision_id, role, position, filename, media_type, sha256, size) "
        "VALUES (?,?,?,?,?,?,?,?)",
        [(str(uuid.uuid4()), revision_id, item["role"], item["position"], item["filename"], item["media_type"],
          item["sha256"], item["size"]) for item in assets])


def assets_of(conn, revision_id: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT * FROM pattern_revision_assets WHERE revision_id=? ORDER BY role, position", (revision_id,))]


def is_present(asset: dict) -> bool:
    try:
        return blob_path(asset["sha256"]).stat().st_size == asset["size"]
    except OSError:
        return False


def read_asset(asset: dict) -> bytes:
    """The recorded bytes or an explicit error, never today's library file."""
    try:
        data = blob_path(asset["sha256"]).read_bytes()
    except OSError:
        fail(410, "asset_missing", "This project's saved copy of the pattern file is missing from storage")
    if hashlib.sha256(data).hexdigest() != asset["sha256"]:
        fail(409, "asset_changed", "This project's saved copy of the pattern file is damaged")
    return data


def render_pages(pdf_asset: dict) -> list[dict]:
    """Render page images from the pinned PDF. Hold SOURCE_LOCK."""
    folder = _STAGING / f"render-{uuid.uuid4().hex}"
    folder.mkdir(parents=True)
    try:
        (folder / "recipe.pdf").write_bytes(read_asset(pdf_asset))
        return [_asset("page", index, page) for index, page in enumerate(library._convert_pdf_to_pages(folder))]
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def add_pages(conn, revision_id: str, pages: list[dict]) -> None:
    if not conn.execute("SELECT 1 FROM pattern_revision_assets WHERE revision_id=? AND role='page'",
                        (revision_id,)).fetchone():
        _insert_assets(conn, revision_id, pages)


def delete_revisions(conn, recipe_id: str) -> list[str]:
    """Remove a deleted pattern's revisions; returns file hashes to hand to discard_unused()."""
    hashes = [row[0] for row in conn.execute(
        "SELECT DISTINCT a.sha256 FROM pattern_revision_assets a JOIN pattern_revisions r ON r.id=a.revision_id "
        "WHERE r.recipe_id=?", (recipe_id,))]
    conn.execute("DELETE FROM pattern_revisions WHERE recipe_id=?", (recipe_id,))
    conn.execute("DELETE FROM project_legacy_state WHERE recipe_id=?", (recipe_id,))
    return hashes


def discard_unused(conn, hashes: list[str]) -> None:
    """Delete files no revision uses any more. Hold SOURCE_LOCK, after commit."""
    for sha256 in hashes:
        if not conn.execute("SELECT 1 FROM pattern_revision_assets WHERE sha256=?", (sha256,)).fetchone():
            blob_path(sha256).unlink(missing_ok=True)


def clear_staging() -> None:
    """Drop partial copies left by an interrupted run. Startup only."""
    shutil.rmtree(_STAGING, ignore_errors=True)
