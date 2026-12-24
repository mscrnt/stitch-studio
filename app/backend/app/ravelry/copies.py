"""What a copy of the data must not keep, without the web app or the credential storage (backups import this)."""


def forget(conn):
    """The read-only app credentials and the cache stay on the server that has them. A restored copy starts with
    Ravelry discovery switched off; the key file of this installation is not in any copy.

    Members' connections stay too (ST-152): a copy has no tokens, no authorization on its way and no OAuth client
    secret, and its settings generation moves on, so nothing given here can be used or finished from a copy. The
    client ID and the address stay: an administrator enters the secret again, and members connect again. Whatever
    members' own connections were answered (since version 43) goes with them, and so does the record of which library
    PDFs members imported (since version 45): the imported patterns stay, as ordinary private patterns."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ravelry_settings'").fetchone():   # since version 39
        conn.execute("UPDATE ravelry_settings SET enabled=0,username='',credentials='',retry_until=0,version=version+1 "
                     "WHERE enabled<>0 OR username<>'' OR credentials<>'' OR retry_until<>0 "
                     "OR EXISTS (SELECT 1 FROM ravelry_metadata_cache)")   # a copy that never had any stays as it was
        conn.execute('DELETE FROM ravelry_metadata_cache')
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ravelry_connections'").fetchone():   # since version 42
        conn.execute("UPDATE ravelry_oauth_settings SET client_secret='',version=version+1,generation=generation+1 "
                     "WHERE client_secret<>'' OR EXISTS (SELECT 1 FROM ravelry_connections) OR EXISTS (SELECT 1 FROM ravelry_oauth_pending)")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ravelry_member_cache'").fetchone():   # since version 43
            conn.execute('DELETE FROM ravelry_member_waits')
            conn.execute('DELETE FROM ravelry_member_cache')
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ravelry_library_imports'").fetchone():   # since version 45
            conn.execute('DELETE FROM ravelry_library_imports')
        conn.execute('DELETE FROM ravelry_oauth_pending')
        conn.execute('DELETE FROM ravelry_connections')
