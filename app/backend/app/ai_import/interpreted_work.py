"""Prepare chosen custom work under the native supervisor, then use ordinary save."""
import json
import shutil
from fastapi import HTTPException

from app.ai_import import fragments
from app.core.database import database
from app.core.errors import fail
from app.native import service as native
from app.sharing import access


def spans(current,changes,selected):
    """Locations in the merged text, including shifts from other chosen rewrites."""
    original=changes[0][0].statement_text;positions=[]
    for fragment,text,ident,note in changes:
        old=original[fragment.start:fragment.end]
        if current==original:start=fragment.start
        else:
            if original.count(old)!=1 or current.count(old)!=1:raise fragments.Changed()
            start=current.index(old)
        positions.append((start,start+len(old),text,ident))
    positions.sort();offset=0;out=[]
    for start,end,text,ident in positions:
        if ident in selected:out.append([start+offset,start+offset+len(text)])
        offset+=len(text)-(end-start)
    return out


def untouched(review,parent,source):
    """Existing decisions about that edited instruction must not be orphaned."""
    prefix=parent+'~';start=source['start'];end=start+len(source.get('fragment',{}).get('statement_text',source['text']))
    for entry in review['classifications']:
        target=entry['target'];plain=target.split(':',1)[-1]
        old='unknown:'+source['region']+':'
        at=target[len(old):] if target.startswith(old) else ''
        if plain==parent or plain.startswith(prefix) or at.isdecimal() and start<=int(at)<end:
            if entry['as']!='work':
                fail(409,'ai_result_target','This instruction already has review decisions. Check its current wording before interpreting it again')


def prepare(draft_id,version,review,choices,user):
    with database() as conn:
        access.member_now(conn,user);row=native._draft(conn,user,draft_id)
        task=native._request(row,'native_interpreted_work',review,stored=native._stored(conn,draft_id,version))
        task['previous']=task['document']
        task['work_choices']=choices
    folder=None
    try:
        try:said,folder=native._checked(task)
        except HTTPException as exc:
            if isinstance(exc.detail,dict) and exc.detail.get('code')=='invalid_review' and exc.detail.get('path')=='interpreted_work':
                fail(409,'ai_result_target','This wording overlaps another instruction or review choice. Check the current draft before choosing it')
            raise
        from app.native import document
        import hashlib
        path=folder/'result.json'
        if not 1<=said['size']<=document.MOST_DOCUMENT or path.stat().st_size!=said['size']:
            fail(409,'ai_result_target','The interpreted instructions could not be prepared')
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=said['result']:
            fail(409,'ai_result_target','The interpreted instructions changed before they were shown')
        with database() as conn:
            access.member_now(conn,user);native._draft(conn,user,draft_id)
        return json.loads(data)['review']
    finally:
        if folder:shutil.rmtree(folder,ignore_errors=True)
