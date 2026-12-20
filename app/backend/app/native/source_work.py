"""Source-only custom work; reuse pinned source builders, never model choices."""
from copy import deepcopy

from app.ai_import import grounded_plan,native_tools,operator_slots,sequence_plan
from app.native import document,figures,interpreted,source_techniques


def context(payload):
    return {'aliases':sequence_plan._aliases(payload),'ordinary':grounded_plan.aliases(payload),
            'definitions':source_techniques.bindings(payload)}


def construct(unit,payload,legend,context):
    restricted,frame=sequence_plan._frame(unit,payload,context['aliases'])
    if not restricted:frame=grounded_plan.frame(unit,payload,context['ordinary'])
    template=operator_slots.template(unit,payload,frame,legend,context['definitions'],[])
    if not template:template=source_techniques.template(unit,payload,frame,legend,context['definitions'])
    if not template:return None
    text=operator_slots.construct(template,{},[])
    if not text:return None
    origin=frame['origin'];evidence=[]
    if origin.get('evidence'):evidence.append(origin['evidence'])
    elif origin.get('line'):evidence.append(f'i{origin["image"]}:{origin["line"]}:{origin["sha256"]}')
    for slot in template['slots']:evidence.extend(slot['evidence'])
    evidence.extend(f'{n["region"]}:{n["sha256"]}' for n in frame.get('notes',[]))
    return {'text':text,'evidence':list(dict.fromkeys(evidence)),
            'work':bool(frame.get('qualified') or not native_tools._recognized(text,unit,payload))}


def bind(doc,readings,manifest,info):
    """Derive once for all candidates; node ids depend on source target and clause path.

    Each reading receives only its own new classifications, so a subset can be
    saved independently. The ordinary save revalidates the chosen combination.
    """
    work=[r for r in readings if r.get('unchecked')]
    if not work:return
    review=deepcopy(doc['review']);targets={r['correction']['target'] for r in readings}
    review['corrections']=[c for c in review['corrections'] if c['target'] not in targets]+[r['correction'] for r in readings]
    info={**info,'figures':figures.retained(doc.get('figures',[]))}
    prepared=document.derive(manifest,info,review);document.validate(prepared,manifest,info)
    choices=[{'correction':r['correction']['id'],'ranges':[[0,len(r['text'])]],
        'note':'Source legend reading chosen. Custom working instructions; stitch counts are not checked.'} for r in work]
    previous={c['id'] for c in review['classifications']}
    review=interpreted.review_of(prepared,choices)
    added=[c for c in review['classifications'] if c['id'] not in previous]
    for entry in added:entry['id']='source-work-'+entry['id'].removeprefix('ai-work-')
    checked=document.derive(manifest,info,review);document.validate(checked,manifest,info)
    by_correction={n['correction']:n for s in prepared['sections'] for n in s['items'] if n.get('correction')}
    for reading in work:
        nodes=set();stack=[by_correction[reading['correction']['id']]]
        while stack:
            node=stack.pop();nodes.add(node['id']);stack.extend(node.get('clauses',[])+node.get('body',[]))
        reading['classifications']=[c for c in added if c['target'] in nodes]
        if not reading['classifications']:raise interpreted.Changed()
