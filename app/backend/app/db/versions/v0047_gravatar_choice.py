"""The Gravatar choice (ST-172): every profile starts with it off, which the column's default already did. Nothing to fill."""


def apply(conn, snapshots):
    return {"profiles": conn.execute("SELECT COUNT(*) FROM social_profiles").fetchone()[0],
            "on": conn.execute("SELECT COUNT(*) FROM social_profiles WHERE gravatar = 1").fetchone()[0]}
