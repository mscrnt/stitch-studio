"""Personal folders, independent of a pattern's public labels and versions."""
import unicodedata

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.projects.service import _fields, _identifier, _integer, _text
from app.sharing import access


def _folder(conn, user, folder_id):
    access.member_now(conn, user)
    row = conn.execute('SELECT id,name,version FROM pattern_folders WHERE id=? AND owner_id=?', (folder_id, user['id'])).fetchone()
    if row is None:
        fail(404, 'folder_not_found', 'This folder is no longer here')
    return row


def _name(body):
    name = unicodedata.normalize('NFC', _text(body.get('name'), 'name', 80).strip())
    if not name:
        fail(400, 'invalid_request', 'Give your folder a name')
    return name, name.casefold()


def listing(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn, current_user)
        rows = conn.execute('SELECT f.id,f.name,f.version,COUNT(m.recipe_id) AS count FROM pattern_folders f '
                            'LEFT JOIN pattern_folder_members m ON m.folder_id=f.id WHERE f.owner_id=? '
                            'GROUP BY f.id ORDER BY f.name_key,f.id', (current_user['id'],)).fetchall()
        shared = filed_shares(conn, current_user)
        # ST-187: what others share with this person and they filed counts too, as long as it is shared
        return {'folders': [{**dict(row), 'count': row['count'] + sum(1 for folder in shared.values() if folder == row['id'])} for row in rows]}


def filed_shares(conn, user) -> dict:
    """share id -> folder id, for the patterns shared with this person right now that they put in one of their folders."""
    return {row['share_id']: row['folder_id'] for row in conn.execute(
        f"SELECT sf.share_id, sf.folder_id FROM share_folder_members sf JOIN shares s ON s.id=sf.share_id "
        f"JOIN pattern_folders f ON f.id=sf.folder_id AND f.owner_id=s.recipient_id WHERE s.recipient_id=? AND s.kind='pattern' AND {access.LIVE}",
        (user['id'],))}


def create(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {'id', 'name'})
    folder_id = _identifier(body.get('id'), 'id')
    name, key = _name(body)
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        prior = conn.execute('SELECT * FROM pattern_folders WHERE id=?', (folder_id,)).fetchone()
        if prior is not None:
            if prior['owner_id'] != current_user['id']:
                fail(404, 'folder_not_found', 'This folder is no longer here')
            if prior['name'] != name:
                fail(409, 'operation_reused', 'This folder was already created with another name')
            return dict(_folder(conn, current_user, folder_id))
        if conn.execute('SELECT 1 FROM pattern_folders WHERE owner_id=? AND name_key=?', (current_user['id'], key)).fetchone():
            fail(409, 'folder_name_used', 'You already have a folder with this name')
        if conn.execute('SELECT COUNT(*) FROM pattern_folders WHERE owner_id=?', (current_user['id'],)).fetchone()[0] >= 100:
            fail(409, 'too_many', 'You can keep up to 100 folders')
        conn.execute('INSERT INTO pattern_folders(id,owner_id,name,name_key) VALUES (?,?,?,?)', (folder_id, current_user['id'], name, key))
        return dict(_folder(conn, current_user, folder_id))


def rename(folder_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {'name', 'version'})
    version = _integer(body.get('version'), 'version', 1, 2**53)
    name, key = _name(body)
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        row = _folder(conn, current_user, folder_id)
        if row['name'] == name:
            return dict(row)
        if row['version'] != version:
            fail(409, 'stale', 'This folder changed in another window. Open it again', current=dict(row))
        if conn.execute('SELECT 1 FROM pattern_folders WHERE owner_id=? AND name_key=? AND id<>?', (current_user['id'], key, folder_id)).fetchone():
            fail(409, 'folder_name_used', 'You already have a folder with this name')
        conn.execute('UPDATE pattern_folders SET name=?,name_key=?,version=version+1 WHERE id=?', (name, key, folder_id))
        return dict(_folder(conn, current_user, folder_id))


def remove(folder_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {'version'})
    version = _integer(body.get('version'), 'version', 1, 2**53)
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        row = _folder(conn, current_user, folder_id)
        if row['version'] != version:
            fail(409, 'stale', 'This folder changed in another window. Open it again', current=dict(row))
        conn.execute('DELETE FROM pattern_folders WHERE id=?', (folder_id,))
        return {'removed': folder_id}


def move(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: folder_id (or null for none), and recipe_ids (one's own patterns) or share_ids (patterns shared with one, ST-187)."""
    _fields(body, {'folder_id', 'recipe_ids', 'share_ids'})
    if 'share_ids' in body:
        if 'recipe_ids' in body:
            fail(400, 'invalid_request', 'Move own patterns and shared ones apart')
        return _move_shared(body, current_user)
    ids = body.get('recipe_ids')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or any(not isinstance(item, str) or not item or len(item) > 300 for item in ids):
        fail(400, 'invalid_request', 'Choose between 1 and 200 patterns')
    ids = sorted(set(ids))
    folder_id = body.get('folder_id')
    if folder_id is not None:
        folder_id = _identifier(folder_id, 'folder_id')
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, ids, current_user)
        if folder_id is not None:
            _folder(conn, current_user, folder_id)
        conn.executemany('DELETE FROM pattern_folder_members WHERE recipe_id=?', [(item,) for item in ids])
        if folder_id is not None:
            conn.executemany('INSERT INTO pattern_folder_members(recipe_id,folder_id) VALUES (?,?)', [(item, folder_id) for item in ids])
        return {'moved': len(ids), 'folder_id': folder_id}


def _move_shared(body: dict, current_user: dict) -> dict:
    ids = body.get('share_ids')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or any(not isinstance(item, str) or not item or len(item) > 300 for item in ids):
        fail(400, 'invalid_request', 'Choose between 1 and 200 patterns')
    ids = sorted(set(ids))
    folder_id = body.get('folder_id')
    if folder_id is not None:
        folder_id = _identifier(folder_id, 'folder_id')
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        for share_id in ids:   # the same answer as for a share that never was, for anything not shared with this person now
            if access.received(conn, share_id, current_user)['kind'] != 'pattern':
                fail(404, 'share_not_found', 'Nothing is shared with you under this address')
        if folder_id is not None:
            _folder(conn, current_user, folder_id)
        conn.executemany('DELETE FROM share_folder_members WHERE share_id=?', [(item,) for item in ids])
        if folder_id is not None:
            conn.executemany('INSERT INTO share_folder_members(share_id,folder_id) VALUES (?,?)', [(item, folder_id) for item in ids])
        return {'moved': len(ids), 'folder_id': folder_id}


def selected(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {'recipe_ids'})
    ids = body.get('recipe_ids')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or any(not isinstance(item, str) or not item or len(item) > 300 for item in ids):
        fail(400, 'invalid_request', 'Choose between 1 and 200 patterns')
    ids = list(dict.fromkeys(ids))
    with database() as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, ids, current_user)
        rows = {row['id']: dict(row) for row in conn.execute(f"SELECT id,title FROM recipes WHERE id IN ({','.join('?' for _ in ids)})", ids)}
        return {'patterns': [rows[item] for item in ids]}
