"""Ravelry discovery is added switched off, with no credentials and an empty cache. Nothing that existed changes."""


def apply(conn, snapshots):
    row = conn.execute("SELECT enabled, credentials FROM ravelry_settings").fetchone()
    return {"enabled": bool(row[0]), "credentials_set": bool(row[1]),
            "metadata_cache_entries": conn.execute("SELECT COUNT(*) FROM ravelry_metadata_cache").fetchone()[0]}
