"""The files of a pattern exactly as they arrived.

Their bytes are in the revision store, where nothing is ever overwritten. The pattern's
own folder holds working copies, which people crop, turn and reorder. ST-187: until it is changed, a working copy is a
link to the stored file (revisions.link), and a change puts a new file in its place.
"""
import hashlib
import uuid
from pathlib import Path

from app.core.paths import DATA_DIR
from app.projects import revisions
from app.recipes import files as library

PUBLIC = ("id", "position", "kind", "filename", "media_type", "sha256", "size", "origin", "source_url", "added_at")


def listed(conn, recipe_id: str) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT * FROM pattern_originals WHERE recipe_id=? ORDER BY position", (recipe_id,))]


def add(conn, recipe_id: str, incoming: list[dict], origin: str, source_url: str = "", user_id: str = "") -> list[dict]:
    """Record files behind those already there. incoming: kind, filename, media_type, stored_as, and data or sha256 and size.
    Hold SOURCE_LOCK."""
    first = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM pattern_originals WHERE recipe_id=?", (recipe_id,)).fetchone()[0]
    for position, item in enumerate(incoming, first):
        sha256, size = revisions.store(item["data"])
        conn.execute(
            "INSERT INTO pattern_originals (id, recipe_id, position, kind, filename, media_type, sha256, size, stored_as, origin, "
            "source_url, added_by, added_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), recipe_id, position, item["kind"], item["filename"], item["media_type"], sha256, size,
             item.get("stored_as", ""), origin, source_url, user_id, revisions.now()))
        if item.get("stored_as"):
            revisions.link(DATA_DIR / recipe_id / item["stored_as"], sha256, blob_checked=True)
    return listed(conn, recipe_id)


def found(recipe_id: str, image_order: str, file_type: str) -> list[tuple[str, str, Path]]:
    """What the folder of an earlier pattern still has: kind, name and the least edited copy."""
    folder = DATA_DIR / recipe_id
    items = []
    if file_type == "images":
        for name in library._source_image_names(folder, image_order or ""):
            untouched = folder / ".originals" / name   # kept since before originals were recorded, when colours were adjusted
            items.append(("image", name, untouched if untouched.is_file() else folder / name))
    pdf = folder / "recipe.pdf"
    if pdf.is_file() and not library._pdf_is_app_generated(folder):
        items.append(("pdf", pdf.name, pdf))
    return items


def ensure(conn, recipe_id: str) -> list[dict]:
    """The recorded originals. A pattern from before they existed gets what it has today, labelled 'found'.
    Call this before anything changes a pattern's files. Hold SOURCE_LOCK."""
    recorded = listed(conn, recipe_id)
    recipe = conn.execute("SELECT file_type, image_order FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if recorded or not recipe:
        return recorded
    return add(conn, recipe_id, [
        {"kind": kind, "filename": name, "stored_as": name, "data": path,
         "media_type": revisions.MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")}
        for kind, name, path in found(recipe_id, recipe["image_order"], recipe["file_type"])], "found")


def available(conn, recipe_id: str) -> list[dict]:
    """The same list for reading only: nothing is recorded, and unrecorded files are read where they are."""
    recorded = listed(conn, recipe_id)
    if recorded:
        return [{**item, "path": revisions.blob_path(item["sha256"])} for item in recorded]
    recipe = conn.execute("SELECT file_type, image_order FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    items = []
    for position, (kind, name, path) in enumerate(found(recipe_id, recipe["image_order"], recipe["file_type"]) if recipe else []):
        items.append({"id": "", "position": position, "kind": kind, "filename": name, "sha256": library._file_sha256(path),
                      "media_type": revisions.MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream"),
                      "size": path.stat().st_size, "origin": "found", "source_url": "", "added_at": "", "path": path})
    return items


def restore(conn, recipe_id: str, stored_as: str) -> bytes | None:
    """The bytes a working copy began with."""
    row = conn.execute("SELECT * FROM pattern_originals WHERE recipe_id=? AND stored_as=?", (recipe_id, stored_as)).fetchone()
    return revisions.read_asset(dict(row)) if row else None


def content_hash(hashes: list[str]) -> str:
    """The same files give the same answer in any order, as it has always been in this library."""
    return hashlib.sha256("".join(sorted(hashes)).encode()).hexdigest()
