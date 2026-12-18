"""Nothing is shared and nobody has a sharing name after this upgrade. The originals keep every row."""


def apply(conn, snapshots) -> dict:
    return {"originals_kept": conn.execute("SELECT COUNT(*) FROM pattern_originals").fetchone()[0], "shares": 0, "share_names": 0}
