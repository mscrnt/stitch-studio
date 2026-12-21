"""Private immutable reading copies of frozen image revisions.

The source revision never acquires files. Only an explicit native approval makes
a new revision containing the reading PDF and its original-page previews.
"""
import hashlib
import json
import shutil
import uuid

from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.sharing import access

PREFIX, FILENAME = 'reading-', 'reading-pages.pdf'


def ready(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_readings'").fetchone() is not None


def of(conn, revision_id, sha256=None):
    if not ready(conn):
        return None
    row = conn.execute('SELECT * FROM image_readings WHERE revision_id=?', (revision_id,)).fetchone()
    return row if row and (sha256 is None or row['pdf_sha256'] == sha256) else None


def file(row):
    return {'id': PREFIX + row['id'], 'revision_id': row['revision_id'], 'role': 'reading', 'position': 0,
            'filename': FILENAME, 'media_type': 'application/pdf', 'sha256': row['pdf_sha256'], 'size': row['pdf_size'],
            'anchor_asset_id': row['anchor_asset_id']}


def selected(conn, revision_id, asset_id):
    row = of(conn, revision_id)
    return file(row) if row and asset_id == PREFIX + row['id'] else None


def picture(conn, revision_id, sha256, number):
    row = of(conn, revision_id, sha256)
    if not row or not 1 <= number <= len(inputs := json.loads(row['inputs_json'])):
        return None
    item = inputs[number - 1]
    return conn.execute('SELECT * FROM pattern_revision_assets WHERE id=? AND revision_id=? AND sha256=? AND size=?',
                        (item['id'], revision_id, item['sha256'], item['size'])).fetchone()


def covered(conn, revision_id, sha256):
    row = of(conn, revision_id, sha256)
    return {item['sha256'] for item in json.loads(row['inputs_json'])} if row else set()


def prepare(recipe_id, revision_id, user, stop):
    """Bounded rendering outside every lock/transaction; cancellation wins at landing."""
    from app.extraction import service as extraction

    def owned(conn):
        access.member_now(conn, user)
        visibility.require_confirmed(conn, [recipe_id], user)
        if not conn.execute('SELECT 1 FROM pattern_revisions WHERE id=? AND recipe_id=?', (revision_id, recipe_id)).fetchone():
            fail(404, 'source_not_found', 'These pictures are no longer available')

    with database() as conn:
        owned(conn)
        if row := of(conn, revision_id):
            return file(row)
        assets = [dict(item) for item in revisions.assets_of(conn, revision_id) if item['role'] == 'image']
    if not assets:
        fail(404, 'source_not_found', 'Add the pattern pictures first')
    inputs = [{key: item[key] for key in ('id', 'position', 'filename', 'media_type', 'sha256', 'size')} for item in assets]
    canonical = json.dumps(inputs, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    request = {'mode': 'image_pages', 'seconds': 120,
               'inputs': [{key: item[key] for key in ('sha256', 'size', 'media_type')} |
                          {'path': str(revisions.blob_path(item['sha256']))} for item in assets]}
    said, folder = extraction._child(request, stop, 120)
    if folder is None:
        code = said.get('failure', 'internal')
        fail(422, code if code in ('cancelled', 'timeout', 'source_too_large', 'too_many_pages', 'unreadable_image', 'asset_missing', 'asset_changed') else 'image_read_failed',
             'We could not read these pictures. Your originals are still here')
    stored = None
    try:
        with SOURCE_LOCK:
            if stop():
                fail(409, 'cancelled', 'This conversion was stopped')
            with database(write=True) as conn:
                owned(conn)
                if row := of(conn, revision_id):
                    return file(row)
                # The inputs name a frozen revision; no current-library files are consulted.
                stored = revisions.store(folder / 'reading.pdf')
                if stored != (said['result'], said['size']):
                    fail(409, 'asset_changed', 'The reading copy changed before it could be saved')
                identity = str(uuid.uuid4())
                conn.execute('INSERT INTO image_readings VALUES (?,?,?,?,?,?,?,?,?,?)',
                             (identity, revision_id, assets[0]['id'], canonical, hashlib.sha256(canonical.encode()).hexdigest(),
                              *stored, said['profile'], json.dumps(said['tools'], sort_keys=True), now()))
                return file(of(conn, revision_id))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        if stored:
            with SOURCE_LOCK, database(write=True) as conn:
                revisions.discard_unused(conn, [stored[0]])


def inherit(conn, source_revision_id, target_revision_id):
    """Bind an existing reading copy to a metadata-only snapshot of the same images."""
    row=of(conn,source_revision_id)
    if row is None or of(conn,target_revision_id):
        return
    assets={(item['position'],item['filename'],item['sha256'],item['size']):item for item in revisions.assets_of(conn,target_revision_id) if item['role']=='image'}
    inputs=[]
    for item in json.loads(row['inputs_json']):
        asset=assets.get((item['position'],item['filename'],item['sha256'],item['size']))
        if asset is None:fail(409,'guide_source_changed','The original pictures changed. Start a fresh import to use them')
        inputs.append({**item,'id':asset['id']})
    canonical=json.dumps(inputs,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    conn.execute('INSERT INTO image_readings VALUES (?,?,?,?,?,?,?,?,?,?)',
                 (str(uuid.uuid4()),target_revision_id,inputs[0]['id'],canonical,hashlib.sha256(canonical.encode()).hexdigest(),
                  row['pdf_sha256'],row['pdf_size'],row['profile'],row['tools_json'],now()))


def attach(conn, source_revision_id, target_revision_id, sha256):
    """Only a newly approved carrier gains the reading file. Originals stay exact."""
    row = of(conn, source_revision_id, sha256)
    if row is None:
        return
    revision = revisions.assets_of(conn, target_revision_id)
    if any(item['sha256'] == sha256 and item['role'] == 'pdf' for item in revision):
        return
    conn.execute('INSERT INTO pattern_revision_assets (id,revision_id,role,position,filename,media_type,sha256,size) VALUES (?,?,?,?,?,?,?,?)',
                 (str(uuid.uuid4()), target_revision_id, 'pdf', 0, FILENAME, 'application/pdf', row['pdf_sha256'], row['pdf_size']))
    for number, item in enumerate(json.loads(row['inputs_json'])):
        conn.execute('INSERT INTO pattern_revision_assets (id,revision_id,role,position,filename,media_type,sha256,size) VALUES (?,?,?,?,?,?,?,?)',
                     (str(uuid.uuid4()), target_revision_id, 'page', number, item['filename'], item['media_type'], item['sha256'], item['size']))


def extras(conn, revision_id):
    """Known added reading assets, for source-equivalence checks only."""
    native = conn.execute('SELECT source_revision_id,file_sha256 FROM pattern_revision_native WHERE revision_id=?', (revision_id,)).fetchone()
    row = of(conn, native['source_revision_id'], native['file_sha256']) if native else None
    if row is None:
        return set()
    return {('pdf', 0, FILENAME, 'application/pdf', row['pdf_sha256'], row['pdf_size']),
            *(('page', n, item['filename'], item['media_type'], item['sha256'], item['size']) for n, item in enumerate(json.loads(row['inputs_json'])))}


def companion(conn, picked):
    """The reading file accompanies only an explicitly chosen native component."""
    if not picked or not of(conn, picked['source_revision_id'], picked['file_sha256']):
        return None
    return next((dict(item) for item in revisions.assets_of(conn, picked['revision_id']) if item['role'] == 'pdf'
                 and (item['sha256'], item['size'], item['media_type']) ==
                 (picked['file']['sha256'], picked['file']['size'], picked['file']['media_type'])), None)
