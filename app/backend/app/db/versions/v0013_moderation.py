"""Nobody is blocked, reported or hidden after this upgrade. Shares, profiles and posts stay as they were."""


def apply(conn, snapshots) -> dict:
    return {"blocks": 0, "reports": 0, "holds": 0, "shares_kept": conn.execute("SELECT COUNT(*) FROM shares").fetchone()[0],
            "posts_kept": conn.execute("SELECT COUNT(*) FROM social_posts").fetchone()[0]}
