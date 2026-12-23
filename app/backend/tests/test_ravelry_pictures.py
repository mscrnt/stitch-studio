"""ST-165: the guarded way a Ravelry pattern's photo reaches a member (app/ravelry/pictures.py). Nothing here reaches a
network: name lookups, sockets and the image host are invented."""
import io
import socket
import ssl
import threading
import time
import unittest
from unittest import mock

from PIL import Image, ImageCms, PngImagePlugin

from app.ravelry import client, pictures

HOST = 'images4-a.ravelrycache.com'


def jpeg(size=(40, 30)):
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = 'Invented camera'
    exif[0x8825] = {2: (1.0, 2.0, 3.0)}   # a place, the way a phone writes it
    Image.new('RGB', size, (10, 120, 200)).save(out, 'JPEG', exif=exif.tobytes())
    return out.getvalue()


class Addresses(unittest.TestCase):
    def test_only_the_reviewed_hosts_over_https_as_written(self):
        for host in sorted(pictures.HOSTS):
            self.assertEqual(pictures.usable(f'https://{host}/uploads/a/b.jpg'), f'https://{host}/uploads/a/b.jpg')
        self.assertEqual(pictures.usable(f'https://{HOST}:443/x.jpg'), f'https://{HOST}:443/x.jpg')
        for refused in (f'http://{HOST}/x.jpg', f'https://{HOST}:8443/x.jpg', f'https://user@{HOST}/x.jpg',
                        f'https://user:pw@{HOST}/x.jpg', f'https://{HOST}./x.jpg', f'https://{HOST}.evil.test/x.jpg',
                        f'https://evil.{HOST}/x.jpg', 'https://images4-c.ravelrycache.com/x.jpg', 'https://ravelrycache.com/x.jpg',
                        f'https://{HOST}', f'https://{HOST}/x.jpg#part', f'https://{HOST}/x .jpg', f'https://{HOST}/x\n.jpg',
                        f'ftp://{HOST}/x.jpg', f'//{HOST}/x.jpg', 'data:image/png;base64,AAAA', 'https://[::1]/x.jpg',
                        f'https://{HOST}/' + 'a' * 2100, None, 7, ['https://' + HOST + '/x.jpg']):
            with self.subTest(refused=refused):
                self.assertIsNone(pictures.usable(refused))

    def test_st167_the_two_smaller_size_hosts_are_reviewed_exactly(self):
        """images4-g and images4-h, where Ravelry's own answers put medium_url and small2_url: by their exact names
        only, never a wider pattern of names."""
        self.assertEqual(pictures.HOSTS, {f'images4-{n}.ravelrycache.com' for n in 'abdfgh'})
        for host in ('images4-g.ravelrycache.com', 'images4-h.ravelrycache.com'):
            for size in ('medium_url', 'small2_url'):
                with self.subTest(host=host, size=size):
                    url = f'https://{host}/uploads/invented/{size}.jpg'
                    self.assertEqual(pictures.usable(url), url)
                    self.assertEqual(client.cover({'id': 5, size: url, 'aspect_ratio': 1.0}),
                                     {'id': 5, 'url': url, 'credit': '', 'ratio': 1.0}, 'the next size when there is no medium2_url')
                    self.assertEqual(client.photos([{'id': 6, size: url}]), [{'id': 6, 'url': url, 'credit': ''}])
        both = {'id': 7, 'medium2_url': f'https://{HOST}/large.jpg', 'medium_url': 'https://images4-g.ravelrycache.com/m.jpg'}
        self.assertEqual(client.cover(both)['url'], f'https://{HOST}/large.jpg', 'the large photo when there is one')
        for refused in ('https://images4-c.ravelrycache.com/x.jpg', 'https://images4-e.ravelrycache.com/x.jpg',
                        'https://images4-i.ravelrycache.com/x.jpg', 'https://images4-gg.ravelrycache.com/x.jpg',
                        'https://images4-g.ravelrycache.com.evil.test/x.jpg', 'https://evil.images4-h.ravelrycache.com/x.jpg',
                        'https://images4-h.ravelrycache.co/x.jpg', 'https://images4-g-ravelrycache.com/x.jpg',
                        'https://images5-g.ravelrycache.com/x.jpg', 'http://images4-g.ravelrycache.com/x.jpg',
                        'https://images4-h.ravelrycache.com:8443/x.jpg', 'https://example.test/images4-g.ravelrycache.com/x.jpg'):
            with self.subTest(refused=refused):
                self.assertIsNone(pictures.usable(refused))
                self.assertIsNone(client.cover({'id': 5, 'medium_url': refused, 'small2_url': refused}))

    def test_another_host_is_noted_by_its_name_alone_and_only_once(self):
        pictures._heard.clear()
        with self.assertLogs('app.ravelry.pictures', 'WARNING') as said:
            for _ in range(3):
                pictures.usable('https://images9-z.example.test/secret-path/zz-private-zz.jpg?token=zz-private-zz')
        self.assertEqual(len(said.output), 1)
        self.assertIn('images9-z.example.test', said.output[0])
        self.assertNotIn('zz-private-zz', said.output[0])

    def test_a_patterns_photos_are_a_bounded_closed_list(self):
        rows = [{'id': n, 'medium2_url': f'https://{HOST}/{n}.jpg', 'copyright_holder': f'Holder {n}', 'caption': 'zz', 'user_id': 5}
                for n in range(1, 10)]
        rows[1:1] = [{'id': 1, 'medium2_url': f'https://{HOST}/again.jpg'}, {'id': True, 'medium_url': f'https://{HOST}/t.jpg'},
                     {'id': 'x'}, 'odd', {'id': 30, 'square_url': f'https://{HOST}/30.jpg'}]
        found = client.photos(rows)
        self.assertEqual([one['id'] for one in found], [1, 2, 3, 4, 5, 6])
        self.assertEqual(set(found[0]), {'id', 'url', 'credit'})
        self.assertEqual(found[0]['url'], f'https://{HOST}/1.jpg')
        self.assertEqual(client.photos([{'id': 3, 'medium2_url': 'http://' + HOST + '/a.jpg', 'medium_url': f'https://{HOST}/b.jpg'}]),
                         [{'id': 3, 'url': f'https://{HOST}/b.jpg', 'credit': ''}], 'the next size, never http made https')
        self.assertEqual(client.photos(None), [])
        self.assertEqual(client.photos([{'id': 4, 'medium_url': f'https://{HOST}/c.jpg', 'copyright_holder': 'A\x00b' + 'c' * 400}])[0]['credit'],
                         'Ab' + 'c' * 198)


class FakeSocket:
    made = []

    def __init__(self, family, kind, proto):
        self.peer, self.connected, self.closed = None, None, False
        FakeSocket.made.append(self)

    def settimeout(self, value):
        self.timeout = value

    def connect(self, address):
        self.connected = address
        self.peer = getattr(FakeSocket, 'peer', address)

    def getpeername(self):
        return self.peer

    def close(self):
        self.closed = True

    def do_handshake(self):
        self.shaken = True


class Connecting(unittest.TestCase):
    def setUp(self):
        FakeSocket.made = []
        if hasattr(FakeSocket, 'peer'):
            del FakeSocket.peer

    def lookup(self, *answers):
        calls = []

        def getaddrinfo(host, port, **kind):
            calls.append(host)
            return [(socket.AF_INET6 if ':' in one else socket.AF_INET, socket.SOCK_STREAM, 6, '', (one, port)) for one in answers]
        return calls, getaddrinfo

    def test_no_private_address_is_ever_connected_to(self):
        for private in ('127.0.0.1', '10.1.2.3', '192.168.1.5', '172.16.0.9', '169.254.169.254', '100.64.0.1', '0.0.0.0',
                        '::1', 'fe80::1', 'fc00::5', '::ffff:127.0.0.1', '::ffff:10.0.0.1', '224.0.0.1'):
            with self.subTest(private=private):
                FakeSocket.made = []
                calls, getaddrinfo = self.lookup(private)
                with mock.patch('socket.getaddrinfo', getaddrinfo), mock.patch('socket.socket', FakeSocket):
                    with self.assertRaises(pictures.Refused):
                        pictures._public(HOST, 443, pictures._now() + 5)
                self.assertEqual(FakeSocket.made, [], 'not even a connection was made')

    def test_the_checked_address_is_the_one_connected_to_and_its_peer_is_checked_again(self):
        calls, getaddrinfo = self.lookup('10.0.0.1', '93.184.216.34')
        with mock.patch('socket.getaddrinfo', getaddrinfo), mock.patch('socket.socket', FakeSocket):
            sock = pictures._public(HOST, 443, pictures._now() + 5)
        self.assertEqual(calls, [HOST], 'one lookup: no second one that could answer otherwise')
        self.assertEqual(sock.connected, ('93.184.216.34', 443))
        FakeSocket.made = []
        FakeSocket.peer = ('10.9.9.9', 443)   # the connection turned out to reach another peer
        with mock.patch('socket.getaddrinfo', getaddrinfo), mock.patch('socket.socket', FakeSocket):
            with self.assertRaises(pictures.Refused):
                pictures._public(HOST, 443, pictures._now() + 5)
        self.assertTrue(all(one.closed for one in FakeSocket.made))

    def test_tls_is_verified_for_the_hosts_own_name(self):
        context = pictures._context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        wrapped = []
        connection = pictures._Connection(HOST, deadline=pictures._now() + 5)
        connection.checked = mock.Mock(wrap_socket=lambda raw, server_hostname, **kw: wrapped.append((server_hostname, kw)) or raw)
        with mock.patch.object(pictures, '_public', lambda host, port, deadline: FakeSocket(0, 0, 0)):
            connection.connect()
        connection.watch.cancel()
        # The handshake waits until the deadline holds the TLS socket (ST-165 R2): it is made by connect itself.
        self.assertEqual(wrapped, [(HOST, {'do_handshake_on_connect': False})])
        self.assertIs(connection.watch.sock, connection.wrapped)
        self.assertTrue(connection.wrapped.shaken)


class Response:
    def __init__(self, status=200, headers=None, body=b''):
        self.status, self.headers, self.body = status, headers or {}, io.BytesIO(body)

    def getheader(self, name):
        return self.headers.get(name)

    def read(self, size):
        return self.body.read(size)

    def close(self):
        self.closed = True


class Host:
    """An invented image host behind _Connection: what was asked of it, and what it answers."""

    def __init__(self, response):
        self.response, self.requests = response, []

    def __call__(self, host, deadline):
        test = self

        class Connection:
            sock = None

            def request(self, method, target, headers):
                test.requests.append((host, method, target, headers))

            def getresponse(self):
                return test.response

            def close(self):
                pass
        return Connection()


class Fetching(unittest.TestCase):
    def fetch(self, response, url=f'https://{HOST}/uploads/a.jpg?v=2'):
        host = Host(response)
        with mock.patch.object(pictures, '_Connection', host):
            try:
                return pictures.fetch(url), host.requests
            except pictures.Refused as refusal:
                return refusal.code, host.requests

    def test_one_plain_get_with_nothing_of_the_member(self):
        (body, kind), requests = self.fetch(Response(body=jpeg()))
        self.assertEqual(kind, 'image/jpeg')
        self.assertEqual(len(requests), 1)
        host, method, target, headers = requests[0]
        self.assertEqual((host, method, target), (HOST, 'GET', '/uploads/a.jpg?v=2'))
        self.assertEqual(set(headers), {'User-Agent', 'Accept'}, 'no Authorization, Cookie or Referer')

    def test_no_redirect_no_other_answer_and_nothing_too_big(self):
        for response, code in ((Response(302, {'Location': 'http://10.0.0.1/'}), 'ravelry_unavailable'),
                               (Response(404), 'ravelry_unavailable'),
                               (Response(headers={'Content-Length': str(pictures.MOST_BYTES + 1)}, body=jpeg()), 'ravelry_response_invalid'),
                               (Response(headers={'Content-Length': 'many'}, body=jpeg()), 'ravelry_response_invalid'),
                               (Response(headers={'Content-Encoding': 'gzip'}, body=jpeg()), 'ravelry_response_invalid'),
                               (Response(body=b'\xff\xd8\xff' + b'\0' * pictures.MOST_BYTES), 'ravelry_response_invalid')):
            with self.subTest(status=response.status, headers=response.headers):
                self.assertEqual(self.fetch(response)[0], code)
        self.assertEqual(self.fetch(Response(body=jpeg()), url=f'http://{HOST}/a.jpg'), ('ravelry_photo_missing', []))

    def test_a_slow_host_runs_out_of_time(self):
        class Slow(Response):
            def read(self, size):
                return b'\xff'
        clock = iter(range(0, 1000, 1))
        with mock.patch.object(pictures, '_now', lambda: next(clock)):
            self.assertEqual(self.fetch(Slow())[0], 'ravelry_unavailable')

    def test_at_most_two_at_once(self):
        self.assertTrue(pictures.AT_ONCE.acquire(timeout=0))
        self.assertTrue(pictures.AT_ONCE.acquire(timeout=0))
        try:
            with mock.patch.object(pictures, 'SECONDS', -1.9):
                self.assertEqual(self.fetch(Response(body=jpeg())), ('ravelry_busy', []))
        finally:
            pictures.AT_ONCE.release()
            pictures.AT_ONCE.release()


class Pictures(unittest.TestCase):
    def test_a_picture_is_written_anew_without_what_the_file_carried(self):
        body, kind = pictures.clean(jpeg())
        with Image.open(io.BytesIO(body)) as image:
            self.assertEqual((image.format, kind, dict(image.getexif())), ('JPEG', 'image/jpeg', {}))
            self.assertNotIn('icc_profile', image.info)
        info = PngImagePlugin.PngInfo()
        info.add_text('Comment', 'zz-private-zz')
        out = io.BytesIO()
        Image.new('RGBA', (8, 8), (0, 0, 0, 0)).save(out, 'PNG', pnginfo=info)
        body, kind = pictures.clean(out.getvalue())
        self.assertEqual(kind, 'image/png')
        self.assertNotIn(b'zz-private-zz', body)
        # ST-165 R3: a transparent PNG carrying an ICC profile, camera and GPS EXIF and a comment keeps none of them.
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        exif = Image.Exif()
        exif[0x010F] = 'zz-invented-camera'
        exif[0x8825] = {1: 'N', 2: (47.0, 30.0, 12.0)}
        info = PngImagePlugin.PngInfo()
        info.add_text('Comment', 'zz-private-zz')
        out = io.BytesIO()
        Image.new('RGBA', (8, 8), (10, 20, 30, 128)).save(out, 'PNG', icc_profile=icc, exif=exif.tobytes(), pnginfo=info)
        with Image.open(io.BytesIO(out.getvalue())) as source:
            self.assertEqual(source.info.get('icc_profile'), icc, 'the invented source does carry them')
        body, kind = pictures.clean(out.getvalue())
        self.assertEqual(kind, 'image/png')
        with Image.open(io.BytesIO(body)) as image:
            self.assertNotIn('icc_profile', image.info)
            self.assertEqual(dict(image.getexif()), {})
            self.assertNotIn('Comment', image.info)
            self.assertEqual(image.getpixel((0, 0)), (10, 20, 30, 128), 'the pixels themselves stay')
        for invented in (icc[:64], b'zz-invented-camera', b'zz-private-zz'):
            self.assertNotIn(invented, body)
        out = io.BytesIO()
        Image.new('RGB', (8, 8)).save(out, 'JPEG', icc_profile=icc, exif=exif.tobytes())
        body, _kind = pictures.clean(out.getvalue())
        with Image.open(io.BytesIO(body)) as image:
            self.assertNotIn('icc_profile', image.info)
            self.assertEqual(dict(image.getexif()), {})
        out = io.BytesIO()
        Image.new('RGB', (8, 8)).save(out, 'WEBP')
        self.assertEqual(pictures.clean(out.getvalue())[1], 'image/jpeg')

    def test_only_what_the_bytes_show_and_only_so_big(self):
        gif, big, svg = io.BytesIO(), io.BytesIO(), b'<svg xmlns="http://www.w3.org/2000/svg"><script>bad()</script></svg>'
        Image.new('RGB', (4, 4)).save(gif, 'GIF')
        Image.new('RGB', (2001, 10)).save(big, 'PNG')
        for raw in (svg, b'<html><script>bad()</script></html>', gif.getvalue(), big.getvalue(), jpeg()[:40], b'',
                    b'RIFF\0\0\0\0WEBPjunk', b'\x89PNG\r\n\x1a\n' + b'\0' * 30):
            with self.subTest(raw=raw[:16]):
                with self.assertRaises(pictures.Refused) as refused:
                    pictures.clean(raw)
                self.assertEqual(refused.exception.code, 'ravelry_response_invalid')


class OneDeadline(unittest.TestCase):
    """ST-165 R2: the photo's one deadline covers the lookup, every address, the handshake, the header and the body."""

    def test_every_address_tried_shares_the_one_deadline(self):
        clock = [100.0]
        timeouts = []

        class Slow(FakeSocket):
            def settimeout(self, value):
                timeouts.append(value)

            def connect(self, address):
                clock[0] += timeouts[-1]   # the whole timeout passes without an answer
                raise socket.timeout('no answer')
        found = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (f'93.184.216.{n}', 443)) for n in range(1, 9)]
        with mock.patch.object(pictures, '_now', lambda: clock[0]), mock.patch('socket.getaddrinfo', lambda *a, **k: found), \
                mock.patch('socket.socket', Slow):
            with self.assertRaises(pictures.Refused):
                pictures._public(HOST, 443, clock[0] + pictures.SECONDS)
        self.assertLessEqual(sum(timeouts), pictures.SECONDS + 1e-9, timeouts)
        self.assertEqual(len(timeouts), 1, 'once the deadline passed, no further address is tried')
        self.assertLessEqual(clock[0], 100.0 + pictures.SECONDS + 1e-9)

    def test_a_slow_lookup_is_waited_for_until_the_deadline_only_and_lookups_are_bounded(self):
        busy, most, release = [0], [0], threading.Event()

        def stuck(*args, **kind):
            busy[0] += 1
            most[0] = max(most[0], busy[0])
            release.wait(10)
            busy[0] -= 1
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]
        with mock.patch('socket.getaddrinfo', stuck):
            started = time.monotonic()
            for _ in range(10):
                with self.assertRaises(pictures.Refused):
                    pictures._public(HOST, 443, pictures._now() + 0.2)
            spent = time.monotonic() - started
            self.assertLessEqual(most[0], pictures.MOST_RESOLVING, 'lookups still busy are bounded')
            release.set()
        self.assertLess(spent, 0.2 * pictures.MOST_RESOLVING + 1.0, 'past the bound a photo is refused at once')
        for _ in range(50):   # the bounded lookups end, and their places come back
            if busy[0] == 0 and pictures._resolving.acquire(blocking=False):
                pictures._resolving.release()
                break
            time.sleep(0.05)
        self.assertEqual(busy[0], 0)


class Trickle:
    """A local plain-TCP host that answers a little at a time for ever: `header` stops in the middle of the header,
    otherwise the header is whole and the body trickles. It notes when the connection was ended."""

    def __init__(self, header):
        self.server = socket.create_server(('127.0.0.1', 0))
        self.port, self.header, self.ended = self.server.getsockname()[1], header, threading.Event()
        threading.Thread(target=self.serve, daemon=True).start()

    through = False   # every slow piece was sent: nothing ended the connection

    def wrap(self, conn):
        return conn

    def serve(self):
        conn, _ = self.server.accept()
        try:
            conn = self.wrap(conn)
        except OSError:   # the client ended it during the handshake
            self.ended.set()
            return
        with conn:
            try:
                conn.recv(65536)
                conn.sendall(b'HTTP/1.1 200 OK\r\n' if self.header else b'HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n')
                for _ in range(200):
                    conn.sendall(b'X-Invented: still coming\r\n' if self.header else b'\xff' * 10)
                    time.sleep(0.05)
                self.through = True
            except OSError:
                pass
            conn.settimeout(3)
            try:
                while conn.recv(1):
                    pass
            except OSError:
                pass
            self.ended.set()


class Trickling(unittest.TestCase):
    def run_against(self, host):
        class Plain(pictures._Connection):   # the very connection, without TLS, to the local host
            def connect(self):
                raw = socket.create_connection(('127.0.0.1', host.port), timeout=pictures._left(self.deadline))
                self.watch = pictures._Watch(raw, self.deadline)
                self.sock = self.wrapped = raw
        with mock.patch.object(pictures, '_Connection', Plain), mock.patch.object(pictures, 'SECONDS', 0.6):
            started = time.monotonic()
            with self.assertRaises(pictures.Refused):
                pictures._download(HOST, '/a.jpg')
            spent = time.monotonic() - started
        self.assertLess(spent, 1.5, f'the deadline held: {spent:.2f} s')
        self.assertTrue(host.ended.wait(3), 'the live connection was ended')

    def test_a_header_that_never_ends(self):
        self.run_against(Trickle(header=True))

    def test_a_body_that_keeps_coming_slowly(self):
        self.run_against(Trickle(header=False))


_TLS = {}


def _tls():
    """A certificate authority made for these tests and a server certificate it signed for HOST, as (CA PEM, server
    context). Trusted only by the contexts the tests make: the system's trust store is never changed."""
    if not _TLS:
        import datetime
        import tempfile
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
        now = datetime.datetime.now(datetime.timezone.utc)
        ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Invented test authority')])
        ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(hours=1))
              .not_valid_after(now + datetime.timedelta(days=1))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
              .sign(ca_key, hashes.SHA256()))
        leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)]))
                .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(hours=1)).not_valid_after(now + datetime.timedelta(days=1))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                .sign(ca_key, hashes.SHA256()))
        folder = tempfile.mkdtemp()
        chain, secret = f'{folder}/chain.pem', f'{folder}/key.pem'
        with open(chain, 'wb') as out:
            out.write(leaf.public_bytes(serialization.Encoding.PEM))
        with open(secret, 'wb') as out:
            out.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(chain, secret)
        _TLS.update(ca=ca.public_bytes(serialization.Encoding.PEM).decode(), server=server)
    return _TLS['ca'], _TLS['server']


def _trusting_the_test_authority():
    """pictures._context with the test authority as its only trust: the chain and the host name are still checked."""
    context = ssl.create_default_context(cadata=_tls()[0])
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class TlsTrickle(Trickle):
    """Trickle over real TLS, with the test certificate for HOST."""

    def __init__(self, header, stall=False):
        self.stall = stall
        super().__init__(header)

    def wrap(self, conn):
        if self.stall:   # never answers the handshake; notes when the client ends the connection
            conn.settimeout(5)
            try:
                while conn.recv(65536):
                    pass
            except OSError:
                pass
            raise OSError('stalled')
        return _tls()[1].wrap_socket(conn, server_side=True)


class Whole(TlsTrickle):
    """A TLS host that answers one small JPEG at once."""

    def serve(self):
        conn, _ = self.server.accept()
        try:
            with self.wrap(conn) as tls:
                tls.recv(65536)
                tls.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\n\xff\xd8\xff\xd9')
        except OSError:
            pass
        self.ended.set()


class Owning(unittest.TestCase):
    """ST-165 R2 (fix-002): the deadline ends the socket that owns the live descriptor. Wrapping in TLS detaches the
    plain socket, so a watch left holding it would end nothing."""

    def pair(self):
        mine, theirs = socket.socketpair()
        self.addCleanup(mine.close)
        self.addCleanup(theirs.close)
        theirs.settimeout(3)
        return mine, theirs

    def wrapped(self, mine):
        wrapped = pictures._context().wrap_socket(mine, server_hostname=HOST, do_handshake_on_connect=False)
        self.addCleanup(wrapped.close)
        self.assertEqual(mine.fileno(), -1, 'the TLS socket took the descriptor over')
        return wrapped

    def test_the_deadline_ends_the_tls_socket_once_it_is_handed_over(self):
        mine, theirs = self.pair()
        watch = pictures._Watch(mine, pictures._now() + 60)
        self.addCleanup(watch.cancel)
        wrapped = self.wrapped(mine)
        watch.hand(wrapped)
        watch.end()
        self.assertTrue(watch.fired)
        self.assertEqual(theirs.recv(1), b'', 'the peer sees the connection closed')
        with self.assertRaises(OSError):
            wrapped.do_handshake()

    def test_a_deadline_that_came_during_wrapping_ends_the_tls_socket_when_handed(self):
        mine, theirs = self.pair()
        watch = pictures._Watch(mine, pictures._now() - 1)   # fires at once, before the wrapping
        self.addCleanup(watch.cancel)
        watch.timer.join(2)
        self.assertTrue(watch.fired)
        wrapped = self.wrapped(mine)
        watch.hand(wrapped)
        self.assertEqual(theirs.recv(1), b'')

    def test_a_cancelled_watch_ends_nothing_later(self):
        mine, theirs = self.pair()
        watch = pictures._Watch(mine, pictures._now() + 0.2)
        wrapped = self.wrapped(mine)
        watch.hand(wrapped)
        watch.cancel()
        watch.end()   # a timer already running when cancelled
        time.sleep(0.4)
        self.assertFalse(watch.fired)
        theirs.settimeout(0.2)
        with self.assertRaises(socket.timeout):
            theirs.recv(1)

    def test_the_real_connection_hands_the_tls_socket_to_its_watch(self):
        host = Whole(header=False)
        local = lambda name, port, deadline: socket.create_connection(('127.0.0.1', host.port), timeout=pictures._left(deadline))
        with mock.patch.object(pictures, '_context', _trusting_the_test_authority), mock.patch.object(pictures, '_public', local):
            connection = pictures._Connection(HOST, pictures._now() + 5)
            try:
                connection.connect()
                self.assertIsInstance(connection.wrapped, ssl.SSLSocket)
                self.assertIs(connection.watch.sock, connection.wrapped, 'the watch holds the live TLS socket')
                self.assertEqual(connection.wrapped.server_hostname, HOST)
            finally:
                connection.watch.cancel()
                connection.close()
                connection.wrapped.close()


class TlsTrickling(unittest.TestCase):
    """ST-165 R2 (fix-002): the one deadline over real TLS, through the very connection, against a local host with a
    test certificate trusted only here. The host must see the connection closed within the interval, not merely the
    client give up afterwards."""

    def run_against(self, host, expected=pictures.Refused):
        local = lambda name, port, deadline: socket.create_connection(('127.0.0.1', host.port), timeout=pictures._left(deadline))
        with mock.patch.object(pictures, '_context', _trusting_the_test_authority), mock.patch.object(pictures, '_public', local), \
                mock.patch.object(pictures, 'SECONDS', 0.6):
            started = time.monotonic()
            with self.assertRaises(expected):
                pictures._download(HOST, '/a.jpg')
            spent = time.monotonic() - started
        self.assertLess(spent, 1.5, f'the deadline held: {spent:.2f} s')
        self.assertTrue(host.ended.wait(1.5), 'the host saw the connection end')
        self.assertFalse(host.through, 'the host was cut off, not finished')

    def test_a_handshake_that_never_comes(self):
        self.run_against(TlsTrickle(header=True, stall=True))

    def test_a_header_that_never_ends(self):
        self.run_against(TlsTrickle(header=True))

    def test_a_body_that_keeps_coming_slowly(self):
        self.run_against(TlsTrickle(header=False))

    def test_a_whole_answer_over_verified_tls(self):
        host = Whole(header=False)
        local = lambda name, port, deadline: socket.create_connection(('127.0.0.1', host.port), timeout=pictures._left(deadline))
        with mock.patch.object(pictures, '_context', _trusting_the_test_authority), mock.patch.object(pictures, '_public', local):
            self.assertEqual(pictures._download(HOST, '/a.jpg'), b'\xff\xd8\xff\xd9')

    def test_a_certificate_for_another_name_or_authority_is_refused(self):
        for name, context in (('images4-b.ravelrycache.com', _trusting_the_test_authority), (HOST, pictures._context)):
            with self.subTest(name=name):
                host = Whole(header=False)
                local = lambda n, port, deadline: socket.create_connection(('127.0.0.1', host.port), timeout=pictures._left(deadline))
                with mock.patch.object(pictures, '_context', context), mock.patch.object(pictures, '_public', local):
                    with self.assertRaises(pictures.Refused):
                        pictures._download(name, '/a.jpg')


if __name__ == '__main__':
    unittest.main()
