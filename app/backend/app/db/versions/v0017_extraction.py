"""Room for private source-text extractions. Nothing is extracted by the upgrade, and nothing that is there changes."""


def apply(conn, snapshots) -> dict:
    return {"patterns_kept": conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0],
            "extractions": conn.execute("SELECT COUNT(*) FROM extraction_jobs").fetchone()[0]}
