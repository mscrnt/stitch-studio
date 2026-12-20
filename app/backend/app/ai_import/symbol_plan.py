"""Plan11: choose source-built operations, not model-supplied operands."""
from copy import deepcopy
from typing import Literal

from pydantic import BaseModel,ConfigDict,Field

from app.ai_import import grounded_plan,native_tools,proposals,source_operations,vision_plan

MODE='source-images/4'
SYSTEM=(grounded_plan.SYSTEM+
    ' When source_constructions offers a target, compare its source-built wording with the images and legend. '
    'Choose symbols with text null to use it. Stitch Studio builds that wording from literal source operands and '
    'unambiguous selected legend definitions; do not retype or simplify its counts, repeats or destinations. '
    'A generic increase does not become a half double crochet. If the construction is wrong, use a faithful body '
    'suggestion or keep for review. Never choose symbols for a target with no source construction. '
    'Source constructions are app-built candidates, not existing saved instructions. Null means no model wording: '
    'the app still offers its own candidate for explicit review, marked as not reviewed by AI. '
    'If you find a candidate incorrect or uncertain, choose keep and explain instead of null. ')


class Choice(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    operation:Literal['symbols','body','rewrite','keep']
    text:str|None=Field(min_length=1,max_length=2000)
    explanation:str=Field(min_length=1,max_length=500)
    uncertainty:str|None=Field(min_length=1,max_length=500)


class Plan(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    format:Literal['stitch-native-plan/11']
    entries:dict[str,Choice|None]=Field(max_length=proposals.MOST_PASSAGES)


def available(payload):
    if not grounded_plan.available(payload):return False
    legend=source_operations.options(payload)
    if not legend:return False
    aliases=grounded_plan.aliases(payload)
    return any(source_operations.construct(unit,payload,grounded_plan.frame(unit,payload,aliases),legend)
               for unit in payload['input']['units'])


def reference(payload):
    result=grounded_plan.reference(payload);legend=source_operations.options(payload)
    result.update(schema='stitch-import-library/11',symbol_options=legend,
        source_constructions={unit['target']:source_operations.construct(unit,payload,result['source_frames'][unit['target']],legend)
                              for unit in payload['input']['units']})
    return result


def schema(payload):
    found=grounded_plan.schema(payload);found['title']='SymbolPlan'
    found['properties']['format']={'type':'string','const':'stitch-native-plan/11'}
    choice=deepcopy(found['$defs']['keep']);choice['properties']['operation']['enum']=['symbols']
    found['$defs']['symbols']=choice
    for target,made in reference(payload)['source_constructions'].items():
        if made:found['properties']['entries']['properties'][target]['anyOf'].insert(0,{'$ref':'#/$defs/symbols'})
    return found


def prepare(payload,json_mode=False):
    result={**payload,'system':SYSTEM,'input':{**payload['input'],'vision_mode':MODE,'library':reference(payload)}}
    if json_mode:
        result['input']['proposal_version']=8
        result['system']+=' Return only the stitch-native-plan/11 JSON object, with every target key. Null means no change.'
    else:
        result['tool_schema']=schema(payload)
        result['system']+=' Call plan_native_import once with stitch-native-plan/11, with every target key. Null means no change.'
    return result


def check(payload):
    json_mode=payload['input'].get('proposal_version')==8;expected=prepare(payload,json_mode)
    if (payload['system']!=expected['system'] or payload['input'].get('vision_mode')!=MODE
            or payload['input'].get('library')!=expected['input']['library']
            or (not json_mode and payload.get('tool_schema')!=expected['tool_schema'])):raise proposals.Invalid()


def tool(payload):
    check(payload)
    return {'type':'function','function':{'name':native_tools.NAME,'description':
        'Choose source-built native instructions or faithful working-body suggestions for review.',
        'strict':True,'parameters':schema(payload)}}


def for_payload(value,payload):
    check(payload);proposals.validate(value,payload['input']['units'],allow_roles=True)
    if value['version']!=8 or any(e['action'] not in ('rewrite','keep') for e in value['entries']):raise proposals.Invalid()
    known={u['target']:u for u in payload['input']['units']};library=payload['input']['library']
    for entry in value['entries']:
        made=library['source_constructions'][entry['target']]
        if entry['origin']=='source_legend':
            if entry['action']!='rewrite' or not made or entry['text']!=made['text']:raise proposals.Invalid()
            continue
        if entry['action']=='keep':continue
        if not grounded_plan._supported(entry,known[entry['target']],payload,library['source_frames'][entry['target']]):
            raise proposals.Invalid()
    return value


def normalize(value,payload):
    check(payload);plan=Plan.model_validate(value);known={u['target']:u for u in payload['input']['units']}
    if set(plan.entries)!=set(known):raise proposals.Invalid()
    library=payload['input']['library'];entries=[]
    for target,unit in known.items():
        choice=plan.entries[target];made=library['source_constructions'][target]
        if choice is None:
            if made:
                entries.append({'target':target,'target_sha256':unit['target_sha256'],'origin':'source_legend',
                    'action':'rewrite','text':made['text'],'explanation':
                        'Built by Stitch Studio from the source quantities and selected legend; AI supplied no wording.',
                    'uncertainty':'AI did not review this reading. Compare it with the source before choosing it.'})
            continue
        if (choice.operation in ('symbols','keep'))!=(choice.text is None):raise proposals.Invalid()
        frame=library['source_frames'][target];text=choice.text;valid=False;note='';origin='model'
        if choice.operation=='symbols' and made:
            text=made['text'];valid=True;origin='source_legend';note='Built from the source operands and selected legend by Stitch Studio. '
        elif choice.operation=='body' and frame and grounded_plan._body(text):
            text=frame['label']+' '+text.strip()+(' '+frame['total'] if frame['total'] else '')
            valid=grounded_plan._supported({'text':text},unit,payload,frame)
            note='Source label and printed total retained by Stitch Studio. '
        elif choice.operation=='rewrite' and not frame:
            text=vision_plan._total_notation(text);valid=grounded_plan._supported({'text':text},unit,payload,frame)
        entries.append({'target':target,'target_sha256':unit['target_sha256'],'origin':origin,'action':'rewrite' if valid else 'keep',
            'text':text if valid else unit['text'],'explanation':(note+choice.explanation)[:500] if valid else choice.explanation,
            'uncertainty':choice.uncertainty if valid or choice.operation=='keep' else choice.uncertainty or
                'Kept the original because this instruction still needs a faithful source interpretation.'})
    return for_payload({'schema':'stitch-ai-proposal','version':8,'entries':entries},payload)


def proposal(raw,payload):
    return normalize(native_tools._arguments(raw),payload)
