"""ST-169: where a pattern imported from a member's own Ravelry library came from, and that it stays private
(pattern_provider_origins, version 45). Read by the rules of sharing, remixing and Community publication
(publishing/rights.py, sharing/offers.py) and by exports; written once, by library.py, in the transaction that makes
the import wait. Nothing a person types (a source name, a link) makes a pattern one of these, and nothing unmakes it."""

RESTRICTED = 'ravelry_import'   # the basis rights.own gives such a pattern: nothing allowed beyond one's own use


def ready(conn) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_provider_origins'").fetchone())


def of(conn, recipe_id: str) -> dict | None:
    """The pattern's provider origin, or None: a pattern from anywhere else, or a database from before version 45."""
    if not ready(conn):
        return None
    row = conn.execute('SELECT provider, restriction, title, credit, source_url, added_at FROM pattern_provider_origins WHERE recipe_id=?',
                       (recipe_id,)).fetchone()
    return dict(row) if row else None


def record(conn, recipe_id: str, title: str, credit: str, source_url: str, now: str) -> None:
    conn.execute("INSERT INTO pattern_provider_origins (recipe_id, provider, restriction, title, credit, source_url, added_at) "
                 "VALUES (?, 'ravelry', 'private', ?, ?, ?, ?)", (recipe_id, title[:300], credit[:200], source_url, now))
