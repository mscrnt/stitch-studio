"""Add empty import controls without changing existing AI settings or credentials."""


def apply(conn, snapshots):
    return {'patterns_kept': conn.execute('SELECT COUNT(*) FROM recipes').fetchone()[0], 'import_connections': 0}
