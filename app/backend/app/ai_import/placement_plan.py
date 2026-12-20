"""Plan/library 8: profile-12 placement syntax with the existing source-role choices."""
from copy import deepcopy
import json
from typing import Literal

from app.ai_import import native_tools as legacy, proposals, role_plan as previous
from app.native import crochet_foundations


class Plan(previous.Plan):
    format: Literal['stitch-native-plan/8']


def _base(payload):
    if payload['input']['parser_profile'] != crochet_foundations.PROFILE:
        raise proposals.Invalid()
    return {**payload,'input':{**payload['input'],'parser_profile':'community-en/11'}}


def examples(payload):
    if payload['input']['settings']['craft'] != 'crochet':return []
    parser=legacy._parser(payload)
    words=['6 sc in second ch from hook','2 sc in each st around']
    return [{'text':text,'clauses':[{k:v for k,v in n.items() if k!='span'}
            for n in parser.clauses(text,0,len(text),'crochet')]} for text in words]


def reference(payload):
    result=previous.reference(_base(payload))
    result.update(schema='stitch-import-library/8',parser_profile=crochet_foundations.PROFILE)
    result['examples']+=examples(payload)
    return result


def system(payload,json_mode=False):
    return previous._system(_base(payload),json_mode).replace('community-en/11',crochet_foundations.PROFILE).replace(
        'plan version 6','plan version 8').replace('"version":5','"version":6')+(
        ' Multiple stitches into an ordinal chain retain that chain destination. '
        'Use 6 sc in second ch from hook for six stitches in that one chain; never substitute a ring. '
        'Use 2 sc in each st around for two stitches per previous stitch. '
        'Do not use the one-stitch hook form when the source says several stitches in that chain.'
    )


def schema(units):
    result=previous.schema(units)
    result['properties']['format']={'type':'string','const':'stitch-native-plan/8'}
    return result


def prepare(payload):
    return {**payload,'system':system(payload),'input':{**payload['input'],'library':reference(payload)},
            'tool_schema':schema(payload['input']['units'])}


def prepare_json(payload):
    result=previous.prepare_json(_base(payload))
    return {**payload,'system':system(payload,True),'input':{**payload['input'],'proposal_version':6,
            **{key:result['input'][key] for key in ('work_options','reference_options','heading_options')}}}


def check_json(payload):
    expected=prepare_json(payload)
    if (payload['system']!=expected['system'] or type(payload['input'].get('proposal_version')) is not int
            or payload['input']['proposal_version']!=6 or any(not previous.work_plan._subset(
                payload['input'].get(key),expected['input'][key]) for key in ('work_options','reference_options','heading_options'))):
        raise proposals.Invalid()


def allowed(unit,payload,kind):
    key='as_written' if kind=='work' else kind
    library=payload['input'].get('library',{})
    flag=(library.get('placement_options',{}).get(unit['target'],{}).get(key)
          if library.get('schema')=='stitch-import-library/8' else payload['input'].get(kind+'_options',{}).get(unit['target']))
    return flag is True and previous.offered(unit,_base(payload),kind)


def tool(payload):
    expected=reference(payload);actual=payload['input'].get('library')
    if isinstance(actual,dict) and isinstance(actual.get('placement_options'),dict):
        for key in ('as_written','reference','heading'):
            flags={t:o.get(key) for t,o in actual['placement_options'].items() if isinstance(o,dict)}
            if previous.work_plan._subset(flags,{t:o[key] for t,o in expected['placement_options'].items()}):
                for target,flag in flags.items():expected['placement_options'][target][key]=flag
    if payload['system']!=system(payload) or payload.get('tool_schema')!=schema(payload['input']['units']) or actual!=expected:
        raise proposals.Invalid()
    return {'type':'function','function':{'name':legacy.NAME,'description':'Build source-linked native instructions with explicit stitch placement for review.',
            'strict':True,'parameters':payload['tool_schema']}}


def rewrite_supported(text,unit,payload):
    from app.ai_import import document_plan,vision_plan
    if text==unit['text']:return True
    kind=legacy._parser(payload).classify(text,'body',None)
    if kind['type']=='meta':
        fields=document_plan.options(unit,payload)['details_fields']
        return any(text==field.capitalize()+': '+unit['text'] for field in fields)
    return vision_plan._supported({'text':text},unit,payload)


def prose_allowed(unit,payload):
    from app.ai_import import document_plan
    # Known structured wording is a no-op at apply time. An unread paragraph
    # may use the legacy manual choice only for actual assembly/finishing.
    return (legacy._parser(payload).classify(unit['text'],'body',None)['type']!='prose'
            or document_plan.options(unit,payload)['manual_step'])


def proposal(raw,payload):
    tool(payload);plan=Plan.model_validate(legacy._arguments(raw))
    units={u['target']:u for u in payload['input']['units']}
    if set(plan.entries)!=set(units):raise proposals.Invalid()
    delegated=previous.prepare(_base(payload));delegated=deepcopy(delegated)
    for target,options in payload['input']['library']['placement_options'].items():
        for key in ('as_written','reference','heading'):
            delegated['input']['library']['placement_options'][target][key]=options[key]
    readings={}
    for target,step in plan.entries.items():
        if step is None or step.operation!='rewrite':continue
        if step.text is None or any(v is not None for v in (step.source_quote,step.chains,step.field)):raise proposals.Invalid()
        supported=rewrite_supported(step.text,units[target],payload)
        readings[target]={'target':target,'target_sha256':units[target]['target_sha256'],'action':'rewrite' if supported else 'keep',
            'text':step.text if supported else units[target]['text'],'explanation':step.explanation,
            'uncertainty':step.uncertainty if supported else step.uncertainty or 'This instruction still needs a supported, faithful form.'}
    converted=deepcopy(raw)
    converted['choices'][0]['message']['tool_calls'][0]['function']['arguments']=json.dumps({'format':'stitch-native-plan/6',
        'entries':{target:step.model_dump() if step is not None and target not in readings else None for target,step in plan.entries.items()}})
    result=previous.proposal(converted,delegated)
    entries={e['target']:e for e in result['entries']};entries.update(readings)
    return proposals.for_payload({'schema':'stitch-ai-proposal','version':6,'entries':[entries[t] for t in units if t in entries]},payload)
