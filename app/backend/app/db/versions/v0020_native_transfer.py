"""Passing on approved written patterns. Five new, empty tables; nothing that is there changes."""


def apply(conn, snapshots) -> dict:
    return {"shares_kept": conn.execute("SELECT COUNT(*) FROM shares").fetchone()[0],
            "community_versions_kept": conn.execute("SELECT COUNT(*) FROM community_versions").fetchone()[0],
            "approved_native_kept": conn.execute("SELECT COUNT(*) FROM pattern_revision_native").fetchone()[0]}
