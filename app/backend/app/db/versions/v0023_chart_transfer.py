"""New immutable chart transfer sidecars only; no old content is opted in."""


def apply(conn, snapshots):
    return {'charts_kept': conn.execute('SELECT COUNT(*) FROM pattern_revision_chart').fetchone()[0],
            'received_charts': 0, 'shared_charts': 0}
