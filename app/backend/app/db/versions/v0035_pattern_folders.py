def apply(conn, snapshots):
    return {'patterns_kept': conn.execute('SELECT COUNT(*) FROM recipes').fetchone()[0], 'pattern_folders': 0, 'post_pattern_links': 0}
