"""Every account gets its sign-in key, and no two accounts may share one. If two already do, nothing is upgraded.

The fold is written out here, not imported: an upgrade never changes once released. It is the same as
app/auth/identity.username_key, which a test checks.
"""
import unicodedata


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", name).casefold())


def apply(conn, snapshots):
    users = conn.execute("SELECT id, username FROM users").fetchall()
    conn.executemany("UPDATE users SET username_key=? WHERE id=?", [(_key(row[1]), row[0]) for row in users])
    shared = conn.execute("SELECT COUNT(*), COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM users GROUP BY username_key HAVING n > 1)").fetchone()
    if shared[0]:
        raise RuntimeError(
            f"{shared[1]} accounts sign in with the same username as another account in a different case ({shared[0]} such names). "
            "From this version on a username signs in whatever its case, so only one account may have it. Which one keeps it is "
            "for an administrator to decide; this upgrade does not merge, rename or choose. Keep using the previous version until "
            "that is settled")
    conn.execute("CREATE UNIQUE INDEX users_username_key ON users (username_key)")
    return {"users": len(users), "keys": conn.execute("SELECT COUNT(DISTINCT username_key) FROM users").fetchone()[0]}
