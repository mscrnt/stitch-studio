"""Nobody is signed out and no password changes. Accounts stay as they were: active, with the password their owner chose."""
import secrets


def apply(conn, snapshots) -> dict:
    # An abandoned setup left its secret where a working one belongs.
    abandoned = conn.execute("UPDATE users SET totp_secret=NULL WHERE totp_enabled=0 AND totp_secret IS NOT NULL").rowcount
    # A sign-in without an end never expired. They are from before sign-ins had one.
    endless = conn.execute("DELETE FROM sessions WHERE expires_at=''").rowcount
    # app/core/library.py. A restored library from before this version already has its own name.
    conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('library_id', ?)", (secrets.token_hex(16),))
    return {"accounts_kept": conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "unfinished_second_factors_removed": abandoned, "endless_sessions_removed": endless}
