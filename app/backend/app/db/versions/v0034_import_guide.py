def apply(conn, snapshots):
    return {'native_drafts_kept': conn.execute('SELECT COUNT(*) FROM native_drafts').fetchone()[0], 'import_guides': 0}
