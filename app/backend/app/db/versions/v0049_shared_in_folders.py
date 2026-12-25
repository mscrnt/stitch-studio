"""Shared patterns in one's own folders (ST-187): a new, empty table. Nothing is filed yet."""


def apply(conn, snapshots):
    return {"shares": conn.execute("SELECT COUNT(*) FROM shares WHERE state='active'").fetchone()[0], "filed": 0}
