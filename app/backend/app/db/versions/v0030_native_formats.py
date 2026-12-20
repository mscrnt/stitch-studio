"""No old content is read again or relabelled by the format upgrade."""


def apply(conn, snapshots):
    return {'approved_kept': conn.execute('SELECT COUNT(*) FROM pattern_revision_native').fetchone()[0], 'native_formats': 0}
