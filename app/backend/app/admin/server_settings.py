"""The server settings shown to an administrator, with stale-edit protection."""
from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones

from fastapi import Body, Depends

from app.admin.accounts import _change
from app.auth.service import require_admin
from app.core import runtime
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.projects.service import _fields, _integer


def _shown(conn):
    value = runtime.values(conn)
    zone = value['timezone']
    if zone not in available_timezones():
        zone = 'UTC'
    return {**value, 'timezone': zone, 'timezones': sorted(available_timezones()),
            'local_time': datetime.now(ZoneInfo(zone)).isoformat(timespec='seconds')}


def read(admin: dict = Depends(require_admin)):
    with _change(admin, 'server_settings_read', None, only_check=True) as (conn, _):
        return _shown(conn)


def change(body: dict = Body(...), admin: dict = Depends(require_admin)):
    _fields(body, {'revision', *runtime.KEYS})
    revision = _integer(body.get('revision'), 'revision', 0, 2**53)
    try:
        changes = runtime.normalized({key: value for key, value in body.items() if key != 'revision'})
    except ValueError as error:
        fail(400, 'server_setting_invalid', str(error))
    with _change(admin, 'server_settings_changed', None) as (conn, _):
        current = runtime.values(conn)
        same = all(current[key] == value for key, value in changes.items())
        if revision != current['revision'] and not same:
            fail(409, 'server_settings_stale', 'Someone else saved these settings. Please take a look before saving again.', current=_shown(conn))
        if not same:
            rows = {runtime.PREFIX + key: str(value).lower() if isinstance(value, bool) else value for key, value in changes.items()}
            rows[runtime.PREFIX + 'revision'] = str(current['revision'] + 1)
            conn.executemany('INSERT INTO app_settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', rows.items())
            _log_user_action(conn, admin, 'server_settings_changed', metadata={'changed': sorted(changes)})
        answer = _shown(conn)
    runtime.apply_clock()
    return answer
