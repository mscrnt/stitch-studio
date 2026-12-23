"""Everything about Ravelry that this server keeps is encrypted with a key that only this installation has:
DATA_ROOT/.ravelry.key, 32 random bytes, readable by the app's user alone.

Keys are derived from it (HKDF-SHA256), one for each purpose, so no key is used for two things:
- the read-only app password: AES-256-GCM, bound to its username, so a sealed password does not open under another;
- kept search results: AES-256-GCM, bound to the entry's name and the settings version it belongs to;
- the names of kept results: HMAC-SHA256 of the search, so the database does not show what anybody searched for;
- for member connections (ST-152), AES-256-GCM each: the OAuth client secret, bound to its client ID; the PKCE
  verifier of an authorization on its way, bound to its state and member; and a member's tokens, bound to the
  member, the purpose and the generation of the OAuth settings they were given under.
- for a member's own discovery and search answers, kept apart from the shared ones: the entry names, HMAC-SHA256 of
  the connection and the search; the entries, AES-256-GCM bound to the connection, the name, the OAuth setup's
  generation and the search settings' version.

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


def _writable_master():
    """The installation key, made the first time, and replaced when the one there cannot be read."""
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
    return master


def _sealed(key, value: str, context: bytes) -> str:
    nonce = random.token_bytes(NONCE_BYTES)
    return PREFIX + base64.urlsafe_b64encode(nonce + AESGCM(key).encrypt(nonce, value.encode(), context)).decode()


def _opened(key_of, value: str, context: bytes) -> str:
    if not value or not value.startswith(PREFIX):
        raise Missing()
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):].encode())
        return AESGCM(key_of()).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], context).decode()
    except (InvalidTag, ValueError, UnicodeError):
        raise Missing() from None


def seal(value: str, username: str) -> str:
    """The password, sealed for this username. Makes the installation key the first time, and replaces one that
    cannot be read."""
    return _sealed(_derived(_writable_master(), b'credentials'), value, _context('credentials', username))


def open_secret(value: str, username: str) -> str:
    return _opened(lambda: _key(b'credentials'), value, _context('credentials', username))


# Member connections (ST-152). Each purpose has its own derived key, and each value is bound to what it belongs to,
# so a sealed value cannot be moved to another client, member, purpose or settings generation and still open.
PURPOSES = (b'oauth client', b'oauth pending', b'member tokens')


def seal_for(purpose: bytes, value: str, *owner) -> str:
    if purpose not in PURPOSES:
        raise ValueError('Unknown purpose')
    return _sealed(_derived(_writable_master(), purpose), value, _context(purpose.decode(), *owner))


def open_for(purpose: bytes, value: str, *owner) -> str:
    """The value, or Missing: no key, another key, another owner or nothing saved."""
    if purpose not in PURPOSES:
        raise ValueError('Unknown purpose')
    return _opened(lambda: _key(purpose), value, _context(purpose.decode(), *owner))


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


# A member's own answers (member.py): keys of their own, and every name and entry bound to the connection it came
# with, so an entry of one member or connection neither matches nor opens for another.
def member_entry_name(connection_id: str, *search) -> str:
    return hmac.new(_key(b'member cache names'), _context('member search', connection_id, *search), hashlib.sha256).hexdigest()


def _member_context(connection_id: str, name: str, generation: int, settings_version: int) -> bytes:
    return _context('member cache', connection_id, name, generation, settings_version)


def seal_member_entry(data: bytes, connection_id: str, name: str, generation: int, settings_version: int) -> bytes:
    nonce = random.token_bytes(NONCE_BYTES)
    return nonce + AESGCM(_key(b'member cache')).encrypt(nonce, data, _member_context(connection_id, name, generation, settings_version))


def open_member_entry(sealed: bytes, connection_id: str, name: str, generation: int, settings_version: int) -> bytes:
    try:
        return AESGCM(_key(b'member cache')).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:],
                                                      _member_context(connection_id, name, generation, settings_version))
    except (InvalidTag, ValueError, TypeError):
        raise Missing() from None
