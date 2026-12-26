"""ST-165: a Ravelry pattern's photos, for a member who opens its details with their own Ravelry connection.

The browser never contacts a Ravelry image host and never names an address: it asks this server for photo N of
pattern P (service.photo), and the server takes the address only from that pattern's projection, as this member's own
connection gave it. Only the four image hosts reviewed for ST-165 are used, exactly as written, over HTTPS on port 443:
no other host, no domain pattern, no http link made into https. This is a deliberately narrow list, not a promise that
every Ravelry photo can be shown; an address on another host is left out and its host name alone is noted once.

One photo is one GET: no redirect, no credentials, no cookie and no Referer go to the image host. The host's name is
resolved once and its address checked before anything is sent; the connection goes to that checked address and its peer
is checked again, so a second lookup can never point elsewhere. TLS is the standard library's own, verifying the
certificate for the host name. At most two downloads at once, and 3 MiB each; one deadline of five seconds covers
the lookup, every address tried, the TLS handshake, the header and the body, and ends the connection when it passes. What comes back is a
picture only when its bytes say so (JPEG, PNG or WebP, at most 2000 by 2000 pixels), decoded by Pillow and written out
anew, so nothing the file carried (camera, place, profile or comments) is passed on. Nothing of it is kept."""
import http.client
import io
import ipaddress
import logging
import re
import socket
import ssl
import threading
import time
import warnings
from urllib.parse import urlsplit

# ST-167: g and h serve the smaller sizes (medium_url, small2_url) of Ravelry's own answers, seen there and reviewed.
HOSTS = frozenset({'images4-a.ravelrycache.com', 'images4-b.ravelrycache.com',
                   'images4-d.ravelrycache.com', 'images4-f.ravelrycache.com',
                   'images4-g.ravelrycache.com', 'images4-h.ravelrycache.com'})
SIZES = ('medium2_url', 'medium_url', 'small2_url')   # 640, 500 and 320 pixels on the longest side, in that order
MOST = 6              # photos of one pattern
MOST_LISTED = 60      # entries of a pattern's photo list looked at
MOST_URL = 2048
MOST_BYTES = 3 * 1024 * 1024
SECONDS = 5
MOST_SIDE = 2000
AT_ONCE = threading.BoundedSemaphore(2)
MOST_RESOLVING = 4    # name lookups at once, also those still busy after their photo gave up
_resolving = threading.BoundedSemaphore(MOST_RESOLVING)
_now = time.monotonic
TYPES = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp'}

_log = logging.getLogger(__name__)
_heard = set()
_heard_lock = threading.Lock()


class Refused(Exception):
    def __init__(self, code='ravelry_unavailable'):
        super().__init__(code)
        self.code = code


def _unknown(host):
    """A host that is not on the list: its name only, once, for a later review of the list."""
    name = host if re.fullmatch(r'[a-z0-9.-]{1,253}', host or '') else '(unreadable)'
    with _heard_lock:
        if name in _heard or len(_heard) >= 16:
            return
        _heard.add(name)
    _log.warning('A Ravelry photo on a host that is not on the reviewed list was left out: %s', name)


def usable(value):
    """The address as Ravelry gave it, when it is one this server may fetch; otherwise None."""
    if not isinstance(value, str) or not 0 < len(value) <= MOST_URL or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ''
    if parts.scheme != 'https' or '@' in parts.netloc or port not in (None, 443) or not parts.path.startswith('/') or parts.fragment:
        return None
    if host not in HOSTS:
        _unknown(host)
        return None
    if parts.netloc.lower() not in (host, f'{host}:443'):   # nothing else in the authority, such as a trailing dot
        return None
    return value


def why(value):
    """ST-198: in a word or two, why `value` is no address usable() takes, or '' when it is one. For a note that names
    the shape of Ravelry's answers (client._tell_pictures): never the address, only the name of a host off the list."""
    if usable(value):
        return ''
    if not isinstance(value, str):
        return 'not text'
    if not value:
        return 'empty'
    if len(value) > MOST_URL:
        return 'too long'
    if any(ord(c) <= 32 or ord(c) == 127 for c in value):
        return 'spaces or controls'
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return 'unreadable'
    if parts.scheme != 'https':
        return parts.scheme if parts.scheme in ('http', 'data', 'ftp') else 'no scheme' if not parts.scheme else 'other scheme'
    host = parts.hostname or ''
    if host not in HOSTS:
        return 'host ' + (host if re.fullmatch(r'[a-z0-9.-]{1,60}', host) else '(unreadable)')   # a short note
    return 'port' if port not in (None, 443) else 'authority or path'


def _address(text):
    ip = ipaddress.ip_address(text.split('%', 1)[0])
    return ip.ipv4_mapped if ip.version == 6 and ip.ipv4_mapped else ip


def _left(deadline):
    """Seconds still left before the one deadline of this photo, or Refused once it has passed."""
    left = deadline - _now()
    if left <= 0:
        raise Refused()
    return left


def _resolve(host, port, deadline):
    """The host's addresses, looked up once. A lookup cannot be stopped, so it runs on a thread of its own and is waited
    for only until the deadline. At most MOST_RESOLVING lookups exist at once, including any still busy after their
    photo gave up, so repeated photos cannot pile up lookups: past that bound a photo is refused at once."""
    left = _left(deadline)
    if not _resolving.acquire(blocking=False):
        raise Refused()
    box, done = {}, threading.Event()

    def look():
        try:
            box['found'] = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        except (OSError, UnicodeError):
            box['found'] = None
        finally:
            _resolving.release()
            done.set()
    threading.Thread(target=look, name='ravelry-photo-lookup', daemon=True).start()
    if not done.wait(left) or not box.get('found'):
        raise Refused()
    return box['found']


def _public(host, port, deadline):
    """A connection to a public address of `host`: resolved once, each address checked before it is connected to,
    the connection made to that very address, and the connected peer checked again. Every address tried shares the
    one deadline; once it has passed, no further address is tried."""
    for family, kind, proto, _name, address in _resolve(host, port, deadline)[:8]:
        try:
            ip = _address(address[0])
        except ValueError:
            continue
        if not ip.is_global or ip.is_multicast:
            continue
        left = _left(deadline)
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(left)
            sock.connect(address)
            if _address(sock.getpeername()[0]) != ip:
                raise OSError('another peer')
            return sock
        except (OSError, ValueError):
            sock.close()
    raise Refused()


class _Watch:
    """Ends the connection at the deadline, whatever it is doing then: the TLS handshake, the header or the body. A
    timeout on each read alone would let a host that sends a little at a time go on for ever.

    It always holds the socket that owns the live descriptor. Wrapping a socket in TLS moves the descriptor into the
    TLS socket and detaches the plain one, so the connection hands the TLS socket over (hand) before any byte of the
    handshake is sent; a deadline that came meanwhile ends the TLS socket at once. Ending is a shutdown of the
    descriptor in both directions: the thread reading wakes with an end or an error, and the host sees the connection
    closed. The thread that owns the connection closes it (_download), so a descriptor is never closed under a reader
    and reused. A cancelled watch does nothing any more, even if its timer is already running."""

    def __init__(self, sock, deadline):
        self.sock, self.fired, self.done = sock, False, False
        self.lock = threading.Lock()
        self.timer = threading.Timer(max(0.0, deadline - _now()), self.end)
        self.timer.daemon = True
        self.timer.start()

    @staticmethod
    def _stop(sock):
        # The descriptor's own shutdown, also for a TLS socket: its TLS state, which the reading thread is using, is
        # not touched from this thread.
        try:
            socket.socket.shutdown(sock, socket.SHUT_RDWR)
        except OSError:   # detached, already closed or already ended
            pass

    def hand(self, sock):
        with self.lock:
            self.sock = sock
            if self.fired and not self.done:
                self._stop(sock)

    def end(self):
        with self.lock:
            if self.done:
                return
            self.fired = True
            self._stop(self.sock)

    def cancel(self):
        with self.lock:
            self.done = True
        self.timer.cancel()


def _context():
    """The standard library's verified TLS: the certificate chain and the host name are checked."""
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class _Connection(http.client.HTTPSConnection):
    """HTTPS to one checked public address of the host, with the certificate verified for the host's name, all of it
    within the photo's one deadline."""

    def __init__(self, host, deadline):
        self.checked = _context()
        self.deadline = deadline
        self.wrapped = None   # http.client lets go of `sock` once an answer will close; the deadline still holds it
        self.watch = None
        super().__init__(host, 443, timeout=SECONDS, context=self.checked)

    def connect(self):
        raw = _public(self.host, self.port, self.deadline)
        wrapped = None
        try:
            self.watch = _Watch(raw, self.deadline)
            raw.settimeout(_left(self.deadline))
            # The TLS socket takes the descriptor over and detaches raw; the deadline goes with it before the handshake.
            wrapped = self.checked.wrap_socket(raw, server_hostname=self.host, do_handshake_on_connect=False)
            self.watch.hand(wrapped)
            self.sock = self.wrapped = wrapped
            wrapped.settimeout(_left(self.deadline))
            wrapped.do_handshake()   # the certificate and the host name are checked here
        except BaseException:
            if wrapped is not None:
                wrapped.close()
            raw.close()
            raise


def _limit(connection, left):
    """Each read also waits no longer than the time left. An answer that closes lets http.client close the TLS socket
    once the body is read, so a socket already closed is left alone; the watch holds the deadline either way."""
    wrapped = getattr(connection, 'wrapped', None)
    if wrapped is not None and wrapped.fileno() != -1:
        wrapped.settimeout(left)


def _download(host, target):
    deadline = _now() + SECONDS
    connection = _Connection(host, deadline)
    response = None
    try:
        connection.request('GET', target, headers={'User-Agent': 'StitchStudio-RavelryPhoto/1',
                                                    'Accept': 'image/jpeg, image/png, image/webp'})
        _limit(connection, _left(deadline))
        response = connection.getresponse()
        if response.status != 200:   # a redirect is not followed
            raise Refused()
        length = (response.getheader('Content-Length') or '').strip()
        if length and (not length.isdigit() or int(length) > MOST_BYTES):
            raise Refused('ravelry_response_invalid')
        if (response.getheader('Content-Encoding') or 'identity').strip().lower() != 'identity':
            raise Refused('ravelry_response_invalid')
        body = bytearray()
        while True:
            _limit(connection, _left(deadline))
            chunk = response.read(min(65536, MOST_BYTES + 1 - len(body)))
            if not chunk:
                break
            body += chunk
            if len(body) > MOST_BYTES:
                raise Refused('ravelry_response_invalid')
        watch = getattr(connection, 'watch', None)
        if (watch is not None and watch.fired) or _now() >= deadline:   # an end the deadline made is no answer
            raise Refused()
        return bytes(body)
    except (OSError, http.client.HTTPException, ValueError):
        raise Refused() from None
    finally:
        watch = getattr(connection, 'watch', None)
        if watch is not None:
            watch.cancel()
        # This thread closes what it opened: the answer, then the connection, and the TLS socket even where
        # http.client let go of it for an answer that closes.
        if response is not None:
            response.close()
        connection.close()
        wrapped = getattr(connection, 'wrapped', None)
        if wrapped is not None:
            wrapped.close()


def _kind(raw):
    if raw.startswith(b'\xff\xd8\xff'):
        return 'JPEG'
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'PNG'
    if len(raw) >= 12 and raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return 'WEBP'
    return None


def clean(raw):
    """(bytes, media type) of the picture written anew, or Refused: what the bytes are decides, not what they were called."""
    from PIL import Image
    kind = _kind(raw)
    if kind is None:
        raise Refused('ravelry_response_invalid')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw), formats=[kind]) as image:
                width, height = image.size
                if image.format != kind or not (0 < width <= MOST_SIDE and 0 < height <= MOST_SIDE):
                    raise Refused('ravelry_response_invalid')
                image.seek(0)   # the first frame alone
                image.load()
                alpha = image.mode in ('RGBA', 'LA', 'PA', 'RGBa', 'La') or 'transparency' in image.info
                plain = image.convert('RGBA' if alpha else 'RGB')
        # Fresh pixels in a new image: nothing of the file's own information (EXIF, place, ICC profile, text) can be
        # carried over by conversion or by the encoder.
        plain = Image.frombytes(plain.mode, plain.size, plain.tobytes())
        out = io.BytesIO()
        if alpha:
            plain.save(out, 'PNG')
            return out.getvalue(), TYPES['PNG']
        plain.save(out, 'JPEG', quality=85)
        return out.getvalue(), TYPES['JPEG']
    except Refused:
        raise
    except Exception:   # Pillow says a broken or hostile file in many ways, a too large one among them
        raise Refused('ravelry_response_invalid') from None


def fetch(url):
    """One photo, fetched and written anew: (bytes, media type), or Refused."""
    if usable(url) is None:
        raise Refused('ravelry_photo_missing')
    parts = urlsplit(url)
    target = parts.path + (f'?{parts.query}' if parts.query else '')
    if not AT_ONCE.acquire(timeout=SECONDS + 2):
        raise Refused('ravelry_busy')
    try:
        raw = _download(parts.hostname, target)
    finally:
        AT_ONCE.release()
    return clean(raw)
