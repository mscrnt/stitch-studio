"""Source-only readings in the limited child. No database, credentials or network."""
import hashlib
import json
from pathlib import Path

from app.ai_import import fragments,grounded_plan,images,page_furniture,proposals,source_operations
from app.native import document,run

SCHEMA='stitch-source-readings/1'
MOST_RESULT=images.MOST_WIRE+2*proposals.MOST_REPLY


def corrections(doc,units,payload):
    legend=source_operations.options(payload);aliases=grounded_plan.aliases(payload)
    previous={entry['target']:entry for entry in doc['review']['corrections']}
    groups={};blocked=0
    for unit in units:
        made=source_operations.construct(unit,payload,grounded_plan.frame(unit,payload,aliases),legend)
        if not made:continue
        part=fragments.Fragment.model_validate(unit['fragment']).bind(unit) if 'fragment' in unit else None
        target=part.statement_target if part else unit['target']
        original=part.statement_text if part else unit['text']
        group=groups.setdefault(target,{'unit':unit,'original':original,'sha256':part.statement_sha256 if part else unit['target_sha256'],
                                        'changes':[],'text':None,'evidence':[]})
        if part:group['changes'].append((part,made['text']))
        else:group['text']=made['text']
        group['evidence'].extend(made['evidence'])
    out=[]
    for target,group in groups.items():
        unit=group['unit'];start=unit['start'];end=start+len(group['original'])
        def decided(entry):
            if entry['target']=='prose:'+target:return True
            prefix='unknown:'+unit['region']+':'
            at=entry['target'][len(prefix):] if entry['target'].startswith(prefix) else ''
            return at.isdecimal() and start<=int(at)<end
        if any(decided(entry) for entry in doc['review']['classifications']):
            blocked+=1;continue
        saved=previous.get(target);current=saved['text'] if saved else group['original']
        if group['changes']:
            try:text=fragments.patch(current,group['changes'],document.MOST_CORRECTION)
            except fragments.Changed:blocked+=1;continue
        else:
            text=group['text']
            if saved and current!=text:blocked+=1;continue
        if text==current:continue
        note='Source legend reading chosen. Built locally from the source quantities and selected legend.'
        if saved:note+=' Previous review: '+saved['reason']
        ident='source-'+hashlib.sha256(json.dumps([target,group['sha256'],text],ensure_ascii=False).encode()).hexdigest()[:40]
        out.append({'id':ident,'page':unit['page'],'original':group['original'],'current':current,'text':text,
            'evidence':list(dict.fromkeys(group['evidence'])),
            'correction':{'id':ident,'target':target,'target_sha256':group['sha256'],'text':text,'reason':note[:500]}})
    return out,blocked


def build(request,say):
    doc,_=run.checked_document(request)
    if doc['review'].get('profile')!='community-en/12' or doc['source']['kind']!='pdf' or doc['settings']['language']!='en':
        raise run.Failed('source_readings_unavailable')
    selected=request['pages'] or [p['number'] for p in doc['source']['pages']]
    available={p['number'] for p in doc['source']['pages']}
    if any(page not in available for page in selected):raise run.Failed('source_readings_choices')
    try:views=images.choices(request['views'],available)
    except images.Invalid:raise run.Failed('source_readings_choices') from None
    rendered={}
    images.main({'source':request['figure_source'],'views':views,'with_context':True,
                 'seconds':min(request['seconds'],images.SECONDS),'folder':request['folder']},lambda **value:rendered.update(value))
    if 'result' not in rendered:raise run.Failed('source_readings_large' if rendered.get('failure')=='ai_image_large' else 'source_readings_failed')
    records=images.validate(json.loads((Path(request['folder'])/'result.json').read_bytes()))
    regions=[region for region in doc['source']['regions'] if region['page'] in selected]
    regions,_=page_furniture.select(regions)
    all_units=proposals.units(regions,craft=doc['settings']['craft'],profile=doc['review']['profile'])
    if len(all_units)>2000:raise run.Failed('source_readings_large')
    units=all_units
    passages={'first':1 if units else 0,'last':len(units),'total':len(units)}
    payload={'images':records,'input':{'parser_profile':doc['review']['profile'],'settings':doc['review']['settings'],
        'units':units,'scope':{'text_only':False},'source_images':images.describe(records)}}
    found,blocked=corrections(doc,units,payload)
    result={'schema':SCHEMA,'version':request['base_version'],'document_sha256':request['document']['sha256'],
        'images':records,'passages':passages,'source_units':len(units),'readings':found,'edited_kept':blocked}
    data=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode()
    if len(data)>MOST_RESULT:raise run.Failed('source_readings_large')
    (Path(request['folder'])/'result.json').write_bytes(data)
    say(result=hashlib.sha256(data).hexdigest(),size=len(data))
