"""Private import-guide metadata. Only final native approval changes the pattern."""
import hashlib
import json
import shutil
from fastapi import Body, Depends
from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects import revisions
from app.projects.service import _fields, _integer, _text
from app.recipes import details, search
from app.sharing import access


def ready(conn):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_import_guides'").fetchone())


def metadata(conn, recipe_id):
    row=conn.execute('SELECT title,description FROM recipes WHERE id=?',(recipe_id,)).fetchone()
    values={'title':row['title'],'description':row['description'],'details':details.read(conn,recipe_id)}
    sha=hashlib.sha256(json.dumps(values,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'title':values['title'],'details':values['details'],'base':sha}


def _view(conn, draft):
    current=metadata(conn,draft['recipe_id'])
    row=conn.execute('SELECT * FROM native_import_guides WHERE draft_id=?',(draft['id'],)).fetchone() if ready(conn) else None
    return {**({'version':row['version'],'stage':row['stage'],'title':row['title'],'details':json.loads(row['details_json']),
                 'base':row['base_metadata_sha256']} if row else {'version':0,'stage':0,**current}), 'current':current}


def one(native_draft_id:str, user:dict=Depends(get_current_user)):
    from app.native import service
    with database() as conn:
        access.member_now(conn,user)
        return _view(conn,service._draft(conn,user,native_draft_id))


def roles(native_draft_id:str,user:dict=Depends(get_current_user)):
    from app.native import service
    with database() as conn:
        access.member_now(conn,user)
        row=service._draft(conn,user,native_draft_id)
        if not row['version']:fail(404,'version_not_found','This draft is still being read')
        stored=service._stored(conn,native_draft_id,row['version'])
        request=service._request(row,'native_guidance',stored=stored)
    said,folder=service._checked(request)
    try:
        path=folder/'result.json'
        if path.stat().st_size!=said['size'] or said['size']>4*1024*1024:
            fail(409,'source_changed','The saved guidance changed before it could be read')
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=said['guidance_sha256']:
            fail(409,'source_changed','The saved guidance changed before it could be read')
        with database() as conn:
            access.member_now(conn,user)
            current=service._draft(conn,user,native_draft_id)
            if current['version']!=row['version'] or said['result']!=current['document_sha256']:
                fail(409,'stale_draft','This import changed in another window')
        return {'version':row['version'],'document_sha256':said['result'],'references':json.loads(data)}
    finally:
        if folder:shutil.rmtree(folder,ignore_errors=True)


def save(native_draft_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    from app.native import service
    _fields(data,{'version','stage','title','details','base'})
    version=_integer(data.get('version'),'version',0,2**53)
    stage=_integer(data.get('stage'),'stage',0,3)
    title=_text(data.get('title'),'title',300,required=True).strip()
    if not title:fail(400,'invalid_request','Give your pattern a name')
    facts=details.check(data.get('details'))
    with revisions.SOURCE_LOCK, database(write=True) as conn:
        access.member_now(conn,user)
        draft=service._draft(conn,user,native_draft_id)
        if draft['status']!='open':fail(409,'draft_not_open','This draft is no longer being edited')
        old=_view(conn,draft)
        if data.get('base')!=old['current']['base']:
            fail(409,'guide_pattern_changed','The pattern details changed in another window',current=old)
        if all(old[key]==value for key,value in {'stage':stage,'title':title,'details':facts,'base':data['base']}.items()):return old
        if version!=old['version']:fail(409,'guide_changed','This import changed in another window',current=old)
        stamp=revisions.now()
        conn.execute('INSERT INTO native_import_guides VALUES (?,?,?,?,?,?,?) ON CONFLICT(draft_id) DO UPDATE SET '
            'version=excluded.version,stage=excluded.stage,title=excluded.title,details_json=excluded.details_json,'
            'base_metadata_sha256=excluded.base_metadata_sha256,updated_at=excluded.updated_at',
            (native_draft_id,version+1,stage,title,json.dumps(facts,ensure_ascii=False,sort_keys=True),data['base'],stamp))
        conn.execute('UPDATE native_drafts SET updated_at=?,expires_at=? WHERE id=?',(stamp,service._after(),native_draft_id))
        return _view(conn,draft)


def bind_source(conn, draft, user, version):
    """In approval's SOURCE_LOCK + transaction: keep files/pins, capture chosen metadata."""
    from app.ocr import readings
    _integer(version,'guide_version',1,2**53)
    guide=_view(conn,draft)
    if guide['version']!=version or guide['stage']!=3:
        fail(409,'guide_changed','Open the preview of your latest changes before using the pattern')
    if guide['base']!=guide['current']['base']:
        fail(409,'guide_pattern_changed','The pattern details changed in another window')
    source=revisions.read_source(conn,draft['recipe_id'])
    original=conn.execute('SELECT * FROM pattern_revisions WHERE id=?',(draft['revision_id'],)).fetchone()
    extra=readings.extras(conn,draft['revision_id'])
    keys=('role','position','filename','media_type','sha256','size')
    before=sorted(value for item in revisions.assets_of(conn,draft['revision_id']) if item['role'] in ('pdf','image','text') and (value:=tuple(item[key] for key in keys)) not in extra)
    after=sorted(tuple(item[key] for key in keys) for item in source['assets'])
    if before!=after or source['file_type']!=original['file_type']:
        fail(409,'guide_source_changed','The original files changed. Start a fresh import to use those files')
    # Metadata only. The captured source files and all earlier revisions remain immutable.
    conn.execute('UPDATE recipes SET title=? WHERE id=?',(guide['title'],draft['recipe_id']))
    details.save(conn,draft['recipe_id'],guide['details'])
    source=revisions.read_source(conn,draft['recipe_id'])
    source_id=revisions.record(conn,source,user_id=user['id'])
    if source_id!=draft['revision_id']:
        readings.inherit(conn,draft['revision_id'],source_id)
    search.update(conn,draft['recipe_id'])
    return {**dict(draft),'revision_id':source_id,'component_revision_id':draft['revision_id']}
