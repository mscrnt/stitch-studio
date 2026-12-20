"""An owned text request, shown before consent. No provider calls in this module."""
import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, HTTPException

from app.ai_import import accounting as ledger, execution, native_tools, page_furniture, policy, proposals, requests, settings, usage
from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.extraction import service as extraction
from app.native import as_written,references,sections,illustrations,roles,service as native
from app.projects.service import _fields, _identifier
from app.sharing import access

SYSTEM = proposals.SYSTEM


def expire():
    now=ledger.stamp();old=(datetime.fromisoformat(now)-timedelta(minutes=30)).isoformat()
    with database(write=True) as conn:
        conn.execute("DELETE FROM ai_import_consents WHERE expires_at<=? AND (attempt_id IS NULL OR created_at<=? OR "
                     "NOT EXISTS (SELECT 1 FROM ai_import_attempts a WHERE a.id=attempt_id AND a.state='sending'))",(now,old))


def _kept(conn,user,consent_id):
    access.member_now(conn,user)
    row=conn.execute('SELECT * FROM ai_import_consents WHERE id=? AND owner_id=? AND expires_at>?',(consent_id,user['id'],ledger.stamp())).fetchone()
    if row is None:
        fail(404,'ai_consent_gone','Please review a fresh request before continuing')
    visibility.require_confirmed(conn,[row['recipe_id']],user)
    source=extraction._job(conn,user,row['extraction_id'])
    if source['revision_id']!=row['revision_id'] or source['result_sha256']!=row['manifest_sha256']:
        fail(404,'ai_consent_gone','Please review a fresh request before continuing')
    snapshot=json.loads(row['snapshot_json'])
    current=conn.execute('SELECT * FROM ai_import_connections WHERE id=? AND archived_at IS NULL',(snapshot['connection_id'],)).fetchone()
    if current is None or (current['scope']=='personal' and current['owner_id']!=user['id']):
        fail(404,'ai_consent_gone','This connection is no longer available')
    if not policy.operator(conn,user['id']) and (policy.local(conn,snapshot['config']) or policy.local(conn,json.loads(current['config_json']))):
        fail(404,'ai_consent_gone','This connection is no longer available')
    if source['source_sha256']!=snapshot['source_sha256']:
        fail(404,'ai_consent_gone','The source changed. Please review a fresh request')
    return row,source,snapshot


def _view(conn,user,row,source,snapshot):
    payload=json.loads(row['payload_json'])
    if ledger.digest(payload)!=row['payload_sha256']:
        fail(409,'ai_consent_changed','Please review a fresh request')
    cfg=snapshot['config'];stale=False
    try:
        _,expected=ledger.plan(conn,user['id'],snapshot['connection_id'],snapshot['job_id'],snapshot['source_sha256'],row['payload_sha256'],snapshot['input_bound'])
        stale=expected!=row['consent_sha256']
    except ledger.Refused:
        stale=True
    quote=None if cfg['billing']=='local' else ledger.cost(snapshot['input_bound'],cfg['output_limit'],cfg)
    return {'id':row['id'],'consent_sha256':row['consent_sha256'],'expires_at':row['expires_at'],'funding':snapshot['scope'],
            'source':{'recipe_id':row['recipe_id'],'extraction_id':row['extraction_id'],'revision':source['revision_number'],'filename':source['filename'],
                      'pages':payload['input']['scope']['pages'],'total_pages':source['page_count'],'needs_ocr_pages':source['needs_ocr_pages'],
                      'omitted_page_furniture':payload['input']['scope'].get('omitted_page_furniture',0),
                      'passages':payload['input']['scope'].get('passages',{'first':1,'last':len(payload['input']['units']),'total':len(payload['input']['units'])})},
            'destination':{**{k:cfg[k] for k in ('provider','base_url','model','billing','currency','rate_date','output_limit')},
                           'response_mode':cfg.get('response_mode','prompt'),'thinking':cfg.get('thinking','default')},
            'rates':{'input':settings.values.amount(cfg['input_micro']),'output':settings.values.amount(cfg['output_micro'])},
            'quoted_cost':settings.values.amount(quote),'payload':payload,'stale':stale,'execution_ready':execution.ready(cfg),
            'attempt':usage._row_view(conn,ledger._attempt(conn,user['id'],row['attempt_id']),own=True) if row['attempt_id'] else None}


def preview(recipe_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','extraction_id','connection_id','pages','craft','language','terminology','first_passage','passage_count','include_page_furniture','draft_id'})
    operation=_identifier(data.get('operation_id'),'operation_id')
    extraction_id=_identifier(data.get('extraction_id'),'extraction_id');connection_id=_identifier(data.get('connection_id'),'connection_id')
    chosen={'craft':data.get('craft'),'language':data.get('language'),'terminology':data.get('terminology')}
    if chosen['craft'] not in ('knitting','crochet') or chosen['language'] not in ('en','de','fr','es','hu','no') or chosen['terminology'] not in ('unknown','us','uk'):
        fail(400,'ai_consent_choices','Choose a craft, language and terminology')
    pages=data.get('pages')
    if type(data.get('include_page_furniture',False)) is not bool:
        fail(400,'ai_consent_choices','Choose whether to include the page labels')
    if pages is not None and (not isinstance(pages,list) or not 1<=len(pages)<=500 or any(type(n) is not int or not 1<=n<=500 for n in pages) or len(set(pages))!=len(pages)):
        fail(400,'ai_consent_choices','Choose the pages to include')
    expire()
    with database() as conn:
        access.member_now(conn,user);visibility.require_confirmed(conn,[recipe_id],user)
        prior,sha=requests.previous(conn,user,operation,'preview',[recipe_id,data])
        if prior:
            try:
                return _view(conn,user,*_kept(conn,user,prior['subject_id']))
            except HTTPException as error:
                if error.status_code==404:
                    fail(410,'ai_consent_gone','That preview ended. Please make a new one')
                raise
    original,manifest=extraction._result(extraction_id,user)
    if original['recipe_id']!=recipe_id:
        fail(404,'extraction_not_found','This extraction is not available')
    profile=roles.PROFILE
    if data.get('draft_id') is not None:
        with database() as conn:
            target=native._draft(conn,user,_identifier(data['draft_id'],'draft_id'))
            saved=json.loads(target['settings_json'])
            if any(target[k]!=original[v] for k,v in (('recipe_id','recipe_id'),('revision_id','revision_id'),('manifest_sha256','result_sha256'),('file_sha256','source_sha256'))) or saved['settings']!={'craft':chosen['craft'],'language':'en','terminology':chosen['terminology']}:
                fail(409,'ai_result_target','Choose a draft of this exact source and settings')
            profile=saved.get('profile')
    selected=sorted(pages if pages is not None else [p['number'] for p in manifest['pages']])
    by_page={p['number']:p for p in manifest['pages']}
    if any(n not in by_page for n in selected):
        fail(400,'ai_consent_choices','Choose pages that are in this file')
    regions=[]
    for number in selected:
        page=by_page[number];lookup={r['id']:r for r in page['regions']}
        regions.extend({'page':number,'id':key,'kind':lookup[key]['kind'],'text':lookup[key]['text'],'sha256':lookup[key]['sha256']} for key in page['proposed_order'])
    if not any(r['text'].strip() for r in regions):
        fail(409,'ai_text_missing','These pages need readable text or OCR first')
    regions,omitted=(regions,0) if data.get('include_page_furniture',False) else page_furniture.select(regions)
    if not any(r['text'].strip() for r in regions):
        fail(409,'ai_instruction_text_missing','Choose a page with pattern text after leaving out its page labels')
    all_units=proposals.units(regions,craft=chosen['craft'] if chosen['language']=='en' else None,profile=profile)
    if len(regions)>2000 or len(all_units)>2000:
        fail(413,'ai_consent_large','Choose fewer pages for this request')
    try:units,passages=proposals.batch(all_units,data.get('first_passage',1),data.get('passage_count',proposals.DEFAULT_PASSAGES))
    except proposals.Invalid:fail(400,'ai_consent_choices','Choose a passage in these pages and up to 32 passages to read')
    payload={'system':SYSTEM,'input':{'schema':'stitch-import-request/1','settings':chosen,'parser_profile':profile,
             'scope':{'pages':selected,'text_only':True,'other_pages':len(manifest['pages'])-len(selected),'passages':passages,'omitted_page_furniture':omitted},'regions':regions,
             'units':units}}
    with database(write=True) as conn:
        access.member_now(conn,user);visibility.require_confirmed(conn,[recipe_id],user)
        current=extraction._job(conn,user,extraction_id)
        if current['recipe_id']!=recipe_id or any(current[k]!=original[k] for k in ('result_sha256','revision_id','asset_id','source_sha256','source_size')):
            fail(409,'ai_consent_changed','The source changed. Please review it again')
        prior,sha=requests.previous(conn,user,operation,'preview',[recipe_id,data])
        if prior:
            return _view(conn,user,*_kept(conn,user,prior['subject_id']))
        if conn.execute('SELECT COUNT(*) FROM ai_import_consents WHERE owner_id=?',(user['id'],)).fetchone()[0]>=20:
            fail(429,'ai_attempts_busy','Close an earlier request before making another')
        try:
            _,cfg=ledger._connection(conn,user['id'],connection_id)
            if profile==roles.PROFILE and cfg.get('response_mode')!='native_tools':
                from app.ai_import import role_plan
                payload=role_plan.prepare_json(payload)
            elif profile in (sections.PROFILE,illustrations.PROFILE) and cfg.get('response_mode')!='native_tools':
                from app.ai_import import section_plan
                payload=section_plan.prepare_json(payload)
            elif profile==references.PROFILE and cfg.get('response_mode')!='native_tools':
                from app.ai_import import reference_plan
                payload=reference_plan.prepare_json(payload)
            elif profile==as_written.PROFILE and cfg.get('response_mode')!='native_tools':
                from app.ai_import import work_plan
                payload=work_plan.prepare_json(payload)
            if cfg.get('response_mode','prompt')=='json_schema':payload['output_schema']=proposals.schema_for_payload(payload)
            elif cfg.get('response_mode')=='native_tools':payload=native_tools.prepare(payload,version=6 if profile==roles.PROFILE else 5 if profile in (sections.PROFILE,illustrations.PROFILE) else 4 if profile==references.PROFILE else 3 if profile==as_written.PROFILE else 2)
            encoded=ledger.encode(payload)
            if len(encoded.encode())>65536:fail(413,'ai_consent_large','Choose fewer pages for this request')
            payload_sha=ledger.digest(payload)
            snapshot,consent_sha=ledger.plan(conn,user['id'],connection_id,extraction_id,current['source_sha256'],payload_sha,len(encoded.encode())+4096)
        except ledger.Refused as error:
            fail(409,error.code,'This connection is not ready for this request')
        identity=str(uuid.uuid4());now=ledger.stamp();until=(datetime.fromisoformat(now)+timedelta(minutes=15)).isoformat()
        conn.execute('INSERT INTO ai_import_consents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                     (identity,user['id'],recipe_id,current['revision_id'],extraction_id,current['result_sha256'],payload_sha,encoded,ledger.encode(snapshot),consent_sha,None,now,until))
        requests.remember(conn,user,operation,'preview',sha,identity)
        return _view(conn,user,*_kept(conn,user,identity))


def one(consent_id:str,user:dict=Depends(get_current_user)):
    expire()
    with database() as conn:
        return _view(conn,user,*_kept(conn,user,consent_id))


def remove(consent_id:str,user:dict=Depends(get_current_user)):
    with database(write=True) as conn:
        _kept(conn,user,consent_id)
        conn.execute('DELETE FROM ai_import_consents WHERE id=?',(consent_id,))
        return {'removed':True}


def confirm(consent_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','consent_sha256','confirm'})
    operation=_identifier(data.get('operation_id'),'operation_id')
    if data.get('confirm') is not True:
        fail(400,'ai_consent_confirm','Confirm the text and destination before continuing')
    expire();schedule=None
    with database(write=True) as conn:
        access.member_now(conn,user)
        prior,sha=requests.previous(conn,user,operation,'confirm',[consent_id,data])
        if prior:
            return usage._row_view(conn,ledger._attempt(conn,user['id'],prior['subject_id']),own=True)
        row,source,snapshot=_kept(conn,user,consent_id)
        if data.get('consent_sha256')!=row['consent_sha256']:
            fail(409,'ai_consent_changed','Please review a fresh request')
        if row['attempt_id']:
            attempt=ledger._attempt(conn,user['id'],row['attempt_id'])
        else:
            if not execution.ready(snapshot['config']):
                fail(503,'ai_import_unavailable','This connection is not ready for assisted imports yet')
            try:
                attempt=ledger.reserve(conn,user['id'],operation,snapshot,row['consent_sha256'])
            except ledger.Refused as error:
                fail(409,error.code,'Please review the request and available spending again')
            conn.execute('UPDATE ai_import_consents SET attempt_id=? WHERE id=?',(attempt['id'],consent_id))
            schedule=attempt['id']
        requests.remember(conn,user,operation,'confirm',sha,attempt['id'])
        answer=usage._row_view(conn,attempt,own=True)
    if schedule:
        try:
            execution.enqueue(schedule)
        except Exception:
            with database(write=True) as conn:
                ledger.cancel(conn,user['id'],schedule)
            fail(503,'ai_import_unavailable','The request could not start. Please check its usage record before retrying')
    return answer


def claim(attempt_id):
    """For a trusted worker: commit the one send claim before returning any key."""
    expire()
    with database(write=True) as conn:
        row=conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()
        if row is None or row['user_id'] is None:
            return None
        body=conn.execute('SELECT * FROM ai_import_consents WHERE attempt_id=?',(attempt_id,)).fetchone()
        if body is None:
            ledger.cancel(conn,row['user_id'],attempt_id)
            return None
        user={'id':row['user_id']}
        def check(current,saved):
            try:
                kept,_,snapshot=_kept(current,user,body['id'])
                return execution.ready(snapshot['config']) and ledger.digest(json.loads(kept['payload_json']))==saved['payload_sha256']
            except HTTPException:
                return False
        if not ledger.begin(conn,row['user_id'],attempt_id,check):
            return None
        key=conn.execute('SELECT api_key FROM ai_import_keys WHERE connection_id=?',(row['connection_id'],)).fetchone()
        result={'attempt_id':attempt_id,'user_id':row['user_id'],'recipe_id':body['recipe_id'],'extraction_id':body['extraction_id'],
                'payload':json.loads(body['payload_json']),'config':json.loads(row['snapshot_json'])['config'],'api_key':key[0] if key else None,
                'local_allowed':policy.operator(conn,row['user_id']) and settings.values.origin(json.loads(row['snapshot_json'])['config']['base_url']) in policy.origins(conn)}
    return result


def finish(attempt_id,outcome,reported_usage):
    """Trusted provider completion: record cost, then remove the private payload."""
    with database(write=True) as conn:
        row=conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()
        if row is None:
            return None
        answer=ledger.settle(conn,row['user_id'],attempt_id,outcome,reported_usage)
        conn.execute('DELETE FROM ai_import_consents WHERE attempt_id=?',(attempt_id,))
        return answer
