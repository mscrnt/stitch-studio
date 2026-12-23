"""Nobody is connected yet and no OAuth client is set up. The read-only search settings stay as they were."""


def apply(conn, snapshots):
    return {"ravelry_connections": conn.execute("SELECT COUNT(*) FROM ravelry_connections").fetchone()[0],
            "oauth_client_set": bool(conn.execute("SELECT client_id FROM ravelry_oauth_settings").fetchone()[0]),
            "search_settings_kept": conn.execute("SELECT COUNT(*) FROM ravelry_settings").fetchone()[0]}
