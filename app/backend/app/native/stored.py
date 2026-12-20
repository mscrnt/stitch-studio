"""What the written drafts keep in the database and file store, in plain SQL and without importing the app: backups,
restores and clean-up use it, also from the command line (as app/catalog/copies.py does for product imports)."""
from datetime import datetime, timedelta, timezone

DAYS = 30


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def after(days: int = DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def ready(conn) -> bool:
    """False only for a database from before v0018."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_drafts'").fetchone() is not None


def forget(conn, where: str, params: tuple) -> list[str]:
    """Remove drafts (alias d) with their versions in this transaction. Returns the file hashes that they used."""
    rows = conn.execute(f"SELECT d.id, d.manifest_sha256 FROM native_drafts d WHERE {where}", params).fetchall()
    hashes = [row[1] for row in rows]
    for row in rows:
        hashes += [found[0] for found in conn.execute("SELECT document_sha256 FROM native_draft_versions WHERE draft_id=?", (row[0],))]
        conn.execute("DELETE FROM native_draft_versions WHERE draft_id=?", (row[0],))
        conn.execute("DELETE FROM native_drafts WHERE id=?", (row[0],))
    return hashes


def interrupt(conn) -> None:
    """What was waiting or being read ends; nothing starts it again by itself."""
    if ready(conn):
        stamp = _now()
        conn.execute("UPDATE native_drafts SET status='interrupted', finished_at=?, updated_at=?, expires_at=? WHERE status IN ('queued','running')",
                     (stamp, stamp, after()))


def forget_expired(conn) -> list[str]:
    """Drafts whose 30 days are over. Approved content is not a draft and stays."""
    if not ready(conn):
        return []
    return forget(conn, "d.expires_at IS NOT NULL AND d.expires_at <= ? AND d.status NOT IN ('queued','running')", (_now(),)) + sweep(conn)


def references(conn) -> set[str]:
    """Every file hash that drafts and approved content use."""
    if not ready(conn):
        return set()
    found = set()
    for query in ("SELECT manifest_sha256 FROM native_drafts", "SELECT document_sha256 FROM native_draft_versions",
                  "SELECT native_sha256 FROM pattern_revision_native", "SELECT manifest_sha256 FROM pattern_revision_native"):
        found.update(row[0] for row in conn.execute(query))
    if passing_on(conn):   # since version 20: written patterns as they were passed on
        found.update(row[0] for row in conn.execute("SELECT sha256 FROM native_projections"))
    return found


def in_use(conn, sha256: str) -> bool:
    if not ready(conn):
        return False
    if passing_on(conn) and conn.execute("SELECT 1 FROM native_projections WHERE sha256=?", (sha256,)).fetchone():
        return True
    return conn.execute("SELECT 1 FROM native_drafts WHERE manifest_sha256=? UNION SELECT 1 FROM native_draft_versions WHERE document_sha256=? "
                        "UNION SELECT 1 FROM pattern_revision_native WHERE native_sha256=? OR manifest_sha256=?", (sha256,) * 4).fetchone() is not None


def passing_on(conn) -> bool:
    """False for a database from before version 20."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_projections'").fetchone() is not None


USERS = ("share_native", "pattern_revision_native_received", "submission_round_native", "community_version_native")


def sweep(conn) -> list[str]:
    """Passed-on written patterns that nothing uses any more: no share, revision, round, Community version or report. Their
    rows go, and their hashes are returned for discard_unused(). A projection is never kept only because its source is."""
    if not passing_on(conn):
        return []
    used = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {table} u WHERE u.transfer_sha256=p.sha256)" for table in USERS)
    gone = [row[0] for row in conn.execute(f"SELECT p.sha256 FROM native_projections p WHERE {used} "
                                           "AND NOT EXISTS (SELECT 1 FROM report_media m WHERE m.sha256=p.sha256)")]
    conn.executemany("DELETE FROM native_projections WHERE sha256=?", [(sha,) for sha in gone])
    from app.native import formats
    formats.sweep(conn)
    return gone
