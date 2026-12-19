"""Add empty attempt accounting; older sources and connections are untouched."""


def apply(conn, snapshots):
    return {'connections_kept': conn.execute('SELECT COUNT(*) FROM ai_import_connections').fetchone()[0], 'attempts': 0}
