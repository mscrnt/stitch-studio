"""Restoring a backup on the server, while the app that will use it has never been started.

The target is a new or empty data folder. Everything is unpacked and checked in a hidden
folder of the target first, and a marker keeps the app from starting there until the last
step. Each step is on the disk before the next one begins, so after a power failure too there is
either the marker or a complete library. Nothing existing is ever changed, so the old installation stays the way back.
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.backups import archive
from app.core import library
from app.core.paths import UNFINISHED_RESTORE

_IGNORED = {"lost+found"}   # new file systems come with it


class Refused(Exception):
    """An expected reason that the operator can act on."""


def _space(folder: Path, needed: int) -> None:
    if shutil.disk_usage(folder).free < needed + 32 * 1024 * 1024:
        raise Refused(f"There is not enough free space in {folder}. This needs about {needed // 1024 ** 2 + 32} MB.")


def check(path: Path) -> dict:
    """Everything a restore checks, without a target. Needs room for the database in the temporary folder."""
    with tempfile.TemporaryDirectory(prefix="stitch-check-") as work:
        return archive.read(path, Path(work))


def restore(path: Path, target: Path) -> dict:
    if not path.is_file():
        raise Refused(f"There is no backup file at {path}.")
    made_target = not target.exists()
    try:
        target.mkdir(mode=0o750, parents=False, exist_ok=True)
        marker = target / UNFINISHED_RESTORE.name
        if {entry.name for entry in target.iterdir()} - _IGNORED:
            raise Refused(f"{target} is not empty. A backup is only restored into a new, empty folder or volume, never over existing data. Nothing was changed.")
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))   # from here on this folder is ours to clean up
    except OSError as exc:
        raise Refused(f"{target} cannot be used: {exc.strerror or exc}.") from exc

    work, moves = target / ".restore", []
    try:
        _sync(marker)
        _sync(target)
        if made_target:
            _sync(target.parent)
        if {entry.name for entry in target.iterdir()} - _IGNORED - {marker.name}:
            raise Refused(f"Something else is using {target}.")
        _space(target, path.stat().st_size)   # nothing in a backup is compressed
        files = work / "files"
        files.mkdir(parents=True, mode=0o700)
        checked = archive.read(path, work, files)
        _prepare(work / "recipes.db", checked["manifest"])
        for blob in files.glob("revisions/blobs/*/*"):
            blob.chmod(0o440)
        _sync_all(work)
        moves = [(part, target / part.name) for part in (*sorted(files.iterdir()), work / "recipes.db")]   # the database last
        for source, destination in moves:
            if destination.exists():
                raise Refused(f"Something else is using {target}.")
            source.rename(destination)
        shutil.rmtree(work)
        _sync(target)
        marker.unlink()
        _sync(target)
        return checked
    except BaseException:
        # Only what this attempt made. The marker goes last: until then the app does not start here.
        marker.touch(mode=0o600)
        _sync(target)
        for part in (*(destination for source, destination in moves if not source.exists()), work):
            shutil.rmtree(part) if part.is_dir() else part.unlink(missing_ok=True)
        _sync(target)
        marker.unlink()
        if made_target:
            target.rmdir()
        raise


def _sync(path: Path) -> None:
    """Returns when this file, or the list of what is in this folder, is on the disk. An OSError says that it is not."""
    if os.name == "posix":
        handle = os.open(path, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)


def _sync_all(folder: Path) -> None:
    if hasattr(os, "sync"):
        os.sync()   # everything at once is much faster, but only asking for each file tells of an error
    for root, _, files in os.walk(folder, topdown=False):
        for name in files:
            _sync(Path(root, name))
        _sync(Path(root))


def _prepare(database: Path, manifest: dict) -> None:
    with closing(sqlite3.connect(database)) as conn, conn:
        archive.forget_sign_ins(conn)   # also when the archive was made by something that did not
        # Nobody should get mail from a copy that somebody only wanted to look at. An administrator turns it on again.
        conn.execute("UPDATE app_settings SET value='false' WHERE key='mail_enabled'")
        library.rename(conn)   # what browsers kept of the old one no longer counts, whatever its numbers are
        conn.execute("INSERT INTO user_action_log (id, user_id, username, action, recipe_id, recipe_title, metadata_json, created_at) VALUES (?,NULL,'','backup_restored',NULL,'',?,?)",
                     (str(uuid.uuid4()), json.dumps({"backup": manifest["id"], "captured_at": manifest["captured_at"]}),
                      datetime.now(timezone.utc).replace(tzinfo=None).isoformat()))
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise archive.Invalid("inconsistent", "Records in this backup refer to others that are not there")


def describe(checked: dict) -> str:
    facts, manifest = checked["facts"], checked["manifest"]
    lines = [f"Backup {manifest['id']} of {manifest['captured_at']} (schema {facts['schema_version']}, {checked['size'] / 1024 ** 2:.1f} MB)",
             f"  {facts['accounts']} accounts, {facts['administrators']} of them administrators who can sign in",
             f"  {facts['patterns']} patterns, {facts['projects']} projects, {facts['project_photos']} progress photos, {facts['yarns']} yarns, {facts['stock_items']} stock items, {len(manifest['files'])} files",
             "  Every file has the size and SHA-256 hash from the manifest; the database is sound."]
    if manifest["problems"]:
        lines.append(f"  {len(manifest['problems'])} files were already missing or damaged in the library when this backup was made:")
        lines += [f"    {item['problem']}: {ascii(item['path'])}" for item in manifest["problems"][:20]]
    return "\n".join(lines)


def command(args) -> int:
    """check-backup and restore-backup of app/cli.py."""
    try:
        if args.command == "check-backup":
            print(describe(check(args.archive)))
            print("This backup can be restored. Nothing was changed.")
        else:
            print(describe(restore(args.archive, args.into)))
            print(f"Restored into {args.into}. Everybody has to sign in again. Temporary passwords, invitations and links in messages from before no longer work.\n"
                  "Outgoing mail is off: enter its password again and turn it on under Settings, Mail server. Until then nobody can sign up by themselves or replace a forgotten password by email. "
                  "Enter the AI connection again if you use it. Keep the old installation until you have looked at this one.")
        return 0
    except (Refused, archive.Invalid, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"Error: {exc.strerror or exc}" + (f" ({exc.filename})" if exc.filename else ""), file=sys.stderr)
    except KeyboardInterrupt:
        print("Error: Stopped.", file=sys.stderr)
    if args.command == "restore-backup":
        left = args.into / UNFINISHED_RESTORE.name
        print(f"What was already written could not be removed. Do not use {args.into}; start again with a new one." if left.exists()
              else "Nothing was restored.", file=sys.stderr)
    return 1
