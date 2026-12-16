"""Which library this is: a random name that every restore from a backup replaces.

Browsers keep copies of what the server told them, with the numbers of those versions. The same numbers
mean something else in a restored library, whose records went another way from the backup on. So numbers are
only compared within one library, and a request that names another one is refused before anything is read.
"""
import secrets

from app.core.database import database

_KEY = "library_id"


def rename(conn) -> None:
    conn.execute("INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (_KEY, secrets.token_hex(16)))


def name(conn) -> str:
    return conn.execute("SELECT value FROM app_settings WHERE key=?", (_KEY,)).fetchone()[0]


def current() -> str:
    with database() as conn:
        return name(conn)
