"""How often somebody may guess, or ask for an account. Kept in memory: a restart forgets it, and each try still costs a slow hash.

`what` is counted apart: whoever tried too often to join can still sign in, and the other way round.
"""
import ipaddress
import threading
import time

from app.auth.identity import username_key

WINDOW = 15 * 60
MOST = 10
_attempts: dict[str, list[tuple[float, str]]] = {}
_lock = threading.Lock()


def _place(ip: str) -> str:
    """One household has a whole IPv6 network, so that counts as one place."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    return str(ipaddress.ip_network((address, 64), strict=False)) if address.version == 6 else ip


def start(ip: str, username: str, what: str = "") -> bool:
    """Counts before the password is looked at, so that many guesses at the same time do not slip through."""
    now, place = time.time(), what + _place(ip)
    with _lock:
        for key in [key for key, items in _attempts.items() if items[-1][0] < now - WINDOW]:
            del _attempts[key]
        recent = [item for item in _attempts.get(place, []) if item[0] > now - WINDOW]
        if len(recent) >= MOST:
            return False
        _attempts[place] = [*recent, (now, username_key(username))]
        return True


def succeeded(ip: str, username: str, what: str = "") -> None:
    """Forgets the guesses for this account only: signing in to one's own gives no new guesses at somebody else's."""
    place = what + _place(ip)
    with _lock:
        left = [item for item in _attempts.get(place, []) if item[1] != username_key(username)]
        if left:
            _attempts[place] = left
        else:
            _attempts.pop(place, None)
