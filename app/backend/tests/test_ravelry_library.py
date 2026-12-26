"""ST-169: the guarded download of one PDF of a member's own Ravelry library (app/ravelry/library.py) and the shapes
it reads (client.volumes, client.one_volume, oauth.download_link). Nothing here reaches a network: name lookups are
invented, and the download host is a local TLS host with a certificate from a test authority trusted only here."""
import datetime
import io
import json
import os
import socket
import ssl
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from fastapi import HTTPException

from app.ravelry import client, library, oauth, pictures

HOST = 'downloads.invented.test'
TARGET = '/files/51.pdf?signature=zz-invented-signed-capability'
PDF = b'%PDF-1.4\n% invented library pattern\n' + b'0' * 300 + b'\n%%EOF\n'

_AUTHORITY = {}


def _authority():
    """A certificate authority made for these tests and, for each name asked, a server context with a certificate it
    signed for that name. The system's trust store is never changed."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    if not _AUTHORITY:
        now = datetime.datetime.now(datetime.timezone.utc)
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Invented library test authority')])
        made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(hours=1))
                .not_valid_after(now + datetime.timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .sign(key, hashes.SHA256()))
        _AUTHORITY.update(key=key, name=name, pem=made.public_bytes(serialization.Encoding.PEM).decode(), servers={})

    def server(host):
        if host not in _AUTHORITY['servers']:
            now = datetime.datetime.now(datetime.timezone.utc)
            key = ec.generate_private_key(ec.SECP256R1())
            leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
                    .issuer_name(_AUTHORITY['name']).public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(now - datetime.timedelta(hours=1)).not_valid_after(now + datetime.timedelta(days=1))
                    .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
                    .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                    .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                    .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(_AUTHORITY['key'].public_key()), critical=False)
                    .sign(_AUTHORITY['key'], hashes.SHA256()))
            folder = tempfile.mkdtemp()
            chain, secret = f'{folder}/chain.pem', f'{folder}/key.pem'
            Path(chain).write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
            Path(secret).write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(chain, secret)
            _AUTHORITY['servers'][host] = context
        return _AUTHORITY['servers'][host]
    return _AUTHORITY['pem'], server


def _trusting_the_test_authority():
    """pictures._context with the test authority as its only trust: the chain and the host name are still checked."""
    context = ssl.create_default_context(cadata=_authority()[0])
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class Host:
    """A local TLS host that answers one request: `head` (the status line and headers, without the blank line), then
    the body in `pieces`, `pause` seconds apart, then it closes. It keeps what it was asked."""

    def __init__(self, head, *pieces, pause=0.0, name=HOST):
        self.server = socket.create_server(('127.0.0.1', 0))
        self.port, self.head, self.pieces, self.pause, self.name = self.server.getsockname()[1], head, pieces, pause, name
        self.asked, self.ended = b'', threading.Event()
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        conn, _ = self.server.accept()
        try:
            with _authority()[1](self.name).wrap_socket(conn, server_side=True) as tls:
                self.asked = tls.recv(65536)
                tls.sendall(self.head.encode() + b'\r\n\r\n')
                for piece in self.pieces:
                    tls.sendall(piece)
                    time.sleep(self.pause)
        except OSError:
            pass
        finally:
            self.server.close()
            self.ended.set()


def _answer(body=PDF, kind='application/pdf', length=True, more=''):
    head = 'HTTP/1.1 200 OK\r\nConnection: close'
    if kind is not None:
        head += f'\r\nContent-Type: {kind}'
    if length is True:
        head += f'\r\nContent-Length: {len(body)}'
    elif length is not False:
        head += f'\r\nContent-Length: {length}'
    return head + more


class Downloading(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        for patch in (mock.patch.object(library, 'FOLDER', self.folder), mock.patch.object(pictures, '_context', _trusting_the_test_authority)):
            patch.start()
            self.addCleanup(patch.stop)
        self.part = self.folder / 'invented.part'
        library._heard.clear()

    def fetch(self, host, cancelled=lambda: False, path=TARGET):
        local = lambda name, port, deadline: socket.create_connection(('127.0.0.1', host.port), timeout=pictures._left(deadline))
        with mock.patch.object(pictures, '_public', local):
            library._download(HOST, path, self.part, cancelled)

    def refused(self, host, code=None, **given):
        with self.assertRaises(HTTPException) as caught:
            self.fetch(host, **given)
        self.assertEqual(caught.exception.status_code, 409)
        if code:
            self.assertEqual(caught.exception.detail['code'], code)
        self.assertTrue(host.ended.wait(3), 'the connection was ended')
        return caught.exception.detail

    def test_a_whole_pdf_is_written_for_this_server_alone(self):
        host = Host(_answer(), PDF)
        self.fetch(host)
        self.assertEqual(self.part.read_bytes(), PDF)
        if os.name == 'posix':
            self.assertEqual(self.part.stat().st_mode & 0o777, 0o600)
        line, *headers = host.asked.decode().split('\r\n')
        self.assertEqual(line, f'GET {TARGET} HTTP/1.1')
        self.assertIn(f'Host: {HOST}', headers)
        self.assertIn('Accept: application/pdf', headers)
        self.assertFalse(any(header.lower().startswith(('authorization', 'cookie')) for header in headers), 'no credential goes to the file host')

    def test_a_pdf_without_a_length_is_read_to_its_end(self):
        host = Host(_answer(length=False), PDF[:100], PDF[100:])
        self.fetch(host)
        self.assertEqual(self.part.read_bytes(), PDF)

    def test_a_redirect_is_not_followed_and_names_its_host_alone(self):
        host = Host('HTTP/1.1 302 Found\r\nLocation: https://cdn.elsewhere.invented/x.pdf?signature=zz-other-capability\r\nContent-Length: 0')
        with self.assertLogs('app.ravelry.library', 'WARNING') as heard:
            self.refused(host, 'ravelry_download_refused')
        self.assertEqual(len(heard.output), 1)
        self.assertIn('cdn.elsewhere.invented', heard.output[0])
        self.assertNotIn('signature', heard.output[0])
        self.assertNotIn('x.pdf', heard.output[0])
        self.assertFalse(self.part.exists())

    def test_a_redirect_to_an_unreadable_place_names_no_host(self):
        host = Host('HTTP/1.1 307 Temporary Redirect\r\nLocation: https://[not-a-host/zz-capability\r\nContent-Length: 0')
        with self.assertLogs('app.ravelry.library', 'WARNING') as heard:
            self.refused(host, 'ravelry_download_refused')
        self.assertNotIn('zz-capability', heard.output[0])

    def test_refusals_and_trouble_of_the_host(self):
        for status, code in ((401, 'ravelry_download_refused'), (403, 'ravelry_download_refused'), (404, 'ravelry_download_refused'),
                             (410, 'ravelry_download_refused'), (429, 'ravelry_unavailable'), (500, 'ravelry_unavailable'), (204, 'ravelry_unavailable')):
            with self.subTest(status=status):
                self.refused(Host(f'HTTP/1.1 {status} Invented\r\nContent-Length: 0'), code)
                self.assertFalse(self.part.exists())

    def test_only_a_pdf_is_taken(self):
        for kind in ('text/html', 'application/octet-stream', 'application/x-pdf', '', None):
            with self.subTest(kind=kind):
                self.refused(Host(_answer(kind=kind), PDF), 'ravelry_download_invalid')
                self.assertFalse(self.part.exists())
        self.fetch(Host(_answer(kind='Application/PDF; charset=binary'), PDF))
        self.assertEqual(self.part.read_bytes(), PDF)

    def test_bytes_that_are_no_pdf(self):
        self.refused(Host(_answer(b'<html>not a pdf</html>'), b'<html>not a pdf</html>'), 'ravelry_download_invalid')

    def test_an_encoded_answer(self):
        self.refused(Host(_answer(more='\r\nContent-Encoding: gzip'), PDF), 'ravelry_download_invalid')

    def test_too_large_said_or_sent(self):
        with mock.patch.object(library, 'MAX_PDF_BYTES', 200):
            self.refused(Host(_answer(length=201), PDF), 'ravelry_download_too_large')
            self.refused(Host(_answer(length='12x'), PDF), 'ravelry_download_too_large')
            self.refused(Host(_answer(length=False), PDF), 'ravelry_download_too_large')

    def test_an_answer_shorter_than_it_said(self):
        self.refused(Host(_answer(length=len(PDF) + 50), PDF), 'ravelry_unavailable')

    def test_one_deadline_for_all_of_it(self):
        with mock.patch.object(library, 'SECONDS', 0.6), mock.patch.object(library, 'CHUNK', 16):
            started = time.monotonic()
            self.refused(Host(_answer(length=False), *[PDF[i:i + 8] for i in range(0, len(PDF), 8)], pause=0.05))
            self.assertLess(time.monotonic() - started, 1.6)

    def test_cancelled_while_it_comes(self):
        asked = []

        def cancelled():
            asked.append(1)
            return len(asked) > 2
        with mock.patch.object(library, 'CHUNK', 32):
            self.refused(Host(_answer(), PDF[:64], PDF[64:], pause=0.05), 'ravelry_import_cancelled', cancelled=cancelled)

    def test_a_certificate_for_another_name(self):
        self.refused(Host(_answer(), PDF, name='other.invented.test'), 'ravelry_unavailable')
        self.assertFalse(self.part.exists())

    def test_a_file_already_on_its_way(self):
        self.part.write_bytes(b'')
        self.refused(Host(_answer(), PDF), 'ravelry_import_running')


class Addresses(unittest.TestCase):
    def setUp(self):
        library._heard.clear()

    def test_only_a_reviewed_https_host(self):
        with mock.patch.object(library, 'DOWNLOAD_HOSTS', frozenset({HOST})):
            self.assertEqual(library._usable(f'https://{HOST}{TARGET}'), (HOST, TARGET))
            self.assertEqual(library._usable(f'https://{HOST.upper()}:443/files/51.pdf'), (HOST, '/files/51.pdf'))
            for url in (f'http://{HOST}{TARGET}', f'https://{HOST}:8443{TARGET}', f'https://someone@{HOST}{TARGET}',
                        f'https://{HOST}{TARGET}#part', f'https://{HOST}', f'https://{HOST}:x/a.pdf', 'https:///a.pdf', 'not an address'):
                with self.subTest(url=url), self.assertRaises(HTTPException) as caught:
                    library._usable(url)
                self.assertEqual(caught.exception.detail['code'], 'ravelry_response_invalid')

    def test_an_unreviewed_host_is_named_once_and_its_address_never(self):
        with mock.patch.object(library, 'DOWNLOAD_HOSTS', frozenset({HOST})), self.assertLogs('app.ravelry.library', 'WARNING') as heard:
            for _ in range(2):
                with self.assertRaises(HTTPException) as caught:
                    library._usable('https://files.unreviewed.invented/51.pdf?signature=zz-capability')
                self.assertEqual(caught.exception.detail['code'], 'ravelry_download_host_unreviewed')
        self.assertEqual(len(heard.output), 1)
        self.assertIn('files.unreviewed.invented', heard.output[0])
        self.assertNotIn('signature', heard.output[0])

    def test_the_reviewed_list_is_names_alone(self):
        self.assertIsInstance(library.DOWNLOAD_HOSTS, frozenset)
        for name in library.DOWNLOAD_HOSTS:
            self.assertRegex(name, r'^[a-z0-9.-]+$')
        self.assertEqual(library.TYPES, ('application/pdf',), 'another type only from evidence')

    def test_the_one_reviewed_ravelry_host_exactly(self):
        # The host a member's deliberate import named, reviewed as it is: no suffix, neighbour or look-alike, and the
        # same rules for its address as for any other reviewed host.
        self.assertEqual(library.DOWNLOAD_HOSTS, frozenset({'pdf.ravelrycache.com'}))
        self.assertEqual(library._usable('https://pdf.ravelrycache.com/invented/51.pdf?invented=1'), ('pdf.ravelrycache.com', '/invented/51.pdf?invented=1'))
        self.assertEqual(library._usable('https://PDF.ravelrycache.com:443/invented/51.pdf'), ('pdf.ravelrycache.com', '/invented/51.pdf'))
        with self.assertLogs('app.ravelry.library', 'WARNING'):
            for host in ('ravelrycache.com', 'images4-a.ravelrycache.com', 'x.pdf.ravelrycache.com', 'pdf.ravelrycache.com.invented',
                         'pdf-ravelrycache.com', 'pdf.ravelrycache.co', 'www.ravelry.com', 'api.ravelry.com'):
                with self.subTest(host=host), self.assertRaises(HTTPException) as caught:
                    library._usable(f'https://{host}/invented/51.pdf')
                self.assertEqual(caught.exception.detail['code'], 'ravelry_download_host_unreviewed')
        for url in ('http://pdf.ravelrycache.com/invented/51.pdf', 'https://pdf.ravelrycache.com:8443/invented/51.pdf',
                    'https://someone@pdf.ravelrycache.com/invented/51.pdf', 'https://pdf.ravelrycache.com/invented/51.pdf#part',
                    'https://pdf.ravelrycache.com.:443/invented/51.pdf'):
            with self.subTest(url=url), self.assertRaises(HTTPException) as caught:
                library._usable(url)
            self.assertIn(caught.exception.detail['code'], ('ravelry_response_invalid', 'ravelry_download_host_unreviewed'))


def _volume_row(**more):
    return {'id': 41, 'title': 'Invented hat volume', 'author_name': 'Invented designer', 'pattern_id': 9, 'has_downloads': True,
            'notes': 'Invented seller notes', 'ravelry_download_url': 'https://www.ravelry.com/dl/zz', 'price': 5, **more}


class Shapes(unittest.TestCase):
    def test_a_library_page(self):
        data = {'volumes': [_volume_row(), _volume_row(), _volume_row(id=42, title=None, has_downloads='yes')],
                'paginator': {'page': 1, 'page_count': 3, 'results': 70}}
        page = client.volumes(data)
        self.assertEqual([item['id'] for item in page['items']], [41, 42])
        self.assertEqual(page['items'][0], {'id': 41, 'name': 'Invented hat volume', 'credit': 'Invented designer', 'pattern_id': 9, 'files': True})
        self.assertEqual((page['items'][1]['name'], page['items'][1]['files']), ('42', None))
        self.assertEqual((page['page'], page['pages'], page['total']), (1, 3, 70))
        for bad in (None, {}, {'volumes': {}, 'paginator': {}}, {'volumes': [], 'paginator': None}, {'volumes': [{'id': 'x'}], 'paginator': {}},
                    {'volumes': [_volume_row()] * (client.MOST_LIBRARY_PAGE + 1), 'paginator': {}}):
            with self.subTest(bad=str(bad)[:60]), self.assertRaises(client.Unavailable):
                client.volumes(bad)

    def test_a_volume_without_a_first_photo_is_shown_with_its_own_picture(self):
        """ST-197: a PDF in a library may come with no first_photo; its own picture, on a reviewed host, is its cover."""
        own = 'https://images4-f.ravelrycache.com/uploads/invented/small.jpg'
        rows = [_volume_row(id=41, small_image_url=own, cover_image_url='https://images.invented/big.jpg'),   # not reviewed
                _volume_row(id=42, square_image_url='https://images4-f.ravelrycache.com/uploads/invented/square.jpg', small_image_url=own,
                            cover_image_url='https://images4-a.ravelrycache.com/uploads/invented/cover.jpg'),
                _volume_row(id=43, first_photo={'id': 7, 'medium_url': 'https://images4-d.ravelrycache.com/uploads/invented/m.jpg'}, small_image_url=own),
                _volume_row(id=44, small_image_url='http://images4-f.ravelrycache.com/uploads/invented/small.jpg'),
                # ST-198: a photo of its own in the smaller sizes alone is its cover too, at the largest that can be had.
                _volume_row(id=45, first_photo={'id': 8, 'medium_url': 'http://images4-g.ravelrycache.com/uploads/invented/m.jpg',
                                                'square_url': 'https://images4-g.ravelrycache.com/uploads/invented/q.jpg',
                                                'small_url': 'https://images4-g.ravelrycache.com/uploads/invented/s.jpg'})]
        rows[0]['image_count'] = 0   # not a picture
        self.addCleanup(setattr, client, '_told_pictures', client._told_pictures)
        client._told_pictures = False
        with self.assertLogs('app.ravelry.client', 'WARNING') as told:
            items = client.volumes({'volumes': rows, 'paginator': {'page': 1, 'page_count': 1, 'results': 5}})['items']
            client.volumes({'volumes': rows, 'paginator': {'page': 1, 'page_count': 1, 'results': 5}})
        self.assertEqual([item.get('cover') for item in items], [
            {'id': 41, 'url': own, 'credit': '', 'ratio': None},
            {'id': 42, 'url': own, 'credit': '', 'ratio': None},   # the small one first
            {'id': 7, 'url': 'https://images4-d.ravelrycache.com/uploads/invented/m.jpg', 'credit': '', 'ratio': None},
            None,
            {'id': 8, 'url': 'https://images4-g.ravelrycache.com/uploads/invented/s.jpg', 'credit': '', 'ratio': None}])
        self.assertEqual(told.output, ['WARNING:app.ravelry.client:A Ravelry library page: picture fields '
                                       'cover_image_url (host images.invented x1, usable x1), first_photo (usable x2), '
                                       'first_photo.medium_url (http x1, usable x1), first_photo.small_url (usable x1), '
                                       'first_photo.square_url (usable x1), small_image_url (http x1, usable x3), '
                                       'square_image_url (usable x1)'], 'names and reasons only, once')
        self.assertNotIn('uploads', ''.join(told.output), 'never an address')

    def test_a_library_photo_without_its_own_number(self):
        """ST-199: as a real library page had it, a PDF's own photo with every address usable but no number of its own
        is its cover under the volume's own number. A copy: the row stays as Ravelry gave it, and the note says why the
        photo itself was not taken, by shape only. Its own valid number is kept; Pattern and Activity photos still need one."""
        import copy
        big = 'https://images4-b.ravelrycache.com/uploads/invented/m2.jpg'
        sizes = {'medium2_url': big, 'small_url': 'https://images4-b.ravelrycache.com/uploads/invented/s.jpg',
                 'thumbnail_url': 'https://images4-b.ravelrycache.com/uploads/invented/t.jpg'}
        rows = [_volume_row(id=51, first_photo={**sizes, 'copyright_holder': ' Invented\u0000 holder ', 'aspect_ratio': 9.5},
                            small_image_url='http://images4-b.ravelrycache.com/uploads/invented/own.jpg'),
                _volume_row(id=52, first_photo={**sizes, 'id': 'invented-photo-number'}),
                _volume_row(id=53, first_photo={**sizes, 'id': True}),
                _volume_row(id=54, first_photo={**sizes, 'id': 0}),
                _volume_row(id=55, first_photo={**sizes, 'id': 2**53}),
                _volume_row(id=56, first_photo={**sizes, 'id': None}),
                _volume_row(id=57, first_photo={**sizes, 'id': 12}),                                     # its own number
                _volume_row(id=58, first_photo={'id': 13, 'medium_url': 'http://images4-b.ravelrycache.com/uploads/invented/m.jpg'}),
                _volume_row(id=59, first_photo={'medium_url': 'http://images4-b.ravelrycache.com/uploads/invented/m.jpg'}),
                _volume_row(id=60, first_photo={'medium_url': 'https://images.invented/uploads/m.jpg'}),
                _volume_row(id=61, first_photo={'copyright_holder': 'Invented'})]
        given = copy.deepcopy(rows)
        self.addCleanup(setattr, client, '_told_pictures', client._told_pictures)
        client._told_pictures = False
        with self.assertLogs('app.ravelry.client', 'WARNING') as told:
            items = client.volumes({'volumes': rows, 'paginator': {'page': 1, 'page_count': 1, 'results': 11}})['items']
        self.assertEqual(rows, given, 'the row Ravelry gave is not changed')
        self.assertEqual(items[0]['cover'], {'id': 51, 'url': big, 'credit': 'Invented holder', 'ratio': client.COVER_RATIOS[1]})
        self.assertEqual([item.get('cover', {}).get('id') for item in items], [51, 52, 53, 54, 55, 56, 12, None, None, None, None])
        self.assertTrue(all(item['cover']['url'] == big for item in items[:7]), 'the largest size first')
        # Four reasons a field at most, the first ones met: so the line stays short.
        self.assertEqual(told.output, ['WARNING:app.ravelry.client:A Ravelry library page: picture fields '
                                       'first_photo (no photo id x1, photo id bool x1, photo id out of range x2, photo id str x1), '
                                       'first_photo.medium2_url (usable x7), first_photo.medium_url (host images.invented x1, http x2), '
                                       'first_photo.small_url (usable x7), first_photo.thumbnail_url (usable x7), small_image_url (http x1)'])
        for photo, why in (({**sizes}, 'no photo id'), ({**sizes, 'id': None}, 'photo id NoneType'), ({**sizes, 'id': 1.0}, 'photo id float'),
                           ({**sizes, 'id': 12}, 'usable'), (rows[7]['first_photo'], 'not usable'), (rows[8]['first_photo'], 'not usable'),
                           (rows[9]['first_photo'], 'not usable'), (rows[10]['first_photo'], 'not usable')):
            with self.subTest(why=why):
                self.assertEqual(client._photo_why(photo), why)
        for secret in ('uploads', 'invented-photo-number', '9007199254740992'):
            self.assertNotIn(secret, ''.join(told.output), 'never an address or a number')
        # Elsewhere a photo still needs a number of its own.
        for photo in ({**sizes}, {**sizes, 'id': '12'}, {**sizes, 'id': True}):
            with self.subTest(photo=str(photo.get('id'))):
                self.assertIsNone(client.cover(photo))
                self.assertIsNone(client.cover(photo, client.VOLUME_PHOTO_SIZES))
        self.assertIsNone(client._numberless({**sizes, 'id': 12}, 51), 'a valid number of its own is its own')
        self.assertEqual(library._list_parts('invented_name', 1), ('library pdf 4', 'invented_name', 1, client.LIBRARY_PAGE),
                         'a page kept before, without these covers, is never read again')

    def test_why_an_address_is_not_taken(self):
        """ST-198: the reason in a word or two, never the address; a host's name only when it is off the list."""
        from app.ravelry import pictures
        for value, reason in (('https://images4-g.ravelrycache.com/a.jpg', ''), ('http://images4-g.ravelrycache.com/a.jpg', 'http'),
                              ('/uploads/a.jpg', 'no scheme'), ('//images4-g.ravelrycache.com/a.jpg', 'no scheme'),
                              ('https://images.invented/a.jpg', 'host images.invented'), ('https://images4-g.ravelrycache.com:8443/a.jpg', 'port'),
                              ('https://images4-g.ravelrycache.com/a b.jpg', 'spaces or controls'), ('x' * 3000, 'too long'),
                              ('gopher://images4-g.ravelrycache.com/a', 'other scheme'), (7, 'not text'), ('https://[::1', 'unreadable'),
                              ('', 'empty'), (f"https://{'a' * 61}.invented/a.jpg", 'host (unreadable)')):
            with self.subTest(value=str(value)[:40]):
                self.assertEqual(pictures.why(value), reason)

    def test_a_volumes_files(self):
        from app.core.foundation import MAX_PDF_BYTES
        files = [{'product_attachment_id': 51, 'filename': '../hat?.pdf', 'bytes': 1000, 'content_type': 'application/pdf', 'language_code': 'en',
                  'ravelry_download_url': 'https://www.ravelry.com/dl/zz', 'thumbnail_url': 'https://images.invented/t.jpg'},
                 {'product_attachment_id': 51, 'filename': 'again.pdf', 'content_type': 'application/pdf'},
                 {'product_attachment_id': 52, 'filename': 'big.pdf', 'bytes': MAX_PDF_BYTES + 1, 'content_type': 'application/pdf'},
                 {'product_attachment_id': 53, 'filename': 'chart.png', 'content_type': 'image/png', 'language_code': 'not a code!'},
                 {'product_attachment_id': 54, 'content_type': 'application/pdf'},
                 {'filename': 'no number.pdf'}, 'not a row']
        answer = client.one_volume({'volume': _volume_row(volume_attachments=files)}, 41)['volume']
        self.assertNotIn('notes', json.dumps(answer))
        self.assertNotIn('ravelry.com/dl', json.dumps(answer))
        self.assertNotIn('thumbnail', json.dumps(answer))
        self.assertEqual([(item['id'], item['name'], item['pdf'], item['importable']) for item in answer['attachments']],
                         [(51, '_hat_.pdf', True, True), (52, 'big.pdf', True, False), (53, 'chart.png', False, False), (54, 'pattern.pdf', True, True)])
        self.assertEqual([item['language'] for item in answer['attachments']], ['en', '', '', ''])
        self.assertEqual(client.one_volume({'volume': _volume_row(volume_attachments=None)}, 41)['volume']['attachments'], [])
        for bad, asked in (({'volume': _volume_row()}, 42), ({'volume': _volume_row(id='41')}, '41'), ({'volume': _volume_row(volume_attachments={})}, 41),
                           ({}, 41), (None, 41)):
            with self.subTest(bad=str(bad)[:60]), self.assertRaises(client.Unavailable):
                client.one_volume(bad, asked)


class Answer(io.BytesIO):
    status = 200


class Opener:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def open(self, request, timeout=None):
        self.asked.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return Answer(self.answer)


class DownloadLinks(unittest.TestCase):
    def ask(self, answer, attachment=51):
        opener = Opener(answer)
        with mock.patch.object(oauth, 'build_opener', lambda *handlers: opener):
            return oauth.download_link('invented-access-token', attachment), opener.asked

    def test_one_link_asked_for_with_the_members_token(self):
        url = f'https://{HOST}{TARGET}'
        found, asked = self.ask(json.dumps({'download_link': {'url': url, 'expires_at': '2026-12-23T12:00:00Z', 'activated_at': None}}).encode())
        self.assertEqual(found, url)
        self.assertEqual(len(asked), 1)
        self.assertEqual((asked[0].get_method(), asked[0].full_url), ('POST', oauth.DOWNLOAD_LINK.format(51)))
        self.assertEqual(asked[0].get_header('Authorization'), 'Bearer invented-access-token')
        self.assertEqual(asked[0].data, b'')

    def test_answers_that_are_no_link(self):
        for body in (b'{}', b'[]', b'not json', json.dumps({'download_link': {'url': ''}}).encode(),
                     json.dumps({'download_link': {'url': 'https://a.invented/' + 'x' * oauth.MOST_URL}}).encode(),
                     json.dumps({'download_link': {'url': 'https://a.invented/a b.pdf'}}).encode(),
                     json.dumps({'download_link': {'url': 'https://a.invented/é.pdf'}}).encode(),
                     json.dumps({'download_link': {'url': 'https://a.invented/\n.pdf'}}).encode(),
                     b'{"download_link": {"url": "https://a.invented/a.pdf"}, "x": "' + b'y' * oauth.MOST_LINK + b'"}'):
            with self.subTest(body=body[:50]), self.assertRaises(oauth.Failed) as caught:
                self.ask(body)
            self.assertEqual(caught.exception.code, 'ravelry_response_invalid')

    def test_refusals(self):
        for status, code, finished in ((404, 'ravelry_download_refused', False), (401, 'ravelry_authorization_refused', True),
                                       (403, 'ravelry_authorization_refused', True), (429, 'ravelry_rate_limited', False),
                                       (500, 'ravelry_unavailable', False)):
            with self.subTest(status=status), self.assertRaises(oauth.Failed) as caught:
                self.ask(HTTPError(oauth.DOWNLOAD_LINK.format(51), status, 'refused', {}, io.BytesIO(b'')))
            self.assertEqual((caught.exception.code, caught.exception.finished), (code, finished))
        for attachment in (0, -1, '51', True, 2**53):
            with self.subTest(attachment=attachment), self.assertRaises(ValueError):
                self.ask(b'{}', attachment)

    def test_what_a_purpose_asks_for_and_is_given(self):
        self.assertEqual(oauth.SCOPES, {'normal': ('offline_access',), 'library-pdf': ('offline_access', 'library-pdf')})
        self.assertTrue(oauth.granted('', 'library-pdf'))
        self.assertTrue(oauth.granted('offline_access library-pdf', 'library-pdf'))
        self.assertFalse(oauth.granted('offline_access', 'library-pdf'))
        self.assertFalse(oauth.granted('offline_access library-pdf-extra', 'library-pdf'))
        self.assertTrue(oauth.granted('offline_access', 'normal'))
        for purpose in ('normal', 'library-pdf'):
            address, _verifier = oauth.begin('invented-client', 'https://stitch.invented/callback', 'invented-state', purpose)
            self.assertNotIn('patternstore', address)
            self.assertNotIn('profile-write', address)


if __name__ == '__main__':
    unittest.main()
