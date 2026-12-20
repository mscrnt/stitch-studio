"""Plan/library 5 and proposal 4 add exact, explicitly reviewed section labels."""
import json
from copy import deepcopy
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai_import import native_tools as legacy, proposals, reference_plan as previous, work_plan
from app.native import sections

SYSTEM=previous.SYSTEM.replace('plan version 4','plan version 5').replace('community-en/8','community-en/9')+(
    ' A heading option identifies a short printed section label separated from its following paragraph. '
    'Use heading only when the source begins a genuine new part, not for an instruction, fact, credit or diagram label. '
    'A new part may restart row numbering. The words stay EXACT and the user reviews the choice. '
    'For heading all argument fields are null. Use keep if the purpose is uncertain.'
)
JSON_SYSTEM=previous.JSON_SYSTEM.replace('"version":3','"version":4').replace('community-en/8','community-en/9')+(
    ' When heading_options is true, keep_heading with EXACT source words can mark a genuine section label. '
    'It is never a way to remove an instruction or a count error. A section can restart row numbering. Use keep if unsure.'
)


class Step(previous.Step):
    operation: Literal['join','shared_space','rewrite','keep','details','manual_step','as_written','reference','heading']


class Plan(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    format: Literal['stitch-native-plan/5']
    entries: dict[str,Step|None]=Field(max_length=proposals.MOST_PASSAGES)


def _input(payload):
    if payload['input']['parser_profile'] not in (sections.PROFILE,'community-en/10'):raise proposals.Invalid()
    return {**payload,'input':{**payload['input'],'parser_profile':'community-en/8'}}


def _system(payload,json_mode=False):
    text=JSON_SYSTEM if json_mode else SYSTEM
    return (text.replace('community-en/9','community-en/10')+' Reference-figure images and private figure notes are not part of this text request.'
            if payload['input']['parser_profile']=='community-en/10' else text)


def eligible(unit,payload):
    return payload['input']['settings']['language']=='en' and 'fragment' not in unit and sections.heading_candidate(unit['text'])


def reference(payload):
    found=deepcopy(previous.prepare(_input(payload))['input']['library'])
    found.update(schema='stitch-import-library/5',parser_profile=payload['input']['parser_profile'])
    for unit in payload['input']['units']:found['placement_options'][unit['target']]['heading']=eligible(unit,payload)
    return found


def schema(units):
    found=previous.schema(units);found['properties']['format']={'type':'string','const':'stitch-native-plan/5'}
    variant=deepcopy(found['$defs']['Step']['anyOf'][-1]);variant['properties']['operation']={'type':'string','enum':['heading']}
    found['$defs']['Step']['anyOf'].append(variant)
    return found


def prepare(payload):
    return {**payload,'system':_system(payload),'input':{**payload['input'],'library':reference(payload)},'tool_schema':schema(payload['input']['units'])}


def prepare_json(payload):
    found=previous.prepare_json(_input(payload))
    return {**found,'system':_system(payload,True),'input':{**found['input'],'parser_profile':payload['input']['parser_profile'],'proposal_version':4,
        'heading_options':{u['target']:eligible(u,payload) for u in payload['input']['units']}}}


def check_json(payload):
    expected=prepare_json(payload)
    if (payload['system']!=_system(payload,True) or type(payload['input'].get('proposal_version')) is not int or payload['input']['proposal_version']!=4
            or any(not work_plan._subset(payload['input'].get(key),expected['input'][key])
                   for key in ('work_options','reference_options','heading_options'))):raise proposals.Invalid()


def allowed(unit,payload,kind):
    library=payload['input'].get('library',{});flag='as_written' if kind=='work' else kind
    declared=(library.get('placement_options',{}).get(unit['target'],{}).get(flag)
              if library.get('schema')=='stitch-import-library/5' else payload['input'].get(kind+'_options',{}).get(unit['target']))
    offered=eligible(unit,payload) if kind=='heading' else previous.work_offered(unit,payload) if kind=='work' else previous.eligible(unit,payload)
    return offered and declared is True


def tool(payload):
    expected=reference(payload);actual=payload['input'].get('library')
    if isinstance(actual,dict) and isinstance(actual.get('placement_options'),dict):
        for key in ('as_written','reference','heading'):
            flags={t:o.get(key) for t,o in actual['placement_options'].items() if isinstance(o,dict)}
            if work_plan._subset(flags,{t:o[key] for t,o in expected['placement_options'].items()}):
                for target,flag in flags.items():expected['placement_options'][target][key]=flag
    if payload['system']!=_system(payload) or payload.get('tool_schema')!=schema(payload['input']['units']) or actual!=expected:raise proposals.Invalid()
    return {'type':'function','function':{'name':legacy.NAME,'description':'Organize source-bound work, notes and genuine section labels for review.',
        'strict':True,'parameters':payload['tool_schema']}}


def proposal(raw,payload):
    tool(payload);plan=Plan.model_validate(legacy._arguments(raw));units={u['target']:u for u in payload['input']['units']}
    if set(plan.entries)!=set(units):raise proposals.Invalid()
    headings={}
    for target,step in plan.entries.items():
        if step is None or step.operation!='heading':continue
        if any(value is not None for value in (step.source_quote,step.chains,step.text,step.field)):raise proposals.Invalid()
        unit=units[target];ok=allowed(unit,payload,'heading')
        headings[target]={'target':target,'target_sha256':unit['target_sha256'],'action':'keep_heading' if ok else 'keep','text':unit['text'],
            'explanation':step.explanation,'uncertainty':step.uncertainty or ('Check that this begins a new part; row numbering may restart.' if ok else 'This passage still needs instruction review.')}
    base=previous.prepare(_input(payload))
    for target,flags in payload['input']['library']['placement_options'].items():
        for key in ('as_written','reference'):base['input']['library']['placement_options'][target][key]=flags[key]
    delegated=deepcopy(raw)
    delegated['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps({'format':'stitch-native-plan/4',
        'entries':{target:step.model_dump() if step and target not in headings else None for target,step in plan.entries.items()}})
    made=previous.proposal(delegated,base);entries={e['target']:e for e in made['entries']};entries.update(headings)
    return proposals.validate({'schema':'stitch-ai-proposal','version':4,'entries':[entries[t] for t in units if t in entries]},
        list(units.values()),allow_heading=True)
