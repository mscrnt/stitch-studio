"""Projects start with no added patterns. Every project keeps its own pattern, version and place exactly as they were."""


def apply(conn, snapshots):
    return {"project_patterns": conn.execute("SELECT COUNT(*) FROM project_patterns").fetchone()[0],
            "projects_kept": conn.execute("SELECT COUNT(*) FROM project_sessions").fetchone()[0],
            "positions_kept": conn.execute("SELECT COUNT(*) FROM project_positions").fetchone()[0]}
