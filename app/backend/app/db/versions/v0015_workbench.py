"""Room for working steps, bookmarks and personal preferences. Nothing is guessed from what a project already has:
no step is made from a pattern, and every reading place keeps what it said, with no step chosen."""


def apply(conn, snapshots) -> dict:
    return {"projects_kept": conn.execute("SELECT COUNT(*) FROM project_sessions").fetchone()[0],
            "places_kept": conn.execute("SELECT COUNT(*) FROM project_positions").fetchone()[0],
            "record_ops_kept": conn.execute("SELECT COUNT(*) FROM project_record_ops").fetchone()[0],
            "counter_events_kept": conn.execute("SELECT COUNT(*) FROM project_counter_events").fetchone()[0]}
