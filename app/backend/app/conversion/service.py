"""Durable local import orchestration. Existing bounded workers do all parsing; review is always explicit."""
import hashlib
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone

from fastapi import Body, Depends, HTTPException

from app.auth.service import get_current_user
from app.ai_import import automatic
from app.conversion import stored
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.extraction import manifest, service as extraction
from app.ocr import models as ocr_models
from app.ocr import readings
from app.native import document, service as native
from app.native.crochet_foundations import PROFILE
from app.projects import revisions
from app.projects.service import _fields, _identifier, _integer
from app.sharing import access

_wake = threading.Event()
_paused = threading.Event()
_lock = threading.Lock()
_thread = None
_log = logging.getLogger(__name__)
_ALIVE = "(expires_at IS NULL OR expires_at>?)"
_WORK = "('queued','extracting','reading')"


def settings(value):
    if value is None:
        return {'craft': 'auto', 'language': 'en', 'terminology': 'unknown'}
    if not isinstance(value, dict) or set(value) - {'craft', 'language', 'terminology'}:
        fail(400, 'invalid_request', 'Choose a craft, language and terminology')
    result = {'craft': value.get('craft', 'auto'), 'language': value.get('language', 'en'), 'terminology': value.get('terminology', 'unknown')}
    if result['craft'] not in (*document.CRAFTS, 'auto') or result['language'] not in document.LANGUAGES or result['terminology'] not in document.TERMS:
        fail(400, 'invalid_request', 'Choose a craft, language and terminology')
    return result


def _owned(conn, user, recipe_id):
    access.member_now(conn, user)
    visibility.require_confirmed(conn, [recipe_id], user)


def _row(conn, user, recipe_id, run_id):
    _owned(conn, user, recipe_id)
    row = conn.execute(f'SELECT * FROM native_import_runs WHERE id=? AND owner_id=? AND recipe_id=? AND {_ALIVE}',
                       (run_id, user['id'], recipe_id, stored.stamp())).fetchone()
    if row is None:
        fail(404, 'conversion_not_found', 'This conversion is no longer available')
    return row


def described(row):
    return stored.view(row)


def one(recipe_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        _owned(conn, current_user, recipe_id)
        row=stored.latest(conn, recipe_id, current_user['id'])
        return {'run': {**described(row), 'assistance':automatic.describe(conn,row['id'])} if row else None}


def enqueue(conn, user, recipe_id, revision_id, chosen=None, *, assist=True):
    """Inside confirmation's write transaction; no child or thread is started here."""
    _owned(conn, user, recipe_id)
    active = conn.execute("SELECT * FROM native_import_runs WHERE recipe_id=? AND state IN ('queued','extracting','choices','reading','review') "
                          f'AND {_ALIVE}', (recipe_id, stored.stamp())).fetchone()
    if active:
        if active['revision_id'] != revision_id:
            fail(409, 'conversion_pending', 'A conversion of earlier files is still waiting. Review it or stop it before converting the new files')
        return active
    # An expired waiting review must not block the partial unique index.
    stored.expire(conn)
    row = conn.execute('SELECT id,facts_json FROM pattern_revisions WHERE id=? AND recipe_id=?', (revision_id, recipe_id)).fetchone()
    if row is None:
        fail(404, 'pattern_not_found', 'This pattern is no longer available')
    assets = [dict(item) for item in revisions.assets_of(conn, revision_id) if (item['role'], item['media_type']) in extraction.READABLE]
    manual=json.loads(row['facts_json']).get('text',{}).get('origin')=='edited'
    assets.sort(key=lambda item: (0 if item['role']==('text' if manual else 'pdf') else 1 if item['role'] in ('pdf','text') else 2,item['position']))
    asset = assets[0] if assets else None
    busy = conn.execute("SELECT COUNT(*) FROM native_import_runs WHERE state IN ('queued','extracting','reading')").fetchone()[0] >= 16
    pictures = any(item['role'] == 'image' for item in revisions.assets_of(conn, revision_id))
    state, reason = ('needs_source', 'image_source') if asset is None and not pictures else ('failed', 'conversion_busy') if busy else ('queued', None)
    run_id, stamp = str(uuid.uuid4()), stored.stamp()
    conn.execute('INSERT INTO native_import_runs (id,owner_id,recipe_id,revision_id,asset_id,state,settings_json,failure_code,created_at,updated_at,expires_at) '
                 'VALUES (?,?,?,?,?,?,?,?,?,?,?)', (run_id, user['id'], recipe_id, revision_id, asset['id'] if asset else None, state,
                 json.dumps(settings(chosen), sort_keys=True), reason, stamp, stamp, None if state == 'queued' else stored.after()))
    if assist:
        automatic.enrol(conn,run_id,user)
    return conn.execute('SELECT * FROM native_import_runs WHERE id=?', (run_id,)).fetchone()


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _request(conn, user, recipe_id, operation, purpose, asked):
    prior = conn.execute('SELECT * FROM native_import_requests WHERE user_id=? AND operation_id=?', (user['id'], operation)).fetchone()
    if prior is None:
        return None
    if prior['purpose'] != purpose or prior['request_sha256'] != asked:
        fail(409, 'operation_reused', 'This request was already used for something else')
    try:
        return _row(conn, user, recipe_id, prior['run_id'])
    except HTTPException as exc:
        if exc.status_code == 404:
            fail(410, 'conversion_gone', 'That conversion was removed. Start a new one to try again')
        raise


def _remember(conn, user, operation, purpose, asked, run_id):
    conn.execute('INSERT INTO native_import_requests VALUES (?,?,?,?,?,?)', (user['id'], operation, purpose, asked, run_id, stored.stamp()))


def start(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(data, {'operation_id', 'settings'})
    operation, chosen = _identifier(data.get('operation_id'), 'operation_id'), settings(data.get('settings'))
    asked = _digest([recipe_id, chosen])
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        _owned(conn, current_user, recipe_id)
        if prior := _request(conn, current_user, recipe_id, operation, 'start', asked):
            return {'run': described(prior)}
        revision_id = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=current_user['id'])
        row = enqueue(conn, current_user, recipe_id, revision_id, chosen)
        _remember(conn, current_user, operation, 'start', asked, row['id'])
        answer = described(row)
    wake()
    return {'run': answer}


def choices(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(data, {'operation_id', 'run', 'version', 'settings'})
    operation = _identifier(data.get('operation_id'), 'operation_id')
    version = _integer(data.get('version'), 'version', 1, 2**53)
    chosen = settings(data.get('settings'))
    if chosen['craft'] == 'auto':
        fail(400, 'invalid_request', 'Choose knitting or crochet for this pattern')
    asked = _digest([recipe_id, data.get('run'), data.get('version'), chosen])
    with database(write=True) as conn:
        _owned(conn, current_user, recipe_id)
        if prior := _request(conn, current_user, recipe_id, operation, 'choices', asked):
            return {'run': described(prior)}
        row = _row(conn, current_user, recipe_id, data.get('run'))
        if row['state'] != 'choices' or version != row['version']:
            fail(409, 'conversion_changed', 'This conversion changed. Please open it again')
        conn.execute("UPDATE native_import_runs SET settings_json=?,state='extracting',failure_code=NULL,expires_at=NULL,started_at=?,updated_at=?,version=version+1 WHERE id=?",
                     (json.dumps(chosen, sort_keys=True), stored.stamp(), stored.stamp(), row['id']))
        _remember(conn, current_user, operation, 'choices', asked, row['id'])
        answer = described(conn.execute('SELECT * FROM native_import_runs WHERE id=?', (row['id'],)).fetchone())
    wake()
    return {'run': answer}


def cancel(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(data, {'operation_id', 'run'})
    operation = _identifier(data.get('operation_id'), 'operation_id')
    asked = _digest([recipe_id, data.get('run')])
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        _owned(conn, current_user, recipe_id)
        if prior := _request(conn, current_user, recipe_id, operation, 'cancel', asked):
            return {'run': described(prior)}
        row = _row(conn, current_user, recipe_id, data.get('run'))
        if row['state'] != 'approved':
            _update(conn, row['id'], state='cancelled', finished_at=stored.stamp(), expires_at=stored.after())
        automatic.cancel(conn,row['id'],current_user)
        _remember(conn, current_user, operation, 'cancel', asked, row['id'])
        answer = described(conn.execute('SELECT * FROM native_import_runs WHERE id=?', (row['id'],)).fetchone())
    _stop_jobs(row, current_user)
    return {'run': answer}


def cancel_assistance(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Continue with the editable draft; cancelling help never discards the original import."""
    _fields(data,{'run'})
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        row=_row(conn,current_user,recipe_id,data.get('run'))
        automatic.cancel(conn,row['id'],current_user)
    wake()
    return one(recipe_id,current_user)


def finish(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Choose an already reviewed native revision as the import result. This never approves or repins anything."""
    from app.charts import passing, service as charts
    from app.native import transfers
    _fields(data, {'operation_id', 'run', 'version', 'revision_id'})
    operation = _identifier(data.get('operation_id'), 'operation_id')
    version = _integer(data.get('version'), 'version', 1, 2**53)
    revision_id = _identifier(data.get('revision_id'), 'revision_id')
    asked = _digest([recipe_id, data.get('run'), data.get('version'), revision_id])
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        _owned(conn, current_user, recipe_id)
        if prior := _request(conn, current_user, recipe_id, operation, 'finish', asked):
            return {'run': described(prior)}
        row = _row(conn, current_user, recipe_id, data.get('run'))
        if version != row['version']:
            fail(409, 'conversion_changed', 'This conversion changed. Please open it again')
        if row['state'] not in ('review', 'reading', 'needs_source', 'choices', 'approved'):
            fail(409, 'conversion_changed', 'This conversion was stopped. Please open it again')
        source = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=current_user['id'])
        passing.compatible(conn, recipe_id, revision_id, source)
        written = transfers.native_of(conn, revision_id)
        grid = charts.charts_of(conn, revision_id)
        if not ((written and written['kind'] == 'approved') or any(item['kind'] == 'approved' for item in grid)):
            fail(409, 'conversion_not_reviewed', 'Review and approve the conversion before using it as your pattern')
        _update(conn, row['id'], state='approved', approved_revision_id=revision_id, failure_code=None,
                finished_at=stored.stamp(), expires_at=None)
        _remember(conn, current_user, operation, 'finish', asked, row['id'])
        answer = described(conn.execute('SELECT * FROM native_import_runs WHERE id=?', (row['id'],)).fetchone())
    _stop_jobs(row, current_user)
    return {'run': answer}


def _update(conn, run_id, **fields):
    fields['updated_at'] = stored.stamp()
    conn.execute(f"UPDATE native_import_runs SET {','.join(key+'=?' for key in fields)},version=version+1 WHERE id=?", (*fields.values(), run_id))


def _stop_jobs(row, user):
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        automatic.cancel(conn,row['id'],user)
    for key, worker in (('extraction_id', extraction), ('draft_id', native)):
        if not row[key]:
            continue
        try:
            worker.cancel(row[key], {'operation_id': str(uuid.uuid5(uuid.UUID(row['id']), 'stop:'+key))}, user)
        except HTTPException:
            pass  # a completed or gone personal draft does not become un-approved or recreated


def _work_row(run_id):
    with database() as conn:
        row = conn.execute(f'SELECT n.*, a.media_type FROM native_import_runs n LEFT JOIN pattern_revision_assets a ON a.id=n.asset_id '
                           f'WHERE n.id=? AND n.state IN {_WORK}', (run_id,)).fetchone()
        if row is None:
            return None, None
        user = conn.execute('SELECT * FROM users WHERE id=?', (row['owner_id'],)).fetchone()
        if user is None:
            return None, None
        _owned(conn, dict(user), row['recipe_id'])
        return dict(row), dict(user)


def _land(run_id, user, **fields):
    with database(write=True) as conn:
        row = conn.execute(f'SELECT * FROM native_import_runs WHERE id=? AND state IN {_WORK}', (run_id,)).fetchone()
        if row is None:
            return False
        _owned(conn, user, row['recipe_id'])
        _update(conn, run_id, **fields)
        return True


def identify(words):
    """A conservative draft suggestion from source wording, never a declaration of author intent."""
    words = words[:64_000]
    knit = len(re.findall(r'\b(?:cast[ -]on|knit|purl|knitting|[kp]\d+|k2tog|ssk)\b', words, re.I))
    crochet = len(re.findall(r'\b(?:crochet|magic (?:ring|circle)|sl\s*st|sc|hdc|dc|ch\s*\d+)\b', words, re.I))
    if knit >= 2 and crochet == 0:
        return 'knitting'
    if crochet >= 2 and knit == 0:
        return 'crochet'
    return None


def step(run_id):
    row, user = _work_row(run_id)
    if row is None:
        return
    if row['started_at'] and (datetime.now(timezone.utc) - datetime.fromisoformat(row['started_at'])).total_seconds() > 600:
        if row['state']=='reading' and row['draft_id'] and native.one(row['draft_id'],user)['status']=='open':
            with revisions.SOURCE_LOCK, database(write=True) as conn:
                automatic.cancel(conn,run_id,user)
            _land(run_id,user,state='review',failure_code=None,finished_at=stored.stamp(),expires_at=stored.after())
            return
        _land(run_id, user, state='failed', failure_code='conversion_timeout', finished_at=stored.stamp(), expires_at=stored.after())
        _stop_jobs(row, user)
        return
    if row['state'] == 'queued':
        with database() as conn:
            assist=conn.execute('SELECT ocr_enabled FROM native_import_assistance WHERE run_id=?',(run_id,)).fetchone() if automatic.ready(conn) else None
        ocr_enabled=assist is None or bool(assist[0])
        if row['asset_id'] is None:
            if not ocr_enabled:
                _land(run_id,user,state='needs_source',failure_code='ocr_disabled',finished_at=stored.stamp(),expires_at=stored.after())
                return
            def stopped():
                with database() as conn:
                    return conn.execute("SELECT 1 FROM native_import_runs WHERE id=? AND state='queued'", (run_id,)).fetchone() is None
            reading = readings.prepare(row['recipe_id'], row['revision_id'], user, stopped)
            row['asset_id'], row['media_type'] = reading['id'], reading['media_type']
        made = extraction.create(row['recipe_id'], {'operation_id': str(uuid.uuid5(uuid.UUID(run_id), 'extract')),
                                  'revision_id': row['revision_id'], 'asset_id': row['asset_id'],
                                  'profile': ocr_models.profile(json.loads(row['settings_json'])['language'])
                                  if ocr_enabled and row['media_type'] == 'application/pdf' and json.loads(row['settings_json'])['language'] in ocr_models.PACKS
                                  else manifest.CURRENT_LAYOUT_PROFILE}, user)
        if not _land(run_id, user, extraction_id=made['id'], state='extracting', started_at=stored.stamp()):
            _stop_jobs({**row, 'extraction_id': made['id']}, user)
    elif row['state'] == 'extracting':
        found = extraction.one(row['extraction_id'], user)
        if found['status'] in ('queued', 'running'):
            return
        if found['status'] not in ('complete', 'partial'):
            _land(run_id, user, state='needs_source' if found['status'] == 'needs_ocr' else 'failed',
                  failure_code='needs_ocr' if found['status'] == 'needs_ocr' else found['failure_code'] or found['status'],
                  finished_at=stored.stamp(), expires_at=stored.after())
            return
        chosen = json.loads(row['settings_json'])
        if chosen['craft'] == 'auto':
            pages = extraction.pages(row['extraction_id'], 1, 3, user)['pages']
            words = '\n'.join(region['text'] for page in pages for region in page['regions'])
            chosen['craft'] = identify(words)
            if chosen['craft'] is None:
                _land(run_id, user, state='choices', failure_code='craft_needed', expires_at=stored.after())
                return
        from app.recipes import authoring
        with database() as conn:
            authored=authoring.for_run(conn,run_id) is not None
        made = native.create(row['recipe_id'], {'operation_id': str(uuid.uuid5(uuid.UUID(run_id), 'native:'+_digest(chosen))),
                            'extraction_id': row['extraction_id'], 'profile': 'source-cards/1' if authored else PROFILE, **chosen}, user)
        if not _land(run_id, user, state='reading', draft_id=made['id'], settings_json=json.dumps(chosen, sort_keys=True)):
            _stop_jobs({**row, 'draft_id': made['id']}, user)
    elif row['state'] == 'reading':
        found = native.one(row['draft_id'], user)
        if found['status'] in ('queued', 'running'):
            return
        from app.recipes import authoring
        if found['status'] in ('open','approved') and authoring.finish(row,user):
            return
        if found['status']=='open' and automatic.advance(row,user):
            return
        _land(run_id, user, state='review' if found['status'] in ('open', 'approved') else 'failed',
              failure_code=found['failure_code'], finished_at=stored.stamp(), expires_at=stored.after())


def _loop():
    while True:
        _wake.wait(1)
        _wake.clear()
        if _paused.is_set():
            continue
        with database(write=True) as conn:
            if not stored.ready(conn):
                continue
            stored.expire(conn)
            rows = conn.execute(f'SELECT id FROM native_import_runs WHERE state IN {_WORK} ORDER BY created_at,id LIMIT 16').fetchall()
        for row in rows:
            _advance_safely(row['id'])


def _advance_safely(run_id):
    try:
        step(run_id)
    except Exception as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else {}
        code = detail.get('code', 'conversion_failed') if isinstance(detail, dict) else 'conversion_failed'
        code = code if isinstance(code, str) and re.fullmatch('[a-z_]{1,64}', code) else 'conversion_failed'
        with database(write=True) as conn:
            current = conn.execute(f'SELECT * FROM native_import_runs WHERE id=? AND state IN {_WORK}', (run_id,)).fetchone()
            if current:
                if isinstance(exc, HTTPException) and exc.status_code == 429 and current['attempts'] < 3:
                    _update(conn, run_id, attempts=current['attempts']+1)
                else:
                    _update(conn, run_id, state='failed', failure_code=code, finished_at=stored.stamp(), expires_at=stored.after())
                    automatic.cancel(conn,run_id,{'id':current['owner_id']})
        _log.info('native import %s stopped (%s)', run_id, code)


def wake():
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, name='native-import', daemon=True)
            _thread.start()
    _wake.set()


def recover():
    with database(write=True) as conn:
        if not stored.ready(conn):
            return
        stored.interrupt(conn)
        stored.expire(conn)
    wake()
