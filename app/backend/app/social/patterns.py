"""Selected source files on a post. Every answer uses the post's current audience."""
import hashlib
import io
import json
import zipfile

from fastapi import Body, Depends, Request, Response

from app.auth.service import get_current_user
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.projects import revisions
from app.projects.service import _fields
from app.publishing import rights
from app.recipes import exporting
from app.sharing import access, offers
from app.social import policy, shown

MOST_PATTERNS = 8
MOST_BYTES = 40 * 1024 * 1024
ROLES = ('pdf', 'image', 'text')


def files(conn, revision_id):
    return [dict(row) for row in revisions.assets_of(conn, revision_id) if row['role'] in ROLES]


def prepare(conn, user, choices, audience, people):
    if not isinstance(choices, list) or not 1 <= len(choices) <= MOST_PATTERNS:
        fail(400, 'post_pattern_limit', 'Choose up to 8 patterns for one post')
    result, seen = [], set()
    for choice in choices:
        if not isinstance(choice, dict):
            fail(400, 'invalid_request', 'Choose a pattern from your library')
        _fields(choice, {'recipe_id', 'basis', 'statement', 'post_pattern'})
        old = None
        if 'post_pattern' in choice:
            if set(choice) != {'post_pattern'}:
                fail(400, 'invalid_request', 'Choose an existing post pattern or a library pattern')
            old = conn.execute('SELECT a.* FROM social_post_patterns a JOIN social_posts p ON p.id=a.post_id '
                               'WHERE a.id=? AND p.author_id=?', (choice['post_pattern'], user['id'])).fetchone()
            if old is None or conn.execute(f"SELECT {policy.held('post', '?')}", (old['post_id'],)).fetchone()[0]:
                fail(404, 'social_post_not_found', 'This post is no longer available')
            revision = conn.execute('SELECT * FROM pattern_revisions WHERE id=?', (old['revision_id'],)).fetchone()
            recipe_id = revision['recipe_id']
            choice = {'recipe_id': recipe_id, 'basis': old['basis'], 'statement': old['statement']}
        else:
            recipe_id = choice.get('recipe_id')
            if not isinstance(recipe_id, str) or not 1 <= len(recipe_id) <= 300:
                fail(400, 'invalid_request', 'Choose a pattern from your library')
        if recipe_id in seen:
            fail(400, 'invalid_request', 'Each pattern can be included once')
        seen.add(recipe_id)
        prepared = offers._prepare(conn, choice, user, 'pattern', recipe_id, user['id'])['share']
        revision_id = old['revision_id'] if old else prepared['revision_id']
        inherited = rights.own(conn, user, recipe_id)
        if audience == 'public' and ((inherited['basis'] == 'unknown' and prepared['basis'] not in ('own_work', 'permitted'))
                                     or (inherited['basis'] != 'unknown' and not inherited['rights'].get('publish'))):
            fail(409, 'publication_not_permitted', 'This pattern needs permission before it can be shared publicly')
        credit = rights.public(inherited.get('lineage'))
        if audience == 'public' and (rights.unpublished_credit(inherited.get('lineage') or rights.empty())
                                    or rights.unpublished_terms(inherited.get('lineage') or rights.empty())):
            fail(409, 'publication_credit_private', 'This pattern needs public credit before it can be shared publicly')
        picked = files(conn, revision_id)
        if not picked:
            fail(409, 'asset_not_found', 'This pattern has no source files to share')
        if any(not revisions.is_present(asset) for asset in picked):
            fail(409, 'asset_missing', 'A pattern file is no longer available')
        result.append({'revision_id': revision_id, 'basis': prepared['basis'], 'statement': prepared['statement'],
                       'credit': credit, 'files': picked})
    if sum(row['size'] for item in result for row in item['files']) > MOST_BYTES or sum(len(item['files']) for item in result) > 100:
        fail(413, 'post_pattern_limit', 'Choose fewer patterns for this post (up to 40 MB of files)')
    token = hashlib.sha256(json.dumps([user['id'], audience, sorted(people), result], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return result, token


def preview(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    from app.social import posts
    _fields(body, {'patterns', 'audience', 'people'})
    if body.get('audience') not in posts.AUDIENCES:
        fail(400, 'invalid_request', 'Choose who this post is for')
    if (body['audience'] == 'selected') != ('people' in body):
        fail(400, 'invalid_request', 'Choose people only for a selected audience')
    with assets.LIBRARY, database(write=True) as conn:
        policy.taking_part(conn, current_user)
        people = posts._people(conn, current_user['id'], body.get('people')) if body['audience'] == 'selected' else []
        picked, token = prepare(conn, current_user, body.get('patterns'), body['audience'], people)
        return {'preview': token, 'patterns': [describe(conn, item, None) for item in picked]}


def describe(conn, row, attachment_id):
    revision = conn.execute('SELECT title,file_type FROM pattern_revisions WHERE id=?', (row['revision_id'],)).fetchone()
    return {'id': attachment_id, 'title': revision['title'], 'file_type': revision['file_type'],
            'credit': row['credit'] if 'credit' in row.keys() else json.loads(row['credit_json']),
            'files': [{key: asset[key] for key in ('id', 'filename', 'media_type', 'size', 'role')} for asset in files(conn, row['revision_id'])]}


def attached(conn, post_id):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='social_post_patterns'").fetchone():
        return []
    return [describe(conn, row, row['id']) for row in conn.execute('SELECT * FROM social_post_patterns WHERE post_id=? ORDER BY position', (post_id,))]


def save(conn, post_id, picked):
    for position, item in enumerate(picked):
        conn.execute('INSERT INTO social_post_patterns VALUES (?,?,?,?,?,?,?)',
                     (shown.new_id(), post_id, position, item['revision_id'], item['basis'], item['statement'], json.dumps(item['credit'], ensure_ascii=False)))


def _file(post_id, attachment_id, asset_id, request, user):
    from app.social import posts
    with assets.LIBRARY, database() as conn:
        seen = policy.member(conn, user) if user else policy.guest(conn)
        posts._seen_post(conn, seen, post_id)
        row = conn.execute('SELECT revision_id FROM social_post_patterns WHERE id=? AND post_id=?', (attachment_id, post_id)).fetchone()
        asset = next((item for item in files(conn, row['revision_id']) if item['id'] == asset_id), None) if row else None
        if asset is None:
            fail(404, 'asset_not_found', 'This file is no longer available')
        headers = {**exporting._headers(asset['filename'], asset['size']), 'Cache-Control': 'no-store', 'ETag': '"'+asset['sha256']+'"'}
        if request.headers.get('if-none-match') == headers['ETag']:
            headers.pop('Content-Length', None)
            return Response(status_code=304, headers=headers)
        return Response(revisions.read_asset(asset), media_type=asset['media_type'], headers=headers)


def file(post_id: str, attachment_id: str, asset_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    return _file(post_id, attachment_id, asset_id, request, current_user)


def guest_file(post_id: str, attachment_id: str, asset_id: str, request: Request):
    return _file(post_id, attachment_id, asset_id, request, None)


def evidence(conn, post_id):
    """One bounded ZIP per pattern; reports keep the exact files even after source deletion."""
    descriptions, bundles = [], []
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='social_post_patterns'").fetchone():
        return descriptions, bundles
    for row in conn.execute('SELECT * FROM social_post_patterns WHERE post_id=? ORDER BY position', (post_id,)):
        description = describe(conn, row, row['id'])
        descriptions.append(description)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED) as archive:
            archive.writestr('pattern.json', json.dumps(description, ensure_ascii=False))
            for position, item in enumerate(files(conn, row['revision_id'])):
                # A number keeps names distinct and prevents paths supplied in a filename.
                name = item['filename'].replace('\\', '/').rsplit('/', 1)[-1]
                archive.writestr(f'{position+1}-{name}', revisions.read_asset(item))
        data = buffer.getvalue()
        bundles.append(('pattern_file', hashlib.sha256(data).hexdigest(), len(data), 'application/zip', 'pattern.zip', data))
    return descriptions, bundles
