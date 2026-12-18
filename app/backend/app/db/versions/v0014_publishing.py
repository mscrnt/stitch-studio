"""Nothing is remixed or submitted after this upgrade. Entries, versions, adoptions, shares, copies and project pins stay
as they were, with their hashes. The six starters that came with the app get their structured rights (remixing, and
publishing remixes, under their bundled MIT terms) only where the version is exactly as shipped; a version an
administrator wrote or changed gets none, and keeps being read and added as before."""


def apply(conn, snapshots) -> dict:
    from app.community import catalog

    bound = [f"{row['entry_id']}#{row['number']}" for row in conn.execute(
        "SELECT entry_id, number FROM community_versions WHERE seed_version IS NOT NULL ORDER BY entry_id, number")
        if catalog.bind_starter(conn, row["entry_id"], row["number"])]
    return {"starters_with_rights": bound, "versions_kept": conn.execute("SELECT COUNT(*) FROM community_versions").fetchone()[0],
            "adoptions_kept": conn.execute("SELECT COUNT(*) FROM community_adoptions").fetchone()[0],
            "shares_kept": conn.execute("SELECT COUNT(*) FROM shares").fetchone()[0], "remixes": 0, "submissions": 0}
