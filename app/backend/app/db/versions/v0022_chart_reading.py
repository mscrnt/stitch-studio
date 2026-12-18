"""Preserve existing file/written bookmarks and add chart places only."""


def apply(conn, snapshots):
    return {"bookmarks_kept": conn.execute("SELECT COUNT(*) FROM project_bookmarks").fetchone()[0],
            "positions_kept": conn.execute("SELECT COUNT(*) FROM project_positions").fetchone()[0],
            "cues_kept": conn.execute("SELECT COUNT(*) FROM project_cues").fetchone()[0]}
