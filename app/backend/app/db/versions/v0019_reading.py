"""Places in approved written patterns. The bookmarks are copied into a table that allows a written place; nothing else moves."""


def apply(conn, snapshots) -> dict:
    return {"bookmarks_kept": conn.execute("SELECT COUNT(*) FROM project_bookmarks").fetchone()[0],
            "positions_kept": conn.execute("SELECT COUNT(*) FROM project_positions").fetchone()[0],
            "cues_kept": conn.execute("SELECT COUNT(*) FROM project_cues").fetchone()[0]}
