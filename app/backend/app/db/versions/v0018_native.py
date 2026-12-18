"""Room for written-pattern drafts and approved native content. Nothing is converted by the upgrade, and nothing that is there changes."""


def apply(conn, snapshots) -> dict:
    return {"patterns_kept": conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0],
            "drafts": conn.execute("SELECT COUNT(*) FROM native_drafts").fetchone()[0]}
