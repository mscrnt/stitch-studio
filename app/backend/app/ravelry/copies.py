"""What a copy of the data must not keep, without the web app or the credential storage (backups import this)."""


def forget(conn):
    """The read-only app credentials and the cache stay on the server that has them. A restored copy starts with
    Ravelry discovery switched off; the key file of this installation is not in any copy."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ravelry_settings'").fetchone():   # since version 39
        conn.execute("UPDATE ravelry_settings SET enabled=0,username='',credentials='',retry_until=0,version=version+1 "
                     "WHERE enabled<>0 OR username<>'' OR credentials<>'' OR retry_until<>0 "
                     "OR EXISTS (SELECT 1 FROM ravelry_metadata_cache)")   # a copy that never had any stays as it was
        conn.execute('DELETE FROM ravelry_metadata_cache')
