"""Import-free format metadata; old stored native files keep their version and bytes."""


def ready(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_formats'").fetchone() is not None


def version(conn, sha256):
    row = conn.execute('SELECT version FROM native_formats WHERE sha256=?',(sha256,)).fetchone() if ready(conn) else None
    return row[0] if row else 1


def remember(conn, sha256, value):
    if value == 1:
        return
    if type(value) is not int or value != 2:
        raise ValueError('native_format_unsupported')
    conn.execute('INSERT OR IGNORE INTO native_formats (sha256,version) VALUES (?,2)',(sha256,))


def sweep(conn):
    if ready(conn):
        conn.execute('DELETE FROM native_formats WHERE NOT EXISTS '
                     '(SELECT 1 FROM pattern_revision_native n WHERE n.native_sha256=native_formats.sha256) '
                     'AND NOT EXISTS (SELECT 1 FROM native_projections p WHERE p.sha256=native_formats.sha256)')
