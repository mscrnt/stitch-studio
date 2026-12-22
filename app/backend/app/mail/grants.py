"""The links in messages: what they are good for, and that they are good for it once.

A link is a purpose and a random code. Kept is only a hash, over the purpose, the name of this library and the code. So a
link finds nothing when it is used for something else, or after the library was restored from a backup. Opening one only
asks whether it still works. Redeeming it deletes it, in the transaction that does what it was for; what else ends it is
in the triggers of db/versions/v0010_mail.sql.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from app.core import library
from app.core.errors import fail
from app.mail.addresses import Address

LIFETIME = {"join": timedelta(hours=2), "address": timedelta(hours=2), "reset": timedelta(minutes=30), "welcome": timedelta(days=7)}
# Another way to the same thing. A welcome is a link of its own only to the screens, which use it without asking again, see mail/settings.py.
KINDS = {"welcome": "address"}


def fingerprint(link: str) -> str:
    """Tells apart whose tries are counted, without keeping the link."""
    return hashlib.sha256(link.encode("utf-8", "surrogatepass")).hexdigest()


def _now() -> str:
    return datetime.utcnow().isoformat()


def _hash(conn, purpose: str, code: str) -> str:
    return hashlib.sha256(f"{purpose}\n{library.name(conn)}\n{code}".encode("utf-8", "surrogatepass")).hexdigest()


def make(conn, purpose: str, address: Address, user_id: str | None = None, language: str = "en", kind: str | None = None) -> tuple[int, str]:
    """Returns its number and the code, which nobody can look up again. Earlier ones still work, see delivered()."""
    assert kind is None or KINDS[kind] == purpose
    code, now = secrets.token_urlsafe(32), datetime.utcnow()
    conn.execute("DELETE FROM mail_grants WHERE expires_at<=?", (now.isoformat(),))
    number = conn.execute("INSERT INTO mail_grants (purpose, user_id, address, address_key, language, token_sha256, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
                          (purpose, user_id, address.text, address.key, language, _hash(conn, purpose, code), now.isoformat(), (now + LIFETIME[kind or purpose]).isoformat())).lastrowid
    return number, f"{kind or purpose}.{code}"


def delivered(conn, number: int) -> None:
    """Only now the ones before it stop working: a message that never arrived must not take away one that did."""
    conn.execute("UPDATE mail_grants SET delivered=1 WHERE number=?", (number,))
    conn.execute("DELETE FROM mail_grants WHERE EXISTS (SELECT 1 FROM mail_grants mine WHERE mine.number=? AND mine.purpose=mail_grants.purpose AND mine.number>mail_grants.number "
                 "AND (mine.user_id=mail_grants.user_id OR (mine.user_id IS NULL AND mine.address_key=mail_grants.address_key)))", (number,))


def find(conn, purpose: str, link: str):
    """Unknown, used, replaced, revoked and expired ones all get the same answer."""
    kind, _, code = link.partition(".")
    row = conn.execute("SELECT * FROM mail_grants WHERE token_sha256=? AND purpose=? AND expires_at>?", (_hash(conn, purpose, code), purpose, _now())).fetchone() if KINDS.get(kind, kind) == purpose else None
    if not row:
        fail(403, "link_invalid", "This link does not work any more. It was used already, it expired, or a newer one was sent")
    return row


def redeem(conn, row) -> None:
    """And all others that were sent for the same."""
    if row["user_id"] is None:
        conn.execute("DELETE FROM mail_grants WHERE purpose=? AND address_key=?", (row["purpose"], row["address_key"]))
    else:
        conn.execute("DELETE FROM mail_grants WHERE purpose=? AND user_id=?", (row["purpose"], row["user_id"]))
