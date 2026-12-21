"""Create a private pattern from the author's own fields and written sections.

The final creation action approves these words, not a model's interpretation.
The existing bounded workers make and validate source-linked native cards.
"""
import hashlib
import json
import re
import uuid

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.extraction import service as extraction
from app.native import document, grammar, service as native
from app.projects import revisions
from app.projects.service import _fields, _identifier, _text
from app.recipes import details, importing, making
from app.sharing import access


def ready(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_authoring_requests'").fetchone() is not None


def presentation(conn, revision_id):
    if not ready(conn) or not conn.execute('SELECT 1 FROM pattern_authored_versions WHERE revision_id=?',(revision_id,)).fetchone():
        return {}
    row=conn.execute('SELECT facts_json FROM pattern_revisions WHERE id=?',(revision_id,)).fetchone()
    return {'authored':True,'details':json.loads(row['facts_json']).get('details',{})}


def _words(value, key, most, required=False):
    value = _text(value, key, most).replace('\r\n', '\n').replace('\r', '\n').strip()
    if (required and not value) or any(ord(char)<32 and char not in '\n\t' for char in value):
        fail(400, 'invalid_request', 'Please check '+key)
    return value


def _content(body):
    _fields(body, {'operation_id', 'title', 'description', 'details', 'craft', 'terminology', 'sizes', 'sections'})
    operation = _identifier(body.get('operation_id'), 'operation_id')
    title = _words(body.get('title'), 'title', 200, True)
    if '\n' in title or '\t' in title:
        fail(400, 'invalid_request', 'Keep the pattern name on one line')
    description = _words(body.get('description', ''), 'description', 4000)
    stated = details.check(body.get('details', {}))
    craft, terminology = body.get('craft'), body.get('terminology', 'unknown')
    if craft not in document.CRAFTS or terminology not in document.TERMS:
        fail(400, 'invalid_request', 'Choose knitting or crochet and the terminology')
    sizes = body.get('sizes', [])
    if not isinstance(sizes, list) or len(sizes)>12 or any(not isinstance(label,str) or not 1<=len(label.strip())<=40 or any(char in label for char in '\n\r\t(),') for label in sizes):
        fail(400, 'invalid_request', 'Use up to 12 size names, separated by commas')
    sizes = [label.strip() for label in sizes]
    if len(set(sizes))!=len(sizes):
        fail(400, 'invalid_request', 'Give each size its own name')
    sections = body.get('sections')
    if not isinstance(sections, list) or not 1<=len(sections)<=100:
        fail(400, 'invalid_request', 'Add between 1 and 100 sections')
    parts = []
    def add(text, kind, label=None):
        if text:
            parts.append({'text': text, 'kind': kind, 'label': label})
    add(title, 'heading', title)
    if stated.get('designer'):
        add('Creator: '+stated['designer'], 'reference')
    add(description, 'reference')
    if sizes:
        size_text = 'Sizes: '+sizes[0]+(' ('+', '.join(sizes[1:])+')' if len(sizes)>1 else '')
        parsed = grammar.classify(size_text, 'body', None)
        if parsed['type']!='sizes' or [label for label,*_ in parsed['labels']]!=sizes:
            fail(400, 'invalid_request', 'Use simple size names, such as S, M and L')
        add(size_text, 'sizes')
    for key, label in (('materials','Materials'),('hook_sizes','Hook'),('gauge','Gauge'),('dimensions','Measurements')):
        value = stated.get(key, '')
        for paragraph in re.split(r'\n\s*\n', value):
            if paragraph.strip():
                add(label+': '+paragraph.strip(), 'reference')
    cards = 0
    for section in sections:
        if not isinstance(section, dict):
            fail(400, 'invalid_request', 'Add a name and instructions for each section')
        _fields(section, {'title','text'})
        heading = _words(section.get('title', ''), 'section name', 120)
        if '\n' in heading or '\t' in heading:
            fail(400, 'invalid_request', 'Keep section names on one line')
        text = _words(section.get('text'), 'instructions', 32000, True)
        add(heading, 'heading', heading)
        for paragraph in re.split(r'\n\s*\n', text):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if len(paragraph)>8000:
                fail(400, 'invalid_request', 'Add a blank line between long steps')
            add(paragraph, 'work')
            cards += 1
    if cards>1000:
        fail(400, 'invalid_request', 'Keep up to 1000 steps in one pattern')
    source, position = [], 0
    for part in parts:
        part['start'], part['end'] = position, position+len(part['text'])
        source.append(part['text'])
        position = part['end']+2
    source = '\n\n'.join(source)+'\n'
    if len(source.encode('utf-8'))>256*1024:
        fail(413, 'text_too_large', 'This pattern is a little too long. Try splitting it into two patterns')
    return operation, title, description, stated, {'craft':craft,'terminology':terminology,'language':'en'}, parts, source


def _view(conn, row, user):
    if row['recipe_id'] is None:
        fail(410, 'authoring_gone', 'This pattern was removed')
    visibility.require_confirmed(conn, [row['recipe_id']], user)
    run = conn.execute('SELECT * FROM native_import_runs WHERE id=? AND owner_id=?', (row['run_id'],user['id'])).fetchone()
    from app.conversion import stored
    return {'id':row['id'], 'recipe_id':row['recipe_id'], 'run':stored.view(run)}


def one(authoring_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn,current_user)
        row=conn.execute('SELECT * FROM pattern_authoring_requests WHERE id=? AND owner_id=?',(authoring_id,current_user['id'])).fetchone()
        if row is None:
            fail(404,'authoring_not_found','This pattern draft is no longer here')
        return _view(conn,row,current_user)


def retry(authoring_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    from app.conversion import service as conversion
    _fields(body,{'operation_id'})
    operation=_identifier(body.get('operation_id'),'operation_id')
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        access.member_now(conn,current_user)
        receipt=conn.execute('SELECT * FROM pattern_authoring_requests WHERE id=? AND owner_id=?',(authoring_id,current_user['id'])).fetchone()
        if receipt is None:
            fail(404,'authoring_not_found','This pattern draft is no longer here')
        _view(conn,receipt,current_user)
        recipe=receipt['recipe_id']
        asked=conversion._digest(['author-retry',authoring_id])
        if conversion._request(conn,current_user,recipe,operation,'start',asked):
            return _view(conn,receipt,current_user)
        source=revisions.read_source(conn,recipe)
        if not any(asset['role']=='text' and asset['sha256']==receipt['source_sha256'] for asset in source['assets']):
            fail(409,'author_source_changed','Your pattern has changed. You can keep editing it from My patterns')
        old=conn.execute('SELECT * FROM native_import_runs WHERE id=?',(receipt['run_id'],)).fetchone()
        if old and old['state'] in ('queued','extracting','reading','approved'):
            conversion._remember(conn,current_user,operation,'start',asked,old['id'])
            return _view(conn,receipt,current_user)
        revision=revisions.record(conn,source,user_id=current_user['id'])
        approved=conn.execute("SELECT outcome FROM native_requests WHERE user_id=? AND operation_id=? AND purpose='approve'",
            (current_user['id'],str(uuid.uuid5(uuid.UUID(old['id']),'author:approve')))).fetchone() if old else None
        if approved and old['revision_id']==revision:
            conn.execute("UPDATE native_import_runs SET state='reading',failure_code=NULL,expires_at=NULL,version=version+1 WHERE id=?",(old['id'],))
            run=old
        else:
            plan=json.loads(receipt['plan_json'])
            chosen=json.loads(old['settings_json']) if old else plan[0]['settings']
            run=conversion.enqueue(conn,current_user,recipe,revision,chosen,assist=False)
            conn.execute('UPDATE pattern_authoring_requests SET run_id=? WHERE id=?',(run['id'],authoring_id))
        conversion._remember(conn,current_user,operation,'start',asked,run['id'])
        answer=_view(conn,conn.execute('SELECT * FROM pattern_authoring_requests WHERE id=?',(authoring_id,)).fetchone(),current_user)
    conversion.wake()
    return answer


def create(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    operation,title,description,stated,settings,plan,source = _content(body)
    asked = hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    from app.conversion import service as conversion
    from app.recipes.repository import _new_recipe_dir
    recipe_id, folder = _new_recipe_dir(title)
    with revisions.SOURCE_LOCK:
        try:
            with database(write=True) as conn:
                access.member_now(conn,current_user)
                prior=conn.execute('SELECT * FROM pattern_authoring_requests WHERE id=?',(operation,)).fetchone()
                if prior is not None:
                    if prior['owner_id']!=current_user['id']:
                        fail(404,'authoring_not_found','This pattern draft is no longer here')
                    if prior['request_sha256']!=asked:
                        fail(409,'operation_reused','This creation request was already used for another pattern')
                    return _view(conn,prior,current_user)
                if conn.execute("SELECT COUNT(*) FROM native_import_runs WHERE owner_id=? AND state IN ('queued','extracting','reading')",(current_user['id'],)).fetchone()[0]>=2:
                    fail(429,'conversion_busy','Two patterns are being prepared already. Try again in a moment')
                making.make(conn,recipe_id,current_user,title=title,description=description,file_type='text',assets=[],
                            text={'content':source,'format':'plain','filename':'pattern.txt','language':'en'},stated=stated,origin='paste')
                revision_id=revisions.record(conn,revisions.read_source(conn,recipe_id),user_id=current_user['id'])
                run=conversion.enqueue(conn,current_user,recipe_id,revision_id,settings,assist=False)
                plan[0]['settings']=settings
                conn.execute('INSERT INTO pattern_authoring_requests VALUES (?,?,?,?,?,?,?,?)',
                             (operation,current_user['id'],asked,recipe_id,run['id'],hashlib.sha256(source.encode()).hexdigest(),json.dumps(plan,ensure_ascii=False),revisions.now()))
                answer=_view(conn,conn.execute('SELECT * FROM pattern_authoring_requests WHERE id=?',(operation,)).fetchone(),current_user)
        except BaseException:
            if folder.exists():
                importing._forget_folder(folder)
            raise
        (folder/importing.NOTE).unlink(missing_ok=True)
    conversion.wake()
    return answer


def for_run(conn, run_id):
    return conn.execute('SELECT * FROM pattern_authoring_requests WHERE run_id=?',(run_id,)).fetchone() if ready(conn) else None


def finish(row, user):
    """Only a creation receipt may finish its own exact submitted words automatically."""
    from app.conversion import service as conversion
    with revisions.SOURCE_LOCK:
        with database() as conn:
            receipt=for_run(conn,row['id'])
            if receipt is None:
                return False
            access.member_now(conn,user)
            if receipt['owner_id']!=user['id'] or receipt['recipe_id']!=row['recipe_id']:
                fail(404,'authoring_not_found','This pattern draft is no longer here')
        with database(write=True) as conn:
            current=revisions.record(conn,revisions.read_source(conn,row['recipe_id']),user_id=user['id'])
            if current!=row['revision_id']:
                fail(409,'author_source_changed','Your pattern changed while its steps were being prepared')
        draft=native.one(row['draft_id'],user)
        operation=lambda purpose:str(uuid.uuid5(uuid.UUID(row['id']),'author:'+purpose))
        if draft['status']=='open':
            answer=json.loads(native.read_document(row['draft_id'],0,user).body)
            manifest=json.loads(extraction.download(row['extraction_id'],user).body)
            if manifest['source']['sha256']!=receipt['source_sha256']:
                fail(409,'source_changed','The written source changed')
            plan=json.loads(receipt['plan_json'])
            review=document.empty_review(**json.loads(row['settings_json']),profile='source-cards/1')
            region_map={region['id']:region for page in manifest['pages'] for region in page['regions']}
            for region in answer['document']['source']['regions']:
                text=region['text'];a=len(text)-len(text.lstrip());b=len(text.rstrip())
                if a==b:
                    continue
                original=region_map[region['id']]
                part=next((part for part in plan if part['start']<=original['start']+a and original['start']+b<=part['end']),None)
                if part is None:
                    fail(409,'source_changed','A written step changed before it could be kept')
                if part['kind']=='sizes':
                    continue
                entry={'id':'author:'+str(len(review['classifications'])),'note':'Written in the pattern editor.'}
                if part['kind']=='reference':
                    entry.update(target='region:'+region['id'],target_sha256=region['sha256'],**{'as':'excluded','reason':'not_instructions'})
                else:
                    entry.update(target=f"prose:{region['id']}:{a}",target_sha256=hashlib.sha256(text[a:b].encode()).hexdigest(),
                                 **{'as':part['kind'],'reason':None,'span':[a,b],'label':part['label']})
                review['classifications'].append(entry)
            with database() as conn:
                prior=conn.execute('SELECT outcome FROM native_requests WHERE user_id=? AND operation_id=? AND purpose=\'save\'',(user['id'],operation('review'))).fetchone()
            if answer['version']!=1 and (prior is None or answer['version']!=int(prior['outcome'])):
                fail(409,'author_draft_changed','You edited this draft in another window. Your changes are safe')
            if prior is None:
                native.save(row['draft_id'],{'operation_id':operation('review'),'base_version':answer['version'],'base_sha256':answer['document_sha256'],'review':review},user)
                answer=json.loads(native.read_document(row['draft_id'],0,user).body)
            approved=native.approve(row['draft_id'],{'operation_id':operation('approve'),'version':answer['version'],
                'document_sha256':answer['document_sha256'],'source_revision_id':answer['draft']['revision_id'],
                'manifest_sha256':answer['draft']['manifest_sha256'],'source_reviewed':True},user)['revision']['id']
        elif draft['status']=='approved':
            with database() as conn:
                prior=conn.execute('SELECT outcome FROM native_requests WHERE user_id=? AND operation_id=? AND purpose=\'approve\'',(user['id'],operation('approve'))).fetchone()
            if prior is None:
                fail(409,'author_draft_changed','This draft changed in another window')
            approved=prior['outcome']
        else:
            return False
        with database(write=True) as conn:
            access.member_now(conn,user)
            conn.execute('INSERT OR IGNORE INTO pattern_authored_versions VALUES (?)',(approved,))
            current_run=conn.execute('SELECT version FROM native_import_runs WHERE id=?',(row['id'],)).fetchone()
        conversion.finish(row['recipe_id'],{'operation_id':operation('finish'),'run':row['id'],'version':current_run['version'],'revision_id':approved},user)
    return True
