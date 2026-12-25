"""The kind of picture shown without one of their own (ST-183): every profile starts with the pattern, which the column's
default already did. Nothing to fill."""


def apply(conn, snapshots):
    return {"profiles": conn.execute("SELECT COUNT(*) FROM social_profiles").fetchone()[0]}
