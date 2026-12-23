"""What one person chose for their own screens: which menu sections they see, and how large working text reads.

Never a permission. Hiding a section takes nothing away and showing one gives nothing: a section that the person may
not use, or that is not turned on, stays as it is whatever this says. Home, Settings, the project they work on and
signing out are not in the list, so nobody can hide their way out.

Separate from the account settings (theme, language): saving those, or moving around in the app, never writes here.
A change is made on the version that the person saw. The answer is the only confirmation: nothing waits on a device.
"""
import json

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects.revisions import now
from app.projects.service import _fields, _integer, _number
from app.sharing import access

SCHEMA = 1
HIDEABLE = ("projects", "recipes", "community", "inventory", "shared", "timeline", "stats", "help")
# ST-164: 'library' (My Library, the default since v0044) and 'resume' (where one left off, only ever chosen).
START_PAGES = ('library', 'resume', 'home', *HIDEABLE)
DEFAULT = {"schema": SCHEMA, "version": 0, "hidden": [], "reading_scale": 1.0, "start_page": 'library'}


def _read(conn, user_id: str) -> dict:
    row = conn.execute("SELECT * FROM user_preferences WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return dict(DEFAULT)
    hidden = [key for key in json.loads(row["hidden_json"]) if key in HIDEABLE]
    return {"schema": row["schema"], "version": row["version"], "hidden": hidden, "reading_scale": row["reading_scale"], "start_page": row['start_page']}


def get_preferences(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        return {**_read(conn, current_user["id"]), "hideable": list(HIDEABLE)}


def save_preferences(data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: base_version (0 the first time), and hidden and/or reading_scale. 409 "stale" comes with what is saved."""
    _fields(data, {"schema", "base_version", "hidden", "reading_scale", "start_page"})
    if data.get("schema", SCHEMA) != SCHEMA:
        fail(400, "preferences_schema", "These preferences are from another version of the app")
    base = _integer(data.get("base_version"), "base_version", 0, 2**53)
    wanted = {}
    if 'start_page' in data:
        if not isinstance(data['start_page'], str) or data['start_page'] not in START_PAGES:
            fail(400, 'invalid_request', 'Choose a start page from your menu')
        wanted['start_page'] = data['start_page']
    if "hidden" in data:
        hidden = data["hidden"]
        if not isinstance(hidden, list) or any(not isinstance(key, str) or key not in HIDEABLE for key in hidden):
            fail(400, "invalid_request", f"hidden can only name {', '.join(HIDEABLE)}")
        wanted["hidden"] = [key for key in HIDEABLE if key in hidden]   # one order, no repeats
    if "reading_scale" in data:
        wanted["reading_scale"] = round(_number(data["reading_scale"], "reading_scale", 0.8, 2.5), 2)
    if not wanted:
        fail(400, "invalid_request", "There is nothing to save")
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        current = _read(conn, current_user["id"])
        if all(current[key] == value for key, value in wanted.items()):
            return {**current, "hideable": list(HIDEABLE)}   # already so, for example after a lost answer
        if base != current["version"]:
            fail(409, "stale", "These preferences were changed somewhere else", current={**current, "hideable": list(HIDEABLE)})
        after = {**current, **wanted}
        conn.execute("INSERT INTO user_preferences (user_id, schema, version, hidden_json, reading_scale, updated_at, start_page) VALUES (?,?,?,?,?,?,?) "
                     "ON CONFLICT (user_id) DO UPDATE SET version=excluded.version, hidden_json=excluded.hidden_json, "
                     "reading_scale=excluded.reading_scale, updated_at=excluded.updated_at, start_page=excluded.start_page",
                     (current_user["id"], SCHEMA, current["version"] + 1, json.dumps(after["hidden"]), after["reading_scale"], now(), after['start_page']))
        return {**_read(conn, current_user["id"]), "hideable": list(HIDEABLE)}
