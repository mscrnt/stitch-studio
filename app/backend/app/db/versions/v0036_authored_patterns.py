def apply(conn, snapshots):
    return {'patterns_kept': conn.execute('SELECT COUNT(*) FROM recipes').fetchone()[0], 'authored_patterns': 0}
