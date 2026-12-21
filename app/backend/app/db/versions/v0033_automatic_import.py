"""Preserve existing runs and their original source; do not send them to a provider."""


def apply(conn, snapshots):
    return {'existing_imports_kept': conn.execute('SELECT COUNT(*) FROM native_import_runs').fetchone()[0], 'automatic_imports': 0}
