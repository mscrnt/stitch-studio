"""Requests to Ravelry with the read-only app credentials or a member's own access token, and the metadata that may
come back from them.

Only https://api.ravelry.com, only the pattern and yarn searches, the pattern details of patterns already found and,
with a member's own token only, their friends' recent activity (ST-164), no redirects (the Authorization header must
not follow one), one bounded answer. `project`, `dated` and `activities` are closed lists: photos, notes,
descriptions, personal attributes, addresses of other answers and anything unknown never cross them, so neither the
cache nor a browser ever sees them. One pattern's details (ST-165, `one_pattern`) are closed too; only for a member's
own connection do they carry its description as plain text and up to six photo addresses on the reviewed image
hosts (pictures.py), which stay in that connection's own cache and on this server. ST-167: with a member's own token,
the seeded lists, their favourites and their friends' activity also carry each row's one documented photo (`cover`),
under the same rules; a search of words never does."""
import base64
import http.client
import json
import math
import re
import socket
import threading
import unicodedata
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.core.webdata import load_json, text
from app.ravelry import pictures

API = 'https://api.ravelry.com'
MOST_RESPONSE = 2 * 1024 * 1024
MOST_ITEM = 65536   # one projected page, in bytes of UTF-8
PAGE_SIZE = 20
TIMEOUT = 10
KINDS = {'patterns': 'patterns/library/', 'yarns': 'yarns/library/'}
MOST_DETAILS = 12   # patterns asked about at once, only for their publication dates
CRAFTS = ('crochet', 'knitting')
# Filters of Ravelry's own pattern search that a seeded discovery list may use: nothing else is ever sent.
FILTERS = {'craft': CRAFTS, 'sort': ('date',)}
_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e\x80-\xff]*"')   # Ravelry's ETags are quoted, and go back quoted
_DAY = re.compile(r'([0-9]{4})[-/]([0-9]{1,2})[-/]([0-9]{1,2})')
EARLIEST = date(1900, 1, 1)   # Ravelry's pattern database does not reach further back
_DECIMAL = re.compile(r'[0-9]+')   # ASCII digits only: str.isdigit would also take superscripts and other scripts
_PRICE = re.compile(r'[0-9]{1,7}(?:\.[0-9]{1,2})?')   # a listed price as Pattern (full) writes it, such as "5.00"
_CURRENCY = re.compile(r'[A-Z]{3}')   # an ISO 4217 code; Ravelry lists PayPal's currencies
# ST-164: friends' activity, as GET /people/{username}/friends/activity.json documents it: pages of at most 50, and
# only these kinds of activity. The documentation writes them with hyphens to ask and with underscores to answer.
FRIENDS_PAGE = 25
MOST_FRIENDS_PAGE = 50
ACTIVITIES = ('added_project_photo', 'added_stash_photo', 'queued_pattern', 'added_favorite', 'added_handspun_photo')
_USERNAME = re.compile(r'[A-Za-z0-9_-]{1,40}')   # a Ravelry username as its people pages write it
_MOMENT = re.compile(r'([0-9]{4})[-/]([0-9]{2})[-/]([0-9]{2})[T ]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)? ?(Z|[+-][0-9]{2}:?[0-9]{2})?')
MOST_SECONDS = 2**31 - 1   # where max-age, s-maxage and Age saturate, as RFC 9111 section 1.2.2 allows
MOST_WAIT = 7 * 24 * 3600   # a longer Retry-After counts as a week; removing or replacing the credentials ends a wait


class Unavailable(Exception):
    def __init__(self, code='ravelry_unavailable', retry_after=0):
        self.code, self.retry_after = code, retry_after
        super().__init__(code)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def decimal(value, most):
    """A delta-seconds value as HTTP writes it, every digit significant (leading zeros mean nothing), saturated at
    `most` without parsing an unbounded number. None when it is not a plain ASCII decimal."""
    if not isinstance(value, str) or not _DECIMAL.fullmatch(value):
        return None
    digits = value.lstrip('0') or '0'
    return most if len(digits) > len(str(most)) else min(int(digits), most)


def etag(value):
    """The ETag as it may be kept and sent back, or None."""
    return value if isinstance(value, str) and len(value) <= 512 and _ETAG.fullmatch(value) else None


def filtered(filters):
    """The on-site search filters that may go with a seeded discovery search, or nothing."""
    chosen = {}
    for name in sorted(filters or {}):
        if name not in FILTERS or filters[name] not in FILTERS[name]:
            raise ValueError('Unknown discovery filter')
        chosen[name] = filters[name]
    return chosen


class Bearer:
    """A member's own access token, in place of the read-only app's username and password (member.py)."""
    def __init__(self, token: str):
        if not isinstance(token, str) or not token or len(token) > 4096 or not token.isascii() or re.search(r'[\x00-\x20\x7f]', token):
            raise ValueError('Unusable access token')
        self.token = token

    def __repr__(self):
        return 'Bearer(...)'   # never the token itself, also not in a traceback


def _authorization(username, password):
    if isinstance(username, Bearer):
        if password is not None:
            raise ValueError('A token goes alone')
        return 'Bearer ' + username.token
    return 'Basic ' + base64.b64encode(f'{username}:{password}'.encode()).decode()


def fetch(kind, query, page, username, password, known_etag=None, *, filters=None, size=PAGE_SIZE, covers=False):
    """(200, projected page, headers) or (304, None, headers). Anything else is Unavailable, without upstream wording.

    An empty query asks for no words: a seeded discovery list says which craft and order it wants instead. `username`
    may be a Bearer, with no password: a member's own request, which is projected exactly as the app's.
    `covers` (ST-167): only the fixed seeded lists ask for them, and only with a member's own token; a search of
    words never carries one, so no photo of it is kept or reaches a browser."""
    if kind not in KINDS:
        raise ValueError('Unknown discovery kind')
    if type(size) is not int or not 1 <= size <= PAGE_SIZE:
        raise ValueError('Unknown discovery size')
    fields = {} if query == '' else {'query': query}
    fields.update({'page': page, 'page_size': size, **filtered(filters)})
    if covers and not (isinstance(username, Bearer) and query == '' and filters):
        raise ValueError('Covers come only with a seeded list of a member')
    return _asked(f'{API}/{kind}/search.json?' + urlencode(fields), username, password, known_etag,
                  lambda data: project(kind, data, covers))


def details(ids, username, password, known_etag=None):
    """The publication dates of patterns a seeded search has already found: (200, {'dated': [...]}, headers) or
    (304, None, headers). Nothing but the day and the craft crosses, and never for anything else."""
    if not ids or len(ids) > MOST_DETAILS or any(type(one) is not int or not 0 < one <= 2**53 - 1 for one in ids):
        raise ValueError('Unknown patterns')
    return _asked(f'{API}/patterns.json?' + urlencode({'ids': ' '.join(str(one) for one in ids)}),
                  username, password, known_etag, dated)


MOST_DESCRIPTION = 6000   # characters of a pattern's description, as plain text (ST-165)
MOST_PARAGRAPHS = 60
MOST_FACT = 200           # characters of one written fact, such as a gauge
GAUGE_DIVISORS = (1, 2, 4)


def pattern(pattern_id, username, password, known_etag=None):
    """ST-165: one pattern, when somebody opens its details: (200, {'pattern': {...}}, headers) or (304, None, headers).

    Asked as GET /patterns.json?ids=<id>, the documented way to Pattern (full) that `details` already uses, for exactly
    one pattern that somebody already sees. With the read-only app's credentials only its facts cross (`facts`); with a
    member's own token also its description, as plain text. Photos, notes as written, personal attributes, downloads,
    PDFs, products, packs, printings, ratings and comments stay on Ravelry."""
    if type(pattern_id) is not int or not 0 < pattern_id <= 2**53 - 1:
        raise ValueError('Unknown pattern')
    member = isinstance(username, Bearer)
    return _asked(f'{API}/patterns.json?' + urlencode({'ids': str(pattern_id)}), username, password, known_etag,
                  lambda data: one_pattern(data, pattern_id, member))


def one_pattern(data, pattern_id, member):
    """The asked pattern from a Pattern (full) map, or Unavailable: another pattern, or more than one, is never taken
    for it. A pattern Ravelry does not list is `ravelry_pattern_missing`."""
    if not isinstance(data, dict) or not isinstance(data.get('patterns'), dict) or len(data['patterns']) > 1:
        raise Unavailable('ravelry_response_invalid')
    rows = list(data['patterns'].values())
    if not rows:
        raise Unavailable('ravelry_pattern_missing')
    row = rows[0]
    if not isinstance(row, dict) or row.get('id') != pattern_id or type(row.get('id')) is not int:
        raise Unavailable('ravelry_response_invalid')
    found = facts(row)
    if member:
        found['description'] = description(row.get('notes_html'))
        found['photos'] = photos(row.get('photos'))
    result = {'pattern': found}
    if len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) > MOST_ITEM:
        raise Unavailable('ravelry_response_invalid')
    return result


def photos(value):
    """ST-165: up to six of a pattern's photos, for its member's own view: the photo's number, its address on one of the
    reviewed image hosts (pictures.usable) and the credit Ravelry gives it, if any. The address stays on the server, in
    the member's own sealed cache (service.photo); a photo on any other host is left out. The credit is the photo's own
    (copyright_holder): a pattern's designer is not taken for the owner of its photos."""
    found, seen = [], set()
    for item in value[:pictures.MOST_LISTED] if isinstance(value, list) else []:
        if len(found) >= pictures.MOST:
            break
        number = item.get('id') if isinstance(item, dict) else None
        if type(number) is not int or not 1 <= number <= 2**53 - 1 or number in seen:
            continue
        url = next((one for one in (pictures.usable(item.get(size)) for size in pictures.SIZES) if one), None)
        if url is None:
            continue
        seen.add(number)
        holder = item.get('copyright_holder')
        found.append({'id': number, 'url': url, 'credit': _fact(holder) if isinstance(holder, str) else ''})
    return found


def _fact(value, limit=MOST_FACT):
    return text(value, limit) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''


def facts(row):
    """What anybody who sees a Ravelry pattern may read in its details: its name and designer, its craft, when it was
    published, whether it is free or what it is listed at, its yarn weight, gauge, yardage and sizes, and how many
    favour it. Each one only when Ravelry says it in the documented shape; nothing is guessed or worked out."""
    slug = row.get('permalink')
    slug = slug if isinstance(slug, str) and re.fullmatch(r'[A-Za-z0-9-]{1,200}', slug) else str(row['id'])
    author = row.get('pattern_author') if isinstance(row.get('pattern_author'), dict) else row.get('designer')
    craft = row.get('craft')
    craft = craft.get('permalink') if isinstance(craft, dict) else ''
    weight = row.get('yarn_weight')
    weight = text(weight.get('name'), 100) if isinstance(weight, dict) and isinstance(weight.get('name'), str) else ''
    price, currency = listed(row)
    divisor = row.get('gauge_divisor')
    least, most = _count(row.get('yardage'), None), _count(row.get('yardage_max'), None)
    return {
        'id': row['id'],
        'name': text(row.get('name'), 300) or str(row['id']),
        'url': 'https://www.ravelry.com/patterns/library/' + quote(slug, safe=''),
        'credit': text(author.get('name'), 200) if isinstance(author, dict) and isinstance(author.get('name'), str) else '',
        'craft': craft if craft in CRAFTS else '',
        'published': published(row.get('published')),
        'free': row['free'] if type(row.get('free')) is bool else None,
        'price': price, 'currency': currency,
        'weight': weight or _fact(row.get('yarn_weight_description'), 100),
        'gauge': _fact(row.get('gauge'), 40),
        'row_gauge': _fact(row.get('row_gauge'), 40),
        'gauge_divisor': divisor if type(divisor) is int and divisor in GAUGE_DIVISORS else None,
        'gauge_pattern': _fact(row.get('gauge_pattern')),
        'yardage': least if least and least <= 100000 else None,
        'yardage_max': most if most and most <= 100000 and (not least or most >= least) else None,
        'sizes': _fact(row.get('sizes_available')),
        'favorites': _count(row.get('favorites_count'), None),
    }


class _Paragraphs(HTMLParser):
    """Pattern notes as Ravelry renders them (notes_html), read as text: a block ends a paragraph, a list item starts
    with a bullet, and every tag, attribute, link address, image, script and style is left out."""
    BLOCKS = {'p', 'div', 'br', 'li', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'pre', 'table', 'tr', 'hr'}
    SKIPPED = {'script', 'style', 'template', 'noscript', 'iframe', 'object', 'svg', 'math'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.line, self.skipping = [], [], 0

    def _end(self):
        line = ' '.join(''.join(self.line).split())
        if line:
            self.parts.append(line)
        self.line = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIPPED:
            self.skipping += 1
        elif tag in self.BLOCKS:
            self._end()
            if tag == 'li' and not self.skipping:
                self.line.append('\u2022 ')

    def handle_startendtag(self, tag, attrs):
        if tag in self.BLOCKS:
            self._end()

    def handle_endtag(self, tag):
        if tag in self.SKIPPED:
            self.skipping = max(0, self.skipping - 1)
        elif tag in self.BLOCKS:
            self._end()

    def handle_data(self, data):
        if not self.skipping:
            self.line.append(data)


def description(value):
    """A pattern's notes as paragraphs of plain text, at most MOST_PARAGRAPHS of them and MOST_DESCRIPTION characters
    together, or []. The browser shows them as text, never as markup."""
    if not isinstance(value, str) or not value.strip():
        return []
    reader = _Paragraphs()
    try:
        reader.feed(value[:200_000])
        reader.close()
    except (AssertionError, ValueError):   # markup too broken to read: no description rather than a wrong one
        return []
    reader._end()
    found, left = [], MOST_DESCRIPTION
    for part in reader.parts:
        plain = ''.join(char for char in part if unicodedata.category(char)[0] != 'C' or char == '\u2022').strip()
        if plain == '\u2022' or not plain:
            continue
        if len(found) == MOST_PARAGRAPHS or left <= 0:
            break
        plain = plain[:left]
        found.append(plain)
        left -= len(plain)
    return found


def friends_activity(name, page, token, known_etag=None, *, size=FRIENDS_PAGE):
    """One page of what this member's Ravelry friends did lately: (200, {'activities': [...], 'page', 'pages'}, headers)
    or (304, None, headers). Only with the member's own token, and only for the username their connection verified."""
    if not isinstance(token, Bearer):
        raise ValueError('Only a member asks about their own friends')
    if not isinstance(name, str) or not _USERNAME.fullmatch(name):
        raise ValueError('Unknown Ravelry username')
    if type(page) is not int or not 1 <= page <= 1000 or type(size) is not int or not 1 <= size <= MOST_FRIENDS_PAGE:
        raise ValueError('Unknown page')
    return _asked(f'{API}/people/{quote(name, safe="")}/friends/activity.json?' + urlencode({'page': page, 'page_size': size}),
                  token, None, known_etag, lambda data: activities(data, member=True))


FAVORITES_PAGE = 24   # favourites per page: whole rows of the Library's grid at 2, 3, 4 and 6 across
MOST_FAVORITES_PAGE = 100   # what Ravelry's documentation accepts


def favorites(name, page, token, known_etag=None, *, size=FAVORITES_PAGE):
    """One page of the patterns this member saved as favourites on Ravelry, newest saved first: (200, {'items': [...],
    'page', 'pages', 'total'}, headers) or (304, None, headers). Only with the member's own token, for the username
    their connection verified, and only patterns (types=pattern)."""
    if not isinstance(token, Bearer):
        raise ValueError('Only a member asks about their own favourites')
    if not isinstance(name, str) or not _USERNAME.fullmatch(name):
        raise ValueError('Unknown Ravelry username')
    if type(page) is not int or not 1 <= page <= 1000 or type(size) is not int or not 1 <= size <= MOST_FAVORITES_PAGE:
        raise ValueError('Unknown page')
    return _asked(f'{API}/people/{quote(name, safe="")}/favorites/list.json?'
                  + urlencode({'types': 'pattern', 'page': page, 'page_size': size}), token, None, known_etag,
                  lambda data: saved(data, member=True))


def saved(data, now=None, member=False):
    """A page of Bookmark (list) entries as My Library may show them: each favourited pattern through the same closed
    list as a search row (project), and when it was saved, which is not when the pattern was published. The member's
    own comment and tags on the favourite, the pattern's photos and anything else stay on Ravelry. An entry of another
    type, or without a usable pattern, is left out; a page of another shape is no answer."""
    if not isinstance(data, dict) or not isinstance(data.get('favorites'), list) or len(data['favorites']) > MOST_FAVORITES_PAGE \
            or not isinstance(data.get('paginator'), dict):
        raise Unavailable('ravelry_response_invalid')
    items, seen = [], set()
    for row in data['favorites']:
        if not isinstance(row, dict) or not _count(row.get('id')):
            raise Unavailable('ravelry_response_invalid')
        found = row.get('favorited')
        if row.get('type') != 'pattern' or not isinstance(found, dict) or not _count(found.get('id')) \
                or not isinstance(found.get('name'), str) or found['id'] in seen:
            continue
        seen.add(found['id'])
        item = project('patterns', {'patterns': [found], 'paginator': {}}, member)['items'][0]
        item['saved'] = moment(row.get('created_at'), now)
        items.append(item)
    paginator = data['paginator']
    pages = _count(paginator.get('page_count'))
    result = {'items': items, 'page': max(1, min(_count(paginator.get('page'), 1), max(pages, 1))), 'pages': pages,
              'total': _count(paginator.get('results'))}
    if len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) > MOST_ITEM:
        raise Unavailable('ravelry_response_invalid')
    return result


LIBRARY_PAGE = 24   # library PDFs per page, as favourites: whole rows of the Library's grid
MOST_LIBRARY_PAGE = 100   # Ravelry's documented default page size; no larger page is asked for
MOST_ATTACHMENTS = 50   # files of one volume looked at
_FILE_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


def library(name, page, token, known_etag=None, *, size=LIBRARY_PAGE):
    """ST-169: one page of the PDFs in this member's own Ravelry library (library/search, type=pdf), newest added
    first: (200, {'items': [...], 'page', 'pages', 'total'}, headers) or (304, None, headers). Ravelry lists PDFs only
    when people search their own library, so only with the member's own token and the username their connection
    verified."""
    if not isinstance(token, Bearer):
        raise ValueError('Only a member asks about their own library')
    if not isinstance(name, str) or not _USERNAME.fullmatch(name):
        raise ValueError('Unknown Ravelry username')
    if type(page) is not int or not 1 <= page <= 1000 or type(size) is not int or not 1 <= size <= MOST_LIBRARY_PAGE:
        raise ValueError('Unknown page')
    return _asked(f'{API}/people/{quote(name, safe="")}/library/search.json?'
                  + urlencode({'type': 'pdf', 'sort': 'added', 'page': page, 'page_size': size}), token, None, known_etag, volumes)


# ST-197: a Volume's own, the small ones first: a cover is fetched once, within pictures.MOST_BYTES and MOST_SIDE.
# ST-198: a library PDF's own photo may come in the smaller sizes alone; a card shows the largest of them there is.
VOLUME_PHOTO_SIZES = (*pictures.SIZES, 'small_url', 'square_url')
VOLUME_PICTURES = ('small_image_url', 'square_image_url', 'cover_image_url')


def _volume(row):
    """A Volume (list or full) as a card shows it: its number, title, author, the pattern it is of and its cover.
    Notes, prices, trade and sale flags stay on Ravelry. ST-197: the cover is its first_photo, or else its own picture
    (VOLUME_PICTURES) on a reviewed image host, under the volume's own number: PDFs in a library came without a
    first_photo, and their cards had no picture. As every cover, its address stays on the server (service.shown_cover)."""
    item = {'id': row['id'], 'name': text(row['title'], 300) if isinstance(row.get('title'), str) else '',
            'credit': text(row['author_name'], 200) if isinstance(row.get('author_name'), str) else '',
            'pattern_id': _count(row.get('pattern_id'), None) or None,
            'files': row['has_downloads'] if type(row.get('has_downloads')) is bool else None}
    item['name'] = item['name'] or str(row['id'])
    if (shown := cover(row.get('first_photo'), VOLUME_PHOTO_SIZES) or _numberless(row.get('first_photo'), row['id'])):
        item['cover'] = shown
    elif (url := next((one for one in (pictures.usable(row.get(name)) for name in VOLUME_PICTURES) if one), None)):
        item['cover'] = {'id': row['id'], 'url': url, 'credit': '', 'ratio': None}
    return item


def _numberless(photo, number):
    """ST-199: a library PDF's own photo that came without a number of its own (seen on a real library page: every
    address usable, its id missing), taken under the volume's own number, as VOLUME_PICTURES are. A copy: the row
    Ravelry gave stays as it came, for _tell_pictures. A photo with a valid number of its own keeps it, and is not
    taken here when none of its sizes is usable; Pattern and Activity photos still need their own (cover)."""
    if not isinstance(photo, dict) or _photo_number(photo.get('id')):
        return None
    return cover({**photo, 'id': number}, VOLUME_PHOTO_SIZES)


def _photo_number(value):
    return type(value) is int and 1 <= value <= 2**53 - 1


def _photo_why(photo):
    """ST-199: why a photo of its own was not taken, said by shape only: never its number or an address."""
    if cover(photo, VOLUME_PHOTO_SIZES):
        return 'usable'
    if _photo_number(photo.get('id')) or not cover({**photo, 'id': 1}, VOLUME_PHOTO_SIZES):
        return 'not usable'
    if 'id' not in photo:
        return 'no photo id'
    kind = type(photo['id']).__name__
    return 'photo id ' + (kind if kind in ('str', 'bool', 'float', 'NoneType', 'list', 'dict') else 'out of range' if kind == 'int' else 'other')


_told_pictures = False
_told_lock = threading.Lock()


def _tell_pictures(rows):
    """ST-197: once, the names (never the values) of the picture fields a library page came with, so that the shape
    Ravelry really gives can be checked without anybody's data. ST-198: each with how many rows had it usable, or why
    not (pictures.why), and the same for the addresses inside a photo of its own. A short line: at most 24 fields, four
    reasons each, and a host's name only when it is off the list and short. ST-199: a photo with usable addresses but
    no number of its own says so (_photo_why)."""
    global _told_pictures
    with _told_lock:
        if _told_pictures or not rows:
            return
        _told_pictures = True
    found: dict[str, dict[str, int]] = {}

    def note(key, reason):
        reasons = found.setdefault(key, {})
        if reason in reasons or len(reasons) < 4:
            reasons[reason] = reasons.get(reason, 0) + 1

    named = re.compile(r'[a-z0-9_]{1,40}')
    for row in rows:
        for key, value in (row.items() if isinstance(row, dict) else ()):
            if isinstance(key, str) and named.fullmatch(key) and isinstance(value, (str, dict)) and value \
                    and any(word in key for word in ('photo', 'image', 'cover', 'picture', 'thumb')):
                if isinstance(value, str):
                    note(key, pictures.why(value) or 'usable')
                    continue
                # ST-198: a photo of its own, with the name of each of its addresses and why that one is not taken.
                # ST-199: said of the photo as Ravelry gave it, not of the copy a card takes under the volume's number.
                note(key, _photo_why(value))
                for inner, address in value.items():
                    if isinstance(inner, str) and named.fullmatch(inner) and (inner == 'url' or inner.endswith('_url')) and isinstance(address, str) and address:
                        note(f'{key}.{inner}', pictures.why(address) or 'usable')
    shown = [f"{key} ({', '.join(f'{reason} x{count}' for reason, count in sorted(reasons.items()))})"
             for key, reasons in sorted(found.items())[:24]]
    import logging
    logging.getLogger(__name__).warning('A Ravelry library page: picture fields %s', ', '.join(shown) or '(none)')


def volumes(data):
    """A page of Volume (list) entries, or Unavailable. A page of another shape is no answer."""
    if not isinstance(data, dict) or not isinstance(data.get('volumes'), list) or len(data['volumes']) > MOST_LIBRARY_PAGE \
            or not isinstance(data.get('paginator'), dict):
        raise Unavailable('ravelry_response_invalid')
    items, seen = [], set()
    for row in data['volumes']:
        if not isinstance(row, dict) or not _count(row.get('id')):
            raise Unavailable('ravelry_response_invalid')
        if row['id'] in seen:
            continue
        seen.add(row['id'])
        items.append(_volume(row))
    _tell_pictures(data['volumes'])
    paginator = data['paginator']
    pages = _count(paginator.get('page_count'))
    result = {'items': items, 'page': max(1, min(_count(paginator.get('page'), 1), max(pages, 1))), 'pages': pages,
              'total': _count(paginator.get('results'))}
    if len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) > MOST_ITEM:
        raise Unavailable('ravelry_response_invalid')
    return result


def volume(volume_id, token, known_etag=None):
    """ST-169: the files of one volume (volumes/show, Volume (full)): (200, {'volume': {...}}, headers) or (304, None,
    headers). Volume (full) does not say whose it is: library.py asks only for a volume that this member's own library
    page listed. Only with the member's own token."""
    if not isinstance(token, Bearer):
        raise ValueError('Only a member asks about their own library')
    if type(volume_id) is not int or not 0 < volume_id <= 2**53 - 1:
        raise ValueError('Unknown volume')
    return _asked(f'{API}/volumes/{volume_id}.json', token, None, known_etag, lambda data: one_volume(data, volume_id))


def one_volume(data, volume_id):
    """The asked volume and its PDFs (VolumeAttachment): each file's attachment number, a safe name, its size, its
    type and its language. Ravelry's browser download address, the thumbnail address and the seller's notes stay
    there. A file is `importable` only when it is a PDF of a size this app takes (at most `most` bytes, or of a size
    Ravelry did not say); the volume being free is never a reason."""
    from app.core.foundation import MAX_PDF_BYTES
    found = data.get('volume') if isinstance(data, dict) else None
    if not isinstance(found, dict) or found.get('id') != volume_id or type(found.get('id')) is not int:
        raise Unavailable('ravelry_response_invalid')
    listed = found.get('volume_attachments')
    if listed is None:
        listed = []
    if not isinstance(listed, list):
        raise Unavailable('ravelry_response_invalid')
    files, seen = [], set()
    for row in listed[:MOST_ATTACHMENTS]:
        if not isinstance(row, dict) or not _count(row.get('product_attachment_id')) or row['product_attachment_id'] in seen:
            continue
        seen.add(row['product_attachment_id'])
        name = row.get('filename') if isinstance(row.get('filename'), str) else ''
        name = _FILE_NAME.sub('_', text(name, 200)).strip(' .') or 'pattern.pdf'
        size = _count(row.get('bytes'), None) or None
        kind = row.get('content_type') if isinstance(row.get('content_type'), str) else ''
        language = row.get('language_code') if isinstance(row.get('language_code'), str) and re.fullmatch(r'[A-Za-z-]{2,12}', row['language_code']) else ''
        files.append({'id': row['product_attachment_id'], 'name': name, 'bytes': size, 'pdf': kind.lower() == 'application/pdf',
                      'language': language, 'importable': kind.lower() == 'application/pdf' and (size is None or size <= MAX_PDF_BYTES)})
    result = {'volume': {**_volume(found), 'attachments': files}}
    if len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) > MOST_ITEM:
        raise Unavailable('ravelry_response_invalid')
    return result


def _asked(url, username, password, known_etag, shape):
    member = isinstance(username, Bearer)
    headers = {'Accept': 'application/json', 'User-Agent': 'StitchStudio-RavelryDiscovery/1',
               'Authorization': _authorization(username, password)}
    if etag(known_etag):
        headers['If-None-Match'] = known_etag
    try:
        response = build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=TIMEOUT)
    except HTTPError as error:
        with error:
            if error.code == 304:
                return 304, None, dict(error.headers.items())
            if error.code == 429:
                raise Unavailable('ravelry_rate_limited', retry_seconds(error.headers.get('Retry-After'))) from None
            if member:
                # A member's token that Ravelry no longer takes is renewed once (member.py). A 403 or 404 is about what
                # was asked, not about the authorization: it never ends the connection.
                raise Unavailable('ravelry_token_refused' if error.code == 401 else 'ravelry_unavailable') from None
            raise Unavailable('ravelry_credentials_refused' if error.code in (401, 403) else 'ravelry_unavailable') from None
    except (URLError, OSError, ValueError, http.client.HTTPException):   # also BadStatusLine and RemoteDisconnected
        raise Unavailable() from None
    try:
        with response:
            raw = response.read(MOST_RESPONSE + 1)
            if len(raw) > MOST_RESPONSE:
                raise Unavailable('ravelry_response_invalid')
            return 200, shape(load_json(raw)), dict(response.headers.items())
    except (ValueError, UnicodeError, RecursionError):
        raise Unavailable('ravelry_response_invalid') from None
    except (OSError, http.client.HTTPException):   # IncompleteRead: the answer broke off
        raise Unavailable() from None


def retry_seconds(value):
    """How long Ravelry asked us to wait, in seconds or as an HTTP date: at least a second and at most a week
    (MOST_WAIT). A minute if it is unreadable."""
    value = (value or '').strip()
    seconds = decimal(value, MOST_WAIT)
    if seconds is None:
        try:
            when = parsedate_to_datetime(value)
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            seconds = int(max(-1, min(MOST_WAIT, (when - datetime.now(timezone.utc)).total_seconds())))
        except (TypeError, ValueError, OverflowError, IndexError):
            seconds = 60
    return max(1, min(MOST_WAIT, seconds))


def _count(value, default=0):
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else default


def cover(value, sizes=pictures.SIZES):
    """ST-167: the one photo a list row documents (Pattern (list) first_photo, Activity (list) photo), for a member's own
    view only: its number, its address on a reviewed image host (pictures.usable), the photo's own credit
    (copyright_holder, never the designer) and its shape (aspect_ratio, within what a card shows). The address stays on
    the server, in that member's connection's own sealed cache; the browser gets the rest (service.shown_cover). None
    when there is no usable photo."""
    if not isinstance(value, dict):
        return None
    number = value.get('id')
    if type(number) is not int or not 1 <= number <= 2**53 - 1:
        return None
    url = next((one for one in (pictures.usable(value.get(size)) for size in sizes) if one), None)
    if url is None:
        return None
    holder, ratio = value.get('copyright_holder'), value.get('aspect_ratio')
    ratio = float(ratio) if type(ratio) in (int, float) and math.isfinite(ratio) and ratio > 0 else None
    return {'id': number, 'url': url, 'credit': _fact(holder) if isinstance(holder, str) else '',
            'ratio': round(min(COVER_RATIOS[1], max(COVER_RATIOS[0], ratio)), 3) if ratio else None}


COVER_RATIOS = (0.8, 1.91)   # width to height: from upright 4:5 to wide 1.91:1, as a picture feed shows them


def project(kind, data, member=False):
    """The page as members may see it with general app credentials: metadata from a closed list, nothing else.
    ST-167: with a member's own token, a pattern also carries its one cover (`cover`), for that member alone."""
    if not isinstance(data, dict) or not isinstance(data.get(kind), list) or len(data[kind]) > PAGE_SIZE \
            or not isinstance(data.get('paginator'), dict):
        raise Unavailable('ravelry_response_invalid')
    items = []
    for row in data[kind]:
        if not isinstance(row, dict) or not _count(row.get('id')) or not isinstance(row.get('name'), str):
            raise Unavailable('ravelry_response_invalid')
        slug = row.get('permalink')
        slug = slug if isinstance(slug, str) and re.fullmatch(r'[A-Za-z0-9-]{1,200}', slug) else str(row['id'])
        item = {'id': row['id'], 'name': text(row['name'], 300) or str(row['id']),
                'url': 'https://www.ravelry.com/' + KINDS[kind] + quote(slug, safe='')}
        if kind == 'patterns':
            author = row.get('pattern_author') if isinstance(row.get('pattern_author'), dict) else row.get('designer')
            item['credit'] = text(author.get('name'), 200) if isinstance(author, dict) and isinstance(author.get('name'), str) else ''
            item['free'] = row['free'] if type(row.get('free')) is bool else None
            if member and (shown := cover(row.get('first_photo'))):
                item['cover'] = shown
        else:
            item['credit'] = text(row['yarn_company_name'], 200) if isinstance(row.get('yarn_company_name'), str) else ''
            weight = row.get('yarn_weight')
            item['weight'] = text(weight['name'], 100) if isinstance(weight, dict) and isinstance(weight.get('name'), str) else ''
            for key in ('grams', 'yardage'):
                item[key] = _count(row.get(key), None)
        items.append(item)
    paginator = data['paginator']
    pages = _count(paginator.get('page_count'))
    result = {'kind': kind, 'items': items, 'page': max(1, min(_count(paginator.get('page'), 1), max(pages, 1))),
              'pages': pages, 'total': _count(paginator.get('results'))}
    if len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) > MOST_ITEM:
        raise Unavailable('ravelry_response_invalid')
    return result


def published(value, today=None):
    """The day Ravelry says a pattern was published, as it is shown on its pattern page, or None.

    Only a real day counts, and only one that has come: a day still ahead, a day before Ravelry existed and anything
    that is not a date are no date at all. The moment we asked is never a publication date."""
    if not isinstance(value, str):
        return None
    found = _DAY.match(value.strip())
    if not found:
        return None
    try:
        day = date(int(found[1]), int(found[2]), int(found[3]))
    except ValueError:
        return None
    today = datetime.now(timezone.utc).date() if today is None else today
    return day.isoformat() if EARLIEST <= day <= today else None


def listed(row):
    """(price, currency) as Ravelry lists a pattern, or (None, None) when that is not known for certain (ST-158).

    A free pattern has no price, a price of zero is not "free" (that is what `free` says), and a price without a
    currency it can be read in is no price: nothing is converted or guessed."""
    price, currency = row.get('price'), row.get('currency')
    if row.get('free') is True or not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
        return None, None
    # A number is read as it is written, never rounded into another amount: 5.5 is "5.5", 5.001 stays "5.001" and is
    # unknown. An integer is bounded before it is written out, so no size of it can fail here.
    if type(price) is int:
        price = str(price) if 0 < price < 10 ** 7 else None
    elif type(price) is float:
        price = repr(price) if math.isfinite(price) else None
    if not isinstance(price, str) or not _PRICE.fullmatch(price.strip()) or not float(price) > 0:
        return None, None
    whole, _, cents = price.strip().partition('.')
    return f"{int(whole)}.{cents.ljust(2, '0')}", currency


def dated(data):
    """Pattern details as a seeded list may use them: the pattern's own id, the day it was published, its craft, and
    the price it is listed at (ST-158).

    Everything else of a full pattern - photos, notes, descriptions, personal attributes, downloads and counts -
    stays on Ravelry."""
    if not isinstance(data, dict) or not isinstance(data.get('patterns'), dict) or len(data['patterns']) > MOST_DETAILS:
        raise Unavailable('ravelry_response_invalid')
    found = []
    for row in data['patterns'].values():
        if not isinstance(row, dict) or not _count(row.get('id')):
            raise Unavailable('ravelry_response_invalid')
        craft = row.get('craft')
        craft = craft.get('permalink') if isinstance(craft, dict) else ''
        price, currency = listed(row)
        found.append({'id': row['id'], 'published': published(row.get('published')),
                      'craft': craft if craft in CRAFTS else '', 'price': price, 'currency': currency,
                      'favorites': _count(row.get('favorites_count'), None)})   # ST-164: how many favour it, if Ravelry says
    return {'dated': found}


def moment(value, now=None):
    """When Ravelry says something happened, in UTC as ISO 8601, or None. A time still ahead, or anything that is not
    a full date and time, is no time at all: the moment we asked never stands in for it."""
    if not isinstance(value, str):
        return None
    found = _MOMENT.fullmatch(value.strip())
    if not found:
        return None
    zone = (found[7] or 'Z').replace(':', '')
    try:
        offset = timezone.utc if zone == 'Z' else datetime.strptime(zone, '%z').tzinfo
        at = datetime(*(int(found[n]) for n in range(1, 7)), tzinfo=offset).astimezone(timezone.utc)
    except ValueError:
        return None
    now = datetime.now(timezone.utc) if now is None else now
    return at.isoformat() if datetime(2007, 1, 1, tzinfo=timezone.utc) <= at <= now else None


def activities(data, now=None, member=False):
    """Friends' activity as a Following list may show it: which friend, what kind of thing they did, the title of what
    they did it to, and when. Their photos, the addresses of other answers (target_uri) and the descriptive title are
    left on Ravelry. An activity of a kind this app does not know, without a time or without a friend, is left out."""
    if not isinstance(data, dict) or not isinstance(data.get('activities'), list) or len(data['activities']) > MOST_FRIENDS_PAGE \
            or not isinstance(data.get('paginator'), dict):
        raise Unavailable('ravelry_response_invalid')
    found = []
    for row in data['activities']:
        if not isinstance(row, dict) or not _count(row.get('id')):
            raise Unavailable('ravelry_response_invalid')
        kind = row.get('activity_type_key')
        kind = kind.replace('-', '_') if isinstance(kind, str) else ''
        who = row.get('user') if isinstance(row.get('user'), dict) else {}
        name, at = who.get('username'), moment(row.get('created_at'), now)
        if kind not in ACTIVITIES or not at or not isinstance(name, str) or not _USERNAME.fullmatch(name):
            continue
        found.append({'id': row['id'], 'kind': kind, 'at': at, 'title': text(row.get('title'), 200),
                      'friend': {'id': _count(who.get('id'), None), 'username': name,
                                 'url': 'https://www.ravelry.com/people/' + quote(name, safe='')}})
        if member and (shown := cover(row.get('photo'))):
            found[-1]['cover'] = shown
    paginator = data['paginator']
    pages = _count(paginator.get('page_count'))
    result = {'activities': found, 'page': max(1, min(_count(paginator.get('page'), 1), max(pages, 1))), 'pages': pages}
    if len(json.dumps(result, ensure_ascii=False, separators=(',', ':')).encode()) > MOST_ITEM:
        raise Unavailable('ravelry_response_invalid')
    return result


def _directives(value):
    found = {}
    for part in (value or '').split(','):
        name, _, argument = part.partition('=')
        if name.strip():
            found.setdefault(name.strip().lower(), argument.strip().strip('"'))
    return found


def lifetime(headers, configured, previous=None, now=None):
    """Seconds that a page may be reused without asking again, or None when it must not be kept at all.

    The operator's TTL is the upper bound. This is the cache of one API client: only the listed fields of answers to
    the installation's own read-only credential, encrypted and bound to its settings, never a member's. So `private`
    alone does not forbid keeping them (ST-157, as Ravelry's API documentation describes keeping answers and asking
    again with their ETag); no-store and Vary: * are never kept. s-maxage comes before max-age, and no-cache or a
    max-age of 0 means: keep it only to ask again with its ETag before any reuse. A 304 without new instructions
    keeps the earlier, possibly shorter, limit; new instructions replace it, always within the operator's TTL.
    A malformed max-age, s-maxage or Age makes the page stale at once.

    A member's own answers follow the same rules, kept only in that member's connection's own cache (member.py),
    which is a private cache in RFC 9111's sense: nobody else ever reads it."""
    headers = {key.lower(): value for key, value in headers.items()}
    control = _directives(headers.get('cache-control'))
    if 'no-store' in control or headers.get('vary', '').strip() == '*':
        return None
    if 'no-cache' in control:
        return 0
    limit = configured if previous is None else min(configured, previous)
    for name in ('s-maxage', 'max-age'):
        if name in control:
            fresh, age = decimal(control[name], MOST_SECONDS), decimal(headers.get('age', '0').strip(), MOST_SECONDS)
            return 0 if fresh is None or age is None else max(0, min(configured, fresh - age))
    if 'expires' in headers:
        try:
            when = parsedate_to_datetime(headers['expires'])
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc).timestamp() if now is None else now
            limit = min(limit, int(when.timestamp() - now))
        except (TypeError, ValueError, OverflowError, IndexError):
            return 0   # an unreadable date means: already expired
    return max(0, limit)
