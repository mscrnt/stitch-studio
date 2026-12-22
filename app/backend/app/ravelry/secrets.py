"""Everything about Ravelry that this server keeps is encrypted with a key that only this installation has:
DATA_ROOT/.ravelry.key, 32 random bytes, readable by the app's user alone.

Three keys are derived from it (HKDF-SHA256), one for each purpose, so no key is used for two things:
- the read-only app password: AES-256-GCM, bound to its username, so a sealed password does not open under another;
- kept search results: AES-256-GCM, bound to the entry's name and the settings version it belongs to;
- the names of kept results: HMAC-SHA256 of the search, so the database does not show what anybody searched for.

The key is not part of a backup, and a copy of the data has no credentials either (copies.forget), so a copy cannot
use them on another server. A key that cannot be read is replaced when a new password is saved; what was sealed with
the old one cannot be opened any more and is entered or asked for again."""
import base64
import hashlib
import hmac
import os
import secrets as random
import threading

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.paths import DATA_ROOT

_lock = threading.Lock()
KEY_BYTES = 32
NONCE_BYTES = 12
PREFIX = 'v1.'   # sealed passwords; anything else (an earlier format too) has to be entered again


class Missing(Exception):
    """It cannot be opened here: no key, another key, or nothing saved. A password has to be entered again."""


class Unwritable(Exception):
    """The key could not be stored."""


def _path():
    return DATA_ROOT / '.ravelry.key'


def _load():
    """The installation key, None without a key file, or Missing for a file that is not such a key."""
    try:
        key = _path().read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        raise Missing() from None
    if len(key) != KEY_BYTES:
        raise Missing()
    return key


def _create(replace):
    """A whole new key, never a partly written one. Without `replace` the first key made, by any process, is kept."""
    path = _path()
    temporary = path.with_name(f'.ravelry.key.{random.token_hex(8)}.tmp')
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(random.token_bytes(KEY_BYTES))
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
            except OSError:   # a file system without links
                if not path.exists():
                    os.replace(temporary, path)
    except OSError:
        raise Unwritable() from None
    finally:
        temporary.unlink(missing_ok=True)


def _derived(master, purpose):
    return HKDF(algorithm=hashes.SHA256(), length=KEY_BYTES, salt=None,
                info=b'stitch-studio ravelry ' + purpose + b' v1').derive(master)


def _key(purpose):
    with _lock:
        master = _load()
    if master is None:
        raise Missing()
    return _derived(master, purpose)


def _context(*parts):
    return b'\x00'.join(str(part).encode() for part in parts)


def seal(value: str, username: str) -> str:
    """The password, sealed for this username. Makes the installation key the first time, and replaces one that
    cannot be read."""
    with _lock:
        try:
            if _load() is None:
                _create(replace=False)
        except Missing:
            _create(replace=True)
        try:
            master = _load()
        except Missing:
            raise Unwritable() from None
        if master is None:
            raise Unwritable()
    nonce = random.token_bytes(NONCE_BYTES)
    sealed = AESGCM(_derived(master, b'credentials')).encrypt(nonce, value.encode(), _context('credentials', username))
    return PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def open_secret(value: str, username: str) -> str:
    if not value or not value.startswith(PREFIX):
        raise Missing()
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):].encode())
        return AESGCM(_key(b'credentials')).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], _context('credentials', username)).decode()
    except (InvalidTag, ValueError, UnicodeError):
        raise Missing() from None


def same_secret(value: str, username: str, password: str) -> bool:
    """Whether the sealed password is this one, for this username. Nothing is shown or kept."""
    try:
        return hmac.compare_digest(open_secret(value, username).encode(), password.encode())
    except Missing:
        return False


def entry_name(*search) -> str:
    """The name under which a search's result is kept: not readable without the installation key."""
    return hmac.new(_key(b'cache names'), _context('search', *search), hashlib.sha256).hexdigest()


def seal_entry(data: bytes, name: str, generation: int) -> bytes:
    nonce = random.token_bytes(NONCE_BYTES)
    return nonce + AESGCM(_key(b'cache')).encrypt(nonce, data, _context('cache', name, generation))


def open_entry(sealed: bytes, name: str, generation: int) -> bytes:
    try:
        return AESGCM(_key(b'cache')).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], _context('cache', name, generation))
    except (InvalidTag, ValueError, TypeError):
        raise Missing() from None
