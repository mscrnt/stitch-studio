"""Two empty tables: nothing has been imported from anybody's Ravelry library yet. Everything else stays as it was."""


def apply(conn, snapshots):
    return {"ravelry_connections": conn.execute("SELECT COUNT(*) FROM ravelry_connections").fetchone()[0],
            "imports": conn.execute("SELECT COUNT(*) FROM ravelry_library_imports").fetchone()[0],
            "origins": conn.execute("SELECT COUNT(*) FROM pattern_provider_origins").fetchone()[0]}
