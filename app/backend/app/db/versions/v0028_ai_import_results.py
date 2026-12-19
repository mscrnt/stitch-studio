"""Keep prior consent/accounting and add only private suggestion sidecars."""


def apply(conn,snapshots):
    return {'attempts_kept':conn.execute('SELECT COUNT(*) FROM ai_import_attempts').fetchone()[0],'results':0}
