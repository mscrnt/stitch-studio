"""The one rule for new passwords, shared by setup, accounts, the admin reset and the local CLI.

Passwords from before this rule keep working until they are changed. Nothing in here
starts the app or opens the database.
"""
import secrets
import unicodedata
from datetime import datetime, timedelta

import bcrypt

MIN_CHARACTERS = 12
MAX_BYTES = 72   # bcrypt looks at no more than this. Longer ones are refused, never cut off quietly.
TEMPORARY_FOR = timedelta(hours=24)
_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"   # without those that are easily read as another
_NOBODY = bcrypt.hashpw(b"nobody has this password", bcrypt.gensalt(rounds=12)).decode()


class Refused(ValueError):
    """`code` is for the screens, the text for everybody else."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def check(password) -> str:
    """A password that somebody wants to use from now on."""
    if not isinstance(password, str) or len(password) < MIN_CHARACTERS:
        raise Refused("password_too_short", f"Password must be at least {MIN_CHARACTERS} characters")
    try:
        size = len(password.encode())
    except UnicodeEncodeError:
        raise Refused("password_invalid", "Password contains characters that cannot be stored") from None
    if size > MAX_BYTES:
        raise Refused("password_too_long", f"Password is too long: at most {MAX_BYTES} bytes, which is {MAX_BYTES} plain letters or fewer "
                                           "when it has accents, other scripts or emoji")
    if any(unicodedata.category(char) == "Cc" for char in password):
        raise Refused("password_invalid", "Password must not contain control characters")
    return password


def make_hash(password: str) -> str:
    return bcrypt.hashpw(check(password).encode(), bcrypt.gensalt(rounds=12)).decode()


def matches(password, stored_hash: str | None) -> bool:
    """Takes equally long for an account that does not exist."""
    try:
        # An old password may be longer than bcrypt reads. It was stored as its beginning, so that is what is compared.
        data = password.encode()[:MAX_BYTES]
        right = bcrypt.checkpw(data, (stored_hash or _NOBODY).encode())
    except (AttributeError, ValueError):
        return False
    return right and bool(stored_hash)


def temporary() -> str:
    """Easy to read out loud, and far too long to guess (about 79 bits)."""
    return "-".join("".join(secrets.choice(_LETTERS) for _ in range(4)) for _ in range(4))


def temporary_until() -> str:
    return (datetime.utcnow() + TEMPORARY_FOR).isoformat()
