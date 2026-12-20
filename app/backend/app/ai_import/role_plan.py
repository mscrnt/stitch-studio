"""Plan/library 6 and proposal 5: source-aware list, note and phase roles.

Previous wire contracts remain unchanged. Only syntax-equivalent structured
builders are delegated; source-role decisions use profile 11's actual rules.
"""
from copy import deepcopy
import json
from typing import Literal

from pydantic import ConfigDict
from app.ai_import import native_tools as legacy, proposals, section_plan as previous, work_plan
from app.native import roles


class Plan(previous.Plan):
    model_config=ConfigDict(strict=True,extra='forbid')
    format: Literal['stitch-native-plan/6']


def _base(payload):
    if payload['input']['parser_profile']!=roles.PROFILE:raise proposals.Invalid()
    return {**payload,'input':{**payload['input'],'parser_profile':'community-en/10'}}


def _system(payload,json_mode=False):
    return previous._system(_base(payload),json_mode).replace('community-en/10',roles.PROFILE).replace(
        'plan version 5','plan version 6').replace('"version":4','"version":5')+(
        ' Source list markers do not make glossary definitions into work. '
        'Prefer reference for offered definitions and explanatory supplies/background. '
        'A marked phase label may name an action, such as a bind-off phase: heading is an explicit review choice, '
        'not proof that all text inside HTML headings is non-working. Keep actual work in the instructions. '
        'A known row or setup remains structured work even when the source marks it as a heading or list item.'
    )


def offered(unit,payload,kind):
    if payload['input']['settings']['language']!='en' or len(unit['text'])>2000:return False
    if 'fragment' in unit:
        work_plan.Fragment.model_validate(unit['fragment']).bind(unit)
        return kind=='work'
    text=unit['text'];section=unit.get('section_title')
    if kind=='heading':return roles.heading_candidate(text)
    if kind=='reference':return not proposals.working_label(text) and roles.reference(text,section)
    return (roles.classify(text,'body',None)['type']=='prose' and not roles.reference(text,section)
            and roles.work_hint(roles.heading_title(text)))


def reference(payload):
    found=deepcopy(previous.reference(_base(payload)))
    found.update(schema='stitch-import-library/6',parser_profile=roles.PROFILE)
    for unit in payload['input']['units']:
        for kind,key in (('work','as_written'),('reference','reference'),('heading','heading')):
            found['placement_options'][unit['target']][key]=offered(unit,payload,kind)
    return found


def schema(units):
    found=previous.schema(units);found['properties']['format']={'type':'string','const':'stitch-native-plan/6'}
    return found


def prepare(payload):
    return {**payload,'system':_system(payload),'input':{**payload['input'],'library':reference(payload)},'tool_schema':schema(payload['input']['units'])}


def prepare_json(payload):
    return {**payload,'system':_system(payload,True),'input':{**payload['input'],'proposal_version':5,
        **{kind+'_options':{u['target']:offered(u,payload,kind) for u in payload['input']['units']}
           for kind in ('work','reference','heading')}}}


def check_json(payload):
    expected=prepare_json(payload)
    if (payload['system']!=expected['system'] or type(payload['input'].get('proposal_version')) is not int
            or payload['input']['proposal_version']!=5 or any(not work_plan._subset(payload['input'].get(key),expected['input'][key])
            for key in ('work_options','reference_options','heading_options'))):raise proposals.Invalid()


def allowed(unit,payload,kind):
    library=payload['input'].get('library',{});key='as_written' if kind=='work' else kind
    flag=(library.get('placement_options',{}).get(unit['target'],{}).get(key) if library.get('schema')=='stitch-import-library/6'
          else payload['input'].get(kind+'_options',{}).get(unit['target']))
    return offered(unit,payload,kind) and flag is True


def tool(payload):
    expected=reference(payload);actual=payload['input'].get('library')
    if isinstance(actual,dict) and isinstance(actual.get('placement_options'),dict):
        for key in ('as_written','reference','heading'):
            flags={t:o.get(key) for t,o in actual['placement_options'].items() if isinstance(o,dict)}
            if work_plan._subset(flags,{t:o[key] for t,o in expected['placement_options'].items()}):
                for target,flag in flags.items():expected['placement_options'][target][key]=flag
    if payload['system']!=_system(payload) or payload.get('tool_schema')!=schema(payload['input']['units']) or actual!=expected:raise proposals.Invalid()
    return {'type':'function','function':{'name':legacy.NAME,'description':'Organize source-bound instructions, glossary notes and phase headings for review.',
        'strict':True,'parameters':payload['tool_schema']}}


def proposal(raw,payload):
    tool(payload);plan=Plan.model_validate(legacy._arguments(raw));units={u['target']:u for u in payload['input']['units']}
    if set(plan.entries)!=set(units):raise proposals.Invalid()
    handled={}
    kinds={'as_written':('work','keep_work'),'reference':('reference','keep_reference'),'heading':('heading','keep_heading')}
    for target,step in plan.entries.items():
        if step is None or step.operation not in kinds:continue
        if any(v is not None for v in (step.source_quote,step.chains,step.text,step.field)):raise proposals.Invalid()
        kind,action=kinds[step.operation];unit=units[target];ok=allowed(unit,payload,kind)
        handled[target]={'target':target,'target_sha256':unit['target_sha256'],'action':action if ok else 'keep','text':unit['text'],
            'explanation':step.explanation,'uncertainty':step.uncertainty or ('Check this role against the source.' if ok else 'This passage still needs review.')}
    base=previous.prepare(_base(payload));delegated=deepcopy(raw)
    delegated['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps({'format':'stitch-native-plan/5',
        'entries':{target:step.model_dump() if step and target not in handled else None for target,step in plan.entries.items()}})
    entries={e['target']:e for e in previous.proposal(delegated,base)['entries']};entries.update(handled)
    return proposals.validate({'schema':'stitch-ai-proposal','version':5,'entries':[entries[t] for t in units if t in entries]},
        list(units.values()),allow_roles=True)
