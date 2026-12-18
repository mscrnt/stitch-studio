"""What charts keep in the database and file store, in plain SQL and without importing the app: backups, restores and
clean-up use it, also from the command line (as app/native/stored.py does for written drafts)."""
from datetime import datetime, timedelta, timezone

DAYS = 30


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def after(days: int = DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def ready(conn) -> bool:
    """False for a database from before version 21."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chart_drafts'").fetchone() is not None


def forget(conn, where: str, params: tuple) -> list[str]:
    """Remove drafts (alias d) with their versions in this transaction. Returns the file hashes that they used."""
    hashes = []
    for row in conn.execute(f"SELECT d.id FROM chart_drafts d WHERE {where}", params).fetchall():
        for found in conn.execute("SELECT document_sha256, preview_sha256 FROM chart_draft_versions WHERE draft_id=?", (row[0],)):
            hashes += [found[0], found[1]]
        conn.execute("DELETE FROM chart_draft_versions WHERE draft_id=?", (row[0],))
        conn.execute("DELETE FROM chart_drafts WHERE id=?", (row[0],))
    return hashes


def interrupt(conn) -> None:
    """What was waiting or being read ends; nothing starts it again by itself."""
    if ready(conn):
        stamp = _now()
        conn.execute("UPDATE chart_drafts SET status='interrupted', finished_at=?, updated_at=?, expires_at=? WHERE status IN ('queued','running')",
                     (stamp, stamp, after()))


def forget_expired(conn) -> list[str]:
    """Drafts whose 30 days are over. Approved charts are not drafts and stay."""
    if not ready(conn):
        return []
    return forget(conn, "d.expires_at IS NOT NULL AND d.expires_at <= ? AND d.status NOT IN ('queued','running')", (_now(),)) + sweep(conn)


QUERIES = ("SELECT document_sha256 FROM chart_draft_versions", "SELECT preview_sha256 FROM chart_draft_versions",
           "SELECT chart_sha256 FROM pattern_revision_chart", "SELECT preview_sha256 FROM pattern_revision_chart")


def references(conn) -> set[str]:
    """Every file hash that chart drafts and the charts of revisions use."""
    if not ready(conn):
        return set()
    found = set()
    for query in QUERIES:
        found.update(row[0] for row in conn.execute(query))
    if passing_on(conn):
        found.update(row[0] for row in conn.execute('SELECT sha256 FROM chart_projections UNION SELECT preview_sha256 FROM chart_projections'))
    return found


def in_use(conn, sha256: str) -> bool:
    if not ready(conn):
        return False
    if passing_on(conn) and conn.execute('SELECT 1 FROM chart_projections WHERE sha256=? OR preview_sha256=?', (sha256, sha256)).fetchone():
        return True
    return conn.execute("SELECT 1 FROM chart_draft_versions WHERE document_sha256=? OR preview_sha256=? "
                        "UNION SELECT 1 FROM pattern_revision_chart WHERE chart_sha256=? OR preview_sha256=?", (sha256,) * 4).fetchone() is not None


def of_pattern(conn, recipe_id: str) -> list[str]:
    """The chart files of a pattern's revisions, for the clean-up after its deletion: kept where a revision stays."""
    if not ready(conn):
        return []
    hashes = []
    for row in conn.execute("SELECT c.chart_sha256, c.preview_sha256 FROM pattern_revision_chart c JOIN pattern_revisions r ON r.id=c.revision_id "
                            "WHERE r.recipe_id=?", (recipe_id,)):
        hashes += [row[0], row[1]]
    if passing_on(conn):
        for row in conn.execute('SELECT p.sha256,p.preview_sha256 FROM pattern_revision_chart_received c JOIN chart_projections p ON p.sha256=c.transfer_sha256 '
                                'JOIN pattern_revisions r ON r.id=c.revision_id WHERE r.recipe_id=?', (recipe_id,)):
            hashes += [row[0], row[1]]
    return hashes


def passing_on(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chart_projections'").fetchone() is not None


USERS = ('share_charts', 'pattern_revision_chart_received', 'submission_round_charts', 'community_version_charts')


def sweep(conn):
    if not passing_on(conn):
        return []
    unused = ' AND '.join(f'NOT EXISTS (SELECT 1 FROM {table} u WHERE u.transfer_sha256=p.sha256)' for table in USERS)
    rows = conn.execute(f'SELECT p.sha256,p.preview_sha256 FROM chart_projections p WHERE {unused} '
                        'AND NOT EXISTS (SELECT 1 FROM report_media m WHERE m.sha256=p.sha256)').fetchall()
    conn.executemany('DELETE FROM chart_projections WHERE sha256=?', [(row[0],) for row in rows])
    return [sha for row in rows for sha in row]
