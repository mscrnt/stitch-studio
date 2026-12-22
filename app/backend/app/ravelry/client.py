"""Requests to Ravelry with the read-only app credentials, and the metadata that may come back from them.

Only https://api.ravelry.com, only the pattern and yarn searches, no redirects (the Authorization header must not
follow one), one bounded answer. `project` is a closed list: photos, notes, descriptions, personal attributes and
anything unknown never cross it, so neither the cache nor a browser ever sees them."""
import base64
import http.client
import json
import re
import socket
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.core.webdata import load_json, text

API = 'https://api.ravelry.com'
MOST_RESPONSE = 2 * 1024 * 1024
MOST_ITEM = 65536   # one projected page, in bytes of UTF-8
PAGE_SIZE = 20
TIMEOUT = 10
KINDS = {'patterns': 'patterns/library/', 'yarns': 'yarns/library/'}
_ETAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e\x80-\xff]*"')   # Ravelry's ETags are quoted, and go back quoted
_DECIMAL = re.compile(r'[0-9]+')   # ASCII digits only: str.isdigit would also take superscripts and other scripts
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


def fetch(kind, query, page, username, password, known_etag=None):
    """(200, projected page, headers) or (304, None, headers). Anything else is Unavailable, without upstream wording."""
    if kind not in KINDS:
        raise ValueError('Unknown discovery kind')
    url = f'{API}/{kind}/search.json?' + urlencode({'query': query, 'page': page, 'page_size': PAGE_SIZE})
    headers = {'Accept': 'application/json', 'User-Agent': 'StitchStudio-RavelryDiscovery/1',
               'Authorization': 'Basic ' + base64.b64encode(f'{username}:{password}'.encode()).decode()}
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
            raise Unavailable('ravelry_credentials_refused' if error.code in (401, 403) else 'ravelry_unavailable') from None
    except (URLError, OSError, ValueError, http.client.HTTPException):   # also BadStatusLine and RemoteDisconnected
        raise Unavailable() from None
    try:
        with response:
            raw = response.read(MOST_RESPONSE + 1)
            if len(raw) > MOST_RESPONSE:
                raise Unavailable('ravelry_response_invalid')
            return 200, project(kind, load_json(raw)), dict(response.headers.items())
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


def project(kind, data):
    """The page as members may see it with general app credentials: metadata from a closed list, nothing else."""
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


def _directives(value):
    found = {}
    for part in (value or '').split(','):
        name, _, argument = part.partition('=')
        if name.strip():
            found.setdefault(name.strip().lower(), argument.strip().strip('"'))
    return found


def lifetime(headers, configured, previous=None, now=None):
    """Seconds that a page may be reused without asking again, or None when it must not be kept at all.

    The operator's TTL is the upper bound. This is a shared cache, so private and no-store are never kept, s-maxage
    comes before max-age, and no-cache means: keep it only to ask again with its ETag. A 304 without new instructions
    keeps the earlier, possibly shorter, limit; new instructions replace it, always within the operator's TTL.
    A malformed max-age, s-maxage or Age makes the page stale at once."""
    headers = {key.lower(): value for key, value in headers.items()}
    control = _directives(headers.get('cache-control'))
    if control.keys() & {'no-store', 'private'} or headers.get('vary', '').strip() == '*':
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
