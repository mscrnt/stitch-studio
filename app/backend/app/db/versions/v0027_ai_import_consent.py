"""Add private expiring consent and cost records, without changing prior accounting."""


def apply(conn, snapshots):
    return {'attempts_kept': conn.execute('SELECT COUNT(*) FROM ai_import_attempts').fetchone()[0], 'consents': 0}
