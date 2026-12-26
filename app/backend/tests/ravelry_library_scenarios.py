"""ST-169: a member's own Ravelry library PDFs and importing one, through the API.

Run by test_ravelry_connections.py in a fresh process. Ravelry is never asked: `Library` is the invented Ravelry of
ravelry_content_scenarios.py, which also answers a member's library search, a volume's details and the request for a
download address. The download itself goes through library._download, whose transport is tested on its own over real
TLS (test_ravelry_library.py); here an invented one writes what the invented host would send."""
import io
import json
import secrets as random
import sqlite3
import threading
import time
import unittest
import zipfile
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.backups import archive
from app.core.database import database
from app.core.paths import DATA_DIR
from app.main import app
from app.ravelry import client, connections, library, oauth, origins
from app.recipes import files as library_files
from ravelry_connection_scenarios import CLIENT, CONNECTION, PRIVATE, SECRET, Answer, Helpers
from ravelry_content_scenarios import Provider
from project_scenarios import new_id
from test_stitch_foundation import tiny_pdf

LIBRARY = '/api/integrations/ravelry/library'
IMPORTS = LIBRARY + '/imports'
HOST = 'downloads.invented.test'
PERSONS = {'invented_ravelry_ana': 1000, 'invented_other_ravelry': 5000, 'invented_ravelry_ben': 7000}


class Library(Provider):
    """`link` answers the download-address request: 200 or an HTTP status (a list: one for each request in turn).
    `scope` is what a token answer says it allows; None: what was asked for. `hold` is (what, entered, release): a
    library page ('library') or a volume ('volume') is answered only once `release` is set, and says when it is asked."""

    def __init__(self):
        super().__init__()
        self.link, self.scope, self.links, self.signed, self.renewal_for_pdf, self.hold = 200, None, [], [], True, None
        self.numberless = False   # ST-199: as a real library page had it, the first PDF's own photo comes without its id

    def approve(self, address, who=None):
        code, state = super().approve(address, who)
        self.codes[code]['who'] = dict(self.codes[code]['who'], _scope=self.codes[code]['scope'] if self.scope is None else self.scope)
        return code, state

    def tokens(self, who, renewal=True):
        pdf = 'library-pdf' in who.get('_scope', '').split()
        answer = super().tokens(who, renewal and (self.renewal_for_pdf or not pdf))
        body = json.loads(answer.getvalue())
        body['scope'] = who.get('_scope') or 'offline_access'
        return Answer(json.dumps(body).encode())

    def answer(self, request):
        parts = urlsplit(request.full_url)
        if parts.path.endswith('/generate_download_link.json'):
            return self.download_link(request, parts)
        if '/library/search.json' in parts.path:
            return self.library_page(request, parts)
        if parts.path.startswith('/volumes/'):
            return self.volume(request, parts)
        return super().answer(request)

    def held(self, what):
        if self.hold and self.hold[0] == what:
            self.hold[1].set()
            assert self.hold[2].wait(10), 'released'

    def whose(self, request):
        token = (request.get_header('Authorization') or '').removeprefix('Bearer ')
        return self.access.get(token), token

    def library_page(self, request, parts):
        who, token = self.whose(request)
        owner = parts.path.split('/')[2]
        self.held('library')
        self.searches.append((who['username'] if who else None, parts.path))
        if who is None or token == self.refuse_once:
            self.refuse_once = None
            raise HTTPError(request.full_url, 401, 'refused', {}, None)
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        assert query == {'type': 'pdf', 'sort': 'added', 'page': query['page'], 'page_size': '24'}, query
        assert owner == who['username'], 'only one\'s own library'
        page, first = int(query['page']), PERSONS.get(owner, 9000)
        body = {'volumes': [{'id': first + page * 10 + n, 'title': f'{owner} pattern {page}{n}', 'author_name': 'Invented designer',
                             'pattern_id': first + page * 10 + n, 'has_downloads': True, 'patterns_count': 1,
                             'cover_image_url': f'https://example.test/{PRIVATE}.jpg', 'notes': PRIVATE,
                             'first_photo': {'id': first + page * 10 + n, 'aspect_ratio': 1.0,
                                             'medium_url': f'https://images4-f.ravelrycache.com/uploads/invented/v{page}{n}.jpg'}}
                            for n in (1, 2)],
                'paginator': {'page': page, 'page_count': 2, 'results': 4}}
        if self.numberless:
            del body['volumes'][0]['first_photo']['id']
            body['volumes'][1]['first_photo']['id'] += 500   # a number of its own, unlike its volume's
        answer = Answer(json.dumps(body).encode())
        answer.headers = {'Content-Type': 'application/json', 'Cache-Control': self.cache_control, 'ETag': f'"{owner}-{page}"'}
        return answer

    def volume(self, request, parts):
        who, _token = self.whose(request)
        self.held('volume')
        self.searches.append((who['username'] if who else None, parts.path))
        if who is None:
            raise HTTPError(request.full_url, 401, 'refused', {}, None)
        number = int(parts.path.split('/')[2].removesuffix('.json'))
        # Like Ravelry, this documents no owner: any volume number is answered, whoever asks.
        body = {'volume': {'id': number, 'title': f'Volume {number}', 'author_name': 'Invented designer', 'pattern_id': number,
                           'notes': PRIVATE, 'notes_html': PRIVATE, 'unapplied_updates': [{'x': PRIVATE}],
                           'volume_attachments': [
                               {'product_attachment_id': number * 10 + 1, 'filename': 'Invented hat.pdf', 'bytes': 2048,
                                'content_type': 'application/pdf', 'language_code': 'en', 'notes': PRIVATE,
                                'ravelry_download_url': f'https://www.ravelry.com/dl/{PRIVATE}',
                                'thumbnail_url': f'https://example.test/{PRIVATE}.png'},
                               {'product_attachment_id': number * 10 + 2, 'filename': 'charts.zip', 'bytes': 4096,
                                'content_type': 'application/zip', 'language_code': None,
                                'ravelry_download_url': f'https://www.ravelry.com/dl/{PRIVATE}'},
                               {'product_attachment_id': number * 10 + 3, 'filename': '../../big.pdf', 'bytes': 60 * 1024 * 1024,
                                'content_type': 'application/pdf', 'language_code': 'de'}]}}
        answer = Answer(json.dumps(body).encode())
        answer.headers = {'Content-Type': 'application/json', 'Cache-Control': self.cache_control}
        return answer

    def download_link(self, request, parts):
        who, token = self.whose(request)
        assert request.get_method() == 'POST', request.get_method()
        status = self.link.pop(0) if isinstance(self.link, list) else self.link
        self.links.append((who['username'] if who else None, parts.path, status))
        if who is None:
            raise HTTPError(request.full_url, 401, 'refused', {}, None)
        if 'library-pdf' not in who.get('_scope', '').split():
            raise HTTPError(request.full_url, 403, 'refused', {}, None)
        if status != 200:
            raise HTTPError(request.full_url, status, 'refused', {'Retry-After': '120'} if status == 429 else {}, None)
        signed = f'https://{HOST}/files/{parts.path.split("/")[2]}.pdf?signature=zz-signed-{random.token_hex(8)}'
        self.signed.append(signed)
        return Answer(json.dumps({'download_link': {'url': signed, 'expires_at': '2026/12/24 10:00:00 +0000', 'activated_at': None}}).encode())

    def everything(self):
        return [*super().everything(), *self.signed]


class Scenarios(Helpers):
    """As ravelry_content_scenarios.Content sets up, with this invented Ravelry; that module's own scenarios run apart."""

    def setUp(self):
        super().setUp()
        self.ravelry = Library()
        for module in (oauth, client):
            patch = mock.patch.object(module, 'build_opener', lambda *handlers: self.ravelry)
            patch.start()
            self.addCleanup(patch.stop)
        hosts = mock.patch.object(library, 'DOWNLOAD_HOSTS', frozenset({HOST}))
        hosts.start()
        self.addCleanup(hosts.stop)
        self.sent, self.during, self.body = [], None, None   # what the invented host was asked; run inside it; what it sends
        fetch = mock.patch.object(library, '_download', self.download)
        fetch.start()
        self.addCleanup(fetch.stop)
        with database(write=True) as conn:
            for table in ('ravelry_library_imports', 'import_queue', 'ravelry_member_cache', 'ravelry_member_waits'):
                conn.execute(f'DELETE FROM {table}')

    def download(self, host, target, part, cancelled):
        """The invented download host: what library._download would have written, or its refusal."""
        self.sent.append((host, target))
        if self.during:
            action, self.during = self.during, None
            action()
        if cancelled():
            library._refused('ravelry_import_cancelled')
        library.FOLDER.mkdir(parents=True, exist_ok=True)
        part.write_bytes(self.body if self.body is not None else tiny_pdf('Invented library hat'))

    # helpers
    def connect_pdf(self, who=None, as_=None):
        address = self.ok(self.keep((who or self.ana).post('/api/integrations/ravelry/connect', json={'purpose': 'library-pdf'})))['address']
        code, state = self.ravelry.approve(address, as_)
        return self.back(who, code=code, state=state)

    def both(self, who=None, as_=None):
        self.ready()
        self.assertEqual(self.connect(who, as_), 'connected')
        self.assertEqual(self.connect_pdf(who, as_), 'pdf_allowed')

    def rows(self, user=None):
        with database() as conn:
            return {row['purpose']: dict(row) for row in conn.execute('SELECT * FROM ravelry_connections WHERE user_id=?',
                                                                       (user or self.ana_user['id'],))}

    def first_volume(self, who=None):
        listed = self.ok(self.keep((who or self.ana).get(LIBRARY)))
        return listed['items'][0]

    def start_import(self, op_id=None, page=1, volume_id=None, attachment_id=None, who=None):
        volume_id = volume_id or self.first_volume(who)['id']
        body = {'op_id': op_id or 'op-' + random.token_hex(6), 'page': page, 'volume_id': volume_id,
                'attachment_id': attachment_id or volume_id * 10 + 1}
        return self.keep((who or self.ana).post(IMPORTS, json=body))

    def ledger(self):
        with database() as conn:
            return [dict(row) for row in conn.execute('SELECT * FROM ravelry_library_imports ORDER BY created_at')]

    def waiting(self, who=None):
        return self.ok((who or self.ana).get('/api/import/queue'))['items']

    def kept(self):
        """What a failed import must not add: origins, live patterns and their folders."""
        with database() as conn:
            counts = [conn.execute(query).fetchone()[0] for query in
                      ('SELECT COUNT(*) FROM pattern_provider_origins', "SELECT COUNT(*) FROM recipes WHERE file_type<>'deleted'")]
        folder = DATA_DIR / 'recipes'
        return counts, sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []

    def no_leftovers(self):
        self.assertEqual(list(library.FOLDER.glob('*.part')) if library.FOLDER.is_dir() else [], [])

    # scenarios
    def test_pdf_downloads_are_a_separate_permission_for_the_same_person(self):
        self.ready()
        self.refused(self.ben.post('/api/integrations/ravelry/connect', json={'purpose': 'library-pdf'}), 409, 'ravelry_not_connected')
        self.refused(self.ana.post('/api/integrations/ravelry/connect', json={'purpose': 'patternstore-pdf'}), 400, 'invalid_request')
        self.refused(self.ana.post('/api/integrations/ravelry/connect', json={'purpose': 'library-pdf', 'more': 1}), 400, 'invalid_request')
        self.assertEqual(self.connect(), 'connected')
        normal = self.rows()['normal']
        self.assertEqual(self.status()['pdf'], {'connected': False, 'reconnect': False})
        address = self.ok(self.ana.post('/api/integrations/ravelry/connect', json={'purpose': 'library-pdf'}))['address']
        code, state = self.ravelry.approve(address)
        self.assertEqual(self.ravelry.codes[code]['scope'], 'offline_access library-pdf')
        self.assertEqual(self.ravelry.codes[code]['code_challenge_method'], 'S256')
        self.assertEqual(self.back(code=code, state=state), 'pdf_allowed')
        rows = self.rows()
        self.assertEqual(rows['normal'], normal, 'the ordinary connection is untouched')
        self.assertEqual((rows['library-pdf']['ravelry_user_id'], rows['library-pdf']['status'], rows['library-pdf']['scope']),
                         (4242, 'connected', 'offline_access library-pdf'))
        self.assertNotEqual(rows['library-pdf']['connection_id'], normal['connection_id'])
        self.assertEqual(self.status()['pdf'], {'connected': True, 'reconnect': False})
        # Another Ravelry person, or an answer that does not allow PDFs, stores nothing and keeps what was there.
        self.assertEqual(self.connect_pdf(as_={'id': 5151, 'username': 'invented_other_ravelry'}), 'other_account')
        self.ravelry.scope = 'offline_access'
        self.assertEqual(self.connect_pdf(), 'pdf_not_granted')
        self.ravelry.scope = None
        self.assertEqual(self.rows(), rows)
        # Removing PDF downloads keeps the ordinary connection; a new ordinary connection removes the PDF permission.
        self.assertEqual(self.ok(self.keep(self.ana.delete(CONNECTION + '/pdf')))['pdf'], {'connected': False, 'reconnect': False})
        self.assertEqual(self.rows(), {'normal': normal})
        self.assertEqual(self.connect_pdf(), 'pdf_allowed')
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(set(self.rows()), {'normal'})
        self.assertEqual(self.connect_pdf(), 'pdf_allowed')
        self.ok(self.ana.delete(CONNECTION))
        self.assertEqual(self.rows(), {})
        self.nothing_leaked()

    def test_the_library_is_the_members_own_paged_and_private(self):
        self.assertEqual(self.ok(self.ana.get(LIBRARY)), {'enabled': False, 'items': [], 'unavailable': '', 'pdf': 'none'})
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        first = self.ok(self.keep(self.ana.get(LIBRARY)))
        self.assertEqual((first['page'], first['pages'], first['total'], first['pdf'], first['unavailable']), (1, 2, 4, 'none', ''))
        self.assertEqual([item['id'] for item in first['items']], [1011, 1012])
        self.assertEqual(set(first['items'][0]), {'id', 'name', 'credit', 'pattern_id', 'files', 'cover'})
        self.assertEqual(first['items'][0]['cover'], {'id': first['items'][0]['id'], 'credit': '', 'ratio': 1.0, 'from': 'library', 'page': 1})
        second = self.ok(self.keep(self.ana.get(LIBRARY + '?page=2')))
        self.assertEqual(second['page'], 2)
        self.assertTrue(set(i['id'] for i in first['items']).isdisjoint(i['id'] for i in second['items']))
        self.assertEqual(self.ravelry.asked_by('invented_ravelry_ana'),
                         ['/people/invented_ravelry_ana/library/search.json'] * 2, 'under the verified username, with her own token')
        self.assertTrue(self.ok(self.ana.get(LIBRARY))['cached'], 'kept for her connection alone')
        self.refused(self.ana.get(LIBRARY + '?page=0'), 400, 'invalid_request')
        self.refused(self.ana.get(LIBRARY + '?page=abc'), 400, 'invalid_request')
        # Ben's library is his: connected as another Ravelry person, he never gets Ana's, from Ravelry or from what is kept.
        self.assertEqual(self.ok(self.ben.get(LIBRARY))['enabled'], False)
        self.assertEqual(self.connect(self.ben, as_={'id': 7777, 'username': 'invented_ravelry_ben'}), 'connected')
        for_ben = self.ok(self.keep(self.ben.get(LIBRARY)))
        self.assertTrue(all(item['name'].startswith('invented_ravelry_ben') for item in for_ben['items']), for_ben)
        # Its cover, through the same rules as the other lists: in that page's answer for this connection only.
        cover = first['items'][0]['cover']
        self.assertEqual(self.ben.get(f"/api/integrations/ravelry/covers/library/1/{first['items'][0]['id']}/{cover['id']}").status_code, 404)
        self.nothing_leaked()

    def test_st199_a_photo_without_its_own_number_is_shown_under_its_volumes(self):
        """ST-199: a PDF's own photo that came without a number is fetched under its volume's number, through the same
        rules as every cover: that page of this connection's own library, the item and the photo both matching."""
        from PIL import Image
        from app.ravelry import pictures
        picture, downloads = io.BytesIO(), []
        Image.new('RGB', (40, 50), (20, 120, 60)).save(picture, 'JPEG')
        patch = mock.patch.object(pictures, '_download', lambda host, target: downloads.append((host, target)) or picture.getvalue())
        patch.start()
        self.addCleanup(patch.stop)
        cover = lambda page, item, photo: f'/api/integrations/ravelry/covers/library/{page}/{item}/{photo}'
        self.ravelry.numberless = True
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(self.connect(self.ben, as_={'id': 7777, 'username': 'invented_ravelry_ben'}), 'connected')
        one, two = self.ok(self.keep(self.ana.get(LIBRARY)))['items']
        self.assertEqual(one['cover'], {'id': one['id'], 'credit': '', 'ratio': 1.0, 'from': 'library', 'page': 1}, 'its volume\'s number')
        self.assertEqual(two['cover']['id'], two['id'] + 500, 'a number of its own stays its own')
        shown = self.ana.get(cover(1, one['id'], one['id']))
        self.assertEqual(shown.status_code, 200, shown.text)
        self.assertEqual((shown.headers['content-type'], shown.headers['cache-control'], shown.headers['x-content-type-options']),
                         ('image/jpeg', 'private, no-store', 'nosniff'))
        self.assertEqual(downloads, [('images4-f.ravelrycache.com', '/uploads/invented/v11.jpg')])
        self.assertEqual(self.ana.get(cover(1, two['id'], two['id'] + 500)).status_code, 200)
        # Only the item and photo the page gave together, on that page, for her own connection.
        for page, item, photo in ((1, two['id'], two['id']), (1, one['id'], two['id'] + 500), (2, one['id'], one['id']),
                                  (1, one['id'] + 1000, one['id'])):
            with self.subTest(page=page, item=item, photo=photo):
                self.refused(self.ana.get(cover(page, item, photo)), 404, 'ravelry_photo_missing')
        self.assertEqual(self.ben.get(cover(1, one['id'], one['id'])).status_code, 404, 'never from her library for him')
        self.assertEqual(len(downloads), 2, 'nothing fetched for a refused one')
        self.nothing_leaked()

    def test_a_volumes_files_only_for_a_volume_on_the_members_own_page(self):
        self.ready()
        self.assertEqual(self.connect(), 'connected')
        self.assertEqual(self.connect(self.ben, as_={'id': 7777, 'username': 'invented_ravelry_ben'}), 'connected')
        mine, his = self.first_volume(), self.first_volume(self.ben)
        shown = self.ok(self.keep(self.ana.get(f"{LIBRARY}/1/{mine['id']}")))
        self.assertEqual(shown['pdf'], 'none')
        files = shown['volume']['attachments']
        self.assertEqual([(f['id'], f['name'], f['bytes'], f['pdf'], f['language'], f['importable']) for f in files],
                         [(mine['id'] * 10 + 1, 'Invented hat.pdf', 2048, True, 'en', True),
                          (mine['id'] * 10 + 2, 'charts.zip', 4096, False, '', False),
                          (mine['id'] * 10 + 3, '_.._big.pdf', 60 * 1024 * 1024, True, 'de', False)])
        self.assertNotIn('cover', shown['volume'])
        asked = len(self.ravelry.searches)
        # Somebody else's volume, one on another page, or a number nobody listed: nothing is asked about it.
        for path in (f"{LIBRARY}/1/{his['id']}", f"{LIBRARY}/2/{mine['id']}", f"{LIBRARY}/1/123456"):
            with self.subTest(path=path):
                self.refused(self.ana.get(path), 404, 'ravelry_library_item_moved')
        self.assertFalse([path for _who, path in self.ravelry.searches[asked:] if path.startswith('/volumes/')])
        for path in (f"{LIBRARY}/0/{mine['id']}", f"{LIBRARY}/1/x", f"{LIBRARY}/1001/{mine['id']}"):
            with self.subTest(path=path):
                self.refused(self.ana.get(path), 400, 'invalid_request')
        self.nothing_leaked()

    def test_an_import_waits_privately_with_its_original_and_makes_nothing_else(self):
        self.both()
        self.refused(self.keep(self.ben.post(IMPORTS, json={'op_id': 'op-ben-0001', 'page': 1, 'volume_id': 1, 'attachment_id': 11})),
                     409, 'ravelry_not_connected')
        volume = self.first_volume()
        answer = self.ok(self.start_import('op-first-0001', volume_id=volume['id']))
        self.assertEqual((answer['op_id'], answer['status']), ('op-first-0001', 'staged'))
        recipe_id = answer['recipe_id']
        self.assertEqual(self.ravelry.links, [('invented_ravelry_ana', f"/product_attachments/{volume['id'] * 10 + 1}/generate_download_link.json", 200)])
        self.assertEqual([(host, target.split('?')[0]) for host, target in self.sent], [(HOST, f"/files/{volume['id'] * 10 + 1}.pdf")])
        waiting = self.waiting()
        self.assertEqual([item['recipe_id'] for item in waiting], [recipe_id])
        self.assertEqual(self.waiting(self.ben), [])
        self.assertEqual(self.ben.get(f'/api/recipes/{recipe_id}').status_code, 404)
        item = waiting[0]
        self.assertEqual(item['recipe']['title'], f"Volume {volume['id']}", 'the title the volume\'s own details give')
        self.assertEqual([(o['kind'], o['filename'], o['origin'], o['source_url']) for o in item['originals']],
                         [('pdf', 'Invented hat.pdf', 'website', 'https://www.ravelry.com/patterns/library/invented-scarf')])
        self.assertEqual((item['proposed']['source_name'], item['proposed']['designer']), ('Ravelry', 'Invented designer'))
        self.assertTrue(item['pdf_pages'], 'its pages are there to look at, as for an upload')
        # Confirmed in the library's own review, it reads like any pattern: the original as it came, and nothing else made.
        final = self.ok(self.ana.post(f'/api/import/confirm/{recipe_id}', json={'title': 'Invented library hat'}))['recipe_id']
        self.assertEqual(self.ok(self.ana.get(f'/api/recipes/{final}'))['title'], 'Invented library hat')
        pdf = self.ana.get(f'/api/recipes/{final}/pdf')
        self.assertEqual((pdf.status_code, pdf.content[:5]), (200, b'%PDF-'))
        self.assertEqual(self.ledger()[0]['recipe_id'], final, 'the record follows the pattern into the library')
        with database() as conn:
            for table in ('project_sessions', 'social_posts', 'shares', 'native_import_runs', 'ai_text_jobs'):
                with self.subTest(table=table):
                    self.assertEqual(conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0], 0)
        self.no_leftovers()
        self.nothing_leaked()

    def test_the_same_import_or_the_same_file_is_never_downloaded_twice(self):
        self.both()
        volume = self.first_volume()
        first = self.ok(self.start_import('op-same-0001', volume_id=volume['id']))
        # The answer was lost: the same op_id, again and by its own address, gives the same import and asks Ravelry nothing.
        self.assertEqual(self.ok(self.start_import('op-same-0001', volume_id=volume['id'])), first)
        self.assertEqual(self.ok(self.ana.get(IMPORTS + '/op-same-0001')), first)
        # Another op_id for the same file: the import that is there already.
        self.assertEqual(self.ok(self.start_import('op-other-0001', volume_id=volume['id'])),
                         {'op_id': 'op-same-0001', 'status': 'already', 'recipe_id': first['recipe_id']})
        self.assertEqual(len(self.ravelry.links), 1)
        # Given up in the review, the file may come again, once.
        self.ok(self.ana.post(f"/api/import/discard/{first['recipe_id']}"))
        again = self.ok(self.start_import('op-again-0001', volume_id=volume['id']))
        self.assertEqual(again['status'], 'staged')
        self.assertEqual(len(self.ravelry.links), 2)
        self.assertEqual([row['state'] for row in self.ledger()], ['released', 'staged'])
        # Two at once, under two op_ids: one downloads, the other is told it is under way.
        self.ok(self.ana.post(f"/api/import/discard/{again['recipe_id']}"))
        gate, results = threading.Event(), []
        self.during = lambda: gate.wait(10)
        go = lambda op: results.append(self.keep(self.ana.post(IMPORTS, json={'op_id': op, 'page': 1, 'volume_id': volume['id'],
                                                                             'attachment_id': volume['id'] * 10 + 1})))
        threads = [threading.Thread(target=go, args=(f'op-race-000{n}',)) for n in (1, 2)]
        threads[0].start()
        time.sleep(0.5)
        threads[1].start()
        time.sleep(0.5)
        gate.set()
        for thread in threads:
            thread.join(10)
        codes = sorted((r.status_code, r.json().get('status') or r.json()['detail']['code']) for r in results)
        self.assertEqual(codes, [(200, 'staged'), (409, 'ravelry_import_running')], codes)
        self.assertEqual(len(self.ravelry.links), 3)
        self.assertEqual(len([item for item in self.waiting()]), 1)
        self.no_leftovers()

    def test_an_import_is_known_while_its_pattern_is_looked_up(self):
        self.both()
        volume = self.first_volume()
        body = {'page': 1, 'volume_id': volume['id'], 'attachment_id': volume['id'] * 10 + 1}
        for where in ('library', 'volume'):
            for ending in ('cancelled', 'staged'):
                with self.subTest(held=where, ending=ending):
                    with database(write=True) as conn:
                        conn.execute('DELETE FROM ravelry_member_cache')   # asked of Ravelry, not answered from what was kept
                    op, results = f'op-held-{where}-{ending}', []
                    entered, release = threading.Event(), threading.Event()
                    self.ravelry.hold = (where, entered, release)
                    links, sent = len(self.ravelry.links), len(self.sent)
                    thread = threading.Thread(target=lambda: results.append(self.keep(self.ana.post(IMPORTS, json={'op_id': op, **body}))))
                    thread.start()
                    try:
                        self.assertTrue(entered.wait(10), 'Ravelry was asked whose the file is')
                        # Its answer is lost or slow: the import is known already, while Ravelry is still being asked.
                        self.assertEqual(self.ok(self.ana.get(f'{IMPORTS}/{op}')), {'op_id': op, 'status': 'downloading'})
                        self.assertEqual(len(self.ravelry.links), links)
                        if ending == 'cancelled':
                            self.assertEqual(self.ok(self.ana.delete(f'{IMPORTS}/{op}')),
                                             {'op_id': op, 'status': 'cancelled', 'code': 'ravelry_import_cancelled'})
                    finally:
                        release.set()
                        thread.join(10)
                        self.ravelry.hold = None
                    if ending == 'cancelled':
                        self.assertEqual((results[0].status_code, results[0].json()['detail']['code']), (409, 'ravelry_import_cancelled'))
                        self.assertEqual((len(self.ravelry.links), len(self.sent)), (links, sent), 'no download address, no download')
                        self.assertEqual(self.ok(self.ana.get(f'{IMPORTS}/{op}'))['status'], 'cancelled')
                        self.assertEqual(self.waiting(), [])
                    else:
                        done = self.ok(results[0])
                        self.assertEqual(done['status'], 'staged')
                        self.assertEqual(self.ok(self.ana.get(f'{IMPORTS}/{op}')), done)
                        self.assertEqual(len(self.ravelry.links), links + 1)
                        self.ok(self.ana.post(f"/api/import/discard/{done['recipe_id']}"))
                    self.no_leftovers()
        # Cancelled while the PDF token is renewed, before the first address or after a refused one: none is asked after it.
        real = connections.fresh
        for renewal in (False, True):
            with self.subTest(held='refresh', after_refused_link=renewal):
                op, results = f'op-held-refresh-{int(renewal)}', []
                entered, release = threading.Event(), threading.Event()

                def held(user, refused='', purpose=connections.NORMAL):
                    if purpose == connections.PDF and bool(refused) == renewal:
                        entered.set()
                        assert release.wait(10), 'released'
                    return real(user, refused=refused, purpose=purpose)

                self.ravelry.link = [401, 200] if renewal else 200
                links, sent = len(self.ravelry.links), len(self.sent)
                with mock.patch.object(connections, 'fresh', held):
                    thread = threading.Thread(target=lambda: results.append(self.keep(self.ana.post(IMPORTS, json={'op_id': op, **body}))))
                    thread.start()
                    try:
                        self.assertTrue(entered.wait(10), 'the PDF token is being renewed')
                        self.assertEqual(self.ok(self.ana.delete(f'{IMPORTS}/{op}'))['status'], 'cancelled')
                    finally:
                        release.set()
                        thread.join(10)
                self.assertEqual((results[0].status_code, results[0].json()['detail']['code']), (409, 'ravelry_import_cancelled'))
                self.assertEqual([status for _w, _p, status in self.ravelry.links[links:]], [401] if renewal else [],
                                 'no download address after the cancel')
                self.assertEqual(len(self.sent), sent)
                self.assertEqual(self.ok(self.ana.get(f'{IMPORTS}/{op}'))['status'], 'cancelled')
                self.assertEqual(self.waiting(), [])
                self.no_leftovers()
        self.ravelry.link = 200
        self.nothing_leaked()

    def test_pdf_trouble_ends_only_the_pdf_permission(self):
        self.both()
        volume = self.first_volume()
        # A refused PDF token is renewed once and asked with again.
        self.ravelry.link = [401, 200]
        self.assertEqual(self.ok(self.start_import('op-renew-0001', volume_id=volume['id']))['status'], 'staged')
        self.assertEqual([status for _w, _p, status in self.ravelry.links], [401, 200])
        # Refused again after renewing: PDF downloads have to be allowed again; the ordinary connection carries on.
        second = self.ok(self.ana.get(LIBRARY))['items'][1]
        self.ravelry.link = [401, 401]
        self.refused(self.start_import('op-ended-0001', volume_id=second['id']), 409, 'ravelry_pdf_reconnect')
        self.assertEqual(self.rows()['library-pdf']['status'], 'reconnect')
        self.assertEqual(self.rows()['normal']['status'], 'connected')
        self.assertEqual(self.status()['pdf'], {'connected': False, 'reconnect': True})
        self.assertEqual(self.ok(self.ana.get(LIBRARY))['pdf'], 'renew')
        self.assertTrue(self.ok(self.ana.get(LIBRARY))['items'])
        self.refused(self.start_import('op-ended-0002', volume_id=second['id']), 409, 'ravelry_pdf_reconnect')
        self.assertEqual(self.connect_pdf(), 'pdf_allowed')
        # Ravelry's daily limit: said with its wait, and the permission is kept.
        self.ravelry.link = 429
        refusal = self.refused(self.start_import('op-limit-0001', volume_id=second['id']), 429, 'ravelry_rate_limited')
        self.assertEqual(refusal['retry_after'], 120)
        self.assertEqual(self.status()['pdf']['connected'], True)
        # Kept for the PDF authorization: a new import at once asks Ravelry for nothing and says how long is left.
        asked = len(self.ravelry.links)
        self.ravelry.link = 200
        again = self.refused(self.start_import('op-limit-0002', volume_id=second['id']), 429, 'ravelry_rate_limited')
        self.assertTrue(0 < again['retry_after'] <= 120, again)
        self.assertEqual(len(self.ravelry.links), asked, 'no second download address while Ravelry asks to wait')
        rows = self.rows()
        with database() as conn:
            self.assertEqual([row[0] for row in conn.execute('SELECT connection_id FROM ravelry_member_waits')],
                             [rows['library-pdf']['connection_id']], 'the ordinary connection does not wait')
        self.assertTrue(self.ok(self.keep(self.ana.get(f"{LIBRARY}/1/{second['id']}")))['volume']['attachments'], 'the library carries on')
        self.assertEqual((self.rows()['library-pdf']['access_token'], self.rows()['normal']['status']),
                         (rows['library-pdf']['access_token'], 'connected'), 'no token is given up for a wait')
        # Once the wait is over, it may be asked for again.
        with database(write=True) as conn:
            conn.execute('UPDATE ravelry_member_waits SET retry_until=0')
        self.ravelry.link = 404
        self.refused(self.start_import('op-gone-0001', volume_id=second['id']), 409, 'ravelry_download_refused')
        # One record for each import that was started; one refused before it began has none.
        self.assertEqual([row['failure_code'] for row in self.ledger()[1:]],
                         ['ravelry_pdf_reconnect', 'ravelry_rate_limited', 'ravelry_download_refused'])
        # A wait belongs to that PDF authorization: removed and allowed again, the new one does not inherit it.
        self.ravelry.link = 429
        self.refused(self.start_import('op-limit-0003', volume_id=second['id']), 429, 'ravelry_rate_limited')
        self.ok(self.ana.delete(CONNECTION + '/pdf'))
        with database() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM ravelry_member_waits').fetchone()[0], 0)
        self.assertEqual(self.connect_pdf(), 'pdf_allowed')
        self.ravelry.link = 200
        later = self.ok(self.ana.get(LIBRARY + '?page=2'))['items'][0]
        self.assertEqual(self.ok(self.start_import('op-after-wait1', page=2, volume_id=later['id']))['status'], 'staged')
        # A PDF token that is ending and cannot be renewed: allow again, and the ordinary connection is untouched.
        self.ravelry.renewal_for_pdf = False
        self.assertEqual(self.connect_pdf(), 'pdf_allowed')
        with database(write=True) as conn:
            conn.execute("UPDATE ravelry_connections SET expires_at=0 WHERE purpose='library-pdf'")
        self.ravelry.link = 200
        self.refused(self.start_import('op-short-0001', volume_id=second['id']), 409, 'ravelry_pdf_reconnect')
        self.assertEqual(self.rows()['normal']['status'], 'connected')
        self.no_leftovers()
        self.nothing_leaked()

    def test_whatever_changes_during_a_download_leaves_no_import(self):
        for name, action, code, state in (
                ('disconnect', lambda: self.ana.delete(CONNECTION), 'ravelry_connection_changed', 'failed'),
                ('pdf-removed', lambda: self.ana.delete(CONNECTION + '/pdf'), 'ravelry_connection_changed', 'failed'),
                ('new-setup', lambda: self.ready(secret='another-secret'), 'ravelry_connection_changed', 'failed'),
                ('reconnected', lambda: self.connect(), 'ravelry_connection_changed', 'failed'),
                ('cancelled', lambda: self.ana.delete(IMPORTS + '/op-change-cancelled'), 'ravelry_import_cancelled', 'cancelled')):
            with self.subTest(change=name):
                self.ravelry.client = (CLIENT, SECRET)
                self.both()
                self.during = action
                op = 'op-change-' + name
                answer = self.start_import(op, volume_id=self.first_volume()['id'])
                self.assertEqual(answer.status_code, 409, answer.text)
                self.assertEqual(answer.json()['detail']['code'], code)
                self.assertEqual(self.waiting(), [])
                self.assertEqual(next(row for row in self.ledger() if row['op_id'] == op)['state'], state)
                self.no_leftovers()
        with database() as conn:   # nothing half made: every pattern there is somebody's
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM recipes WHERE file_type<>'deleted' AND id NOT IN (SELECT recipe_id FROM pattern_owners)").fetchone()[0], 0)
        # Cancelling one that already waits changes nothing: it is given up in the review, as any waiting import.
        self.during = None
        done = self.ok(self.start_import('op-change-late', volume_id=self.first_volume()['id']))
        self.assertEqual(self.ok(self.ana.delete(IMPORTS + '/op-change-late')), done)

    def test_an_unreviewed_host_or_a_file_that_is_no_pdf_leaves_nothing(self):
        self.both()
        volume = self.first_volume()
        with mock.patch.object(library, 'DOWNLOAD_HOSTS', frozenset()), self.assertLogs('app.ravelry.library', 'WARNING') as noted:
            self.refused(self.start_import('op-host-0001', volume_id=volume['id']), 409, 'ravelry_download_host_unreviewed')
        self.assertEqual(noted.output, [f'WARNING:app.ravelry.library:A Ravelry PDF download on a host that is not on the reviewed list was refused: {HOST}'])
        self.assertEqual(self.sent, [])
        self.body = b'<html>' + PRIVATE.encode()
        self.refused(self.start_import('op-html-0001', volume_id=volume['id']), 409, 'ravelry_download_invalid')
        self.body = b'%PDF-1.4 broken ' + PRIVATE.encode()
        self.refused(self.start_import('op-broken-0001', volume_id=volume['id']), 409, 'ravelry_download_invalid')
        self.assertEqual([row['state'] for row in self.ledger()], ['failed'] * 3)
        self.assertEqual(self.waiting(), [])
        self.no_leftovers()
        self.body = None
        self.assertEqual(self.ok(self.start_import('op-good-0001', volume_id=volume['id']))['status'], 'staged')
        self.nothing_leaked()

    def test_what_a_request_may_not_choose(self):
        self.both()
        volume = self.first_volume()
        for body, status, code in (
                ({'op_id': 'short', 'page': 1, 'volume_id': volume['id'], 'attachment_id': 1}, 400, 'invalid_request'),
                ({'op_id': 'op-x-00001', 'page': 0, 'volume_id': volume['id'], 'attachment_id': 1}, 400, 'invalid_request'),
                ({'op_id': 'op-x-00001', 'page': 1, 'volume_id': str(volume['id']), 'attachment_id': 1}, 400, 'invalid_request'),
                ({'op_id': 'op-x-00001', 'page': 1, 'volume_id': volume['id'], 'attachment_id': 1, 'url': 'https://x'}, 400, 'invalid_request')):
            with self.subTest(body=body):
                self.refused(self.ana.post(IMPORTS, json=body), status, code)
        self.assertEqual((self.ravelry.links, self.ledger()), ([], []), 'refused as it came: nothing recorded')
        # Recorded first, then found not to be hers: it ends there, with no download address, and only she sees it.
        ended = {'op-x-moved1': ({'volume_id': 1, 'attachment_id': 11}, 404, 'ravelry_library_item_moved'),
                 'op-x-missing': ({'volume_id': volume['id'], 'attachment_id': 1}, 404, 'ravelry_file_missing'),
                 'op-x-zip0001': ({'volume_id': volume['id'], 'attachment_id': volume['id'] * 10 + 2}, 409, 'ravelry_file_unsupported'),
                 'op-x-big0001': ({'volume_id': volume['id'], 'attachment_id': volume['id'] * 10 + 3}, 409, 'ravelry_file_unsupported')}
        for op, (body, status, code) in ended.items():
            with self.subTest(op=op):
                self.refused(self.ana.post(IMPORTS, json={'op_id': op, 'page': 1, **body}), status, code)
                self.assertEqual(self.ok(self.ana.get(f'{IMPORTS}/{op}')), {'op_id': op, 'status': 'failed', 'code': code})
                self.refused(self.ben.get(f'{IMPORTS}/{op}'), 404, 'ravelry_import_missing')
        self.assertEqual(self.ravelry.links, [])
        self.assertEqual({row['op_id']: (row['state'], row['failure_code']) for row in self.ledger()},
                         {op: ('failed', code) for op, (_body, _status, code) in ended.items()})
        self.refused(self.ana.get(IMPORTS + '/op-unknown-01'), 404, 'ravelry_import_missing')
        self.refused(self.ana.delete(IMPORTS + '/op-unknown-01'), 404, 'ravelry_import_missing')
        # Ben cannot read or cancel Ana's import.
        done = self.ok(self.start_import('op-anas-00001', volume_id=volume['id']))
        self.refused(self.ben.get(IMPORTS + '/op-anas-00001'), 404, 'ravelry_import_missing')
        self.refused(self.ben.delete(IMPORTS + '/op-anas-00001'), 404, 'ravelry_import_missing')
        self.assertEqual(self.ok(self.ana.get(IMPORTS + '/op-anas-00001')), done)

    def test_an_administrators_preview_imports_nothing(self):
        self.both()
        volume = self.first_volume()
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={'X-Session-Token': grant['token']})
        self.assertEqual(self.ok(preview.get(LIBRARY)), {'enabled': False, 'items': [], 'unavailable': '', 'pdf': 'none'})
        for method, path, body in (('POST', IMPORTS, {'op_id': 'op-preview-01', 'page': 1, 'volume_id': volume['id'], 'attachment_id': volume['id'] * 10 + 1}),
                                   ('DELETE', IMPORTS + '/op-preview-01', None), ('DELETE', CONNECTION + '/pdf', None),
                                   ('POST', '/api/integrations/ravelry/connect', {'purpose': 'library-pdf'})):
            with self.subTest(path=path, method=method):
                self.refused(preview.request(method, path, json=body), 403, 'preview_read_only')
        self.assertEqual(self.ok(preview.get(CONNECTION))['pdf'], {'connected': True, 'reconnect': False})
        self.assertEqual((self.ravelry.links, self.ledger()), ([], []))
        self.ok(preview.post('/api/auth/end-preview'))

    def test_a_restart_copies_and_a_deleted_account(self):
        self.both()
        volume = self.first_volume()
        done = self.ok(self.start_import('op-kept-00001', volume_id=volume['id']))
        library.FOLDER.mkdir(parents=True, exist_ok=True)
        (library.FOLDER / 'stopped.part').write_bytes(b'%PDF-half')
        with database(write=True) as conn:
            conn.execute("INSERT INTO ravelry_library_imports (user_id,op_id,ravelry_user_id,volume_id,attachment_id,state,created_at,updated_at) "
                         "VALUES (?,?,4242,5,51,'downloading','x','x')", (self.ana_user['id'], 'op-stopped-001'))
        library.recover()
        self.assertEqual({row['op_id']: (row['state'], row['failure_code']) for row in self.ledger()},
                         {'op-kept-00001': ('staged', ''), 'op-stopped-001': ('failed', 'ravelry_import_interrupted')})
        self.no_leftovers()
        copy = sqlite3.connect(':memory:')
        with database() as conn:
            conn.backup(copy)
        archive.forget_sign_ins(copy)
        self.assertEqual([copy.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in
                          ('ravelry_library_imports', 'ravelry_connections')], [0, 0])
        self.assertEqual(copy.execute('SELECT COUNT(*) FROM recipes WHERE id=?', (done['recipe_id'],)).fetchone()[0], 1, 'the import stays')
        copy.close()
        made = self.ok(self.admin.post('/api/admin/users', json={'username': 'dora', 'password': 'a-disposable-password'}))
        dora = self.sign_in('/api/auth/login', 'dora')
        self.assertEqual(self.connect(dora, as_={'id': 888, 'username': 'invented_dora'}), 'connected')
        self.assertEqual(self.connect_pdf(dora, as_={'id': 888, 'username': 'invented_dora'}), 'pdf_allowed')
        self.ok(self.start_import('op-dora-00001', who=dora))
        self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={'active': False}))
        self.ok(self.admin.delete(f"/api/admin/users/{made['id']}"))
        with database() as conn:
            self.assertEqual([conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id=?', (made['id'],)).fetchone()[0]
                              for table in ('ravelry_connections', 'ravelry_library_imports')], [0, 0])
            # Her waiting import was given up with the account (admin/accounts.py), as any waiting import.
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM import_queue q JOIN recipes r ON r.id=q.recipe_id WHERE q.user_id=?",
                                          (made['id'],)).fetchone()[0], 0)

    def test_one_op_id_names_one_file_of_one_member(self):
        self.both()
        self.assertEqual(self.connect(self.ben, as_={'id': 7777, 'username': 'invented_ravelry_ben'}), 'connected')
        self.assertEqual(self.connect_pdf(self.ben, as_={'id': 7777, 'username': 'invented_ravelry_ben'}), 'pdf_allowed')
        mine, his = self.first_volume(), self.first_volume(self.ben)
        first = self.ok(self.start_import('op-shared-0001', volume_id=mine['id']))
        # The same op_id for another file of hers is a conflict, never a change of what was asked.
        changed = self.refused(self.start_import('op-shared-0001', volume_id=mine['id'], attachment_id=mine['id'] * 10 + 3), 409, 'ravelry_import_changed')
        self.assertEqual(changed['op_id'], 'op-shared-0001')
        # Ben may choose the same op_id: it is his own import, of his own file, with nothing of hers.
        his_import = self.ok(self.start_import('op-shared-0001', volume_id=his['id'], who=self.ben))
        self.assertEqual(his_import['status'], 'staged')
        self.assertNotEqual(his_import['recipe_id'], first['recipe_id'])
        self.assertEqual(self.ok(self.ana.get(IMPORTS + '/op-shared-0001')), first)
        self.assertEqual(self.ok(self.ben.get(IMPORTS + '/op-shared-0001')), his_import)
        self.assertEqual(len(self.ravelry.links), 2)
        self.no_leftovers()

    def test_staging_and_its_record_are_one_commit(self):
        self.both()
        volume = self.first_volume()
        before = self.kept()
        # Stopped just before the commit: nothing waits, no folder or file is left, and the import says it failed.
        with mock.patch.object(origins, 'record', side_effect=RuntimeError('stopped before the commit')):
            with self.assertRaises(RuntimeError):
                self.start_import('op-before-0001', volume_id=volume['id'])
        self.assertEqual(self.waiting(), [])
        self.assertEqual({row['op_id']: row['state'] for row in self.ledger()}, {'op-before-0001': 'failed'})
        self.assertEqual(self.kept(), before)
        self.no_leftovers()
        # Stopped just after it: the import waits and says so, a restart keeps it, and asking again gives it.
        with mock.patch.object(library_files, '_convert_pdf_to_pages', side_effect=RuntimeError('stopped after the commit')):
            with self.assertRaises(RuntimeError):
                self.start_import('op-after-0001', volume_id=volume['id'])
        library.recover()
        row = next(row for row in self.ledger() if row['op_id'] == 'op-after-0001')
        self.assertEqual(row['state'], 'staged')
        self.assertEqual([item['recipe_id'] for item in self.waiting()], [row['recipe_id']])
        self.assertEqual(self.ok(self.start_import('op-after-0001', volume_id=volume['id'])),
                         {'op_id': 'op-after-0001', 'status': 'staged', 'recipe_id': row['recipe_id']})
        self.assertEqual(len(self.ravelry.links), 2, 'never a second download for the same import')

    def test_a_confirmed_import_is_known_until_it_is_deleted(self):
        self.both()
        volume = self.first_volume()
        staged = self.ok(self.start_import('op-confirm-001', volume_id=volume['id']))
        final = self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Invented kept hat'}))['recipe_id']
        self.assertNotEqual(final, staged['recipe_id'])
        self.assertEqual(self.ok(self.start_import('op-confirm-002', volume_id=volume['id'])),
                         {'op_id': 'op-confirm-001', 'status': 'already', 'recipe_id': final})
        self.assertEqual(self.ok(self.ana.get(IMPORTS + '/op-confirm-001'))['recipe_id'], final)
        with database() as conn:
            self.assertEqual(origins.of(conn, final)['restriction'], 'private', 'its origin followed it into the library')
        self.ok(self.ana.delete(f'/api/recipes/{final}'))
        again = self.ok(self.start_import('op-confirm-003', volume_id=volume['id']))
        self.assertEqual(again['status'], 'staged')
        self.assertEqual(len(self.ravelry.links), 2)

    def test_an_import_stays_private_and_its_origin_cannot_be_changed(self):
        self.both()
        volume = self.first_volume()
        staged = self.ok(self.start_import('op-private-01', volume_id=volume['id']))
        recipe = self.ok(self.ana.post(f"/api/import/confirm/{staged['recipe_id']}", json={'title': 'Invented private hat'}))['recipe_id']
        for client, name in ((self.ana, 'ana'), (self.ben, 'ben')):
            self.ok(client.put('/api/sharing/name', json={'name': name}))
        share = {'kind': 'pattern', 'id': recipe, 'recipient': 'ben'}
        for body in (share, {**share, 'basis': 'own_work', 'rights': {'copy': True}}, {**share, 'basis': 'permitted', 'statement': 'Invented'}):
            with self.subTest(share=body):
                self.refused(self.ana.post('/api/sharing/preview', json=body), 409, 'share_not_permitted')
        self.refused(self.ana.post('/api/remixes', json={'op_id': new_id(), 'source': {'recipe': recipe}, 'title': 'x', 'credit': 'x', 'changes': 'x'}),
                     409, 'remix_not_permitted')
        self.assertFalse(self.ok(self.ana.post('/api/remixes/check', json={'source': {'recipe': recipe}}))['allowed'])
        choices = {'recipe': recipe, 'credit': 'Invented', 'summary': 'Invented', 'craft': 'crochet', 'language': 'en', 'terms_name': 'Invented',
                   'terms': 'Invented terms', 'others_may': {'remix': False, 'publish': False}}
        for basis in ('own_work', 'permitted', None):
            with self.subTest(basis=basis):
                self.refused(self.ana.post('/api/publishing/preview', json={**choices, 'basis': basis, 'statement': 'Invented'}), 409, 'publication_not_permitted')
        # Her own reading, export and original stay hers; the export says where it came from.
        exported = self.ana.get(f'/api/recipes/{recipe}/export', params={'format': 'zip'})
        self.assertEqual(exported.status_code, 200, exported.text[:300])
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive_file:
            name = next(entry for entry in archive_file.namelist() if entry.endswith('manifest.json'))
            described = json.loads(archive_file.read(name))['pattern']
        self.assertEqual({key: described['provider_origin'][key] for key in ('provider', 'restriction', 'credit')},
                         {'provider': 'ravelry', 'restriction': 'private', 'credit': 'Invented designer'})
        # Nothing changes its origin, and a source name typed by hand never makes a pattern one of these.
        with database(write=True) as conn, self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE pattern_provider_origins SET restriction='private', title='changed' WHERE recipe_id=?", (recipe,))
        typed = self.pattern(title='Invented typed hat')
        self.ok(self.ana.put(f'/api/recipes/{typed}', data={'title': 'Invented typed hat', 'details': json.dumps(
            {'source_name': 'Ravelry', 'source_url': 'https://www.ravelry.com/patterns/library/invented-scarf'})}))
        with database() as conn:
            self.assertIsNone(origins.of(conn, typed))
        self.assertNotEqual(self.ana.post('/api/sharing/preview', json={**share, 'id': typed}).status_code, 409)
        # A copy of the data keeps the origin, as it keeps the pattern.
        copy = sqlite3.connect(':memory:')
        with database() as conn:
            conn.backup(copy)
        archive.forget_sign_ins(copy)
        self.assertEqual(copy.execute('SELECT restriction FROM pattern_provider_origins WHERE recipe_id=?', (recipe,)).fetchone(), ('private',))
        copy.close()

    def test_an_import_keeps_its_origin_when_the_pattern_cannot_be_asked_about(self):
        self.both()
        volume = self.first_volume()
        unavailable = HTTPException(409, {'code': 'ravelry_unavailable', 'message': 'Invented: Ravelry is not answering'})
        with mock.patch.object(client, 'pattern', side_effect=unavailable):
            staged = self.ok(self.start_import('op-unasked-01', volume_id=volume['id']))
        self.assertEqual(staged['status'], 'staged')
        item = next(item for item in self.waiting() if item['recipe_id'] == staged['recipe_id'])
        self.assertEqual((item['proposed']['source_name'], item['proposed']['designer'], item['proposed']['source_url']),
                         ('Ravelry', 'Invented designer', ''))
        with database() as conn:
            origin = origins.of(conn, staged['recipe_id'])
        self.assertEqual((origin['restriction'], origin['credit'], origin['source_url']), ('private', 'Invented designer', ''))
        self.assertTrue(origin['title'])
        # A connection that ended while asking is not swallowed: nothing is downloaded.
        ended = HTTPException(409, {'code': 'ravelry_reconnect', 'message': 'Invented: connect again'})
        links = len(self.ravelry.links)
        with mock.patch.object(client, 'pattern', side_effect=ended):
            self.refused(self.start_import('op-unasked-02', volume_id=self.ok(self.ana.get(LIBRARY))['items'][1]['id']), 409, 'ravelry_reconnect')
        self.assertEqual(len(self.ravelry.links), links)
        self.no_leftovers()

    def test_a_renewal_that_drops_pdf_downloads_ends_only_that_permission(self):
        self.both()
        volume = self.first_volume()
        for who in self.ravelry.refreshes.values():
            if 'library-pdf' in who.get('_scope', '').split():
                who['_scope'] = 'offline_access'
        with database(write=True) as conn:
            conn.execute("UPDATE ravelry_connections SET expires_at=0 WHERE purpose='library-pdf'")
        self.refused(self.start_import('op-dropped-01', volume_id=volume['id']), 409, 'ravelry_pdf_reconnect')
        self.assertEqual(self.ravelry.links, [], 'no download link was asked for')
        self.assertEqual(self.rows()['normal']['status'], 'connected')
        self.assertNotEqual(self.rows().get('library-pdf', {}).get('status'), 'connected')
        self.assertEqual(self.status()['pdf']['connected'], False)
        self.assertTrue(self.ok(self.ana.get(LIBRARY))['items'], 'the library itself is still there')
        self.no_leftovers()


if __name__ == '__main__':
    unittest.main()
