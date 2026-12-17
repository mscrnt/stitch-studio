"""Addresses from before stay as they are, and none of them counts as shown to be somebody's own."""


def apply(conn, snapshots) -> dict:
    return {"addresses_not_proven": conn.execute("SELECT COUNT(*) FROM users WHERE email <> ''").fetchone()[0]}
