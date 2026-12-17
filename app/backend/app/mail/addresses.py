"""What counts as an email address here, and when two of them are the same.

Deliberately less than the standards allow: no quoted names, comments, bare IP addresses or letters beyond ASCII before
the @, which hardly any server delivers to. A domain may be written in any script. It is compared in its ASCII form.

Two addresses are the same when they only differ in upper and lower case or in how the domain is written. Dots, plus
signs and the like are compared as they are: what they mean is up to each provider, and a wrong guess would hand an
account to somebody else. Mail always goes to the address as its owner wrote it, so ignoring case cannot redirect it.
"""
import re
from typing import NamedTuple

import idna

from app.core.errors import fail

_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class Address(NamedTuple):
    text: str   # as it was written
    key: str    # what is compared
    wire: str   # as a mail server gets it


class Unusable(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def parse(value, local_network: bool = False) -> Address:
    """`local_network`: the domain may be the bare name of a machine, as for the sender on a relay at home."""
    text = value.strip() if isinstance(value, str) else ""
    name, at, domain = text.rpartition("@")
    if not at or len(text) > 254:
        raise Unusable("email_invalid", "This is not a usable email address")
    if len(name) <= 64 and not name.isascii() and name.isprintable() and " " not in name:
        raise Unusable("email_international", "Letters beyond a to z before the @ are not supported")
    try:
        domain = idna.encode(domain, uts46=True, std3_rules=True).decode().lower()
    except (idna.IDNAError, UnicodeError):
        raise Unusable("email_invalid", "This is not a usable email address") from None
    labels = domain.split(".")
    if (len(name) > 64 or not _LOCAL.fullmatch(name) or len(domain) > 253 or not all(_LABEL.fullmatch(label) for label in labels)
            or labels[-1].isdigit() or (len(labels) < 2 and not local_network) or len(name) + len(domain) > 253):
        raise Unusable("email_invalid", "This is not a usable email address")
    return Address(text, f"{name.lower()}@{domain}", f"{name}@{domain}")


def given(value) -> Address:
    """One that somebody typed in."""
    try:
        return parse(value)
    except Unusable as exc:
        fail(400, exc.code, str(exc))
