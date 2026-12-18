"""Preserve every source and approval; new imports opt in through the import flow."""


def apply(conn, snapshots):
    return {'patterns_kept': conn.execute('SELECT COUNT(*) FROM recipes').fetchone()[0], 'native_imports': 0}
