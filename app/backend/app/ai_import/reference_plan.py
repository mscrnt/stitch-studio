"""Plan/library 4 and JSON proposal 3: verbatim non-working pattern references.

Existing plans keep their contracts. Only the syntax-equivalent profile-7
builders are delegated; no received source or review is rewritten in storage.
"""
import json
import re
from copy import deepcopy
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai_import import native_tools as legacy, proposals, work_plan
from app.native import references

SYSTEM = work_plan.SYSTEM.replace('plan version 3', 'plan version 4') + (
    ' This is profile community-en/8, with the same stitch syntax as profile 7. '
    'When reference is offered, use it for sizing facts, abbreviation definitions, credits or background. '
    'The app keeps EXACT source words in a separate reference panel, never as a crafting step. '
    'Do not use reference for working instructions, unsupported stitch fragments or stopping conditions. '
    'A catalog listing without actual instructions cannot become an approved pattern. '
    'Stitch operands and named working rows stay work, even inside explanatory paragraphs. '
    'A stitch definition in its source Abbreviations or Glossary section is reference material. '
    'Reference uses no source_quote, chains, text or field; all are null. Use keep if unsure.'
)
JSON_SYSTEM = work_plan.JSON_SYSTEM.replace('"version":2', '"version":3').replace('community-en/7', 'community-en/8') + (
    ' When reference_options is true, keep_reference with EXACT source text can keep sizing, supplies, '
    'abbreviations, attribution or background in a non-working reference panel. Never use it for instructions '
    'or unread stitch fragments. A listing is not the pattern instructions. Use keep when unsure.'
)


class Step(work_plan.Step):
    operation: Literal['join', 'shared_space', 'rewrite', 'keep', 'details', 'manual_step', 'as_written', 'reference']


class Plan(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    format: Literal['stitch-native-plan/4']
    entries: dict[str, Step | None] = Field(max_length=proposals.MOST_PASSAGES)


def _base(payload):
    if payload['input']['parser_profile'] != references.PROFILE:
        raise proposals.Invalid()
    return work_plan.prepare({**payload, 'input': {**payload['input'], 'parser_profile': 'community-en/7'}})


def eligible(unit, payload):
    return (payload['input']['settings']['language'] == 'en' and 'fragment' not in unit
            and len(unit['text']) <= 2000 and not proposals.working_label(unit['text'])
            and references.eligible(unit['text'],unit.get('section_title')))


def work_offered(unit,payload):
    if payload['input']['settings']['language']!='en' or len(unit['text'])>2000:return False
    if 'fragment' in unit:
        work_plan.Fragment.model_validate(unit['fragment']).bind(unit)
        return True
    return (not references.definition(unit['text'],unit.get('section_title'))
            and references.classify(unit['text'],'body',None)['type']=='prose' and references.work_hint(unit['text']))


def reference(payload):
    found=deepcopy(_base(payload)['input']['library'])
    found['schema']='stitch-import-library/4';found['parser_profile']=references.PROFILE
    for unit in payload['input']['units']:
        found['placement_options'][unit['target']]['as_written']=work_offered(unit,payload)
        found['placement_options'][unit['target']]['reference']=eligible(unit,payload)
    found['scope'] += ' Reference notes stay verbatim and separate from working steps.'
    return found


def schema(units):
    found=work_plan.schema(units)
    found['properties']['format']={'type':'string','const':'stitch-native-plan/4'}
    variant=deepcopy(found['$defs']['Step']['anyOf'][-1])
    variant['properties']['operation']={'type':'string','enum':['reference']}
    found['$defs']['Step']['anyOf'].append(variant)
    return found


def prepare(payload):
    return {**payload,'system':SYSTEM,'input':{**payload['input'],'library':reference(payload)},'tool_schema':schema(payload['input']['units'])}


def prepare_json(payload):
    base=_base(payload)
    return {**payload,'system':JSON_SYSTEM,'input':{**payload['input'],'proposal_version':3,
        'work_options':{u['target']:work_offered(u,payload) for u in payload['input']['units']},
        'reference_options':{u['target']:eligible(u,payload) for u in payload['input']['units']}}}


def check_json(payload):
    expected=prepare_json(payload)
    if (payload['system'] != JSON_SYSTEM or type(payload['input'].get('proposal_version')) is not int
            or payload['input']['proposal_version'] != 3
            or not work_plan._subset(payload['input'].get('work_options'),expected['input']['work_options'])
            or not work_plan._subset(payload['input'].get('reference_options'),expected['input']['reference_options'])):
        raise proposals.Invalid()
    for flags in (payload['input']['work_options'],payload['input']['reference_options']):
        if any(type(flag) is not bool for flag in flags.values()):raise proposals.Invalid()


def allowed(unit,payload,kind):
    library=payload['input'].get('library',{})
    flag=('as_written' if kind=='work' else 'reference')
    declared=(library.get('placement_options',{}).get(unit['target'],{}).get(flag)
              if library.get('schema')=='stitch-import-library/4' else payload['input'].get(kind+'_options',{}).get(unit['target']))
    offered=work_offered(unit,payload) if kind=='work' else eligible(unit,payload)
    return offered and declared is True


def faithful_numbers(text,unit):
    """A free rewrite cannot introduce numeric values absent from its own source.

    This is a conservative bound, not proof of correct arithmetic or placement.
    Verbatim references and the host's source-bound builders need no rewrite.
    """
    words={'zero':0,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,
           'ten':10,'eleven':11,'twelve':12,'thirteen':13,'fourteen':14,'fifteen':15,'sixteen':16,
           'seventeen':17,'eighteen':18,'nineteen':19,'twenty':20,'thirty':30,'forty':40,'fifty':50,
           'sixty':60,'seventy':70,'eighty':80,'ninety':90,'first':1,'second':2,'third':3,'fourth':4}
    def values(value):
        found={Decimal(n.replace(',','.')) for n in re.findall(r'\d+(?:[.,]\d+)?',value)}
        tokens=re.findall(r'[a-z]+',value.lower())
        found.update(Decimal(words[w]) for w in tokens if w in words)
        for a,b in zip(tokens,tokens[1:]):
            if words.get(a,0)>=20 and 1<=words.get(b,0)<=9:found.add(Decimal(words[a]+words[b]))
        return found
    source=unit.get('fragment',{}).get('statement_text',unit['text'])
    return values(text)<=values(source)


def tool(payload):
    expected=reference(payload);actual=payload['input'].get('library')
    if isinstance(actual,dict) and isinstance(actual.get('placement_options'),dict):
        for key in ('as_written','reference'):
            flags={t:o.get(key) for t,o in actual['placement_options'].items() if isinstance(o,dict)}
            if work_plan._subset(flags,{t:o[key] for t,o in expected['placement_options'].items()}):
                for target,flag in flags.items():expected['placement_options'][target][key]=flag
    if payload['system'] != SYSTEM or payload.get('tool_schema') != schema(payload['input']['units']) or actual != expected:
        raise proposals.Invalid()
    if any(type(options[key]) is not bool for options in payload['input']['library']['placement_options'].values() for key in ('as_written','reference')):
        raise proposals.Invalid()
    return {'type':'function','function':{'name':legacy.NAME,'description':'Organize exact source work, facts and reference notes for native review.',
        'strict':True,'parameters':payload['tool_schema']}}


def proposal(raw,payload):
    tool(payload)
    plan=Plan.model_validate(legacy._arguments(raw))
    units={u['target']:u for u in payload['input']['units']}
    if set(plan.entries) != set(units):raise proposals.Invalid()
    notes={}
    for target,step in plan.entries.items():
        if step is None or step.operation not in ('reference','as_written'):continue
        if any(value is not None for value in (step.source_quote,step.chains,step.text,step.field)):raise proposals.Invalid()
        unit=units[target];kind='reference' if step.operation=='reference' else 'work';ok=allowed(unit,payload,kind)
        notes[target]={'target':target,'target_sha256':unit['target_sha256'],'action':('keep_reference' if kind=='reference' else 'keep_work') if ok else 'keep',
            'text':unit['text'],'explanation':step.explanation,
            'uncertainty':step.uncertainty or ('Reference text is not interpreted or used in stitch calculations.' if ok else 'This passage still needs instruction review.')}
    delegated=deepcopy(raw)
    args={'format':'stitch-native-plan/3','entries':{target:step.model_dump() if step and target not in notes else None for target,step in plan.entries.items()}}
    delegated['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps(args)
    made=work_plan.proposal(delegated,_base(payload))
    for item in made['entries']:
        if item['action']=='keep_prose' and allowed(units[item['target']],payload,'work'):item['action']='keep_work'
        if item['action']=='keep_work' and not allowed(units[item['target']],payload,'work'):
            item.update(action='keep',text=units[item['target']]['text'])
        if item['action']=='rewrite' and plan.entries[item['target']].operation=='rewrite' and not faithful_numbers(item['text'],units[item['target']]):
            item.update(action='keep',text=units[item['target']]['text'],explanation='Kept the source because this suggestion introduced a number not stated here.',
                uncertainty='Review the original quantity; no fixed count was guessed.')
    entries={item['target']:item for item in made['entries']};entries.update(notes)
    return proposals.validate({'schema':'stitch-ai-proposal','version':3,'entries':[entries[t] for t in units if t in entries]},
        list(units.values()),allow_reference=True)
