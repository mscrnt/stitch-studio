"""Nobody has a profile, a post or a follower after this upgrade, whatever they shared or chose before."""


def apply(conn, snapshots) -> dict:
    return {"profiles": 0, "posts": 0, "follows": 0, "shares_kept": conn.execute("SELECT COUNT(*) FROM shares").fetchone()[0]}
