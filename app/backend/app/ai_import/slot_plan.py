"""Plan14: source-built ordered instructions; image choices only fill opaque slots."""
from typing import Literal

from pydantic import BaseModel,ConfigDict,Field

from app.ai_import import interpret_plan,native_tools,operator_slots,proposals,reading_guidance,sequence_plan

MODE='source-images/7'
SYSTEM=sequence_plan.SYSTEM.replace('plan13','plan14')+(
    ' For operator_templates, the app owns every ordered source slot, quantity, condition and definition. '
    'Never rewrite those rows or supply a working body. Choose source_slots and bind ONLY the listed opaque '
    'slot ids to offered source_techniques ids, after comparing that exact printed symbol with the selected images. '
    'A blank text slot is an unencoded source mark, not permission to remove an operation. '
    'A compound symbol is not the primitive slip stitch. Look at the complete mark and its actual legend line. '
    'Keep every opaque slot when you cannot identify it: choose keep for the whole target. '
    'Do not infer a symbol from the surrounding stitch counts or pattern sequence. '
    'For an entirely source-built template choose source_slots with empty bindings, or null for no AI wording. '
    'The app retains the full source conditions and puts custom work in native navigation with unchecked counts. '
    'Other targets use the earlier offered operations. No choice approves a pattern.'
)


class SlotChoice(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    operation:Literal['source_slots']
    bindings:dict[str,str]=Field(max_length=operator_slots.MOST_SLOTS)
    explanation:str=Field(min_length=1,max_length=500)
    uncertainty:str|None=Field(min_length=1,max_length=500)


class Plan(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    format:Literal['stitch-native-plan/14']
    entries:dict[str,SlotChoice|interpret_plan.Choice|None]=Field(max_length=proposals.MOST_PASSAGES)


def _parts(payload):
    library=sequence_plan.reference(payload);offered=operator_slots.techniques(payload)
    templates={u['target']:operator_slots.template(u,payload,library['source_frames'][u['target']],
        library['symbol_options'],library['source_definitions'],offered) for u in payload['input']['units']}
    return library,offered,templates


def available(payload):
    return interpret_plan.available(payload) and any(_parts(payload)[2].values())


def reference(payload):
    library,offered,templates=_parts(payload)
    return {**library,'schema':'stitch-import-library/14','source_techniques':offered,'operator_templates':templates,
        'operator_order':'Source slots stay in their printed order. Bind only opaque slots; never add, drop or move work.'}


def schema(payload):
    found=sequence_plan.schema(payload);found['title']='SourceSlotPlan'
    found['properties']['format']={'type':'string','const':'stitch-native-plan/14'}
    for target,template in reference(payload)['operator_templates'].items():
        if not template:continue
        choice=SlotChoice.model_json_schema()
        properties={slot['id']:{'type':'string','enum':slot['choices']} for slot in template['slots'] if slot['text'] is None}
        choice['properties']['bindings']={'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
        variants=[choice,{'$ref':'#/$defs/keep'}]
        if not properties:variants.append({'type':'null'})
        found['properties']['entries']['properties'][target]={'anyOf':variants}
    return found


def prepare(payload,json_mode=False,*,guidance_version=2):
    payload=reading_guidance.attach(payload,version=guidance_version)
    result={**payload,'system':SYSTEM,'input':{**payload['input'],'vision_mode':MODE,'library':reference(payload)}}
    if json_mode:
        result.pop('tool_schema',None);result['input']['proposal_version']=11
        result['system']+=' Return only stitch-native-plan/14 JSON with every target key.'
    else:
        result['input'].pop('proposal_version',None);result['tool_schema']=schema(payload)
        result['system']+=' Call plan_native_import once with stitch-native-plan/14 and every target key.'
    return result


def check(payload):
    plain=payload['input'].get('proposal_version')==11
    # V1 crochet was guided; saved knitting snapshots had no guidance field.
    expected=prepare(payload,plain,guidance_version=1 if 'reading_guidance' not in payload['input'] else 2)
    if (payload['system']!=expected['system'] or payload['input'].get('vision_mode')!=MODE
        or payload['input'].get('reading_guidance')!=expected['input'].get('reading_guidance')
        or payload['input'].get('library')!=expected['input']['library']
        or not plain and payload.get('tool_schema')!=expected['tool_schema']):raise proposals.Invalid()


def tool(payload):
    check(payload)
    return {'type':'function','function':{'name':native_tools.NAME,'description':
        'Choose source-defined meanings for opaque symbols while the app preserves instruction order.',
        'strict':True,'parameters':schema(payload)}}


def _action(text,unit,payload,template):
    return 'rewrite' if not template['frame'].get('qualified') and native_tools._recognized(text,unit,payload) else 'rewrite_work'


def for_payload(value,payload):
    check(payload);proposals.validate(value,payload['input']['units'],allow_roles=True)
    if value['version']!=11:raise proposals.Invalid()
    library=payload['input']['library'];units={u['target']:u for u in payload['input']['units']};old=sequence_plan.prepare(payload)
    for entry in value['entries']:
        template=library['operator_templates'][entry['target']];bindings=entry['source_slots']
        if not template:
            if bindings is not None:raise proposals.Invalid()
            legacy={k:v for k,v in entry.items() if k!='source_slots'}
            sequence_plan.for_payload({'schema':'stitch-ai-proposal','version':10,'entries':[legacy]},old);continue
        if entry['action']=='keep':
            if bindings is not None or entry['origin']!='model':raise proposals.Invalid()
            continue
        text=operator_slots.construct(template,bindings,library['source_techniques'])
        if (not text or entry['text']!=text or entry['action']!=_action(text,units[entry['target']],payload,template)
            or entry['origin']!=('model' if bindings else 'source_legend')):raise proposals.Invalid()
    return value


def normalize(value,payload):
    check(payload);plan=Plan.model_validate(value);units={u['target']:u for u in payload['input']['units']};library=payload['input']['library']
    if set(plan.entries)!=set(units):raise proposals.Invalid()
    delegated={'format':'stitch-native-plan/13','entries':{target:
        {'operation':'keep','text':None,'explanation':'Ordered source work handled by plan14.','uncertainty':None}
        if library['operator_templates'][target] else choice.model_dump() if choice else None for target,choice in plan.entries.items()}}
    entries={e['target']:{**e,'source_slots':None} for e in sequence_plan.normalize(delegated,sequence_plan.prepare(payload))['entries']}
    for target,choice in plan.entries.items():
        template=library['operator_templates'][target]
        if not template:
            if isinstance(choice,SlotChoice):raise proposals.Invalid()
            continue
        bindings=None
        if isinstance(choice,SlotChoice):bindings=choice.bindings
        elif choice is None:
            if any(slot['text'] is None for slot in template['slots']):raise proposals.Invalid()
            bindings={}
        elif choice.operation!='keep' or choice.text is not None:raise proposals.Invalid()
        unit=units[target];text=operator_slots.construct(template,bindings,library['source_techniques']) if bindings is not None else None
        if bindings is not None and text is None:raise proposals.Invalid()
        action=_action(text,unit,payload,template) if text else 'keep'
        explanation=choice.explanation if choice else 'Built by Stitch Studio from the ordered source wording and selected definitions; AI supplied no wording.'
        uncertainty=choice.uncertainty if choice else 'AI did not review this reading. Compare it with the source before choosing it.'
        if action=='rewrite_work':uncertainty=(interpret_plan.UNCHECKED+' '+(uncertainty or ''))[:500]
        entries[target]={'target':target,'target_sha256':unit['target_sha256'],'origin':'model' if bindings or action=='keep' else 'source_legend',
            'action':action,'text':text or unit['text'],'source_slots':bindings,'explanation':explanation,'uncertainty':uncertainty}
    return for_payload({'schema':'stitch-ai-proposal','version':11,'entries':[entries[t] for t in units if t in entries]},payload)


def proposal(raw,payload):
    return normalize(native_tools._arguments(raw),payload)
