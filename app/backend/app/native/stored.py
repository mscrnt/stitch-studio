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
    return forget(conn, "d.expires_at IS NOT NULL AND d.expires_at <= ? AND d.status NOT IN ('queued','running')", (_now(),))


def references(conn) -> set[str]:
    """Every file hash that drafts and approved content use."""
    if not ready(conn):
        return set()
    found = set()
    for query in ("SELECT manifest_sha256 FROM native_drafts", "SELECT document_sha256 FROM native_draft_versions",
                  "SELECT native_sha256 FROM pattern_revision_native", "SELECT manifest_sha256 FROM pattern_revision_native"):
        found.update(row[0] for row in conn.execute(query))
    return found


def in_use(conn, sha256: str) -> bool:
    if not ready(conn):
        return False
    return conn.execute("SELECT 1 FROM native_drafts WHERE manifest_sha256=? UNION SELECT 1 FROM native_draft_versions WHERE document_sha256=? "
                        "UNION SELECT 1 FROM pattern_revision_native WHERE native_sha256=? OR manifest_sha256=?", (sha256,) * 4).fetchone() is not None
