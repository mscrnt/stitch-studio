"""Operator choices that can change while the app is running."""
import ipaddress
import os
import sqlite3
import threading
import time
from contextlib import closing
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from starlette.middleware.cors import CORSMiddleware

from app.core.paths import DB_PATH

KEYS = ('ai_enabled', 'timezone', 'trusted_proxies', 'allowed_origins')
PREFIX = 'server_'
_BOOT_ZONE = os.environ.get('TZ', 'UTC') or 'UTC'
_clock_lock = threading.Lock()


def values(conn=None):
    if conn is None:
        try:
            with closing(sqlite3.connect(f'{DB_PATH.resolve().as_uri()}?mode=ro', uri=True, timeout=5)) as conn:
                conn.row_factory = sqlite3.Row
                return values(conn)
        except (sqlite3.Error, OSError):
            return {'ai_enabled': False, 'timezone': 'UTC', 'trusted_proxies': '', 'allowed_origins': '', 'revision': 0}
    kept = {row['key'][len(PREFIX):]: row['value'] for row in conn.execute(
        "SELECT key,value FROM app_settings WHERE key LIKE 'server!_%' ESCAPE '!'")}
    return {
        'ai_enabled': kept.get('ai_enabled', os.environ.get('STITCH_AI_ENABLED', '')).strip().lower() in ('1', 'true', 'yes', 'on'),
        'timezone': kept.get('timezone', _BOOT_ZONE),
        'trusted_proxies': kept.get('trusted_proxies', os.environ.get('TRUSTED_PROXIES', '')),
        'allowed_origins': kept.get('allowed_origins', os.environ.get('ALLOWED_ORIGINS', '')),
        'revision': int(kept.get('revision', '0')),
    }


def networks():
    result = []
    for item in values()['trusted_proxies'].split(','):
        try:
            if item.strip():
                result.append(ipaddress.ip_network(item.strip(), strict=False))
        except ValueError:
            pass  # Ignore an invalid deployment default; in-app changes are validated.
    return result


def normalized(body):
    """Validate the whole choice before any of it is stored."""
    from app.core.mail import validate_origin
    if set(body) - set(KEYS):
        raise ValueError('Choose only the settings shown here.')
    result = {}
    for key, value in body.items():
        if key == 'ai_enabled':
            if type(value) is not bool:
                raise ValueError('Choose whether import assistance is on or off.')
            result[key] = value
            continue
        if not isinstance(value, str) or len(value) > 4000:
            raise ValueError('Please shorten this setting and try again.')
        if key == 'timezone':
            value = value.strip()
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError('Choose a timezone from the list, such as America/Los_Angeles.') from None
            result[key] = value
        else:
            items = [part.strip() for part in value.replace('\n', ',').split(',') if part.strip()]
            if len(items) > 32:
                raise ValueError('Keep this list to 32 addresses or fewer.')
            try:
                items = [str(ipaddress.ip_network(item, strict=False)) if key == 'trusted_proxies' else validate_origin(item) for item in items]
            except ValueError:
                raise ValueError('Check the addresses in this list.') from None
            result[key] = ','.join(dict.fromkeys(items))
    return result


def apply_clock():
    zone = values()['timezone']
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = 'UTC'
    if hasattr(time, 'tzset'):
        with _clock_lock:
            os.environ['TZ'] = zone
            time.tzset()


class ConfiguredCORS:
    """A fresh policy for each request, without mutating an in-flight response."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        origins = [part.strip() for part in values()['allowed_origins'].split(',') if part.strip()]
        handler = CORSMiddleware(self.app, allow_origins=origins, allow_credentials=True,
            allow_methods=['GET', 'POST', 'PUT', 'DELETE'],
            allow_headers=['Content-Type', 'X-Session-Token', 'X-CSRF-Token', 'X-Stitch-User', 'X-Stitch-Library'])
        await handler(scope, receive, send)
