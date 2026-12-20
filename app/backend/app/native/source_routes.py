"""Read-only preview over an owned native draft; chosen readings use ordinary save."""
import hashlib
import json
import shutil

from fastapi import Body,Depends,HTTPException
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.extraction import service as extraction
from app.native import service
from app.native.source_readings import MOST_RESULT
from app.projects.service import _fields,_integer
from app.sharing import access


def preview(native_draft_id:str,data:dict=Body(...),current_user:dict=Depends(get_current_user)):
    _fields(data,{'base_version','base_sha256','image_views','pages','include_work'})
    include_work=data.get('include_work',False)
    if type(include_work) is not bool:fail(400,'invalid_request','Choose whether to include source working instructions')
    version=_integer(data.get('base_version'),'base_version',1,2**53)
    sha=data.get('base_sha256')
    if not isinstance(sha,str) or len(sha)!=64:fail(400,'invalid_request','Choose the saved draft you want to read')
    pages=data.get('pages')
    if pages is not None and (not isinstance(pages,list) or not 1<=len(pages)<=500
        or any(type(p) is not int or not 1<=p<=500 for p in pages) or len(set(pages))!=len(pages)):
        fail(400,'source_readings_choices','Choose pages from this draft')
    with database() as conn:
        access.member_now(conn,current_user)
        row=service._current(conn,current_user,native_draft_id,version,sha)
        if row['kind']!='pdf' or json.loads(row['settings_json']).get('profile')!='community-en/12':
            fail(409,'source_readings_unavailable','Start a new PDF draft to read a source legend')
        stored=service._stored(conn,native_draft_id,version)
        task=service._request(row,'native_source_readings',stored=stored)
        task.update(pages=pages,views=data.get('image_views'),base_version=version,include_work=include_work)
    def stopped():
        with database() as conn:
            try:
                access.member_now(conn,current_user)
                service._current(conn,current_user,native_draft_id,version,sha)
            except HTTPException:return True
        return False
    folder=None
    try:
        with service._RUNS:
            said,folder=extraction._child(task,stopped,task['seconds'])
        with database() as conn:
            access.member_now(conn,current_user)
            service._current(conn,current_user,native_draft_id,version,sha)
        if folder is None:
            code=said.get('failure','source_readings_failed')
            if code.startswith('source_readings_'):
                fail(400 if code.endswith('choices') else 413 if code.endswith('large') else 409,
                     code,'Choose a smaller area or check this source first')
            service._refused(said)
        path=folder/'result.json'
        if not 1<=said.get('size',0)<=MOST_RESULT or path.stat().st_size!=said['size']:
            fail(409,'source_readings_failed','The source readings could not be prepared')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=said['result']:
            fail(409,'source_readings_failed','The source readings changed before they were shown')
        return Response(raw,media_type='application/json',headers={'Cache-Control':'private, no-store'})
    finally:
        if folder:shutil.rmtree(folder,ignore_errors=True)
