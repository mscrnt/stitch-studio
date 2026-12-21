"""Choose and prepare charts for an explicit audience. All material is derived in the bounded child."""
import hashlib
import json
import shutil
import time
import uuid

from app.charts import stored, transfer
from app.core.database import database
from app.core.errors import fail
from app.native import transfers as native
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now

ROLES = native.ROLES
SECONDS = 60


def choices(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 12:
        fail(400, 'invalid_request', 'Choose at most twelve charts')
    result, seen = [], set()
    for item in value:
        if not isinstance(item, dict) or set(item) - {'revision', 'position', 'explanations'} \
                or not isinstance(item.get('revision'), str) or not 0 < len(item['revision']) <= 64 \
                or isinstance(item.get('position'), bool) or not isinstance(item.get('position'), int) or not 0 <= item['position'] <= 11:
            fail(400, 'invalid_request', 'Each chart needs its chosen version and position')
        key = item['revision'], item['position']
        if key in seen:
            fail(400, 'chart_duplicate', 'Choose each chart once')
        seen.add(key)
        try:
            explanations = transfer.explanations_of(item.get('explanations'))
        except transfer.document.Invalid:
            fail(400, 'invalid_request', 'Each chart explanation is plain text of at most 500 characters')
        result.append({'revision': item['revision'], 'position': item['position'], 'explanations': explanations})
    return result


def compatible(conn, recipe_id, selected, current):
    """Component carriers differ by fingerprint; the underlying files and facts must still be exactly today's snapshot."""
    rows = [conn.execute('SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?', (value, recipe_id)).fetchone()
            for value in (selected, current)]
    if not all(rows):
        fail(404, 'chart_not_found', 'This version is not in your pattern')
    def assets(revision):
        keys = ('role', 'position', 'filename', 'media_type', 'sha256', 'size')
        from app.ocr import readings
        added = readings.extras(conn, revision)
        return sorted(value for item in revisions.assets_of(conn, revision) if (value := tuple(item[key] for key in keys)) not in added)
    if any(rows[0][key] != rows[1][key] for key in ('title', 'description', 'file_type')) \
            or json.loads(rows[0]['facts_json']) != json.loads(rows[1]['facts_json']) or assets(selected) != assets(current):
        fail(409, 'chart_source_changed', 'These charts belong to an earlier source. Choose the version of the files you want to pass on')
    return rows[1]


def native_selection(conn, recipe_id, current, choice):
    """For an explicit component set, accept a written component carried beside charts over the same source-only snapshot."""
    compatible(conn, recipe_id, choice['revision'], current)
    row = native.native_of(conn, choice['revision'])
    if not row:
        fail(404, 'native_not_found', 'This version has no written pattern')
    compatible(conn, recipe_id, row['source_revision_id'], current)
    picked = native.select(conn, recipe_id, row['source_revision_id'], choice)
    source = conn.execute('SELECT * FROM pattern_revisions WHERE id=?', (current,)).fetchone()
    return {**picked, 'source_revision_id': current, 'source_fingerprint': native.outward(source)}


def select(conn, recipe_id, current, selected):
    from app.charts import service
    result, seen = [], set()
    for choice in selected:
        source = compatible(conn, recipe_id, choice['revision'], current)
        row = next((row for row in service.charts_of(conn, choice['revision']) if row['position'] == choice['position']), None)
        if row is None:
            fail(404, 'chart_not_found', 'This version has no chart in that position')
        if row['chart_sha256'] in seen:
            fail(400, 'chart_duplicate', 'Choose each chart once')
        seen.add(row['chart_sha256'])
        files = [item for item in revisions.assets_of(conn, current) if item['role'] in ROLES and item['sha256'] == row['file_sha256']
                 and item['size'] == row['file_size'] and item['media_type'] == row['media_type']]
        if not files:
            fail(409, 'chart_source_not_passed', 'This chart needs the exact source file it was read from. That file is not among the files being passed on')
        file = {key: files[0][key] for key in ('sha256', 'size', 'media_type')}
        result.append({'revision_id': choice['revision'], 'position': choice['position'], 'chart_sha256': row['chart_sha256'],
                       'chart_size': row['chart_size'], 'preview_sha256': row['preview_sha256'], 'preview_size': row['preview_size'],
                       'source_revision_id': current, 'source_fingerprint': native.outward(source), 'file': file, 'explanations': choice['explanations'],
                       'request': {'mode': 'chart_transfer', 'seconds': SECONDS, 'explanations': choice['explanations'],
                                   'document': {'path': str(revisions.blob_path(row['chart_sha256'])), 'sha256': row['chart_sha256'], 'size': row['chart_size']}}})
    return result


def same(earlier, current):
    keys = ('revision_id', 'position', 'chart_sha256', 'chart_size', 'preview_sha256', 'preview_size', 'source_revision_id', 'source_fingerprint', 'file', 'explanations')
    if len(earlier) != len(current) or any(any(one[key] != two[key] for key in keys) for one, two in zip(earlier, current)):
        fail(409, 'chart_changed', 'These chart choices changed while they were being prepared. Preview them again')


def make(picked, seconds=SECONDS):
    from app.native import service as native_service
    from app.extraction import service as extraction
    deadline = time.monotonic() + seconds
    if not native_service._RUNS.acquire(timeout=max(0, seconds)):
        fail(422, 'chart_check_failed', 'Chart preparation is busy. Please try again in a moment')
    try:
        said, folder = extraction._child(picked['request'], lambda: False, _remaining(deadline))
    finally:
        native_service._RUNS.release()
    if 'result' not in said or folder is None:
        if said.get('failure') == 'explanations_invalid':
            fail(400, 'invalid_request', 'An explanation does not name a correction in this chart')
        if said.get('failure') in ('timeout', 'memory_limit'):
            fail(422, 'chart_check_failed', 'Preparing this chart took too long or too much memory')
        fail(409, 'chart_unavailable', 'This chart cannot be passed on because its saved files are missing or invalid')
    expected = picked['file']
    if (said['file_sha256'], said['file_size'], said['media_type'], said['preview_sha256'], said['preview_size']) != \
            (expected['sha256'], expected['size'], expected['media_type'], picked['preview_sha256'], picked['preview_size']) or said['blocking']:
        shutil.rmtree(folder, ignore_errors=True)
        fail(409, 'chart_source_not_passed', 'This chart does not match the chosen source files')
    return said, folder


def descriptor(said):
    return {'schema': transfer.SCHEMA, 'version': 1, 'sha256': said['result'], 'size': said['size'], 'title': said['title'],
            'source_file_sha256': said['file_sha256'], 'preview_sha256': said['preview_sha256'], 'preview_size': said['preview_size'],
            'advisory': said['advisory']}


def prepared(selected):
    result, seen = [], set()
    deadline = time.monotonic() + SECONDS
    for picked in selected:
        said, folder = make(picked, _remaining(deadline))
        try:
            if said['result'] in seen:
                fail(400, 'chart_duplicate', 'These choices contain the same chart material')
            seen.add(said['result'])
            result.append({**descriptor(said), 'document': json.loads((folder / 'result.json').read_bytes())})
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return result


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        fail(422, 'chart_check_failed', 'Preparing these charts took too long. Try fewer charts at once')
    return remaining


def bound(selected, hashes):
    return [{'revision': picked['revision_id'], 'position': picked['position'], 'source_revision': picked['source_revision_id'],
             'source_fingerprint': picked['source_fingerprint'], 'file': picked['file'], 'sha256': sha, 'explanations': picked['explanations']}
            for picked, sha in zip(selected, hashes)]


class Kept:
    def __init__(self, picked):
        self.picked, self.said = picked, []
        self.hashes = []
        deadline = time.monotonic() + SECONDS
        try:
            for choice in picked:
                said, folder = make(choice, _remaining(deadline))
                try:
                    with SOURCE_LOCK:
                        sha, size = revisions.store(folder / 'result.json')
                    self.hashes.append(sha)
                    if sha != said['result'] or size != said['size']:
                        fail(409, 'chart_changed', 'The prepared chart changed before it could be kept')
                    if sha in self.hashes[:-1]:
                        fail(400, 'chart_duplicate', 'These choices contain the same chart material')
                    self.said.append(said)
                finally:
                    shutil.rmtree(folder, ignore_errors=True)
        except BaseException:
            self.discard()
            raise

    def register(self, conn):
        for sha, said in zip(self.hashes, self.said):
            if not revisions.is_present({'sha256': sha, 'size': said['size']}) or not revisions.is_present({'sha256': said['preview_sha256'], 'size': said['preview_size']}):
                fail(409, 'chart_changed', 'A chart file is no longer available. Preview it again')
            keys = ('file_sha256', 'file_size', 'media_type', 'preview_sha256', 'preview_size', 'source_kind', 'page', 'title', 'advisory')
            conn.execute(f"INSERT OR IGNORE INTO chart_projections (sha256,size,{','.join(keys)},created_at) VALUES ({','.join('?' * (len(keys)+3))})",
                         (sha, said['size'], *(said[key] for key in keys), now()))
        return self.hashes

    def discard(self):
        with SOURCE_LOCK, database(write=True) as conn:
            revisions.discard_unused(conn, self.hashes)


class Bundle:
    """Preserve the legacy native Kept interface while holding explicitly selected charts beside it."""
    def __init__(self, picked, charts):
        self.native = native.Kept(picked) if picked else None
        try:
            self.charts = Kept(charts)
        except BaseException:
            if self.native:
                self.native.discard()
            raise
        self.picked = self.native.picked if self.native else None
        self.sha256 = self.native.sha256 if self.native else None

    def register(self, conn):
        return self.native.register(conn) if self.native else None

    def discard(self):
        self.charts.discard()
        if self.native:
            self.native.discard()


def fingerprint(source_fingerprint, native_sha, chart_hashes):
    if not chart_hashes:
        return native.public_fingerprint(source_fingerprint, native_sha) if native_sha else source_fingerprint
    return hashlib.sha256(json.dumps([source_fingerprint, {'native-transfer': native_sha, 'chart-transfers': list(chart_hashes)}], ensure_ascii=False).encode()).hexdigest()


def rows(conn, table, where, params):
    if table not in stored.USERS or not stored.passing_on(conn):
        return []
    return conn.execute(f'SELECT c.*,p.* FROM {table} c JOIN chart_projections p ON p.sha256=c.transfer_sha256 WHERE {where} ORDER BY c.position', params).fetchall()


def described(row):
    return descriptor({**dict(row), 'result': row['sha256']})


def receive(conn, recipe_id, source_revision_id, native_sha, chart_hashes, came_from, user):
    """One received content set, built from a source-only copy. No private approval enters it."""
    from app.charts import service
    source = conn.execute('SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?', (source_revision_id, recipe_id)).fetchone()
    if not source:
        fail(409, 'chart_unavailable', 'The source copy is no longer available')
    if not chart_hashes:
        return native.receive(conn, recipe_id, source_revision_id, native_sha, came_from, user) if native_sha else {'id': source_revision_id, 'number': source['number']}
    if len(chart_hashes) > 12 or len(set(chart_hashes)) != len(chart_hashes):
        fail(409, 'chart_duplicate', 'The content set contains duplicate charts')
    assets = revisions.assets_of(conn, source_revision_id)
    for sha in chart_hashes:
        projection = conn.execute('SELECT * FROM chart_projections WHERE sha256=?', (sha,)).fetchone()
        if not projection or not any(item['role'] in ROLES and item['sha256'] == projection['file_sha256'] and item['size'] == projection['file_size']
                                     and item['media_type'] == projection['media_type'] for item in assets):
            fail(409, 'chart_source_not_passed', 'A chart needs a source file that did not come with this copy')
    marked = fingerprint(source['fingerprint'], native_sha, chart_hashes)
    existing = conn.execute('SELECT id,number FROM pattern_revisions WHERE recipe_id=? AND fingerprint=?', (recipe_id, marked)).fetchone()
    if existing:
        actual = [row[0] for row in conn.execute('SELECT transfer_sha256 FROM pattern_revision_chart_received WHERE revision_id=? ORDER BY position', (existing['id'],))]
        if actual != list(chart_hashes):
            fail(409, 'chart_changed', 'The saved content set does not match this copy')
        return dict(existing)
    carrier = native.receive(conn, recipe_id, source_revision_id, native_sha, came_from, user)['id'] if native_sha else source_revision_id
    revision_id, stamp = str(uuid.uuid4()), now()
    number = conn.execute('SELECT COALESCE(MAX(number),0)+1 FROM pattern_revisions WHERE recipe_id=?', (recipe_id,)).fetchone()[0]
    conn.execute("INSERT INTO pattern_revisions (id,recipe_id,number,fingerprint,title,description,file_type,origin,captured_by,captured_at,facts_json) "
                 "VALUES (?,?,?,?,?,?,?,'captured',?,?,?)", (revision_id, recipe_id, number, marked, source['title'], source['description'], source['file_type'], user['id'], stamp, source['facts_json']))
    conn.execute('INSERT INTO pattern_revision_assets (id,revision_id,role,position,filename,media_type,sha256,size) '
                 'SELECT lower(hex(randomblob(16))),?,role,position,filename,media_type,sha256,size FROM pattern_revision_assets WHERE revision_id=?', (revision_id, carrier))
    service.carry(conn, carrier, revision_id)
    for position, sha in enumerate(chart_hashes):
        conn.execute('INSERT INTO pattern_revision_chart_received (revision_id,position,transfer_sha256,source_number,came_from,created_by,created_at,carried) '
                     'VALUES (?,?,?,?,?,?,?,0)', (revision_id, position, sha, source['number'], came_from, user['id'], stamp))
    return {'id': revision_id, 'number': number}


def received_revision(conn, recipe_id, came_from):
    if not stored.passing_on(conn):
        return {}
    row = conn.execute('SELECT c.revision_id FROM pattern_revision_chart_received c JOIN pattern_revisions r ON r.id=c.revision_id '
                       'WHERE r.recipe_id=? AND c.came_from=? ORDER BY r.number LIMIT 1', (recipe_id, came_from)).fetchone()
    if not row:
        return {}
    result = {'content_revision_id': row['revision_id']}
    if native.native_of(conn, row['revision_id']):
        result['native_revision_id'] = row['revision_id']
    return result
