"""Backups as administrators use them: start, schedule, download, check, and how long they are kept.

One backup at a time, by one implementation, whoever started it. Archives are in
/data/backups/full/. The snapshots from before database upgrades are next to that folder
and are not touched here. Restoring is app/backups/restore.py, on the server.
"""
import asyncio
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Body, Depends, Request
from fastapi.responses import FileResponse

from app.auth.service import require_admin
from app.backups import archive, capture
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.core.paths import DATA_ROOT
from app.inventory import pictures

FOLDER = DATA_ROOT / "backups" / "full"
NAME = re.compile(r"stitch-studio-\d{8}T\d{6}Z-[0-9a-f]{8}\.zip")
EVERY = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}
KEEP_DAYS = 30
TRY_AGAIN = timedelta(hours=1)
SHOWN = 50

_one = threading.Lock()         # held while a backup is made
_checking = threading.Lock()    # held while somebody's archive is looked at
_stop = threading.Event()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _log(text: str) -> None:
    print(f"Backup: {text}", file=sys.stderr, flush=True)


# ── Settings ─────────────────────────────────────────────────────────────────

def _settings(conn) -> dict:
    """How often, for how long, and when next. Nobody has chosen anything yet: no schedule."""
    kept = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM app_settings WHERE key LIKE 'backup\\_%' ESCAPE '\\'")}
    days = kept.get("backup_keep_days", "")
    return {"schedule": kept["backup_schedule"] if kept.get("backup_schedule") in EVERY else "off",
            "keep_days": int(days) if days.isdecimal() and 1 <= int(days) <= 3650 else KEEP_DAYS,
            "next_at": kept.get("backup_next_at") or None}


def _save(conn, **values) -> None:
    for key, value in values.items():
        conn.execute("INSERT INTO app_settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (f"backup_{key}", str(value)))


# ── Making one ───────────────────────────────────────────────────────────────

def _begin(kind: str, user: dict | None) -> dict | None:
    """Take the one place there is and write it down. None while another backup is running. _run() gives the place back."""
    if not _one.acquire(blocking=False):
        return None
    try:
        _settle()
        run_id, started = str(uuid.uuid4()), _now()
        run = {"id": run_id, "kind": kind, "started_at": started.isoformat(),
               "file_name": f"stitch-studio-{started:%Y%m%dT%H%M%SZ}-{run_id[:8]}.zip"}
        with database(write=True) as conn:
            conn.execute("INSERT INTO backup_runs (id, kind, status, started_by, started_at, file_name) VALUES (?,?,'running',?,?,?)",
                         (run_id, kind, user["id"] if user else "", run["started_at"], run["file_name"]))
            if user:
                _log_user_action(conn, user, "backup_started", metadata={"backup": run_id})
        return run
    except BaseException:
        _one.release()
        raise


def _settle() -> None:
    """Backups that were interrupted, so that they do not look as if they were still running. Hold _one."""
    with database(write=True) as conn:
        for row in conn.execute("SELECT id, file_name FROM backup_runs WHERE status='running'").fetchall():
            if NAME.fullmatch(row["file_name"]):   # it was put in place, but not written down as good
                (FOLDER / row["file_name"]).unlink(missing_ok=True)
            conn.execute("UPDATE backup_runs SET status='failed', problem='interrupted', finished_at=?, file_name='' WHERE id=?", (_now().isoformat(), row["id"]))


def _run(run: dict) -> str:
    """Make the backup that _begin() wrote down. Never raises: the outcome is in the database, and a failure in the log too."""
    final = FOLDER / run["file_name"]
    try:
        try:
            FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".making-", dir=FOLDER, ignore_cleanup_errors=True) as work:
                made = capture.take(run, Path(work), final)
            status = "incomplete" if made["preview"]["problem_count"] else "succeeded"
            with database(write=True) as conn:
                conn.execute("UPDATE backup_runs SET status=?, finished_at=?, captured_at=?, size=?, sha256=?, summary_json=? WHERE id=?",
                             (status, _now().isoformat(), made["captured_at"], made["size"], made["sha256"], json.dumps(made["preview"], ensure_ascii=False), run["id"]))
            _log(f"{status}: {run['file_name']} ({made['size'] / 1024 ** 2:.1f} MB)")
        except Exception as exc:
            code = capture.code_of(exc)
            _log(f"failed ({code}): {type(exc).__name__}: {exc}")
            final.unlink(missing_ok=True)
            with database(write=True) as conn:
                conn.execute("UPDATE backup_runs SET status='failed', problem=?, finished_at=?, file_name='' WHERE id=?", (code, _now().isoformat(), run["id"]))
            return "failed"
        try:
            _expire()
        except Exception as exc:
            _log(f"older backups could not be removed: {type(exc).__name__}: {exc}")
        return status
    except Exception as exc:   # not even that could be written down; _settle() does it later
        _log(f"the outcome could not be recorded: {type(exc).__name__}: {exc}")
        return "failed"
    finally:
        _one.release()


def _file(row) -> Path | None:
    """The archive of a run, if it is still the file that was made."""
    if not NAME.fullmatch(row["file_name"]) or row["removed_at"]:
        return None
    path = FOLDER / row["file_name"]
    return path if path.is_file() and not path.is_symlink() and path.stat().st_size == row["size"] else None


def _expire() -> None:
    """After a usable backup: delete older ones past their time. The newest good one always stays, whatever its age."""
    with database(write=True) as conn:
        before = (_now() - timedelta(days=_settings(conn)["keep_days"])).isoformat()
        rows = conn.execute("SELECT * FROM backup_runs WHERE status IN ('succeeded', 'incomplete') AND removed_at IS NULL ORDER BY started_at DESC").fetchall()
        usable = [row for row in rows if _file(row)]
        stays = {row["id"] for row in (*usable[:1], *[row for row in usable if row["status"] == "succeeded"][:1])}
        for row in usable:
            if row["started_at"] < before and row["id"] not in stays:
                _file(row).unlink()
                conn.execute("UPDATE backup_runs SET removed_at=? WHERE id=?", (_now().isoformat(), row["id"]))
        # The list of what happened must not grow forever either.
        conn.execute("DELETE FROM backup_runs WHERE status <> 'running' AND (status='failed' OR removed_at IS NOT NULL) AND started_at < ?",
                     ((_now() - timedelta(days=365)).isoformat(),))


# ── The schedule ─────────────────────────────────────────────────────────────

def _due(now: datetime) -> bool:
    with database() as conn:
        settings = _settings(conn)
    try:
        return settings["schedule"] != "off" and datetime.fromisoformat(settings["next_at"] or now.isoformat()) <= now
    except (ValueError, TypeError):
        return True   # an unreadable time is no reason to never make a backup


def tick(now: datetime | None = None) -> str | None:
    """Make the scheduled backup if its time has come. One, also when several were missed while the server was off."""
    now = now or _now()
    if not _due(now) or not (run := _begin("scheduled", None)):
        return None
    outcome = _run(run)
    with database(write=True) as conn:
        settings = _settings(conn)
        if settings["schedule"] != "off":   # it can have been turned off meanwhile
            if outcome == "failed":
                following = now + TRY_AGAIN
            else:
                every = EVERY[settings["schedule"]]
                try:
                    following = datetime.fromisoformat(settings["next_at"]) + every   # the same time of day as before
                except (ValueError, TypeError):
                    following = now + every
                if following <= now:
                    following = now + every
            _save(conn, next_at=following.isoformat())
    return outcome


def _clock() -> None:
    cleaned = None
    while not _stop.wait(5 if cleaned is None else 60):
        try:
            if cleaned is None or time.monotonic() - cleaned > 3600:
                cleaned = time.monotonic()
                pictures.clean_up()
            tick()
        except Exception as exc:
            _log(f"the schedule had a problem: {type(exc).__name__}: {exc}")


def recover() -> None:
    """At startup, before anybody can ask for a backup."""
    with _one:
        _settle()
        if FOLDER.is_dir():
            for left in (*FOLDER.glob(".making-*"), *FOLDER.glob(".checking-*")):
                shutil.rmtree(left, ignore_errors=True)


def start_clock() -> None:
    _stop.clear()
    threading.Thread(target=_clock, name="backups", daemon=True).start()


# ── For administrators ───────────────────────────────────────────────────────

def _public(row) -> dict:
    summary = json.loads(row["summary_json"])
    return {**{key: row[key] for key in ("id", "kind", "status", "started_at", "finished_at", "captured_at", "size", "sha256", "problem", "file_name")},
            "available": row["status"] in ("succeeded", "incomplete") and _file(row) is not None, "removed": row["removed_at"] is not None,
            "problems": archive.without_names(summary.get("problems", [])), "problem_count": summary.get("problem_count", 0)}


def overview(admin: dict = Depends(require_admin)):
    with database() as conn:
        settings = _settings(conn)
        rows = conn.execute("SELECT * FROM backup_runs ORDER BY started_at DESC LIMIT ?", (SHOWN,)).fetchall()
        good = conn.execute("SELECT * FROM backup_runs WHERE status='succeeded' ORDER BY started_at DESC LIMIT 1").fetchone()
    runs = [_public(row) for row in rows]
    return {**settings, "running": _one.locked(), "last_success": _public(good) if good else None, "runs": runs,
            "folder": "/data/backups/full", "included": archive.INCLUDED, "excluded": archive.EXCLUDED}


def configure(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: schedule ("off", "daily", "weekly"), keep_days. A schedule that is turned on begins right away."""
    if not isinstance(body, dict) or not body or set(body) - {"schedule", "keep_days"}:
        fail(400, "invalid_request", "Expected schedule and keep_days")
    if "schedule" in body and body["schedule"] not in ("off", *EVERY):
        fail(400, "invalid_request", "schedule must be off, daily or weekly")
    if "keep_days" in body and (type(body["keep_days"]) is not int or not 1 <= body["keep_days"] <= 3650):
        fail(400, "invalid_request", "keep_days must be a whole number from 1 to 3650")
    with database(write=True) as conn:
        before = _settings(conn)
        if body.get("schedule", before["schedule"]) != before["schedule"]:
            _save(conn, schedule=body["schedule"], next_at="" if body["schedule"] == "off" else _now().isoformat())
        if "keep_days" in body:
            _save(conn, keep_days=body["keep_days"])
        _log_user_action(conn, admin, "backup_settings_changed", metadata=body)
    return overview(admin)


def make_backup(admin: dict = Depends(require_admin)):
    """Answers at once. The overview tells when it is finished and how it went."""
    run = _begin("manual", admin)
    if not run:
        fail(409, "backup_running", "A backup is already being made")
    threading.Thread(target=_run, args=(run,), name="backup", daemon=True).start()
    return {"id": run["id"]}


def _existing(backup_id: str) -> tuple[sqlite3.Row, Path]:
    with database() as conn:
        row = conn.execute("SELECT * FROM backup_runs WHERE id=? AND status IN ('succeeded', 'incomplete')", (backup_id,)).fetchone()
    path = _file(row) if row else None
    if not path:
        fail(404, "backup_not_found", "This backup is no longer there")
    return row, path


def download(backup_id: str, admin: dict = Depends(require_admin)):
    row, path = _existing(backup_id)
    with database(write=True) as conn:
        _log_user_action(conn, admin, "backup_downloaded", metadata={"backup": row["id"]})
    return FileResponse(path, media_type="application/zip", filename=path.name, headers={"Cache-Control": "no-store"})


def _look(path: Path, work: Path) -> dict:
    try:
        (work / "data").mkdir()
        return archive.preview(archive.read(path, work / "data"))
    except archive.Invalid as exc:
        fail(422, f"backup_{exc.code}", exc.reason)
    except (OSError, sqlite3.Error) as exc:
        fail(507, "no_space" if capture.code_of(exc) == "no_space" else "storage_error", "The backup could not be checked on this server")


class _Checking:
    """One archive at a time, in a folder that is gone afterwards."""

    def __enter__(self) -> Path:
        if not _checking.acquire(blocking=False):
            fail(409, "check_running", "Another backup is being checked. Try again in a moment.")
        try:
            FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.folder = Path(tempfile.mkdtemp(prefix=".checking-", dir=FOLDER))
        except BaseException:
            _checking.release()
            raise
        return self.folder

    def __exit__(self, *_):
        shutil.rmtree(self.folder, ignore_errors=True)
        _checking.release()


def check_existing(backup_id: str, admin: dict = Depends(require_admin)):
    _, path = _existing(backup_id)
    with _Checking() as work:
        return _look(path, work)


async def check_upload(request: Request, admin: dict = Depends(require_admin)):
    """The archive is the body of the request, so that it never has to fit into memory. It is not kept, and nothing is restored."""
    length = request.headers.get("content-length", "")
    expected = int(length) if length.isdecimal() else 0
    with _Checking() as work:
        if shutil.disk_usage(work).free < 2 * expected + 64 * 1024 * 1024:
            fail(507, "no_space", "There is not enough free space on the server to check this backup")
        path, received, pending = work / "backup.zip", 0, bytearray()
        try:
            with path.open("xb") as writer:
                async for chunk in request.stream():
                    pending += chunk
                    received += len(chunk)
                    if len(pending) >= archive.CHUNK:
                        await asyncio.to_thread(writer.write, bytes(pending))
                        pending.clear()
                        if shutil.disk_usage(work).free < 64 * 1024 * 1024:
                            fail(507, "no_space", "There is not enough free space on the server to check this backup")
                writer.write(pending)
        except OSError as exc:
            fail(507, capture.code_of(exc), "The backup could not be stored for checking")
        if not received:
            fail(400, "invalid_request", "Send the backup as the body of the request")
        return await asyncio.to_thread(_look, path, work)
