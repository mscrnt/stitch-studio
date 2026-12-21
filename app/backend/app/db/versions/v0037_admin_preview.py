def apply(conn, snapshots):
    return {'accounts_kept':conn.execute('SELECT COUNT(*) FROM users').fetchone()[0],'previews':0}
