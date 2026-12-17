"""Room for parts, reminders, working time and progress photos. Nothing is guessed from what a project already has."""


def apply(conn, snapshots) -> dict:
    return {"projects_kept": conn.execute("SELECT COUNT(*) FROM project_sessions").fetchone()[0]}
