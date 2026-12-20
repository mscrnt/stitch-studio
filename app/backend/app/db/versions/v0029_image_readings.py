"""No old files or rows change; pictures become readable only by a new request."""


def apply(conn, snapshots):
    return {'revisions_kept': conn.execute('SELECT COUNT(*) FROM pattern_revisions').fetchone()[0], 'image_readings': 0}
