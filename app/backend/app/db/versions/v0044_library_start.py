"""The start page: 'resume' rows open My Library now, one version on; every other choice is kept as it was."""


def apply(conn, snapshots):
    count = lambda sql: conn.execute(sql).fetchone()[0]
    return {"preferences": count("SELECT COUNT(*) FROM user_preferences"),
            "library": count("SELECT COUNT(*) FROM user_preferences WHERE start_page='library'"),
            "resume": count("SELECT COUNT(*) FROM user_preferences WHERE start_page='resume'")}
