"""Private, source-linked model suggestions; chosen wording enters ordinary native review."""
import json
import uuid

from fastapi import Body,Depends

from app.ai_import import accounting as ledger,consent,fragments,proposals,usage
from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.native import crochet_spaces,document,service as native
from app.projects import revisions
from app.projects.service import _fields,_identifier,_integer
from app.sharing import access


def publish(conn,attempt_id,reply):
    """Caller holds SOURCE_LOCK and a write transaction; a late/cancelled reply keeps no content."""
    attempt=conn.execute('SELECT * FROM ai_import_attempts WHERE id=?',(attempt_id,)).fetchone()
    if attempt is None or attempt['state']!='sending' or attempt['user_id'] is None:return False
    user={'id':attempt['user_id']}
    body=conn.execute('SELECT * FROM ai_import_consents WHERE attempt_id=?',(attempt_id,)).fetchone()
    if body is None:return False
    kept,source,snapshot=consent._kept(conn,user,body['id'])
    payload=consent._payload(conn,kept);units=payload['input']['units']
    proposals.for_payload(reply,payload)
    if conn.execute("SELECT COUNT(*) FROM native_drafts WHERE owner_id=? AND status IN ('queued','running')",(user['id'],)).fetchone()[0]>=native.MOST_OPEN_EACH:
        fail(429,'native_busy','Other drafts are still being read')
    if conn.execute('SELECT COUNT(*) FROM native_drafts d WHERE owner_id=? AND '+native.KEPT,(user['id'],revisions.now())).fetchone()[0]>=native.MOST_KEPT_EACH:
        fail(429,'too_many_drafts','Please remove an older draft before making another')
    supplied=json.loads(kept['payload_json'])['input'];choices=supplied['settings']
    # The original remains in its language. Only individually chosen rewrites are interpreted as English instructions.
    saved={'settings':{'craft':choices['craft'],'language':'en','terminology':choices['terminology']},
           'identity':consent.extraction.manifest.identity(dict(source)),'info':native._info(conn,source)}
    profile=supplied.get('parser_profile',crochet_spaces.PROFILE)  # retained consents predate the explicit profile
    if profile is not None:saved['profile']=profile
    draft_id=str(uuid.uuid4());stamp=revisions.now();until=native._after()
    conn.execute("INSERT INTO native_drafts (id,owner_id,recipe_id,revision_id,asset_id,extraction_id,manifest_sha256,manifest_size,"
                 "file_sha256,file_size,media_type,kind,settings_json,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'queued',?,?)",
                 (draft_id,user['id'],source['recipe_id'],source['revision_id'],source['asset_id'],source['id'],source['result_sha256'],source['result_size'],
                  source['source_sha256'],source['source_size'],source['media_type'],source['kind'],json.dumps(saved,ensure_ascii=False,sort_keys=True),stamp,stamp))
    conn.execute('INSERT INTO ai_import_results VALUES (?,?,?,?,?,?,?,?)',
                 (attempt_id,user['id'],source['recipe_id'],draft_id,ledger.encode(units),ledger.encode(reply),stamp,until))
    return True


def _row(conn,user,attempt_id):
    access.member_now(conn,user)
    row=conn.execute('SELECT * FROM ai_import_results WHERE attempt_id=? AND owner_id=? AND expires_at>?',(attempt_id,user['id'],ledger.stamp())).fetchone()
    if row is None:fail(404,'ai_result_gone','These suggestions are no longer available')
    native._draft(conn,user,row['native_draft_id'])
    return row


def one(attempt_id:str,user:dict=Depends(get_current_user)):
    with database() as conn:
        access.member_now(conn,user)
        try:attempt=ledger._attempt(conn,user['id'],attempt_id)
        except ledger.Refused:fail(404,'ai_attempt_unknown','This request is not available')
        answer={'attempt':usage._row_view(conn,attempt,own=True),'result':None}
        row=conn.execute('SELECT * FROM ai_import_results WHERE attempt_id=? AND owner_id=? AND expires_at>?',(attempt_id,user['id'],ledger.stamp())).fetchone()
        if row:
            target=conn.execute('SELECT native_draft_id FROM ai_import_result_targets WHERE attempt_id=?',(attempt_id,)).fetchone()
            draft=native._draft(conn,user,target[0] if target else row['native_draft_id'])
            originals={u['target']:u for u in json.loads(row['units_json'])}
            parser=document.grammar_of(json.loads(draft['settings_json']))
            def placement(item):
                if item['action']=='keep_heading':return {'placement':'heading'}
                if item['action']=='keep_reference':return {'placement':'reference'}
                if item['action']=='rewrite_work':
                    from app.ai_import.interpret_plan import UNCHECKED
                    note=item['uncertainty'] or ''
                    return {'placement':'interpreted','uncertainty':note[len(UNCHECKED):].strip() or None if note.startswith(UNCHECKED) else item['uncertainty']}
                if item['action'] in ('keep_prose','keep_work'):return {'placement':'manual'}
                if item['action']=='rewrite' and 'fragment' not in originals[item['target']] and parser.classify(item['text'],'body',None)['type']=='meta':
                    return {'placement':'details'}
                return {}
            recipe=conn.execute('SELECT id,title FROM recipes WHERE id=?',(row['recipe_id'],)).fetchone()
            answer['result']={'draft':native._view(draft),'recipe':dict(recipe),'source_units':len(originals),
                              'passages':{'first':min(u.get('passage',1) for u in originals.values()),
                                          'last':max(u.get('passage',len(originals)) for u in originals.values()),
                                          'total':max(u.get('total_passages',len(originals)) for u in originals.values())},
                              'entries':[{**item,**placement(item),'original':originals[item['target']]['text'],'page':originals[item['target']]['page'],
                                          **({'context':originals[item['target']]['fragment']['statement_text']} if 'fragment' in originals[item['target']] else {})}
                                         for item in json.loads(row['proposal_json'])['entries']]}
        return answer


def apply(attempt_id:str,data:dict=Body(...),user:dict=Depends(get_current_user)):
    _fields(data,{'operation_id','base_version','base_sha256','selected','confirm','draft_id'})
    operation=_identifier(data.get('operation_id'),'operation_id');version=_integer(data.get('base_version'),'base_version',1,2**53)
    chosen=data.get('selected')
    if data.get('confirm') is not True or not isinstance(chosen,list) or not 1<=len(chosen)<=proposals.MOST_ENTRIES or not all(isinstance(x,str) for x in chosen) or len(set(chosen))!=len(chosen):
        fail(400,'ai_result_selection','Choose the suggestions you have checked')
    with database(write=True) as conn:
        row=dict(_row(conn,user,attempt_id));proposal=json.loads(row['proposal_json']);units={u['target']:u for u in json.loads(row['units_json'])}
        bound=conn.execute('SELECT native_draft_id FROM ai_import_result_targets WHERE attempt_id=?',(attempt_id,)).fetchone()
        target=data.get('draft_id',bound[0] if bound else row['native_draft_id'])
        target=_identifier(target,'draft_id')
        origin=native._draft(conn,user,row['native_draft_id']);destination=native._draft(conn,user,target)
        if bound and target!=bound[0]:fail(409,'ai_result_target','These suggestions already belong to another draft')
        if any(origin[key]!=destination[key] for key in ('recipe_id','revision_id','manifest_sha256','file_sha256','settings_json')):
            fail(409,'ai_result_target','Choose a draft of this exact source and settings')
        conn.execute('INSERT OR IGNORE INTO ai_import_result_targets VALUES (?,?)',(attempt_id,target))
    found={entry['target']:entry for entry in proposal['entries']}
    if any(target not in found for target in chosen):fail(400,'ai_result_selection','Choose suggestions from this request')
    old=json.loads(native.read_document(target,version,user).body)
    if old['document_sha256']!=data.get('base_sha256'):fail(409,'draft_changed','This draft changed. Open it again before choosing suggestions')
    review=old['document']['review']
    prose={item['id']:item for section in old['document']['sections'] for item in section['items'] if item['type'] in ('prose','work','reference')}
    # A source classification cannot be attached to a newly rewritten row by guessing
    # the generated clause id. Let the person review that edited row instead.
    rewrite_parents={units[key]['fragment']['statement_target'] for key in chosen
                     if found[key]['action'] in ('rewrite','rewrite_work') and 'fragment' in units[key]}
    pending={};pending_work={};work_choices=[]
    for unit_target in chosen:
        item=found[unit_target];source=units[unit_target];ident='ai-'+ledger.digest([attempt_id,unit_target])[:40]
        note=(('Source legend reading chosen. ' if item.get('origin')=='source_legend' else 'AI suggestion added to draft. ')
              +('Uncertainty: '+item['uncertainty']+'. ' if item['uncertainty'] else '')+item['explanation'])[:500]
        if item['action']=='keep':continue
        if item['action'] in ('keep_work','keep_reference','keep_heading'):
            choice={'keep_work':'work','keep_reference':'reference','keep_heading':'heading'}[item['action']]
            if review.get('profile') not in (('community-en/7','community-en/8','community-en/9','community-en/10','community-en/11','community-en/12') if choice=='work' else
                    ('community-en/8','community-en/9','community-en/10','community-en/11','community-en/12') if choice=='reference' else ('community-en/9','community-en/10','community-en/11','community-en/12')):
                fail(409,'ai_result_target','This draft does not support that source placement')
            if choice in ('reference','heading') and 'fragment' in source:fail(409,'ai_result_target','Keep an instruction fragment inside its working instruction')
            if 'fragment' in source:
                try:bound=fragments.Fragment.model_validate(source['fragment']).bind(source)
                except ValueError:fail(409,'ai_result_target','This fragment no longer matches its source')
                if bound.statement_target in rewrite_parents or any(c['target']==bound.statement_target for c in review['corrections']):
                    fail(409,'ai_result_target','This row has wording changes. Open its review to choose the as-written work in the updated row')
                node=f"unknown:{source['region']}:{source['start']+bound.start}"
                stack=[i for s in old['document']['sections'] for i in s['items']]
                candidates={}
                while stack:
                    child=stack.pop();candidates[child['id']]=child;stack.extend(child.get('clauses',[])+child.get('body',[]))
                passage=candidates.get(node)
            else:
                node=f"prose:{source['region']}:{source['start']}";passage=prose.get(node)
            if not passage or passage['type'] not in ('prose','unknown','work','reference') or passage['text']!=source['text']:
                fail(409,'ai_result_target','This passage has changed. Review its current wording first')
            previous=next((x for x in review['classifications'] if x['target']==node),None)
            if previous:
                if previous['as']==choice:continue
                fail(409,'ai_result_target','This passage already has a review choice. Review the draft before replacing it')
            review['classifications'].append({'id':ident,'target':node,'target_sha256':item['target_sha256'],
                                              'as':choice,'reason':None,'note':note})
            continue
        if 'fragment' in source:
            if item['action'] not in ('rewrite','rewrite_work'):fail(400,'ai_result_selection','Choose a wording change for this instruction fragment')
            try:bound=fragments.Fragment.model_validate(source['fragment']).bind(source)
            except ValueError:fail(409,'ai_result_target','This fragment no longer matches its source')
            if item['action']=='rewrite_work':
                from app.ai_import import interpreted_work
                interpreted_work.untouched(review,bound.statement_target,source)
                pending_work.setdefault(bound.statement_target,set()).add(ident)
            pending.setdefault(bound.statement_target,[]).append((bound,item['text'],ident,note))
            continue
        if item['action'] in ('rewrite','rewrite_work'):
            if item['action']=='rewrite_work':
                from app.ai_import import interpreted_work
                interpreted_work.untouched(review,unit_target,source)
                work_choices.append({'correction':ident,'ranges':[[0,len(item['text'])]],'note':note})
            previous=next((x for x in review['corrections'] if x['target']==unit_target),None)
            if previous:
                if previous['text']==item['text']:
                    if item['action']=='rewrite_work':work_choices[-1]['correction']=previous['id']
                    continue
                fail(409,'ai_result_target','This passage has been edited. Keep its current wording or review the draft before applying another suggestion')
            if any(x['target']=='prose:'+unit_target for x in review['classifications']):
                fail(409,'ai_result_target','This passage already has a review choice. Review the draft before replacing it')
            review['classifications']=[x for x in review['classifications'] if x['target']!='prose:'+unit_target]
            review['corrections']=[x for x in review['corrections'] if x['target']!=unit_target]
            review['corrections'].append({'id':ident,'target':unit_target,'target_sha256':item['target_sha256'],'text':item['text'],
                                          'reason':note})
        else:
            node=f"prose:{source['region']}:{source['start']}"
            # Keeping already structured wording is a no-op, never a stale prose decision.
            if node not in prose:continue
            if prose[node]['text']!=source['text']:
                fail(409,'ai_result_target','This passage has been edited. Review its current wording first')
            previous=next((x for x in review['classifications'] if x['target']==node),None)
            if previous:
                if previous['as']=='prose':continue
                fail(409,'ai_result_target','This passage already has a review choice. Review the draft before replacing it')
            review['classifications']=[x for x in review['classifications'] if x['target']!=node]
            review['classifications'].append({'id':ident,'target':node,'target_sha256':item['target_sha256'],'as':'prose','reason':None,'note':note})
    for parent,changes in sorted(pending.items()):
        previous=next((c for c in review['corrections'] if c['target']==parent),None)
        current=previous['text'] if previous else changes[0][0].statement_text
        try:merged=fragments.patch(current,[(bound,text) for bound,text,_,_ in changes],document.MOST_CORRECTION)
        except fragments.Changed:fail(409,'ai_result_target','This passage has changed. Review its current wording before choosing another suggestion')
        note='\n'.join(change[3] for change in changes)
        if previous:note+='\nPrevious review: '+previous['reason']
        review['classifications']=[c for c in review['classifications'] if c['target']!='prose:'+parent]
        review['corrections']=[c for c in review['corrections'] if c['target']!=parent]
        review['corrections'].append({'id':'ai-'+ledger.digest([attempt_id,parent,sorted(c[2] for c in changes)])[:40],
                                    'target':parent,'target_sha256':changes[0][0].statement_sha256,'text':merged,'reason':note[:500]})
        if parent in pending_work:
            from app.ai_import import interpreted_work
            try:ranges=interpreted_work.spans(current,changes,pending_work[parent])
            except fragments.Changed:fail(409,'ai_result_target','This fragment has changed. Review its current wording first')
            work_choices.append({'correction':review['corrections'][-1]['id'],'ranges':ranges,'note':note})
    if work_choices:
        from app.ai_import import interpreted_work
        review=interpreted_work.prepare(target,version,review,work_choices,user)
    native_operation=str(uuid.uuid5(uuid.NAMESPACE_URL,'stitch-ai-apply:'+operation))
    answer=native.save(target,{'operation_id':native_operation,'base_version':version,'base_sha256':data['base_sha256'],'review':review},user)
    return {'draft':answer}


def cancel(attempt_id:str,user:dict=Depends(get_current_user)):
    with database(write=True) as conn:
        access.member_now(conn,user)
        try:
            row=ledger.cancel(conn,user['id'],attempt_id)
        except ledger.Refused:fail(404,'ai_attempt_unknown','This request is not available')
        conn.execute('DELETE FROM ai_import_consents WHERE attempt_id=?',(attempt_id,))
        return usage._row_view(conn,row,own=True)
