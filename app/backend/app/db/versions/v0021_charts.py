"""Charts read from a pattern's own files (ST-101D1). Four new, empty tables; nothing that is there changes."""


def apply(conn, snapshots) -> dict:
    return {"revisions_kept": conn.execute("SELECT COUNT(*) FROM pattern_revisions").fetchone()[0],
            "approved_native_kept": conn.execute("SELECT COUNT(*) FROM pattern_revision_native").fetchone()[0],
            "received_native_kept": conn.execute("SELECT COUNT(*) FROM pattern_revision_native_received").fetchone()[0],
            "projects_kept": conn.execute("SELECT COUNT(*) FROM project_sessions").fetchone()[0]}
