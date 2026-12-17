"""Ordered, checksummed schema upgrades with a recovery snapshot.

Startup calls start() before anything else touches the database. The inherited
init_db() adds columns and assigns owners in old databases, so it belongs to the
upgrade: its work and every numbered upgrade are committed together or not at
all. SQLite undoes an unfinished transaction, also after a crash, so no file is
ever deleted or put back here. The snapshot is for going back to an older version.

Each upgrade is db/versions/vNNNN_<name>.sql plus a .py module with
apply(conn, snapshots) -> report. Never edit an upgrade after release: its
checksum is recorded and verified at every start.
"""
import hashlib
import importlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.core.paths import DATA_ROOT, DB_PATH, UNFINISHED_RESTORE

BACKUP_DIR = DATA_ROOT / "backups"
VERSIONS = Path(__file__).with_name("versions")
LOCK_SECONDS = 30


class UpgradeError(RuntimeError):
    """The app must not start; the message tells the operator what to do."""


def _statements(script: str):
    pending = ""
    for line in script.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            yield pending
            pending = ""
    if re.sub(r"--.*", "", pending).strip():
        raise UpgradeError("An SQL script ends with an incomplete statement")


class _OneTransaction(sqlite3.Connection):
    """The startup connection. Code that commits, closes or runs a script as it
    goes keeps working, but only start() decides when anything becomes permanent."""

    def commit(self):
        pass

    def close(self):
        pass

    def executescript(self, script):
        for statement in _statements(script):   # the built-in version would commit
            self.execute(statement)


_starting: _OneTransaction | None = None


def connect(path) -> sqlite3.Connection:
    """Open the database, or join the startup transaction while start() runs."""
    return _starting or sqlite3.connect(str(path))


class Upgrade:
    def __init__(self, sql_path: Path):
        self.sql_path = sql_path
        self.version = int(re.match(r"v(\d{4})_", sql_path.name).group(1))
        self.name = sql_path.stem
        self.checksum = hashlib.sha256(
            sql_path.read_bytes() + b"\0" + sql_path.with_suffix(".py").read_bytes()).hexdigest()

    def apply(self, conn, snapshots):
        return importlib.import_module(f"app.db.versions.{self.name}").apply(conn, snapshots)


def available() -> list[Upgrade]:
    upgrades = [Upgrade(path) for path in sorted(VERSIONS.glob("v*.sql"))]
    if [item.version for item in upgrades] != list(range(1, len(upgrades) + 1)):
        raise UpgradeError("Upgrade files must be numbered from 1 without gaps")
    return upgrades


def _tables(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def pending(conn) -> list[Upgrade]:
    upgrades = available()
    applied = {}
    if "schema_migrations" in _tables(conn):
        applied = {row[0]: row[1] for row in conn.execute("SELECT version, checksum FROM schema_migrations")}
    if applied and max(applied) > len(upgrades):
        raise UpgradeError(
            f"This database was upgraded by a newer Stitch Studio (schema {max(applied)}, this version knows "
            f"{len(upgrades)}). Start the newer version again, or restore a snapshot from {BACKUP_DIR}.")
    for item in upgrades:
        if item.version in applied and applied[item.version] != item.checksum:
            raise UpgradeError(f"Upgrade {item.name} differs from the one already applied to this database")
    return [item for item in upgrades if item.version not in applied]


def _named(prefix: str) -> list[Path]:
    return sorted(BACKUP_DIR.glob(f"{prefix}-*.db"))


def snapshots(version: int) -> list[Path]:
    """Recovery snapshots taken before this upgrade, oldest first."""
    return _named(f"before-v{version:04d}")


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def take_snapshot(prefix: str) -> Path:
    """A complete copy of the database as it was last committed, or the identical one that is already there."""
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged = BACKUP_DIR / "snapshot.tmp"
    staged.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(DB_PATH)) as live, closing(sqlite3.connect(staged)) as copy:
            live.backup(copy)   # consistent even with a live write-ahead log
            copy.execute("PRAGMA journal_mode=DELETE")   # one self-contained file
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise UpgradeError("The database failed its integrity check, so it was not changed")
        os.chmod(staged, 0o600)
        with staged.open("rb+") as handle:
            os.fsync(handle.fileno())
        # A restart loop must not fill the disk with identical copies.
        digest = _digest(staged)
        for existing in _named(prefix):
            if _digest(existing) == digest:
                return existing
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        final = BACKUP_DIR / f"{prefix}-{stamp}.db"
        os.replace(staged, final)
        return final
    finally:
        staged.unlink(missing_ok=True)


def start(initialize) -> None:
    """Run the inherited initialize() and all pending upgrades as one transaction."""
    global _starting
    if UNFINISHED_RESTORE.exists():
        raise UpgradeError(
            f"A restore into {DATA_ROOT} did not finish, so this data is not complete. Restore the backup into a new, empty volume. "
            "The installation that the backup came from was not changed.")
    conn = sqlite3.connect(DB_PATH, timeout=LOCK_SECONDS, isolation_level=None, factory=_OneTransaction)
    snapshot, reports = None, []
    try:
        conn.row_factory = sqlite3.Row
        pending(conn)   # refuse an unknown database before changing any setting
        # These cannot change inside a transaction, so get_db() finds them already set.
        for setting in ("journal_mode=WAL", "temp_store=MEMORY", "foreign_keys=ON"):
            conn.execute(f"PRAGMA {setting}")
        try:
            conn.execute("BEGIN IMMEDIATE")   # nobody else can write until this is finished
        except sqlite3.OperationalError as exc:
            raise UpgradeError(
                f"The database is in use by another program ({exc}). Stop it and start again. Nothing was changed.") from exc
        try:
            todo = pending(conn)
            if todo and "recipes" in _tables(conn):   # otherwise nothing of the owner's is in here yet
                snapshot = take_snapshot(f"before-v{todo[0].version:04d}")
                print(f"Database upgrade to schema {todo[-1].version}: recovery snapshot {snapshot}", file=sys.stderr)
            _starting = conn
            initialize()
            for item in todo:
                reports.append((item.name, _apply(conn, item, snapshot)))
            sqlite3.Connection.commit(conn)
        except BaseException as exc:
            _undo(conn, exc, snapshot)
            if not isinstance(exc, Exception):
                raise
            raise UpgradeError(
                f"The database could not be prepared: {str(exc) or type(exc).__name__}. All database changes of this start were undone; your "
                f"patterns and records are as they were. Solve the problem and start again."
                + (f" Recovery snapshot: {snapshot}." if snapshot else "")) from exc
    finally:
        _starting = None
        sqlite3.Connection.close(conn)
    for name, report in reports:
        print(f"Database upgrade {name} applied: {json.dumps(report, ensure_ascii=False, sort_keys=True)}", file=sys.stderr)


def _apply(conn, item: Upgrade, snapshot: Path | None) -> dict:
    conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL,
        applied_at TEXT NOT NULL, snapshot TEXT NOT NULL, report_json TEXT NOT NULL)""")
    conn.executescript(item.sql_path.read_text(encoding="utf-8"))
    report = item.apply(conn, snapshots(item.version))
    conn.execute("INSERT INTO schema_migrations VALUES (?,?,?,?,?,?)", (
        item.version, item.name, item.checksum, datetime.now(timezone.utc).isoformat(),
        snapshot.name if snapshot else "", json.dumps(report, ensure_ascii=False, sort_keys=True)))
    return report


def _undo(conn, cause: BaseException, snapshot: Path | None) -> None:
    try:
        if conn.in_transaction:   # SQLite has already undone everything after some disk errors
            conn.rollback()
    except sqlite3.Error as exc:
        raise UpgradeError(
            f"The database could not be prepared: {cause}. Undoing the changes also failed: {exc}. Do not delete or "
            f"replace {DB_PATH.name}, {DB_PATH.name}-wal or {DB_PATH.name}-shm: SQLite finishes undoing when the database "
            "is next opened. Check the disk, then start again."
            + (f" If that fails, the data from before this start is in {snapshot}." if snapshot else "")) from cause
