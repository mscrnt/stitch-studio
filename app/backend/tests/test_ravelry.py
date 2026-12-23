"""Ravelry discovery: what may cross from Ravelry, how long it may be kept, how it is fetched, and the stored key.

The API, cache, backup and upgrade cases run in their own process with a fresh data folder (ravelry_scenarios.py)."""
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.error import HTTPError, URLError
from datetime import datetime, timezone

from app.ravelry import client, secrets

PRIVATE = 'private'   # every value that must not cross contains this word


def response(kind='patterns', name='Invented scarf', count=1):
    row = {'id': 7, 'name': name, 'permalink': 'invented-scarf', 'notes': 'private wording', 'notes_html': '<p>private</p>',
           'first_photo': {'url': 'https://example.test/private.jpg'}, 'personal_attributes': {'private': True},
           'pattern_author': {'name': 'Invented designer', 'notes': 'private', 'users': [{'email': 'private@example.test'}]},
           'pattern_sources': [{'private': 1}], 'free': True, 'unknown_field': 'private',
           'yarn_company_name': 'Invented mill', 'yarn_weight': {'name': 'DK', 'private': 'x'}, 'grams': 100, 'yardage': 220,
           'rating_average': 4.5, 'machine_washable': True}
    return {kind: [dict(row, id=7 + n) for n in range(count)],
            'paginator': {'page': 1, 'page_count': 2, 'page_size': 20, 'results': 22, 'last_page': 2, 'secret': 'private'}}


def seeded(craft, first, count=3):
    """A page as Ravelry answers a seeded craft search of the discovery list. A search carries no dates at all."""
    rows = [dict(response()['patterns'][0], id=first + n, name=f'Invented {craft} {n + 1}', permalink=f'invented-{craft}-{n + 1}',
                 pattern_author={'name': f'Invented {craft} designer', 'notes': 'private'}, free=n == 0) for n in range(count)]
    return {'patterns': rows, 'paginator': {'page': 1, 'page_count': 1, 'page_size': 6, 'results': count, 'secret': 'private'}}


def full(number, published, craft='crochet'):
    """One pattern as /patterns.json answers for it: a publication date, and everything that stays on Ravelry."""
    return {'id': number, 'name': 'Invented scarf', 'permalink': 'invented-scarf', 'published': published,
            'created_at': '2020/01/01 00:00:00 -0500', 'updated_at': '2026/01/01 00:00:00 -0500',
            'generally_available': '2019/01/01 00:00:00 -0500', 'craft': {'id': 1, 'name': craft.title(), 'permalink': craft, 'secret': 'private'},
            'notes': 'private wording', 'notes_html': '<p>private</p>', 'photos': [{'url': 'https://example.test/private.jpg'}],
            'first_photo': {'url': 'https://example.test/private.jpg'}, 'personal_attributes': {'queued': True, 'private': 1},
            'pdf_url': 'https://example.test/private.pdf', 'pdf_in_library': True, 'volumes_in_library': [99],
            'download_location': {'url': 'https://example.test/private', 'free': True}, 'comments_count': 12,
            'favorites_count': 34, 'projects_count': 56, 'price': '5.00', 'currency': 'USD', 'gauge': 'private',
            'pattern_author': {'name': 'Invented designer', 'notes': 'private'}, 'unknown_field': 'private'}


def activity(number, kind='added_favorite', at='2026/12/20 10:30:00 -0500', name='invented-friend'):
    """One friend's activity as friends/activity.json answers for it: what crosses, and everything that stays."""
    return {'id': number, 'activity_type_id': 4, 'activity_type_key': kind, 'created_at': at, 'title': f'Invented hat {number}',
            'descriptive_title': 'private: invented-friend faved somebody', 'target_id': 9, 'target_uri': '/projects/private/mittens.json',
            'photo': {'medium_url': 'https://images.example.test/private.jpg'},
            'user': {'id': 77, 'username': name, 'photo_url': 'https://avatars.example.test/private.jpg', 'profile_country_code': 'private'}}


def friends_page(*rows, page=1, pages=1):
    return {'activities': list(rows), 'paginator': {'page': page, 'page_count': pages, 'results': len(rows), 'private': 1}}


class Projection(unittest.TestCase):
    def test_only_listed_metadata_crosses(self):
        patterns, yarns = client.project('patterns', response()), client.project('yarns', response('yarns'))
        self.assertNotIn(PRIVATE, json.dumps([patterns, yarns]))
        self.assertEqual(patterns['items'], [{'id': 7, 'name': 'Invented scarf', 'url': 'https://www.ravelry.com/patterns/library/invented-scarf',
                                              'credit': 'Invented designer', 'free': True}])
        self.assertEqual(yarns['items'], [{'id': 7, 'name': 'Invented scarf', 'url': 'https://www.ravelry.com/yarns/library/invented-scarf',
                                           'credit': 'Invented mill', 'weight': 'DK', 'grams': 100, 'yardage': 220}])
        self.assertEqual({key: patterns[key] for key in ('page', 'pages', 'total')}, {'page': 1, 'pages': 2, 'total': 22})

    def test_only_the_day_and_the_craft_cross_from_pattern_details(self):
        found = client.dated({'patterns': {'101': full(101, '2024-05-01'), '102': full(102, None, 'knitting')}})
        self.assertNotIn(PRIVATE, json.dumps(found))
        self.assertEqual(found, {'dated': [{'id': 101, 'published': '2024-05-01', 'craft': 'crochet', 'price': '5.00', 'currency': 'USD', 'favorites': 34},
                                           {'id': 102, 'published': None, 'craft': 'knitting', 'price': '5.00', 'currency': 'USD', 'favorites': 34}]})
        # ST-164: Ravelry's favourites count, only as a whole number that can be one; anything else is unknown.
        for count in (-1, 1.5, '34', True, None, 2**53):
            with self.subTest(favorites_count=count):
                self.assertIsNone(client.dated({'patterns': {'1': dict(full(1, None), favorites_count=count)}})['dated'][0]['favorites'])
        self.assertEqual(client.dated({'patterns': {'1': dict(full(1, None), favorites_count=0)}})['dated'][0]['favorites'], 0)
        odd = client.dated({'patterns': {'1': dict(full(1, '2024-05-01'), craft={'permalink': 'weaving'}),
                                         '2': dict(full(2, '2024-05-01'), craft='crochet')}})
        self.assertEqual([row['craft'] for row in odd['dated']], ['', ''], 'only crafts this app knows')
        for what, data in (('not an object', []), ('a list of patterns', {'patterns': []}), ('no patterns', {}),
                           ('too many', {'patterns': {str(n): full(n, None) for n in range(client.MOST_DETAILS + 1)}}),
                           ('no id', {'patterns': {'1': {'published': '2024-05-01'}}}),
                           ('a row that is not one', {'patterns': {'1': 'private'}})):
            with self.subTest(what), self.assertRaises(client.Unavailable) as raised:
                client.dated(data)
            self.assertEqual(raised.exception.code, 'ravelry_response_invalid')

    def test_st165_one_patterns_details_cross_as_facts_and_for_a_member_its_description(self):
        row = dict(full(41, '2024-05-01', 'knitting'), yarn_weight={'name': 'DK', 'private': 1}, gauge='22', row_gauge='30',
                   gauge_divisor=4, gauge_pattern='stockinette', yardage=250, yardage_max=300, sizes_available='S, M, L',
                   notes_html='<p>First <b>line</b> &amp; more</p><ul><li>One</li><li>Two <a href="https://example.test/private">x</a></li></ul>'
                              '<script>private()</script><style>.private{}</style><img src="https://example.test/private.jpg">',
                   packs=[{'yarn_id': 1, 'private': 1}], printings=[{'private': 1}], rating_average=4.9, product_id=5)
        app = client.one_pattern({'patterns': {'41': row}}, 41, member=False)['pattern']
        self.assertEqual(set(app), {'id', 'name', 'url', 'credit', 'craft', 'published', 'free', 'price', 'currency', 'weight', 'gauge',
                                    'row_gauge', 'gauge_divisor', 'gauge_pattern', 'yardage', 'yardage_max', 'sizes', 'favorites'})
        self.assertEqual((app['weight'], app['gauge'], app['gauge_divisor'], app['yardage'], app['yardage_max'], app['favorites']),
                         ('DK', '22', 4, 250, 300, 34))
        self.assertEqual(app['url'], 'https://www.ravelry.com/patterns/library/invented-scarf')
        self.assertNotIn('description', app)
        self.assertNotIn('example.test', json.dumps(app))
        member = client.one_pattern({'patterns': {'41': row}}, 41, member=True)['pattern']
        self.assertEqual(member['description'], ['First line & more', '\u2022 One', '\u2022 Two x'])
        self.assertNotIn(PRIVATE, json.dumps(member['description']))
        self.assertNotIn('example.test', json.dumps(member))
        for key, value in (('gauge_divisor', 3), ('gauge_divisor', True), ('yardage', -1), ('yardage', 10**7), ('gauge', ['x']),
                           ('yarn_weight', 'DK'), ('craft', {'permalink': 'weaving'})):
            with self.subTest(key=key, value=value):
                odd = client.one_pattern({'patterns': {'41': dict(row, **{key: value})}}, 41, member=False)['pattern']
                self.assertIn(odd[{'yarn_weight': 'weight'}.get(key, key)], (None, ''))
        smaller = client.one_pattern({'patterns': {'41': dict(row, yardage_max=100)}}, 41, member=False)['pattern']
        self.assertIsNone(smaller['yardage_max'], 'a maximum below the minimum is no range')

    def test_st165_only_the_pattern_asked_for_is_taken(self):
        for data in ({'patterns': {'42': full(42, None)}}, {'patterns': {'41': full(41, None), '42': full(42, None)}},
                     {'patterns': {'41': dict(full(41, None), id='41')}}, {'patterns': {'41': 'x'}}, {'patterns': []}, {'pattern': full(41, None)}, []):
            with self.subTest(data=str(data)[:60]), self.assertRaises(client.Unavailable) as refused:
                client.one_pattern(data, 41, member=True)
            self.assertEqual(refused.exception.code, 'ravelry_response_invalid')
        with self.assertRaises(client.Unavailable) as missing:
            client.one_pattern({'patterns': {}}, 41, member=True)
        self.assertEqual(missing.exception.code, 'ravelry_pattern_missing')

    def test_st165_a_description_is_bounded_plain_text(self):
        self.assertEqual(client.description(None), [])
        self.assertEqual(client.description('<p>   </p>'), [])
        self.assertEqual(client.description('<p>a\u202eb\x00c</p>'), ['abc'])
        many = ''.join(f'<p>Paragraph {n}</p>' for n in range(200))
        self.assertEqual(len(client.description(many)), client.MOST_PARAGRAPHS)
        long = client.description('<p>' + 'x' * 10000 + '</p><p>after</p>')
        self.assertEqual(sum(map(len, long)), client.MOST_DESCRIPTION)
        self.assertEqual(client.description('<svg><text>private</text></svg><p>kept</p>'), ['kept'])

    def test_friends_activity_crosses_as_a_closed_list(self):
        """ST-164: which friend, what kind of thing, the title and when. Photos, other addresses and descriptions stay."""
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        found = client.activities(friends_page(activity(1), activity(2, 'queued-pattern', '2026-12-21T08:00:00Z'), page=1, pages=3), now)
        self.assertNotIn(PRIVATE, json.dumps(found))
        self.assertEqual(found, {'activities': [
            {'id': 1, 'kind': 'added_favorite', 'at': '2026-12-20T15:30:00+00:00', 'title': 'Invented hat 1',
             'friend': {'id': 77, 'username': 'invented-friend', 'url': 'https://www.ravelry.com/people/invented-friend'}},
            {'id': 2, 'kind': 'queued_pattern', 'at': '2026-12-21T08:00:00+00:00', 'title': 'Invented hat 2',
             'friend': {'id': 77, 'username': 'invented-friend', 'url': 'https://www.ravelry.com/people/invented-friend'}}],
            'page': 1, 'pages': 3})
        left_out = (activity(3, 'sent-message'), activity(4, at='2027/01/01 00:00:00 +0000'), activity(5, at='yesterday'),
                    activity(6, at=None), activity(7, name='../../admin'), activity(8, name=''), dict(activity(9), user='private'))
        self.assertEqual(client.activities(friends_page(*left_out), now)['activities'], [], 'unknown kinds, no real time, no friend')
        self.assertEqual(client.activities(friends_page(dict(activity(10), title='<b>Bold</b>\u202ehat')), now)['activities'][0]['title'], 'Bold hat')
        for what, data in (('not an object', []), ('no list', {'activities': {}, 'paginator': {}}), ('no paginator', {'activities': []}),
                           ('too many', friends_page(*(activity(n) for n in range(1, client.MOST_FRIENDS_PAGE + 2)))),
                           ('no id', friends_page({'activity_type_key': 'added_favorite'})), ('not a row', friends_page('private'))):
            with self.subTest(what), self.assertRaises(client.Unavailable) as raised:
                client.activities(data, now)
            self.assertEqual(raised.exception.code, 'ravelry_response_invalid')

    def test_a_listed_price_is_known_or_unknown_and_never_free_by_inference(self):
        # ST-158: the price and its currency as Ravelry lists them; anything doubtful is unknown, and only `free` says free.
        cases = [({'price': '5.00', 'currency': 'USD'}, ('5.00', 'USD')), ({'price': '12', 'currency': 'EUR'}, ('12.00', 'EUR')),
                 ({'price': '7.5', 'currency': 'GBP'}, ('7.50', 'GBP')), ({'price': 8, 'currency': 'CAD'}, ('8.00', 'CAD')),
                 ({'price': ' 4.00 ', 'currency': 'NOK'}, ('4.00', 'NOK')), ({'price': '0007.00', 'currency': 'USD'}, ('7.00', 'USD')),
                 ({'price': '5.00', 'currency': 'USD', 'free': True}, (None, None)),
                 ({'price': '0.00', 'currency': 'USD'}, (None, None)), ({'price': 0, 'currency': 'USD'}, (None, None)),
                 ({'currency': 'USD'}, (None, None)), ({'price': None, 'currency': 'USD'}, (None, None)),
                 ({'price': '5.00'}, (None, None)), ({'price': '5.00', 'currency': 'usd'}, (None, None)),
                 ({'price': '5.00', 'currency': 'US$'}, (None, None)), ({'price': '5.00', 'currency': 'EURO'}, (None, None)),
                 ({'price': '$5.00', 'currency': 'USD'}, (None, None)), ({'price': '5,00', 'currency': 'EUR'}, (None, None)),
                 ({'price': '5.001', 'currency': 'USD'}, (None, None)), ({'price': '-5.00', 'currency': 'USD'}, (None, None)),
                 ({'price': '1e3', 'currency': 'USD'}, (None, None)), ({'price': '12345678.00', 'currency': 'USD'}, (None, None)),
                 ({'price': float('nan'), 'currency': 'USD'}, (None, None)), ({'price': True, 'currency': 'USD'}, (None, None)),
                 ({'price': ['5.00'], 'currency': 'USD'}, (None, None)), ({'price': '٥.00', 'currency': 'USD'}, (None, None)),
                 # ST-158 r2: a number is read as written, never rounded into another amount, and no size makes it fail
                 ({'price': 5.5, 'currency': 'USD'}, ('5.50', 'USD')), ({'price': 5.001, 'currency': 'USD'}, (None, None)),
                 ({'price': 10 ** 400, 'currency': 'USD'}, (None, None))]
        for given, expected in cases:
            with self.subTest(given=repr(given)):
                self.assertEqual(client.listed(given), expected)
        row = dict(full(1, '2024-05-01'), price='9.00', currency='EUR', currency_symbol='private', pretty_price='private',
                   download_location={'url': 'https://example.test/private', 'free': False, 'private': 1})
        answer = client.dated({'patterns': {'1': row}})
        self.assertNotIn(PRIVATE, json.dumps(answer), 'nothing but the price and its code crosses')
        self.assertEqual(sorted(answer['dated'][0]), ['craft', 'currency', 'favorites', 'id', 'price', 'published'])
        self.assertEqual((answer['dated'][0]['price'], answer['dated'][0]['currency']), ('9.00', 'EUR'))

    def test_a_date_is_a_real_day_that_has_come(self):
        from datetime import date
        today = date(2026, 12, 22)
        for value, expected in (('2024-05-01', '2024-05-01'), ('2024/05/01', '2024-05-01'), ('2024/5/1', '2024-05-01'),
                                ('2024-05-01T10:00:00Z', '2024-05-01'), ('2026-12-22', '2026-12-22'),
                                ('2026-12-23', None), ('2099-01-01', None), ('1899-12-31', None), ('2024-02-30', None),
                                ('2024-13-01', None), ('today', None), ('', None), (None, None), (17, None),
                                (str(today), str(today))):
            with self.subTest(value=value):
                self.assertEqual(client.published(value, today), expected)

    def test_links_go_to_ravelry_only(self):
        for slug in ('//elsewhere.test/?token=secret', 'a/../../b', 'javascript:alert(1)', '', None, 'x' * 201):
            data = response()
            data['patterns'][0]['permalink'] = slug
            with self.subTest(slug=slug):
                self.assertEqual(client.project('patterns', data)['items'][0]['url'], 'https://www.ravelry.com/patterns/library/7')

    def test_text_is_plain_and_bounded(self):
        data = response(name='<b>Bold</b>‮ scarf ' + 'x' * 1000)
        name = client.project('patterns', data)['items'][0]['name']
        self.assertLessEqual(len(name), 300)
        self.assertNotIn('<b>', name)
        self.assertNotIn('‮', name)

    def test_malformed_pages_are_refused(self):
        def changed(change):
            data = response()
            change(data)
            return data
        for what, data in (('not an object', []), ('no list', {'patterns': {}, 'paginator': {}}), ('no paginator', {'patterns': []}),
                           ('too many', response(count=21)), ('boolean id', changed(lambda d: d['patterns'][0].update(id=True))),
                           ('negative id', changed(lambda d: d['patterns'][0].update(id=-1))),
                           ('name not text', changed(lambda d: d['patterns'][0].update(name={'x': 1}))),
                           ('row not object', changed(lambda d: d['patterns'].append('x')))):
            with self.subTest(what), self.assertRaises(client.Unavailable) as raised:
                client.project('patterns', data)
            self.assertEqual(raised.exception.code, 'ravelry_response_invalid')
        odd = response()
        odd['paginator'] = {'page': 'one', 'page_count': -3, 'results': 2**60}
        self.assertEqual({k: client.project('patterns', odd)[k] for k in ('page', 'pages', 'total')}, {'page': 1, 'pages': 0, 'total': 0})
        with mock.patch.object(client, 'MOST_ITEM', 200), self.assertRaises(client.Unavailable):
            client.project('patterns', response(count=3))


class Lifetime(unittest.TestCase):
    def test_upstream_rules_within_the_operator_limit(self):
        cases = [({}, 900), ({'Cache-Control': 'public, max-age=60', 'Age': '20'}, 40), ({'Cache-Control': 'max-age=99999'}, 900),
                 ({'Cache-Control': 'max-age=600, s-maxage=30'}, 30), ({'Cache-Control': 'max-age=60', 'Age': '600'}, 0),
                 ({'Cache-Control': 'max-age=soon'}, 0), ({'cache-control': 'No-Cache'}, 0), ({'Cache-Control': 'no-store'}, None),
                 # the installation's own answers: private alone does not forbid keeping them (ST-157)
                 ({'Cache-Control': 'private, max-age=60'}, 60), ({'Cache-Control': 'private="Set-Cookie"'}, 900),
                 ({'Cache-Control': 'max-age=0, private, must-revalidate'}, 0), ({'Cache-Control': 'private, no-store'}, None),
                 ({'Vary': '*'}, None), ({'Expires': 'Thu, 01 Jan 1970 00:01:00 GMT'}, 10),
                 ({'Expires': 'Thu, 01 Jan 1970 00:00:10 GMT'}, 0), ({'Expires': 'not a date'}, 0),
                 ({'Expires': 'Thu, 01 Jan 1970 00:01:00 GMT', 'Cache-Control': 'max-age=300'}, 300),
                 # every digit counts, leading zeros mean nothing, and only ASCII digits are numbers
                 ({'Cache-Control': 'max-age=60', 'Age': '0000000000000060'}, 0), ({'Cache-Control': 'max-age=0000000000000060'}, 60),
                 ({'Cache-Control': 'max-age=6\u00b2'}, 0), ({'Cache-Control': 'max-age=60', 'Age': '\u00b2'}, 0),
                 ({'Cache-Control': 'max-age=\u0666\u0660'}, 0), ({'Cache-Control': 'max-age=60', 'Age': '-5'}, 0),
                 ({'Cache-Control': 'max-age=1' + '0' * 5000}, 900), ({'Cache-Control': 'max-age=1' + '0' * 5000, 'Age': '9' * 5000}, 0)]
        for headers, expected in cases:
            with self.subTest(headers=str(headers)[:80]):
                self.assertEqual(client.lifetime(headers, 900, now=50), expected)
        # large numbers are subtracted before the operator's limit applies
        self.assertEqual(client.lifetime({'Cache-Control': 'max-age=100000', 'Age': '90000'}, 86400), 10000)

    def test_a_304_keeps_a_shorter_earlier_limit(self):
        self.assertEqual(client.lifetime({}, 900, previous=60), 60)
        self.assertEqual(client.lifetime({'ETag': '"x"'}, 900, previous=0), 0)
        self.assertEqual(client.lifetime({'Cache-Control': 'max-age=120'}, 900, previous=60), 120, 'new instructions replace the old')
        self.assertEqual(client.lifetime({}, 300, previous=600), 300, 'never above the operator limit')

    def test_etags_stay_quoted_and_bounded(self):
        for value, kept in (('"abc"', True), ('W/"abc"', True), ('""', True), ('abc', False), ('"a"b"', False), ('"a\r\nX: y"', False),
                            ('"' + 'x' * 600 + '"', False), (None, False), (7, False)):
            with self.subTest(value=value):
                self.assertEqual(client.etag(value), value if kept else None)

    def test_retry_after(self):
        self.assertEqual(client.retry_seconds('42'), 42)
        self.assertEqual(client.retry_seconds('86400'), 86400, 'a long wait is not shortened')
        self.assertEqual(client.retry_seconds('0000000000000060'), 60)
        self.assertEqual(client.retry_seconds('99999999999'), client.MOST_WAIT)
        self.assertEqual(client.retry_seconds('1' + '0' * 5000), client.MOST_WAIT)
        self.assertEqual(client.retry_seconds('Fri, 01 Jan 9999 00:00:00 GMT'), client.MOST_WAIT)
        self.assertEqual(client.retry_seconds('6\u00b2'), 60, 'not a number: a minute')
        self.assertEqual(client.retry_seconds('0'), 1)
        self.assertEqual(client.retry_seconds('Thu, 01 Jan 1970 00:00:00 GMT'), 1)
        self.assertEqual(client.retry_seconds('soon'), 60)
        self.assertEqual(client.retry_seconds(None), 60)


class Transport(unittest.TestCase):
    class Answer(io.BytesIO):
        headers = {'ETag': '"version-1"', 'Cache-Control': 'max-age=60'}

    def opened(self, opener):
        return opener.return_value.open.call_args.args[0]

    def test_fixed_address_credentials_and_conditional_request(self):
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.return_value = self.Answer(json.dumps(response()).encode())
            answer, data, headers = client.fetch('patterns', 'hat & scarf', 2, 'app-user', 'app-secret', '"old"')
            self.assertEqual((answer, len(data['items']), headers['ETag']), (200, 1, '"version-1"'))
            self.assertNotIn(PRIVATE, json.dumps(data))
            request = self.opened(opener)
            self.assertEqual(request.full_url, 'https://api.ravelry.com/patterns/search.json?query=hat+%26+scarf&page=2&page_size=20')
            self.assertEqual(request.get_header('If-none-match'), '"old"')
            self.assertEqual(request.get_header('Authorization'), 'Basic YXBwLXVzZXI6YXBwLXNlY3JldA==')
            self.assertEqual(opener.call_args.args[0].__class__, client.NoRedirect)
            opener.return_value.open.return_value = self.Answer(json.dumps(response('yarns')).encode())
            client.fetch('yarns', 'x', 1, 'u', 'p', 'unquoted')
            self.assertEqual(self.opened(opener).full_url.split('?')[0], 'https://api.ravelry.com/yarns/search.json')
            self.assertIsNone(self.opened(opener).get_header('If-none-match'))
            with self.assertRaises(ValueError):
                client.fetch('people', 'x', 1, 'u', 'p')

    def test_a_seeded_search_sends_only_the_filters_of_the_list(self):
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.return_value = self.Answer(json.dumps(seeded('crochet', 101)).encode())
            answer, data, _ = client.fetch('patterns', '', 1, 'app-user', 'app-secret', filters={'sort': 'date', 'craft': 'crochet'}, size=6)
            self.assertEqual((answer, [item['id'] for item in data['items']]), (200, [101, 102, 103]))
            self.assertEqual(self.opened(opener).full_url,
                             'https://api.ravelry.com/patterns/search.json?page=1&page_size=6&craft=crochet&sort=date')
            self.assertNotIn('query', self.opened(opener).full_url, 'a seeded list asks for no words')
            for filters, size in (({'craft': 'weaving'}, 6), ({'sort': 'popularity'}, 6), ({'personal_attributes': '1'}, 6),
                                  ({'query': 'x'}, 6), ({}, 0), ({}, 21), ({}, '6')):
                with self.subTest(filters=filters, size=size), self.assertRaises(ValueError):
                    client.fetch('patterns', '', 1, 'u', 'p', filters=filters, size=size)

    def test_details_are_asked_only_for_patterns_already_found(self):
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.return_value = self.Answer(json.dumps({'patterns': {'101': full(101, '2024-05-01')}}).encode())
            answer, data, headers = client.details([101, 102], 'app-user', 'app-secret', '"old"')
            self.assertEqual((answer, data['dated'][0]['published'], headers['ETag']), (200, '2024-05-01', '"version-1"'))
            self.assertNotIn(PRIVATE, json.dumps(data))
            self.assertEqual(self.opened(opener).full_url, 'https://api.ravelry.com/patterns.json?ids=101+102')
            self.assertEqual(self.opened(opener).get_header('If-none-match'), '"old"')
            self.assertEqual(self.opened(opener).get_header('Authorization'), 'Basic YXBwLXVzZXI6YXBwLXNlY3JldA==')
            for ids in ([], list(range(1, client.MOST_DETAILS + 2)), [0], [-1], ['101'], [True], [None]):
                with self.subTest(ids=str(ids)[:40]), self.assertRaises(ValueError):
                    client.details(ids, 'u', 'p')
            opener.return_value.open.side_effect = HTTPError('https://api.ravelry.com/patterns.json', 304, '', {'ETag': '"old"'}, io.BytesIO())
            self.assertEqual(client.details([101], 'u', 'p', '"old"')[:2], (304, None))

    def test_st165_one_pattern_is_asked_by_its_number_with_whoever_asks(self):
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.return_value = self.Answer(json.dumps({'patterns': {'41': dict(full(41, '2024-05-01'), gauge='22')}}).encode())
            answer, data, _ = client.pattern(41, client.Bearer('zz-access-1'), None, '"old"')
            self.assertEqual((answer, data['pattern']['id'], data['pattern']['description']), (200, 41, ['private']))
            self.assertEqual(self.opened(opener).full_url, 'https://api.ravelry.com/patterns.json?ids=41')
            self.assertEqual(self.opened(opener).get_header('Authorization'), 'Bearer zz-access-1')
            self.assertEqual(self.opened(opener).get_header('If-none-match'), '"old"')
            opener.return_value.open.return_value = self.Answer(json.dumps({'patterns': {'41': dict(full(41, '2024-05-01'), gauge='22')}}).encode())
            answer, data, _ = client.pattern(41, 'app-user', 'app-secret')
            self.assertNotIn('description', data['pattern'], 'the read-only app never brings a description')
            self.assertNotIn(PRIVATE, json.dumps(data))
            for number in (0, -1, '41', True, None, 2**53):
                with self.subTest(number=number), self.assertRaises(ValueError):
                    client.pattern(number, 'u', 'p')

    def test_friends_activity_is_asked_only_with_the_members_token_for_their_verified_name(self):
        with mock.patch.object(client, 'build_opener') as opener:
            opener.return_value.open.return_value = self.Answer(json.dumps(friends_page(activity(1))).encode())
            answer, data, _ = client.friends_activity('invented-friend', 2, client.Bearer('zz-access-1'), '"old"')
            self.assertEqual((answer, data['activities'][0]['id']), (200, 1))
            self.assertEqual(self.opened(opener).full_url, 'https://api.ravelry.com/people/invented-friend/friends/activity.json?page=2&page_size=25')
            self.assertEqual(self.opened(opener).get_header('Authorization'), 'Bearer zz-access-1')
            for name, page, token, size in (('invented-friend', 1, 'app-user', 25), ('a/b', 1, client.Bearer('t'), 25), ('', 1, client.Bearer('t'), 25),
                                            ('x', 0, client.Bearer('t'), 25), ('x', '1', client.Bearer('t'), 25), ('x', 1, client.Bearer('t'), 51),
                                            ('x', 1, client.Bearer('t'), 0)):
                with self.subTest(name=name, page=page, size=size), self.assertRaises(ValueError):
                    client.friends_activity(name, page, token, size=size)
            opener.return_value.open.return_value = self.Answer(json.dumps(friends_page()).encode())
            client.friends_activity('x', 1, client.Bearer('t'), size=50)
            self.assertIn('page_size=50', self.opened(opener).full_url)

    def test_upstream_failures_say_nothing_of_upstream_text(self):
        url = 'https://api.ravelry.com/patterns/search.json'
        with mock.patch.object(client, 'build_opener') as opener:
            for error, code in [(HTTPError(url, 429, 'private', {'Retry-After': '42'}, io.BytesIO(b'private')), 'ravelry_rate_limited'),
                                (HTTPError(url, 401, 'private', {}, io.BytesIO(b'private')), 'ravelry_credentials_refused'),
                                (HTTPError(url, 403, 'private', {}, io.BytesIO()), 'ravelry_credentials_refused'),
                                (HTTPError(url, 500, 'private', {}, io.BytesIO()), 'ravelry_unavailable'),
                                (HTTPError(url, 302, 'private', {'Location': 'https://elsewhere.test'}, io.BytesIO()), 'ravelry_unavailable'),
                                (URLError('private'), 'ravelry_unavailable'), (TimeoutError('private'), 'ravelry_unavailable')]:
                with self.subTest(code=code, error=type(error).__name__):
                    opener.return_value.open.side_effect = error
                    with self.assertRaises(client.Unavailable) as raised:
                        client.fetch('patterns', 'x', 1, 'u', 'p')
                    self.assertEqual(raised.exception.code, code)
                    self.assertNotIn(PRIVATE, str(raised.exception))
                    self.assertEqual(raised.exception.retry_after, 42 if code == 'ravelry_rate_limited' else 0)
            for error in (http.client.BadStatusLine('private'), http.client.RemoteDisconnected('private')):   # while opening
                opener.return_value.open.side_effect = error
                with self.subTest(opening=type(error).__name__), self.assertRaises(client.Unavailable) as raised:
                    client.fetch('patterns', 'x', 1, 'u', 'p')
                self.assertEqual((raised.exception.code, str(raised.exception)), ('ravelry_unavailable', 'ravelry_unavailable'))

            class BrokenOff(self.Answer):   # the body stops before its length
                def read(self, *args):
                    raise http.client.IncompleteRead(b'{"patterns": [private', 900)
            opener.return_value.open.side_effect = None
            opener.return_value.open.return_value = BrokenOff(b'')
            with self.assertRaises(client.Unavailable) as raised:
                client.fetch('patterns', 'x', 1, 'u', 'p')
            self.assertEqual((raised.exception.code, str(raised.exception)), ('ravelry_unavailable', 'ravelry_unavailable'))
            opener.return_value.open.side_effect = HTTPError(url, 304, '', {'ETag': '"old"'}, io.BytesIO())
            self.assertEqual(client.fetch('patterns', 'x', 1, 'u', 'p', '"old"')[:2], (304, None))

    def test_answers_are_bounded(self):
        with mock.patch.object(client, 'build_opener') as opener:
            for body in (b'x' * (client.MOST_RESPONSE + 1), b'[' * 100000, b'{"patterns": [', b'\xff\xfe', b'1' * 5000):
                opener.return_value.open.side_effect = None
                opener.return_value.open.return_value = self.Answer(body)
                with self.subTest(body=body[:12]), self.assertRaises(client.Unavailable) as raised:
                    client.fetch('patterns', 'x', 1, 'u', 'p')
                self.assertEqual(raised.exception.code, 'ravelry_response_invalid')

    def test_redirects_do_not_forward_credentials(self):
        received = []

        class Destination(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                received.append(self.headers.get('Authorization'))
                self.send_response(200)
                self.end_headers()
        target = ThreadingHTTPServer(('127.0.0.1', 0), Destination)

        class Redirect(Destination):
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', f'http://127.0.0.1:{target.server_port}/elsewhere')
                self.end_headers()
        source = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
        for server in (source, target):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(client, 'API', f'http://127.0.0.1:{source.server_port}'):
                with self.assertRaises(client.Unavailable):
                    client.fetch('patterns', 'x', 1, 'u', 'secret')
            self.assertEqual(received, [])
        finally:
            for server in (source, target):
                server.shutdown()
                server.server_close()


class StoredKey(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.object(secrets, 'DATA_ROOT', self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.key = self.root / '.ravelry.key'

    def test_sealed_with_a_key_of_this_installation(self):
        sealed = secrets.seal('invented-password', 'app-user')
        self.assertNotIn('invented-password', sealed)
        self.assertTrue(sealed.startswith('v1.'))
        self.assertEqual(len(self.key.read_bytes()), 32, 'a 256-bit key')
        self.assertEqual(secrets.open_secret(sealed, 'app-user'), 'invented-password')
        self.assertNotEqual(secrets.seal('invented-password', 'app-user'), sealed, 'a new nonce every time')
        with self.assertRaises(secrets.Missing):
            secrets.open_secret(sealed, 'another-user')   # bound to its username
        tampered = sealed[:-2] + ('A' if sealed[-2] != 'A' else 'B') + sealed[-1]
        with self.assertRaises(secrets.Missing):
            secrets.open_secret(tampered, 'app-user')
        self.assertTrue(secrets.same_secret(sealed, 'app-user', 'invented-password'))
        self.assertFalse(secrets.same_secret(sealed, 'app-user', 'invented-passwore'))
        self.assertFalse(secrets.same_secret(sealed, 'another-user', 'invented-password'))
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ['.ravelry.key'], 'no temporary file is left')
        if os.name != 'nt':
            self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
        first = self.key.read_bytes()
        secrets._create(replace=False)   # as if another process made a key at the same moment
        self.assertEqual(self.key.read_bytes(), first, 'the first key made is kept')
        self.assertEqual(secrets.open_secret(secrets.seal('again', 'u'), 'u'), 'again')

    def test_a_missing_or_different_key_asks_for_the_password_again(self):
        sealed = secrets.seal('invented-password', 'u')
        for what, change in (('removed', lambda: self.key.unlink()), ('another key', lambda: secrets._create(replace=True)),
                             ('not a key', lambda: self.key.write_bytes(b'broken')), ('empty', lambda: self.key.write_bytes(b'')),
                             ('an earlier Fernet key', lambda: self.key.write_bytes(b'A' * 43 + b'='))):
            with self.subTest(what):
                change()
                with self.assertRaises(secrets.Missing):
                    secrets.open_secret(sealed, 'u')
        for value in ('', 'not sealed', 'gAAAAABinvented-earlier-format', 'v1.', 'v1.%%%'):
            with self.assertRaises(secrets.Missing):
                secrets.open_secret(value, 'u')

    def test_saving_again_replaces_a_key_that_cannot_be_read(self):
        self.key.write_bytes(b'half a key')
        sealed = secrets.seal('invented-password', 'u')
        self.assertEqual(secrets.open_secret(sealed, 'u'), 'invented-password')

    def test_a_key_that_cannot_be_written_is_said(self):
        with mock.patch.object(secrets.os, 'open', side_effect=PermissionError('private')), self.assertRaises(secrets.Unwritable):
            secrets.seal('invented-password', 'u')
        self.assertFalse(self.key.exists())

    def test_kept_results_are_sealed_and_named_without_the_search(self):
        with self.assertRaises(secrets.Missing):
            secrets.entry_name('patterns', 'cowl', 1)   # no key, nothing kept
        secrets.seal('invented-password', 'u')
        name = secrets.entry_name('patterns', 'cowl', 1)
        self.assertRegex(name, '^[0-9a-f]{64}$')
        self.assertEqual(name, secrets.entry_name('patterns', 'cowl', 1))
        self.assertNotEqual(name, secrets.entry_name('patterns', 'cowl', 2))
        import hashlib
        self.assertNotIn(name, {hashlib.sha256(text.encode()).hexdigest() for text in ('cowl', '["patterns", "cowl", 1]')}, 'a keyed hash')
        page = b'{"items":[{"name":"Invented cowl"}]}'
        sealed = secrets.seal_entry(page, name, 3)
        self.assertNotIn(b'Invented', sealed)
        self.assertEqual(len(sealed), len(page) + 28)
        self.assertEqual(secrets.open_entry(sealed, name, 3), page)
        for other_name, generation in ((secrets.entry_name('yarns', 'cowl', 1), 3), (name, 4)):
            with self.assertRaises(secrets.Missing):
                secrets.open_entry(sealed, other_name, generation)   # bound to its search and its settings version
        secrets._create(replace=True)
        self.assertNotEqual(secrets.entry_name('patterns', 'cowl', 1), name)
        with self.assertRaises(secrets.Missing):
            secrets.open_entry(sealed, name, 3)


class Integration(unittest.TestCase):
    def test_api_cache_backup_and_upgrade_scenarios(self):
        backend = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            env = {key: value for key, value in os.environ.items() if not key.startswith(('KNITTING_', 'STITCH_', 'TRUSTED_', 'ALLOWED_'))}
            env.update(PYTHONPATH=os.pathsep.join([str(backend), str(backend / 'tests')]),
                       KNITTING_DATA_DIR=str(Path(temporary) / 'data'), KNITTING_LOG_DIR=str(Path(temporary) / 'logs'))
            done = subprocess.run([sys.executable, str(backend / 'tests/ravelry_scenarios.py')], env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-8000:])
            self.assertRegex(done.stderr, r'Ran [1-9]\d* tests')


class Favorites(unittest.TestCase):
    """The member's own Ravelry favourites (client.saved and client.favorites)."""

    def test_saved_patterns_cross_as_search_rows_with_when_they_were_saved(self):
        page = {'favorites': [
            {'id': 1, 'type': 'pattern', 'created_at': '2026/12/01 10:00:00 -0500', 'comment': 'private', 'tag_list': 'private',
             'favorited': full(41, None)},
            {'id': 2, 'type': 'yarn', 'favorited': {'id': 5, 'name': 'private'}},
            {'id': 3, 'type': 'pattern', 'favorited': full(41, None)},             # the same pattern again
            {'id': 4, 'type': 'pattern', 'favorited': {'id': 'x', 'name': 'private'}},
            {'id': 5, 'type': 'pattern', 'created_at': 'soon', 'favorited': dict(full(42, None), name='Second')}],
            'paginator': {'page': 1, 'page_count': 3, 'results': 61, 'secret': 'private'}}
        found = client.saved(page)
        self.assertEqual([item['id'] for item in found['items']], [41, 42])
        row = client.project('patterns', {'patterns': [full(41, None)], 'paginator': {}})['items'][0]
        self.assertEqual(found['items'][0], dict(row, saved=client.moment('2026/12/01 10:00:00 -0500')))
        self.assertTrue(found['items'][0]['saved'])
        self.assertIsNone(found['items'][1]['saved'], 'no usable time is no time')
        self.assertEqual((found['page'], found['pages'], found['total']), (1, 3, 61))
        self.assertNotIn('private', json.dumps(found))
        for broken in (None, {}, {'favorites': {}, 'paginator': {}}, {'favorites': [], 'paginator': None},
                       {'favorites': ['x'], 'paginator': {}}, {'favorites': [{'id': 0}], 'paginator': {}},
                       {'favorites': [{'id': n, 'type': 'pattern'} for n in range(1, 102)], 'paginator': {}}):
            with self.subTest(broken=str(broken)[:40]):
                with self.assertRaises(client.Unavailable):
                    client.saved(broken)

    def test_only_a_member_asks_for_their_own_favourites_and_only_patterns(self):
        token = client.Bearer('invented-token')
        with mock.patch.object(client, '_asked', return_value=(200, {}, {})) as asked:
            client.favorites('invented_knitter', 2, token, '"etag"')
        url = asked.call_args.args[0]
        self.assertEqual(url, 'https://api.ravelry.com/people/invented_knitter/favorites/list.json?types=pattern&page=2&page_size=24')
        self.assertIs(asked.call_args.args[1], token)
        # ST-167: the member's own favourites, projected as client.saved does for a member (with covers).
        shape = asked.call_args.args[4]
        page = {'favorites': [{'id': 1, 'type': 'pattern', 'favorited': {'id': 7, 'name': 'Invented', 'first_photo': {
            'id': 70, 'medium2_url': 'https://images4-a.ravelrycache.com/uploads/x/medium2.jpg', 'copyright_holder': 'Invented Photographer'}}}],
            'paginator': {'page': 1, 'page_count': 1, 'results': 1}}
        self.assertEqual(shape(page), client.saved(page, member=True))
        self.assertEqual(shape(page)['items'][0]['cover']['id'], 70)
        for name, page, who in (('a/b', 1, token), ('invented_knitter', 0, token), ('invented_knitter', 1001, token),
                                ('invented_knitter', 1, 'app-user')):
            with self.subTest(name=name, page=page):
                with self.assertRaises(ValueError):
                    client.favorites(name, page, who)


if __name__ == '__main__':
    unittest.main()
