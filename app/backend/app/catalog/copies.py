"""What a copy of the data forgets of catalog imports that wait for confirmation. It imports nothing of the app: restoring a backup
loads it, and other modules make the data folders when they are loaded, before the files of the backup could arrive in them."""
from datetime import datetime, timezone

OPEN = ("uploaded", "previewed")


def forget(conn, where: str, params: tuple, state: str) -> list[str]:
    """Close the open imports that match, without their rows or file. Returns the hashes of the files that were theirs."""
    hashes = [row[0] for row in conn.execute(f"SELECT upload_sha256 FROM catalog_imports WHERE state IN {OPEN} AND {where} AND upload_sha256 IS NOT NULL", params)]
    for [import_id] in conn.execute(f"SELECT id FROM catalog_imports WHERE state IN {OPEN} AND {where}", params).fetchall():
        conn.execute("DELETE FROM catalog_import_rows WHERE import_id=?", (import_id,))
        conn.execute("UPDATE catalog_imports SET state=?, upload_sha256=NULL, mapping_json=NULL, columns_json=NULL, label=NULL, preview_sha256=NULL, "
                     "counts_json='{}', expires_at=NULL, purged_at=?, version=version+1 WHERE id=?", (state, datetime.now(timezone.utc).isoformat(), import_id))
    return hashes


def forget_open(conn) -> None:
    """In a copy of the data (a backup, or a restored library): no preview waits to be confirmed, and its file does not go along."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_imports'").fetchone():
        forget(conn, "1=1", (), "expired")
