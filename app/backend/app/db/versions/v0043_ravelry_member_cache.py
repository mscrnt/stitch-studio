"""Two empty tables: nothing is kept for any member yet. The connections and both Ravelry setups stay as they were."""


def apply(conn, snapshots):
    return {"ravelry_connections": conn.execute("SELECT COUNT(*) FROM ravelry_connections").fetchone()[0],
            "member_cache": conn.execute("SELECT COUNT(*) FROM ravelry_member_cache").fetchone()[0]}
