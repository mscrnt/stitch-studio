"""Everybody who has an account stays a member. The server stays closed to all others until an administrator opens it."""


def apply(conn, snapshots) -> dict:
    return {"members": conn.execute("SELECT COUNT(*) FROM users WHERE admission='active'").fetchone()[0], "registration_mode": "invite_only"}
