"""The format of a backup, and everything that has to be true before one is believed.

One ZIP file whose entries are stored, never compressed: manifest.json, the database, and
the files that it refers to under files/. Making a backup ends with the same check that a
restore and the preview start with, so there is one opinion about what a good backup is.
Nothing here starts the app or touches its data. docs/BACKUP_FORMAT.md describes the format.
"""
import hashlib
import re
import sqlite3
import stat
import struct
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.catalog import copies
from app.ai_import import copies as ai_copies
from app.ravelry import copies as ravelry_copies
from app.charts import stored as charts_stored
from app.native import stored as native_stored
from app.core.webdata import load_json
from app.db import upgrade

FORMAT = "stitch-studio-backup"
VERSION = 1
MANIFEST = "manifest.json"
DATABASE = "database/recipes.db"
FILES = "files/"

MAX_ENTRIES = 200_000
MAX_MANIFEST = 64 * 1024 * 1024
MAX_DIRECTORY = 128 * 1024 * 1024   # the list at the end of the ZIP, which has to fit into memory
CHUNK = 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}")
PROBLEMS = ("missing", "damaged", "unusable_name")   # of the library itself, when the backup was made
ICONS = tuple(f"branding/icon-{size}.png" for size in (32, 180, 192, 512))
_PLACES = re.compile(r"(?:recipes|yarns)/[^/]+/.+|revisions/blobs/([0-9a-f]{2})/\1[0-9a-f]{62}|stock/[0-9a-f]{64}\.jpg|"
                     + "|".join(map(re.escape, ICONS)))

INCLUDED = ["accounts_and_passwords", "patterns_and_originals", "projects_and_notes", "stock_and_yarns", "pictures", "settings"]
EXCLUDED = ["sign_ins", "temporary_passwords", "open_invitations", "mail_links", "mail_password", "ai_key_and_connection", "ravelry_credentials", "server_configuration", "logs", "other_backups", "offline_copies", "catalog_previews"]


class Invalid(Exception):
    """This archive is not used. The code and the reason are for the screen. Which entry it is about can name somebody's pattern
    or picture, so only whoever works on the server reads that."""

    def __init__(self, code: str, reason: str, entry: str = ""):
        super().__init__(f"{reason}: {entry}" if entry else reason)
        self.code, self.reason = code, reason


def allowed_name(path: str) -> bool:
    """Whether a file of the library may have this path in a backup: below one of its folders, on every system."""
    parts = path.split("/")
    return (len(path) <= 1000 and len(parts) <= 12 and bool(_PLACES.fullmatch(path))
            and not any(part in ("", ".", "..") or len(part.encode("utf-8", "surrogatepass")) > 255 for part in parts)
            and not re.search(r"[\x00-\x1f\x7f\\\ud800-\udfff]", path))


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


# ── The database in a backup ─────────────────────────────────────────────────

def forget_sign_ins(conn) -> None:
    """Whoever has a copy of the data must not be able to continue as somebody who was signed in when it was made.

    Nor does an invitation from before open a door again: it may have been used or withdrawn since."""
    conn.execute("DELETE FROM sessions")   # also sign-ins that are still waiting for a second factor
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admin_previews'").fetchone():
        conn.execute('DELETE FROM admin_previews')
    conn.execute("DELETE FROM product_drafts")
    conn.execute("UPDATE users SET totp_pending=NULL")
    conn.execute("UPDATE users SET temporary_until='2000-01-01T00:00:00+00:00' WHERE temporary_until IS NOT NULL")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='invitations'").fetchone():   # since version 9
        conn.execute("UPDATE invitations SET grant_sha256=NULL, closed_at=?, closed_as='restored' WHERE closed_at IS NULL", (datetime.utcnow().isoformat(),))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mail_grants'").fetchone():   # since version 10
        conn.execute("DELETE FROM mail_grants")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='social_uploads'").fetchone():   # since version 12: not a post yet
        conn.execute("DELETE FROM social_uploads")
    copies.forget_open(conn)   # since version 16: a preview is confirmed only where it was made
    ai_copies.forget(conn)   # since version 25: credentials and deployment approval stay on their server
    ravelry_copies.forget(conn)   # since version 39: remote credentials and cached responses stay here


def references(conn) -> dict[str, str]:
    """Every file that the records need, with the hash of its content where they know it."""
    needed = {}
    for table in ("pattern_revision_assets", "pattern_originals"):
        for [sha] in conn.execute(f"SELECT DISTINCT sha256 FROM {table}"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_photos'").fetchone():   # a backup from before there were any
        for [sha] in conn.execute("SELECT sha256 FROM project_photos UNION SELECT thumb_sha256 FROM project_photos"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='social_media'").fetchone():   # since version 12
        for [sha] in conn.execute("SELECT sha256 FROM social_media UNION SELECT thumb_sha256 FROM social_media "
                                  "UNION SELECT avatar_sha256 FROM social_profiles WHERE avatar_sha256 IS NOT NULL"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_media'").fetchone():   # since version 13
        for [sha] in conn.execute("SELECT DISTINCT sha256 FROM report_media"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='submission_media'").fetchone():   # since version 14
        for [sha] in conn.execute("SELECT sha256 FROM submission_media UNION SELECT sha256 FROM community_version_media"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_imports'").fetchone():   # since version 16
        for [sha] in conn.execute("SELECT DISTINCT upload_sha256 FROM catalog_imports WHERE state='confirmed' AND upload_sha256 IS NOT NULL"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='extraction_jobs'").fetchone():   # since version 17
        for [sha] in conn.execute("SELECT DISTINCT result_sha256 FROM extraction_jobs WHERE result_sha256 IS NOT NULL"):
            needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    for sha in sorted(native_stored.references(conn)):   # since version 18: drafts, their sources and approved written patterns
        needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    for sha in sorted(charts_stored.references(conn)):   # since version 21: chart drafts and the charts of revisions
        needed[f"revisions/blobs/{sha[:2]}/{sha}"] = sha
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_readings'").fetchone():
        for [sha] in conn.execute('SELECT DISTINCT pdf_sha256 FROM image_readings'):
            needed[f'revisions/blobs/{sha[:2]}/{sha}'] = sha
    for [name] in conn.execute("SELECT DISTINCT picture FROM inventory_items WHERE picture <> ''"):
        needed[f"stock/{name}"] = name[:64]
    for recipe, kind, order in conn.execute("SELECT id, file_type, image_order FROM recipes"):
        if kind == "pdf":
            needed[f"recipes/{recipe}/recipe.pdf"] = ""
        elif kind == "images":
            try:
                names = load_json(order or "[]")
            except ValueError:
                names = []
            needed.update((f"recipes/{recipe}/{name}", "") for name in (names if isinstance(names, list) else []) if isinstance(name, str))
    for query in ("SELECT id, image_path FROM yarns", "SELECT yarn_id, image_path FROM yarn_colours"):
        for yarn, path in conn.execute(query):
            if path and path.startswith(f"{yarn}/") and allowed_name(f"yarns/{path}"):   # the app follows no other
                needed[f"yarns/{path}"] = ""
    if conn.execute("SELECT 1 FROM app_settings WHERE key='branding_icon_version' AND value <> ''").fetchone():
        needed.update((name, "") for name in ICONS)
    return needed


def problems(needed: dict[str, str], present: dict[str, str]) -> list[dict]:
    """What the records refer to and the library itself had already lost. present: path and hash."""
    found = [{"path": path, "problem": "missing" if path not in present else "damaged"}
             for path, sha in needed.items() if path not in present or (sha and present[path] != sha)]
    return sorted(found, key=lambda item: item["path"])


def without_names(found: list[dict]) -> list[dict]:
    """The same for the screen: how many files of which folder. Their names can be about somebody's pattern. Also for lists that this has made."""
    counts: dict[tuple[str, str], int] = {}
    for item in found:
        folder = item["path"].split("/")[0]
        key = f"{folder}/…" if folder in ("recipes", "yarns", "revisions", "stock", "branding") else "…", item["problem"]
        counts[key] = counts.get(key, 0) + item.get("count", 1)
    return [{"path": path, "problem": problem, "count": count} for (path, problem), count in sorted(counts.items())]


def _examine(path: Path) -> tuple[dict, dict[str, str]]:
    """What is in this database, and the files it needs. Opens it without being able to change it."""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema=OFF")
            conn.execute("PRAGMA cell_size_check=ON")
            if conn.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok":
                raise Invalid("damaged", "The database in this backup is damaged")
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "schema_migrations" not in tables:
                raise Invalid("not_a_backup", "The database in this backup is not from Stitch Studio")
            applied = {row["version"]: row["checksum"] for row in conn.execute("SELECT version, checksum FROM schema_migrations")}
            known = {item.version: item.checksum for item in upgrade.available()}
            if applied and max(applied) > max(known):
                raise Invalid("newer", f"This backup is from a newer Stitch Studio (schema {max(applied)}, this version knows {max(known)}). "
                                       "Use that version or a newer one.")
            if list(applied) != list(range(1, len(applied) + 1)) or not applied or any(known[number] != checksum for number, checksum in applied.items()):
                raise Invalid("not_a_backup", "The database in this backup was not made by a released Stitch Studio")
            broken = conn.execute("PRAGMA foreign_key_check").fetchone()
            if broken:
                raise Invalid("inconsistent", f"Records in this backup refer to others that are not there (table {broken[0]})")

            def count(table, where="1"):
                return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}").fetchone()[0]
            facts = {"schema_version": max(applied), "accounts": count("users"),
                     "administrators": count("users", "is_admin=1 AND disabled_at IS NULL"),
                     "patterns": count("recipes", "deleted_at IS NULL" if max(applied) >= 8 else "1"), "projects": count("project_sessions"), "yarns": count("yarns"),
                     "project_photos": count("project_photos") if "project_photos" in tables else 0,
                     "working_steps": count("project_cues", "removed_at IS NULL") if "project_cues" in tables else 0, "stock_items": count("inventory_items"), "stock_movements": count("stock_movements")}
            if count("sessions"):
                raise Invalid("inconsistent", "This backup still has sign-ins in it")
            if "invitations" in tables and count("invitations", "grant_sha256 IS NOT NULL"):
                raise Invalid("inconsistent", "This backup still has open invitations in it")
            if "mail_grants" in tables and count("mail_grants"):
                raise Invalid("inconsistent", "This backup still has working links from messages in it")
            if 'ai_import_connections' in tables and (count('ai_import_keys') or count('ai_import_requests')
                    or count('ai_import_connections','enabled=1') or count('ai_import_policy',"local_origins_json<>'[]'")):
                raise Invalid('inconsistent','This backup still has active import connections or credentials in it')
            if 'ai_import_attempts' in tables and count('ai_import_attempts',"state IN ('reserved','sending')"):
                raise Invalid('inconsistent','This backup still has an unfinished provider attempt in it')
            if 'ai_import_consents' in tables and count('ai_import_consents'):
                raise Invalid('inconsistent','This backup still has private provider request bodies in it')
            if 'ai_import_consent_images' in tables and count('ai_import_consent_images'):
                raise Invalid('inconsistent','This backup still has private provider source images in it')
            return facts, references(conn)
    except sqlite3.Error as exc:
        raise Invalid("damaged", f"The database in this backup cannot be read: {exc}") from exc


# ── Reading an archive ───────────────────────────────────────────────────────

def _measure(handle) -> int:
    """The number of entries, without reading the list of them: that could be made to fill the memory."""
    size = handle.seek(0, 2)
    handle.seek(max(0, size - 98))
    tail = handle.read()
    if len(tail) < 22 or tail[-22:-18] != b"PK\5\6" or tail[-2:] != b"\0\0":
        raise Invalid("not_a_backup", "This is not a complete backup file")
    entries, length = struct.unpack("<HL", tail[-12:-6])
    if len(tail) == 98 and tail[-42:-38] == b"PK\6\7" and tail[:4] == b"PK\6\6":   # the form for large archives
        entries, length = struct.unpack("<QQ", tail[32:48])
    if entries > MAX_ENTRIES or length > MAX_DIRECTORY:
        raise Invalid("too_large", "This backup has more files than the app supports")
    handle.seek(0)
    return size


def _entries(archive: zipfile.ZipFile, size: int) -> dict[str, zipfile.ZipInfo]:
    """Every entry by name, after ruling out all that only an altered or foreign file contains."""
    entries, places = {}, set()
    for info in archive.infolist():
        name, kind = info.filename, info.external_attr >> 16
        shown = ascii(name[:120])
        if info.orig_filename != name or not (name in (MANIFEST, DATABASE) or (name.startswith(FILES) and allowed_name(name[len(FILES):]))):
            raise Invalid("unsafe", "This backup has an entry with a name that is not allowed", shown)
        if name in entries:
            raise Invalid("unsafe", "This backup has the same entry twice", shown)
        if stat.S_IFMT(kind) not in (0, stat.S_IFREG) or info.external_attr & 0x10:
            raise Invalid("unsafe", "This backup has an entry that is not a file", shown)
        if info.compress_type != zipfile.ZIP_STORED or info.flag_bits & 0x1 or info.compress_size != info.file_size:
            raise Invalid("unsafe", "This backup has a compressed or encrypted entry", shown)
        entries[name] = info
        places.update(name[:index] for index, char in enumerate(name) if char == "/")
    if len(entries) > MAX_ENTRIES:
        raise Invalid("too_large", "This backup has more files than the app supports")
    if inside := places & entries.keys():
        raise Invalid("unsafe", "This backup has a file where it also has a folder", ascii(min(inside)[:120]))
    if sum(info.file_size for info in entries.values()) > size:
        raise Invalid("unsafe", "The files in this backup claim to be larger than the backup")
    return entries


def _manifest(archive: zipfile.ZipFile, entries: dict[str, zipfile.ZipInfo]) -> dict:
    info = entries.get(MANIFEST)
    if not info:
        raise Invalid("not_a_backup", "This is not a backup of Stitch Studio: it has no manifest")
    if info.file_size > MAX_MANIFEST:
        raise Invalid("too_large", "The manifest of this backup is too large")
    try:
        manifest = load_json(archive.read(info), strict=True)
        if manifest["format"] != FORMAT:
            raise ValueError
        version = manifest["format_version"]
    except (ValueError, KeyError, TypeError) as exc:
        raise Invalid("not_a_backup", "This is not a backup of Stitch Studio") from exc
    if type(version) is int and version > VERSION:
        raise Invalid("newer", "This backup is from a newer Stitch Studio. Use that version or a newer one.")
    try:
        understood = (
            version == VERSION and manifest["database"]["path"] == DATABASE
            and all(isinstance(manifest[key], str) and len(manifest[key]) <= 64 for key in ("id", "kind", "captured_at", "created_at"))
            and all(set(item) == {"path", "size", "sha256"} and isinstance(item["path"], str) and type(item["size"]) is int
                    and SHA.fullmatch(item["sha256"]) for item in (manifest["database"], *manifest["files"]))
            and all(set(item) == {"path", "problem"} and isinstance(item["path"], str) and item["problem"] in PROBLEMS for item in manifest["problems"]))
    except (KeyError, TypeError):
        understood = False
    if not understood:
        raise Invalid("damaged", "The manifest of this backup cannot be understood")
    names = [DATABASE, *(FILES + item["path"] for item in manifest["files"])]
    if len(set(names)) != len(names):
        raise Invalid("unsafe", "The manifest of this backup lists a file twice")
    if set(names) != entries.keys() - {MANIFEST}:
        missing, extra = set(names) - entries.keys(), entries.keys() - {MANIFEST, *names}
        raise Invalid("damaged", f"This backup does not contain what its manifest lists ({len(missing)} missing, {len(extra)} too many)")
    return manifest


def read(path: Path, work: Path, into: Path | None = None) -> dict:
    """Check a whole archive. work: an existing empty folder, which receives the database as recipes.db.

    into: where a restore wants the files; without it they are read and forgotten. Returns the
    manifest, the facts about the database and the size, or raises Invalid.
    """
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise Invalid("not_a_backup", "This is not a file")
        with path.open("rb") as handle:
            size = _measure(handle)
            with zipfile.ZipFile(handle) as archive:
                entries = _entries(archive, size)
                manifest = _manifest(archive, entries)
                present, made = {}, set()
                for item in (manifest["database"], *manifest["files"]):
                    name = DATABASE if item is manifest["database"] else FILES + item["path"]
                    if item is manifest["database"]:
                        target = work / "recipes.db"
                    else:
                        target = into / item["path"] if into else None
                    if target and target.parent not in made:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        made.add(target.parent)
                    _read_entry(archive, entries[name], item, target)
                    present[item["path"]] = item["sha256"]
    except (zipfile.BadZipFile, NotImplementedError, struct.error, EOFError, UnicodeError) as exc:
        raise Invalid("damaged", "This backup file is damaged") from exc
    facts, needed = _examine(work / "recipes.db")
    if facts["schema_version"] != manifest.get("schema_version"):
        raise Invalid("inconsistent", "The manifest and the database of this backup are not from the same moment")
    if not _admitted(problems(needed, present), manifest["problems"]):
        raise Invalid("inconsistent", "This backup lacks files that its records refer to")
    return {"manifest": manifest, "facts": facts, "size": size}


def _admitted(found: list[dict], declared: list[dict]) -> bool:
    """Whether the manifest says exactly what is wrong. A file whose name cannot be in a backup is missing for that reason."""
    found, declared = ({item["path"]: item["problem"] for item in items} for items in (found, declared))
    return (all(declared.get(path) in (problem, "unusable_name") for path, problem in found.items())
            and all(path in found or problem == "unusable_name" for path, problem in declared.items()))


def _read_entry(archive, info, item, target: Path | None) -> None:
    shown = ascii(item["path"][:120])
    if info.file_size != item["size"]:
        raise Invalid("damaged", "A file in this backup does not have the size that the manifest gives", shown)
    sha, writer = hashlib.sha256(), target.open("xb") if target else None
    try:
        with archive.open(info) as reader:
            while chunk := reader.read(CHUNK):
                sha.update(chunk)
                if writer:
                    writer.write(chunk)
    finally:
        if writer:
            writer.close()
    if sha.hexdigest() != item["sha256"]:
        raise Invalid("damaged", "A file in this backup is not what it was when the backup was made", shown)


def preview(checked: dict) -> dict:
    """What an administrator sees before deciding. Numbers only: whose project or note it is stays private."""
    manifest = checked["manifest"]
    return {"id": manifest["id"], "kind": manifest["kind"], "captured_at": manifest["captured_at"], "format_version": manifest["format_version"],
            "size": checked["size"], "files": len(manifest["files"]), **checked["facts"],
            "problem_count": len(manifest["problems"]), "problems": without_names(manifest["problems"]), "can_restore": True,
            "included": INCLUDED, "excluded": EXCLUDED}
