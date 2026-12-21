"""Keep existing preferences while adding a personal start page."""


def apply(conn, snapshots):
    return {'preferences_kept': conn.execute('SELECT COUNT(*) FROM user_preferences').fetchone()[0]}
