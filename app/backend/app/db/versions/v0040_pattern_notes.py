"""Private pattern notes start empty for everybody. Nothing that existed changes, and project notes stay as they are."""


def apply(conn, snapshots):
    return {"pattern_notes": conn.execute("SELECT COUNT(*) FROM pattern_notes").fetchone()[0],
            "project_notes_kept": conn.execute("SELECT COUNT(*) FROM project_notes").fetchone()[0]}
