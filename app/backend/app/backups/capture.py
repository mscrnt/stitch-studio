"""Making one backup of the running library.

The library keeps being used meanwhile, in two passes:
1. Without any lock, working files are copied aside. Files that are named after their
   content never change, so they are only linked.
2. Under the locks that every change to files takes (core/assets.py), SQLite copies the
   database, and whatever changed since the first pass is copied again.
Records and files are therefore from one moment, and only the second pass makes anybody wait.
"""
import errno
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import time
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.backups import archive
from app.core import assets
from app.core.paths import DATA_ROOT, DB_PATH

SECRET_SETTINGS = ("mail_password", "ai_api_key")
_CONTENT_NAMED = re.compile(r"revisions/blobs/.+|stock/.+")
_RECENT = 2_000_000_000   # nanoseconds: a change this soon after the last one can carry the same time
_SPARE = 64 * 1024 * 1024


class Failed(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def code_of(exc: BaseException) -> str:
    """Why it failed, as a word for the screen. Details go to the log."""
    if isinstance(exc, (Failed, archive.Invalid)):
        return exc.code
    if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT, errno.EFBIG) or "disk is full" in str(exc):
        return "no_space"
    if isinstance(exc, sqlite3.DatabaseError) and not isinstance(exc, sqlite3.OperationalError):
        return "damaged"
    return "storage_error"


def _walk(folder: Path):
    """Regular files below a folder with their state. Links are never followed or kept."""
    try:
        with os.scandir(folder) as entries:
            found = sorted(entries, key=lambda entry: entry.name)
    except FileNotFoundError:
        return
    for entry in found:
        if entry.name.endswith(".tmp"):   # half-written, or left by a crash
            continue
        try:
            state = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(state.st_mode):
            yield from _walk(Path(entry.path))
        elif stat.S_ISREG(state.st_mode):
            yield Path(entry.path), state


class _Copies:
    """Files put aside under the same paths as in /data."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.seen: dict[str, tuple] = {}
        self.linked = True

    def name(self, path: Path) -> str:
        return path.relative_to(DATA_ROOT).as_posix()

    def bring(self, path: Path, state) -> None:
        name = self.name(path)
        signature = (state.st_ino, state.st_size, state.st_mtime_ns, state.st_ctime_ns)
        if name in self.seen:
            before, when = self.seen[name]
            if _CONTENT_NAMED.fullmatch(name) or (before == signature and when - max(state.st_ctime_ns, state.st_mtime_ns) > _RECENT):
                return
        when, target = time.time_ns(), self.folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        if not (_CONTENT_NAMED.fullmatch(name) and self._link(path, target)):
            shutil.copyfile(path, target, follow_symlinks=False)
        self.seen[name] = (signature, when)

    def _link(self, path: Path, target: Path) -> bool:
        if self.linked:
            try:
                os.link(path, target, follow_symlinks=False)
                return True
            except FileNotFoundError:
                raise
            except OSError:   # not on this kind of storage
                self.linked = False
        return False


def _check_space(work: Path) -> None:
    """Better to say so now than to fill the disk under everybody who is working."""
    sizes = {name: sum(state.st_size for _, state in _walk(DATA_ROOT / name)) for name in ("recipes", "yarns", "branding", "revisions", "stock")}
    database = sum(path.stat().st_size for suffix in ("", "-wal") if (path := DB_PATH.with_name(DB_PATH.name + suffix)).exists())
    changing = sizes["recipes"] + sizes["yarns"] + sizes["branding"]
    needed = sum(sizes.values()) + changing + 3 * database + _SPARE
    if shutil.disk_usage(work).free < needed:
        raise Failed("no_space", f"A backup needs about {needed // 1024 ** 2} MB of free space")


def _first_pass(copies: _Copies) -> None:
    for name in ("revisions/blobs", "stock", "recipes", "yarns", "branding"):
        for path, state in _walk(DATA_ROOT / name):
            try:
                copies.bring(path, state)
            except FileNotFoundError:   # deleted in this moment; the second pass decides
                pass


def _second_pass(conn, copies: _Copies) -> None:
    """Hold the locks. conn: the copied database."""
    def folder(name):
        for path, state in _walk(DATA_ROOT / name):
            yield copies.name(path)
            copies.bring(path, state)
    kept = set()
    for place, query in (("recipes", "SELECT id FROM recipes"), ("yarns", "SELECT id FROM yarns")):
        for [name] in conn.execute(query):
            if name and "/" not in name and name not in (".", ".."):
                kept.update(folder(f"{place}/{name}"))
    kept.update(name for name in folder("branding") if name in archive.ICONS)
    for name in archive.references(conn).keys() - kept:
        path = DATA_ROOT / name
        if not archive.allowed_name(name):
            continue
        try:
            state = path.lstat()
        except OSError:
            continue   # it stays out, and the manifest says so
        if stat.S_ISREG(state.st_mode):
            copies.bring(path, state)
            kept.add(name)
    for name in copies.seen.keys() - kept:
        del copies.seen[name]


def _clean(conn) -> None:
    """Take out what must not travel with a copy of the data. docs/BACKUP_FORMAT.md lists it."""
    archive.forget_sign_ins(conn)
    conn.execute("DELETE FROM backup_runs")   # the archives they tell of are not in this one
    conn.execute(f"DELETE FROM app_settings WHERE key IN ({','.join('?' * len(SECRET_SETTINGS))})", SECRET_SETTINGS)
    # Otherwise a restored copy would go on sending pages to the AI service by itself.
    conn.execute("UPDATE ai_text_jobs SET status='interrupted', progress_stage='interrupted' WHERE status IN ('queued', 'running')")
    from app.extraction import service as extraction

    if extraction.ready(conn):   # since version 17: a restored copy never goes on with an extraction by itself
        extraction.interrupt(conn)
    from app.native import stored as native

    native.interrupt(conn)   # since version 18: nor reads a draft by itself
    from app.charts import stored as charts

    charts.interrupt(conn)   # since version 21: nor reads a chart by itself
    from app.conversion import stored as conversion
    conversion.interrupt(conn)   # an import never resumes parsing automatically in a restored copy


def _forget_expired(conn) -> None:
    """Since version 17: extraction results whose 30 days are over stay out of the copy, records and files alike; since version 18
    also written drafts, and since version 21 chart drafts."""
    from app.extraction import service as extraction

    if extraction.ready(conn):
        extraction.forget_expired(conn)
        conn.commit()
    from app.native import stored as native

    native.forget_expired(conn)   # since version 18: so do drafts after their 30 days; approved content always goes along
    from app.charts import stored as charts

    charts.forget_expired(conn)   # since version 21: chart drafts too; approved charts always go along
    from app.conversion import stored as conversion
    conversion.expire(conn)
    conn.commit()


def take(run: dict, work: Path, final: Path) -> dict:
    """Make and check one archive at `final`. work: an empty folder on the same disk. Returns what to record about it."""
    _check_space(work)
    copies, raw, database = _Copies(work / "files"), work / "raw.db", work / "recipes.db"
    _first_pass(copies)
    with assets.everything():
        captured_at = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(DB_PATH, timeout=30)) as live, closing(sqlite3.connect(raw)) as copy:
            live.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")
            _forget_expired(copy)
            _second_pass(copy, copies)
    with closing(sqlite3.connect(raw, isolation_level=None)) as copy:
        copy.execute("PRAGMA foreign_keys=OFF")
        _clean(copy)
        copy.execute("VACUUM INTO ?", (str(database),))   # written anew, so nothing that was taken out is left in unused pages
        schema = copy.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        needed = archive.references(copy)
    raw.unlink()

    staged = work / "backup.zip"
    manifest = {"format": archive.FORMAT, "format_version": archive.VERSION, "id": run["id"], "kind": run["kind"],
                "captured_at": captured_at, "created_at": datetime.now(timezone.utc).isoformat(), "schema_version": schema,
                "included": archive.INCLUDED, "excluded": archive.EXCLUDED}
    unusable = sorted(name for name in copies.seen if not archive.allowed_name(name))
    with zipfile.ZipFile(staged, "x", zipfile.ZIP_STORED) as target:
        manifest["database"] = {"path": archive.DATABASE, **_add(target, archive.DATABASE, database)}
        manifest["files"] = [{"path": name, **_add(target, archive.FILES + name, copies.folder / name)} for name in sorted(copies.seen.keys() - set(unusable))]
        lost = archive.problems(needed, {item["path"]: item["sha256"] for item in manifest["files"]})
        named = {ascii(name)[1:-1] for name in unusable}
        manifest["problems"] = [{"path": name, "problem": "unusable_name"} for name in sorted(named)] + [item for item in lost if item["path"] not in named]
        data = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8", "backslashreplace")
        with target.open(_entry(archive.MANIFEST, len(data)), "w") as writer:
            writer.write(data)
    shutil.rmtree(copies.folder, ignore_errors=True)
    database.unlink()

    checking = work / "check"
    checking.mkdir()
    checked = archive.read(staged, checking)   # the whole file again, by the rules that a restore applies
    shutil.rmtree(checking)
    sha = archive.digest(staged)
    os.chmod(staged, 0o600)
    with staged.open("rb+") as handle:
        os.fsync(handle.fileno())
    os.replace(staged, final)
    sync_folder(final.parent)
    return {"captured_at": captured_at, "size": checked["size"], "sha256": sha, "preview": archive.preview(checked)}


def sync_folder(folder: Path) -> None:
    if os.name == "posix":
        handle = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)


def _entry(name: str, size: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, time.gmtime()[:6])
    info.external_attr, info.file_size = (stat.S_IFREG | 0o600) << 16, size
    return info


def _add(target: zipfile.ZipFile, name: str, source: Path) -> dict:
    size, sha = 0, hashlib.sha256()
    with source.open("rb") as reader, target.open(_entry(name, source.stat().st_size), "w") as writer:
        while chunk := reader.read(archive.CHUNK):
            writer.write(chunk)
            sha.update(chunk)
            size += len(chunk)
    return {"size": size, "sha256": sha.hexdigest()}
