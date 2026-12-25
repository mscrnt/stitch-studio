"""Immutable pattern revisions: what a pattern looked like when a project began.

Asset bytes are kept in files named by their SHA-256 under /data/revisions. ST-187: a pattern's own PDF or picture in
/data/recipes is a hard link to the stored file with the same bytes, so one file on disk serves both, and every pattern
with those bytes. That stays safe because nothing ever writes into a library file: a change writes a new file and puts
it in place (core/assets.replace), which leaves the stored one as it was, and a stored file is read-only (0o440), so a
write into it is refused. Where a link cannot be made (another file system), the library file stays a copy.
"""
import errno
import hashlib
import io
import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.errors import fail
from app.core.paths import DATA_DIR, DATA_ROOT
from app.recipes import files as library

REVISION_DIR = DATA_ROOT / "revisions"
_STAGING = REVISION_DIR / "staging"
MEDIA_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".png": "image/png", ".webp": "image/webp", ".md": "text/markdown", ".txt": "text/plain"}

# The library takes this lock for every change to a pattern's files. Holding it
# while copying gives one consistent snapshot, and keeps cleanup away from files
# that are stored but not yet recorded.
SOURCE_LOCK = library.IMAGE_PDF_CONVERSION_LOCK


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def blob_path(sha256: str) -> Path:
    return REVISION_DIR / "blobs" / sha256[:2] / sha256


def _hash(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as reader:
        while chunk := reader.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _same(a: Path, b: Path) -> bool:
    try:
        one, other = a.stat(), b.stat()
    except OSError:
        return False
    return (one.st_dev, one.st_ino) == (other.st_dev, other.st_ino)


def _sound(final: Path, sha256: str, size: int) -> bool:
    """Whether the stored file has exactly these bytes, so that it can be kept (and the links to it with it)."""
    try:
        return final.stat().st_size == size and _hash(final) == (sha256, size)
    except OSError:
        return False


def store(source: Path | bytes) -> tuple[str, int]:
    if isinstance(source, Path) and source.stat().st_nlink > 1:   # very likely a library file linked already: no copy at all
        sha256, size = _hash(source)
        if _same(source, blob_path(sha256)):
            return sha256, size
    _STAGING.mkdir(parents=True, exist_ok=True)
    staged = _STAGING / uuid.uuid4().hex
    digest, size = hashlib.sha256(), 0
    try:
        with (io.BytesIO(source) if isinstance(source, bytes) else source.open("rb")) as reader, staged.open("xb") as writer:
            while chunk := reader.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        os.chmod(staged, 0o440)
        final = blob_path(digest.hexdigest())
        final.parent.mkdir(parents=True, exist_ok=True)
        # The same name always means the same bytes. One that has them stays, with every library file linked to it; one
        # that does not (damaged on disk) is put right.
        if not _sound(final, digest.hexdigest(), size):
            os.replace(staged, final)
        return digest.hexdigest(), size
    finally:
        staged.unlink(missing_ok=True)


_NO_LINKS = False   # set when the file system refuses hard links as such: then linking stops until the next start
_NOT_HERE = {errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP}
_TRIED = DATA_ROOT / ".links-tried.json"   # files no link could be made for, so that a start does not read them again


def link(path: Path, sha256: str, *, path_checked: bool = False, blob_checked: bool = False) -> bool:
    """ST-187: the library file `path` becomes a hard link to the stored file with these bytes. Only after checking that
    both have them (the caller may just have done either); otherwise, or where no link can be made, nothing changes.

    A picture keeps its time of change, which tells that a pattern's pictures changed (repository._source_fingerprint):
    the stored file takes that time when nothing else is linked to it yet, and a picture whose time differs from that of
    a stored file in use stays a copy. Hold SOURCE_LOCK."""
    global _NO_LINKS
    final = blob_path(sha256)
    try:
        if _same(path, final):
            return True
        if _NO_LINKS or not path.is_file() or DATA_DIR.resolve() not in path.resolve().parents:
            return False
        here = path.stat()
        if not path_checked and _hash(path) != (sha256, here.st_size):
            return False
        if not blob_checked and not _sound(final, sha256, here.st_size):
            return False
        there = final.stat()
        if there.st_size != here.st_size:
            return False
        if int(there.st_mtime) != int(here.st_mtime):
            if there.st_nlink == 1:
                os.utime(final, ns=(there.st_atime_ns, here.st_mtime_ns))
            elif path.name != "recipe.pdf":   # nothing tells by a PDF's time
                return False
    except OSError:
        return False
    staged = path.with_name(f".{uuid.uuid4().hex}.tmp")   # what a crash leaves is a .tmp file, which backups pass over
    try:
        os.link(final, staged)
        os.replace(staged, path)   # the file or the link, never neither
        return True
    except OSError as problem:
        if problem.errno in _NOT_HERE:
            _NO_LINKS = True
        return False
    finally:
        staged.unlink(missing_ok=True)


def link_library() -> dict:
    """ST-187: every pattern's own PDF and pictures that have the same bytes as a stored file become links to it: what was
    there before this version, a restored library, anything a link could not be made for at the time. One pattern at a
    time under SOURCE_LOCK, so nothing waits long. A file linked already is only looked at, and one no link could be made
    for is read again only once it has changed. Counts only."""
    from app.core.database import database

    counts = {"patterns": 0, "files": 0, "linked": 0, "already": 0, "unchanged": 0, "bytes_freed": 0}
    try:
        tried = json.loads(_TRIED.read_text(encoding="utf-8"))
        tried = tried if isinstance(tried, dict) else {}
    except (OSError, ValueError):
        tried = {}
    still: dict[str, list] = {}
    with database() as conn:
        rows = [dict(row) for row in conn.execute("SELECT id, file_type, image_order FROM recipes WHERE deleted_at IS NULL")]
    for recipe in rows:
        if _NO_LINKS:
            break
        folder = DATA_DIR / recipe["id"]
        with SOURCE_LOCK:
            if not folder.is_dir():
                continue
            counts["patterns"] += 1
            names = library._source_image_names(folder, recipe["image_order"] or "") if recipe["file_type"] == "images" else []
            paths = [folder / name for name in names]
            if (folder / "recipe.pdf").is_file() and not library._pdf_is_app_generated(folder):
                paths.append(folder / "recipe.pdf")
            for path in paths:
                try:
                    state = path.stat()
                except OSError:
                    continue
                counts["files"] += 1
                if state.st_nlink > 1:   # library files are never linked to anything but a stored file
                    counts["already"] += 1
                    continue
                key, mark = f"{recipe['id']}/{path.name}", [state.st_ino, state.st_size, state.st_mtime_ns]
                if tried.get(key) == mark:
                    counts["unchanged"] += 1
                    still[key] = mark
                    continue
                try:
                    sha256, size = _hash(path)
                except OSError:
                    continue
                if blob_path(sha256).is_file() and link(path, sha256, path_checked=True):
                    counts["linked"] += 1
                    counts["bytes_freed"] += size
                else:
                    still[key] = mark
    if still != tried:
        try:
            staged = _TRIED.with_name(f".{uuid.uuid4().hex}.tmp")
            staged.write_text(json.dumps(still), encoding="utf-8")
            os.replace(staged, _TRIED)
        except OSError:
            pass
    return counts


def start_linking() -> None:
    import threading

    def run():
        try:
            counts = link_library()
            if counts["linked"]:
                print(f"Library files linked to their stored copies: {counts['linked']}, {counts['bytes_freed']} bytes freed", flush=True)
        except Exception as problem:   # never in the way of starting: the next start tries again
            print(f"Linking library files stopped: {type(problem).__name__}", flush=True)

    threading.Thread(target=run, name="library-links", daemon=True).start()


LINKED_ROLES = ("pdf", "image")   # a pattern's own files; never pages or thumbnails, which are drawn again in place


def _asset(role: str, position: int, path: Path, data: bytes | None = None) -> dict:
    sha256, size = store(path if data is None else data)
    if data is None and role in LINKED_ROLES:
        link(path, sha256, path_checked=True, blob_checked=True)   # store has just read both
    return {"role": role, "position": position, "filename": path.name, "sha256": sha256, "size": size,
            "media_type": MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")}


def publishing(conn) -> bool:
    """False only for a database from before v0014 (remixes and Community submissions)."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='remix_requests'").fetchone() is not None


def _knows_text(conn) -> bool:
    """False only while a database from before v0004 is being upgraded: v0001 takes snapshots with this code too."""
    return any(row["name"] == "facts_json" for row in conn.execute("PRAGMA table_info(pattern_revisions)"))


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
    facts = {}
    if _knows_text(conn):
        from app.recipes import details, texts

        if stated := details.stated(conn, recipe_id):
            facts["details"] = stated
        if text := texts.saved(conn, recipe_id):
            facts["text"] = {key: text[key] for key in ("format", "origin", "language")}
            assets.append(_asset("text", 0, Path(f"pattern{texts.SUFFIX[text['format']]}"), text["content"].encode()))
            identity.append({"text": [assets[-1]["sha256"], text["format"]], "details": stated})
        elif stated:
            identity.append({"details": stated})   # a pattern with neither keeps the fingerprint it always had
    return {
        "recipe_id": recipe_id, "title": recipe["title"] or "", "description": recipe["description"] or "",
        "file_type": recipe["file_type"] or "", "assets": assets, "facts": facts,
        "fingerprint": hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest(),
    }


def current_revision(conn, source: dict) -> str | None:
    row = conn.execute("SELECT id FROM pattern_revisions WHERE recipe_id=? AND fingerprint=?",
                       (source["recipe_id"], source["fingerprint"])).fetchone()
    return row["id"] if row else None


def record(conn, source: dict, origin: str = "captured", user_id: str = "") -> str:
    """Save a source snapshot as a revision, or return the identical one. Hold SOURCE_LOCK."""
    folder = DATA_DIR / source["recipe_id"]
    existing = current_revision(conn, source)
    if existing:
        if any(item["role"] == "pdf" for item in source["assets"]):   # its pages may have been made since
            add_pages(conn, existing, lambda: _pages(folder))
        return existing
    revision_id = str(uuid.uuid4())
    recipe_id = source["recipe_id"]
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM pattern_revisions WHERE recipe_id=?",
                          (recipe_id,)).fetchone()[0]
    row = {"id": revision_id, "recipe_id": recipe_id, "number": number, "fingerprint": source["fingerprint"],
           "title": source["title"], "description": source["description"], "file_type": source["file_type"],
           "origin": origin, "captured_by": user_id, "captured_at": now()}
    if source["facts"]:
        row["facts_json"] = json.dumps(source["facts"], ensure_ascii=False, sort_keys=True)
    conn.execute(f"INSERT INTO pattern_revisions ({', '.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    assets = list(source["assets"])
    if any(item["role"] == "pdf" for item in assets):
        assets += _pages(folder)
    if (folder / "thumbnail.jpg").is_file():
        assets.append(_asset("thumbnail", 0, folder / "thumbnail.jpg"))
    if _knows_text(conn):
        from app.recipes import originals

        assets += [{**item, "role": "source"} for item in originals.ensure(conn, recipe_id)]
    _insert_assets(conn, revision_id, assets)
    return revision_id


def _pages(folder: Path) -> list[dict]:
    return [_asset("page", index, page) for index, page in enumerate(library._discover_pdf_pages(folder))]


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


def add_pages(conn, revision_id: str, make) -> None:
    """Add the pages that make() returns, unless the revision has pages. Those it has never change."""
    if not conn.execute("SELECT 1 FROM pattern_revision_assets WHERE revision_id=? AND role='page'",
                        (revision_id,)).fetchone():
        _insert_assets(conn, revision_id, make())


# Everything about a pattern that is not a revision, in an order that the foreign keys allow.
PATTERN_TABLES = ("recipe_categories", "recipe_tags", "recipe_text_versions", "recipe_text_generation_audits", "recipe_charts", "recipe_review_legends",
                  "recipe_review_diagrams", "recipe_review_pages", "recipe_review_sessions", "pattern_favorites", "pattern_details", "pattern_search", "pattern_originals")
# What one person has on a pattern besides projects.
PERSONAL_TABLES = ("project_feedback", "annotations", "recipe_viewer_progress", "recipe_knitting_tools", "project_legacy_state", "pattern_notes")


def delete_pattern(conn, recipe_id: str, owner_id: str) -> list[str]:
    """Remove a pattern whose owner has no project on it. Returns file hashes to hand to discard_unused().

    From the time when patterns were shared, other people's projects can still be pinned to it. They keep the revisions
    that they use and what those people wrote down, and the owner is not told. An empty row holds that together until
    the last of these projects goes."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='social_post_patterns'").fetchone():
        # A private project's pin may retain this revision after library deletion.
        # Keeping that work must not keep outward post access to the deleted source.
        conn.execute('DELETE FROM social_post_patterns WHERE revision_id IN (SELECT id FROM pattern_revisions WHERE recipe_id=?)',(recipe_id,))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_folder_members'").fetchone():
        conn.execute('DELETE FROM pattern_folder_members WHERE recipe_id=?', (recipe_id,))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_authoring_requests'").fetchone():
        conn.execute("UPDATE pattern_authoring_requests SET recipe_id=NULL,run_id=NULL,plan_json='[]' WHERE recipe_id=?", (recipe_id,))
    linked = _linked(conn)
    used = conn.execute("SELECT 1 FROM project_sessions WHERE recipe_id=?" + (" UNION SELECT 1 FROM project_patterns WHERE recipe_id=?" if linked else ""),
                        (recipe_id,) * (2 if linked else 1)).fetchone()
    hashes = {row[0] for row in conn.execute(
        "SELECT a.sha256 FROM pattern_revision_assets a JOIN pattern_revisions r ON r.id=a.revision_id WHERE r.recipe_id=? "
        "UNION SELECT sha256 FROM pattern_originals WHERE recipe_id=? "
        "UNION SELECT pdf_sha256 FROM pattern_search WHERE recipe_id=? AND pdf_sha256<>''", (recipe_id,) * 3)}
    from app.ocr import readings
    if readings.ready(conn):
        hashes.update(row[0] for row in conn.execute('SELECT x.pdf_sha256 FROM image_readings x JOIN pattern_revisions r ON r.id=x.revision_id WHERE r.recipe_id=?', (recipe_id,)))
    from app.extraction import service as extraction

    hashes.update(extraction.pattern_gone(conn, recipe_id))   # its source extractions go now, and a running one stops
    from app.native import service as native

    hashes.update(native.pattern_gone(conn, recipe_id))   # so do its written drafts; approved content stays with a revision that stays
    from app.charts import service as charts

    hashes.update(charts.pattern_gone(conn, recipe_id))   # and its chart drafts; a chart stays with each revision that stays
    # Shares of it end, and a copy that was made from a share can be asked for again.
    conn.execute("UPDATE shares SET state='ended', ended_by='source', ended_at=? WHERE recipe_id=? AND state='active'", (now(), recipe_id))
    conn.execute("UPDATE share_requests SET recipe_id=NULL WHERE recipe_id=?", (recipe_id,))
    if publishing(conn):
        # A deleted remix is not made again by an old request. What was sent for review stays as it was sent.
        conn.execute("UPDATE remix_requests SET recipe_id=NULL WHERE recipe_id=?", (recipe_id,))
        conn.execute("UPDATE community_submissions SET recipe_id=NULL WHERE recipe_id=?", (recipe_id,))
    for table in PATTERN_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE recipe_id=?", (recipe_id,))
    for table in PERSONAL_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE recipe_id=?" + (" AND user_id=?" if used else ""), (recipe_id, owner_id) if used else (recipe_id,))
    # A version stays while a project, or a pattern added to a project (ST-160), is pinned to it.
    pinned = "SELECT revision_id FROM project_sessions WHERE recipe_id=? AND revision_id IS NOT NULL" \
        + (" UNION SELECT revision_id FROM project_patterns WHERE recipe_id=?" if linked else "")
    conn.execute(f"DELETE FROM pattern_revisions WHERE recipe_id=? AND id NOT IN ({pinned})"
                 + (f" AND id NOT IN (SELECT x.source_revision_id FROM pattern_revision_native_received x WHERE x.revision_id IN ({pinned}))"
                    if _received(conn) else ""),
                 (recipe_id,) + (recipe_id,) * (2 if linked else 1) * (2 if _received(conn) else 1))
    conn.execute("UPDATE inventory_log SET recipe_id=NULL WHERE recipe_id=?", (recipe_id,))
    conn.execute("UPDATE ai_text_jobs SET recipe_title='', dismissed=1 WHERE recipe_id=?", (recipe_id,))   # its name goes with it
    if used:
        conn.execute("UPDATE community_adoptions SET recipe_id=NULL WHERE recipe_id=?", (recipe_id,))
        conn.execute("DELETE FROM pattern_owners WHERE recipe_id=?", (recipe_id,))
        conn.execute("UPDATE recipes SET title='', description='', file_type='deleted', thumbnail_path='', content_hash='', image_order='', deleted_at=? WHERE id=?", (now(), recipe_id))
    else:
        conn.execute("DELETE FROM recipes WHERE id=?", (recipe_id,))
    from app.native import stored as native_stored

    hashes.update(native_stored.sweep(conn))   # written patterns passed on only with what went (version 20)
    from app.charts import stored as chart_stored
    hashes.update(chart_stored.sweep(conn))
    return sorted(hashes)


def _received(conn) -> bool:
    """Since version 20 a revision can carry a written pattern passed on to its owner; that row needs the source-only
    revision it names (ON DELETE CASCADE), so a project pinned to the carrier keeps that revision too, until it goes."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_revision_native_received'").fetchone() is not None


def _linked(conn) -> bool:
    """Since version 41 a pattern can be added to a project beside its own (ST-160); such a link keeps its version too."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_patterns'").fetchone() is not None


def forget_deleted_pattern(conn, recipe_id: str) -> list[str]:
    """After a project was deleted, or a pattern taken out of one: what delete_pattern() kept goes with the last project
    and the last link. Returns hashes like it."""
    if not conn.execute("SELECT 1 FROM recipes r WHERE r.id=? AND r.deleted_at IS NOT NULL "
                        "AND NOT EXISTS (SELECT 1 FROM project_sessions p WHERE p.recipe_id=r.id)"
                        + (" AND NOT EXISTS (SELECT 1 FROM project_patterns l WHERE l.recipe_id=r.id)" if _linked(conn) else ""),
                        (recipe_id,)).fetchone():
        return []
    return delete_pattern(conn, recipe_id, "")


def discard_unused(conn, hashes: list[str]) -> None:
    """Delete files that nothing uses any more, and what was read from them. Hold SOURCE_LOCK, after commit."""
    from app.charts import stored as charts   # chart drafts and the charts of revisions (since v0021)
    from app.native import stored as native   # drafts and approved written patterns (since v0018)
    from app.ocr import readings

    for sha256 in hashes:
        if not conn.execute("SELECT 1 FROM pattern_revision_assets WHERE sha256=? UNION SELECT 1 FROM pattern_originals "
                            "WHERE sha256=? UNION SELECT 1 FROM pattern_search WHERE pdf_sha256=? UNION SELECT 1 FROM project_photos "
                            "WHERE sha256=? UNION SELECT 1 FROM project_photos WHERE thumb_sha256=? "
                            "UNION SELECT 1 FROM social_media WHERE sha256=? UNION SELECT 1 FROM social_media WHERE thumb_sha256=? "
                            "UNION SELECT 1 FROM social_uploads WHERE sha256=? UNION SELECT 1 FROM social_uploads WHERE thumb_sha256=? "
                            "UNION SELECT 1 FROM social_profiles WHERE avatar_sha256=? UNION SELECT 1 FROM report_media WHERE sha256=?", (sha256,) * 11).fetchone() \
                and not (publishing(conn) and conn.execute("SELECT 1 FROM submission_media WHERE sha256=? UNION SELECT 1 FROM community_version_media "
                                                            "WHERE sha256=?", (sha256, sha256)).fetchone()) \
                and not (conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_imports'").fetchone()
                         and conn.execute("SELECT 1 FROM catalog_imports WHERE upload_sha256=?", (sha256,)).fetchone()) \
                and not (conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='extraction_jobs'").fetchone()
                         and conn.execute("SELECT 1 FROM extraction_jobs WHERE result_sha256=?", (sha256,)).fetchone()) \
                and not (readings.ready(conn) and conn.execute('SELECT 1 FROM image_readings WHERE pdf_sha256=?', (sha256,)).fetchone()) \
                and not native.in_use(conn, sha256) and not charts.in_use(conn, sha256):
            blob_path(sha256).unlink(missing_ok=True)
            conn.execute("DELETE FROM pdf_facts WHERE sha256=?", (sha256,))
    conn.commit()


def clear_staging() -> None:
    """Drop partial copies left by an interrupted run. Startup only."""
    shutil.rmtree(_STAGING, ignore_errors=True)
