"""One short transaction at a time, for code that does not use the inherited get_db()."""
import sqlite3
from contextlib import contextmanager

from app.core.paths import DB_PATH


@contextmanager
def database(write: bool = False):
    """One transaction. Writers take the lock first, so what they read cannot go stale."""
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    finally:
        if conn.in_transaction:
            conn.rollback()
        conn.close()
