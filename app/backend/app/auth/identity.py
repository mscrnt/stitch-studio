"""Which account a username names. Admin, admin and ADMIN are one sign-in; the account keeps the spelling it was made with.

username_key() is the only way a name becomes the key stored in users.username_key (v0046), and the only key sign-in,
sharing and the attempt limit compare. It is Unicode's canonical caseless match (D145, NFD then full case folding),
kept short as NFC: ß is ss, ς is σ, the ligature ﬁ is fi, and an é typed as one character or as e and an accent is one.
Nothing else: no compatibility folding (Ａ stays apart from A, ² from 2) and no change to spaces inside a name.
Passwords are never folded.

add_user() is the one place an account is written, so no account is made without its key. The unique index on the key
decides between two made at the same time; the second gets the same answer as a name that was already taken.
"""
import sqlite3
import unicodedata

TAKEN = ("username_taken", "Username already exists")


def username_key(name: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", name).casefold())


def free(conn, username: str) -> None:
    from app.core.errors import fail   # here, so that the commands (app/cli.py) use the key without the web app

    if conn.execute("SELECT 1 FROM users WHERE username_key=?", (username_key(username),)).fetchone():
        fail(400, *TAKEN)


def add_user(conn, **columns) -> None:
    from app.core.errors import fail

    columns["username_key"] = username_key(columns["username"])
    try:
        conn.execute(f"INSERT INTO users ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", tuple(columns.values()))
    except sqlite3.IntegrityError as error:
        if "UNIQUE constraint failed: users.username" in str(error):   # the key, or the very same spelling
            fail(400, *TAKEN)
        raise
