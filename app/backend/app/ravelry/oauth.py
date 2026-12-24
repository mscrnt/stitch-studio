"""A member's own Ravelry authorization (OAuth 2.1): the protocol from oauthlib, the requests from here.

oauthlib (BSD-3-Clause) builds the authorization address with its S256 PKCE challenge, the token and refresh request
bodies, and reads token answers and their errors. Every request goes through `_ask` below, with the same rules as the
read-only search (client.py): only https://auth.ravelry.com and https://api.ravelry.com, no redirects (an
Authorization header must not follow one), ten seconds, a bounded answer, and no wording of Ravelry's passed on.

The client ID and secret go in the Authorization header for the code exchange and every refresh, as Ravelry asks;
never in a body or an address. The ordinary authorization asks for the "offline_access" scope alone: a refresh token.
ST-169: a member who chooses to import their own library PDFs gives a second, separate authorization with
"library-pdf" as well (connections.py keeps it in a row of its own). Nothing here asks for store, message or forum
permissions.

Ravelry documents its access tokens as lasting an hour and asks for "offline_access" to get a refresh token. It does
not document whether a refresh gives a new refresh token or how revocation shows itself; the handling of both
follows RFC 6749 (section 6: keep the old refresh token when the answer has none) and is not a verified fact about
Ravelry.

A token answer is checked field by field before oauthlib reads it (`_checked`): oauthlib trusts the shapes it is given,
drops an expires_in of 0 or null as if it were missing, and fails on a scope that is not a string. Only Ravelry's own words
end an authorization (an OAuth error such as invalid_grant); an answer that cannot be read, of whatever status, is
`ravelry_response_invalid` and never erases a connection that may still be good."""
import base64
import http.client
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener

from oauthlib.oauth2 import WebApplicationClient
from oauthlib.oauth2.rfc6749 import errors as oauth_errors

from app.core.webdata import load_json
from app.ravelry import client

AUTHORIZE = 'https://auth.ravelry.com/oauth2/auth'
TOKEN = 'https://auth.ravelry.com/oauth2/token'
IDENTITY = 'https://api.ravelry.com/current_user.json'
ORIGINS = ('https://auth.ravelry.com/', 'https://api.ravelry.com/')
CALLBACK_PATH = '/api/integrations/ravelry/callback'
SCOPE = 'offline_access'
PDF_SCOPE = 'library-pdf'
SCOPES = {'normal': (SCOPE,), 'library-pdf': (SCOPE, PDF_SCOPE)}
DOWNLOAD_LINK = 'https://api.ravelry.com/product_attachments/{}/generate_download_link.json'
MOST_LINK = 16 * 1024
MOST_URL = 4096
VERIFIER_LENGTH = 64   # RFC 7636 allows 43 to 128 characters
MOST_TOKEN = 64 * 1024
MOST_IDENTITY = 256 * 1024
TIMEOUT = client.TIMEOUT
HOUR = 3600
# How long a token of each purpose is used when Ravelry does not say, and at most. Only the ordinary authorization is
# known: an hour (Ravelry's documentation). ST-169: Ravelry says library-pdf tokens end sooner, without saying when, so
# one is used for a quarter of an hour when Ravelry does not say, and never for longer than the ordinary hour. That is
# this app's assumption, not a fact Ravelry documents.
LIFETIMES = {'normal': (HOUR, HOUR), 'library-pdf': (15 * 60, HOUR)}
MOST_SECONDS = 10 ** 9   # a supplied expires_in beyond this is not a duration but a broken answer
MOST_FIELD = 4096
USER_AGENT = 'StitchStudio-RavelryConnection/1'
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
# Ravelry's refusals that end this authorization: the member has to connect again. A broken or unexpected answer is
# not one of them, so it never erases a connection that may still be good; nothing retries by itself either.
# invalid_request is not one either: it says that our request was malformed, not that the grant ended (oauthlib
# raises it as InvalidClientIdError, which is not listed here).
_FINISHED = (oauth_errors.InvalidGrantError, oauth_errors.InvalidClientError, oauth_errors.UnauthorizedClientError,
             oauth_errors.AccessDeniedError, oauth_errors.InvalidScopeError, oauth_errors.UnsupportedGrantTypeError)
_TEMPORARY = (oauth_errors.TemporarilyUnavailableError, oauth_errors.ServerError)


class Failed(Exception):
    """A safe answer: a code, whether the authorization is over (`finished`), and a wait for 429."""

    def __init__(self, code='ravelry_unavailable', finished=False, retry_after=0):
        self.code, self.finished, self.retry_after = code, finished, retry_after
        super().__init__(code)


def callback(origin: str) -> str:
    """The exact address to register with Ravelry, and the one sent: never taken from a request."""
    return origin + CALLBACK_PATH


def begin(client_id: str, redirect_uri: str, state: str, purpose: str = 'normal') -> tuple[str, str]:
    """(authorization address, PKCE verifier) for a fresh state. A new verifier every time."""
    oauth = WebApplicationClient(client_id)
    verifier = oauth.create_code_verifier(VERIFIER_LENGTH)
    address = oauth.prepare_request_uri(AUTHORIZE, redirect_uri=redirect_uri, scope=list(SCOPES[purpose]), state=state,
                                        code_challenge=oauth.create_code_challenge(verifier, 'S256'),
                                        code_challenge_method='S256')
    return address, verifier


def exchange(client_id: str, secret: str, code: str, verifier: str, redirect_uri: str) -> dict:
    """The tokens for an authorization code, or Failed."""
    oauth = WebApplicationClient(client_id)
    body = oauth.prepare_request_body(code=code, redirect_uri=redirect_uri, include_client_id=False, code_verifier=verifier)
    return _token(oauth, *_ask(TOKEN, body, _basic(client_id, secret), MOST_TOKEN, token=True))


def refresh(client_id: str, secret: str, refresh_token: str) -> dict:
    """New tokens for a refresh token, or Failed. The answer may or may not carry a new refresh token."""
    oauth = WebApplicationClient(client_id)
    body = oauth.prepare_refresh_body(refresh_token=refresh_token)
    return _token(oauth, *_ask(TOKEN, body, _basic(client_id, secret), MOST_TOKEN, token=True))


def identity(access_token: str) -> dict:
    """Who this authorization belongs to on Ravelry: only the user's id and username cross, never User (full)."""
    data = _json(_ask(IDENTITY, None, 'Bearer ' + access_token, MOST_IDENTITY)[1])
    user = data.get('user') if isinstance(data, dict) else None
    if not isinstance(user, dict):
        raise Failed('ravelry_response_invalid')
    number, name = user.get('id'), user.get('username')
    if type(number) is not int or not 0 < number <= 2**53 - 1 or not isinstance(name, str) \
            or not 1 <= len(name) <= 128 or _CONTROL.search(name) or name != name.strip():
        raise Failed('ravelry_response_invalid')
    return {'id': number, 'username': name}


def granted(scope: str, purpose: str) -> bool:
    """Whether the scope Ravelry reported allows what this purpose needs. A scope it left out says nothing against it;
    one it sent without library-pdf means the member did not allow PDF downloads."""
    if purpose != 'library-pdf' or not scope:
        return True
    return PDF_SCOPE in scope.split()


def download_link(access_token: str, attachment_id: int) -> str:
    """ST-169: the address of one PDF of this member's own library, made by Ravelry for this request
    (product_attachments/generate_download_link, library-pdf). It is a capability that expires: it is held in memory
    for the one download (library.py) and never logged, kept, shown or used for anything else. Ravelry counts these
    requests, at most 100 a day; nothing here asks twice by itself."""
    if type(attachment_id) is not int or not 0 < attachment_id <= 2**53 - 1:
        raise ValueError('Unknown attachment')
    data = _json(_ask(DOWNLOAD_LINK.format(attachment_id), '', 'Bearer ' + access_token, MOST_LINK, missing='ravelry_download_refused')[1])
    link = data.get('download_link') if isinstance(data, dict) else None
    url = link.get('url') if isinstance(link, dict) else None
    if not isinstance(url, str) or not 0 < len(url) <= MOST_URL or not url.isascii() or _CONTROL.search(url) or ' ' in url:
        raise Failed('ravelry_response_invalid')
    return url


def _seconds(value):
    """A supplied expires_in as whole seconds, or None when it is not a positive duration (0, negative, a boolean, a
    fraction, words, or absurdly long)."""
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 10:
        value = int(value)
    return value if type(value) is int and 0 < value <= MOST_SECONDS else None


def lifetime(tokens: dict, purpose: str) -> int:
    """Seconds an access token of this purpose is used: what Ravelry said, at most the purpose's limit, and the
    purpose's usual lifetime only when Ravelry said nothing. A supplied value that is no duration is a broken answer:
    it never makes a token good for an hour."""
    usual, most = LIFETIMES[purpose]
    if tokens.get('expires_in') is None:   # _checked's mark for a lifetime Ravelry left out, never Ravelry's own null
        return usual
    seconds = _seconds(tokens['expires_in'])
    if seconds is None:
        raise Failed('ravelry_response_invalid')
    return min(seconds, most)


def _basic(client_id: str, secret: str) -> str:
    # RFC 6749 section 2.3.1: both are form-encoded before they are joined.
    return 'Basic ' + base64.b64encode(f"{quote(client_id, safe='')}:{quote(secret, safe='')}".encode()).decode()


def _json(raw: bytes):
    try:
        return load_json(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise Failed('ravelry_response_invalid') from None


def _word(value, most=MOST_FIELD) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= most and value.isascii() and not _CONTROL.search(value)


def _checked(data, refused: bool) -> dict:
    """Only the fields that are read, each in the shape RFC 6749 gives it, for oauthlib to parse; anything else is a
    broken answer. A refusal (HTTP 400 or 401) has to say which OAuth error it is, or it says nothing."""
    if not isinstance(data, dict):
        raise Failed('ravelry_response_invalid')
    if 'error' in data or refused:
        if not _word(data.get('error'), 128):
            raise Failed('ravelry_response_invalid')
        return {'error': data['error']}   # Ravelry's description, address and state are never read or passed on
    access, kind, renewal, scope = (data.get(key) for key in ('access_token', 'token_type', 'refresh_token', 'scope'))
    if not _word(access) or not _word(kind, 64) or kind.lower() != 'bearer' \
            or (renewal is not None and not _word(renewal)) or (scope is not None and not (isinstance(scope, str) and len(scope) <= 512 and not _CONTROL.search(scope))):
        raise Failed('ravelry_response_invalid')
    shown = {'access_token': access, 'token_type': kind}
    if renewal is not None:
        shown['refresh_token'] = renewal
    if scope:
        shown['scope'] = scope
    # Only a lifetime Ravelry left out is the documented hour. One it sent, even null, has to be a duration.
    if 'expires_in' in data:
        seconds = _seconds(data['expires_in'])
        if seconds is None:
            raise Failed('ravelry_response_invalid')
        shown['expires_in'] = seconds
    return shown


def _token(oauth: WebApplicationClient, status: int, raw: bytes) -> dict:
    shown = _checked(_json(raw), status != 200)
    try:
        # No expected scope is passed: oauthlib would then refuse a widened scope with a Warning. The granted scope is
        # recorded, and nothing but offline_access is ever asked for.
        tokens = dict(oauth.parse_request_body_response(json.dumps(shown)))
    except _TEMPORARY:
        raise Failed('ravelry_unavailable') from None
    except _FINISHED:
        raise Failed('ravelry_authorization_refused', finished=True) from None
    except (oauth_errors.OAuth2Error, Warning, ValueError, TypeError, AttributeError, OverflowError, KeyError):
        raise Failed('ravelry_response_invalid') from None   # also an OAuth error that is not one of the above
    if 'error' in shown:   # an error that oauthlib did not raise is still no token
        raise Failed('ravelry_response_invalid')
    return {'access_token': shown['access_token'], 'refresh_token': shown.get('refresh_token'),
            'expires_in': shown.get('expires_in'), 'scope': shown.get('scope', '')}


def _ask(url: str, body, authorization: str, most: int, *, token=False, missing='') -> tuple[int, bytes]:
    """(HTTP status, body) of one bounded request; a refusal of the token endpoint (400, 401) comes back to be read."""
    if not url.startswith(ORIGINS):
        raise ValueError('Only Ravelry')
    headers = {'Accept': 'application/json', 'User-Agent': USER_AGENT, 'Authorization': authorization}
    data = None
    if body is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
        data = body.encode()
    try:
        response = build_opener(client.NoRedirect()).open(Request(url, data=data, headers=headers), timeout=TIMEOUT)
    except HTTPError as error:
        with error:
            if error.code == 429:
                raise Failed('ravelry_rate_limited', retry_after=client.retry_seconds(error.headers.get('Retry-After'))) from None
            if error.code >= 500:
                raise Failed('ravelry_unavailable') from None
            if token and error.code in (400, 401):
                # RFC 6749 section 5.2: the error is in the body, and oauthlib reads it.
                try:
                    raw = error.read(most + 1)
                except (OSError, http.client.HTTPException):
                    raw = b''
                if 0 < len(raw) <= most:
                    return error.code, raw
                # Unreadable, empty or too long: that is no invalid_grant or other refusal of Ravelry's, so the
                # connection stays as it was.
                raise Failed('ravelry_response_invalid') from None
            if not token and error.code in (401, 403):   # Ravelry: a 401 means the member authorizes again
                raise Failed('ravelry_authorization_refused', finished=True) from None
            if missing and error.code == 404:   # ST-169: the file is no longer there for this member
                raise Failed(missing) from None
            raise Failed('ravelry_unavailable') from None
    except (URLError, OSError, ValueError, http.client.HTTPException):
        raise Failed('ravelry_unavailable') from None
    try:
        with response:
            raw = response.read(most + 1)
    except (OSError, http.client.HTTPException):
        raise Failed('ravelry_unavailable') from None
    if len(raw) > most:
        raise Failed('ravelry_response_invalid')
    return getattr(response, 'status', 200), raw
