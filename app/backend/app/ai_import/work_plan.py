"""Tool plan 3 adds exact as-written work, only for the profile that can represent it.

Plans 1 and 2 retain their wire contracts. No model-supplied instruction replaces
an as-written step: the app uses the bound source text and the person chooses it.
"""
import json
from copy import deepcopy
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai_import import document_plan as previous, native_tools as legacy, proposals
from app.ai_import.fragments import Fragment
from app.native.wording import work_hint

SYSTEM = previous.SYSTEM + (
    ' This is plan version 3. When as_written is offered for a target, you may choose it for genuine '
    'work that has no faithful calculated form: measurement conditions, shaping, techniques or work on holders. '
    'Prefer supported structured instructions when faithful. The app keeps the EXACT source, including every '
    'size, repeat, condition and destination, as a navigable native work step or clause. '
    'It explicitly says stitch counts are not checked for that work. Never use it for materials, '
    'page labels, advertisements, known instructions or to hide an arithmetic error. '
    'For as_written all argument fields are null; explain the limitation in uncertainty. '
    'It is a review suggestion, never an approval or a claim that the pattern was checked by making it.'
)
JSON_SYSTEM = proposals.SYSTEM.replace('"version":1', '"version":2') + (
    ' Profile community-en/7 inherits all stitch forms of community-en/6. '
    'When work_options offers true for a target, keep_work with EXACT original text can keep genuine '
    'unsupported work as a native step or clause, including measurement conditions or work on holders. '
    'This is distinct from prose: stitch counts for that work are explicitly not checked. '
    'Prefer a faithful supported structured rewrite; never classify known rows or facts as work. '
    'Explain the limitation in uncertainty. No source wording, sizes, repeats or conditions may be lost.'
)


class Step(previous.Step):
    operation: Literal['join', 'shared_space', 'rewrite', 'keep', 'details', 'manual_step', 'as_written']


class Plan(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    format: Literal['stitch-native-plan/3']
    entries: dict[str, Step | None] = Field(max_length=proposals.MOST_PASSAGES)


def offered(unit, payload):
    if payload['input']['parser_profile'] != 'community-en/7' or payload['input']['settings']['language'] != 'en' or len(unit['text']) > 2000:
        return False
    if 'fragment' in unit:
        Fragment.model_validate(unit['fragment']).bind(unit)
        return True  # units() only offers unread clauses, not parsed work or its count diagnostics
    text=unit['text']
    return (legacy._parser(payload).classify(text, 'body', None)['type'] == 'prose'
            and work_hint(text))


def reference(payload):
    old = previous.reference(payload)
    return {**old, 'schema': 'stitch-import-library/3', 'placement_options': {
        unit['target']: {**old['placement_options'][unit['target']], 'as_written': offered(unit, payload)}
        for unit in payload['input']['units']},
        'as_written': 'Exact source-bound work, navigable and marked as not stitch-count checked. Never silently prose.'}


def allowed(unit,payload):
    """A retained request may offer a more conservative subset of today's cues."""
    library=payload['input'].get('library',{})
    flags=({target:opts.get('as_written') for target,opts in library.get('placement_options',{}).items()}
           if library.get('schema')=='stitch-import-library/3' else payload['input'].get('work_options',{}))
    return offered(unit,payload) and flags.get(unit['target']) is True


def _subset(actual,expected):
    return (isinstance(actual,dict) and actual.keys()==expected.keys()
            and all(type(flag) is bool and (not flag or expected[key]) for key,flag in actual.items()))


def schema(units):
    found = previous.schema(units)
    found['properties']['format'] = {'type': 'string', 'const': 'stitch-native-plan/3'}
    variant = deepcopy(found['$defs']['Step']['anyOf'][-1])
    variant['properties']['operation'] = {'type': 'string', 'enum': ['as_written']}
    found['$defs']['Step']['anyOf'].append(variant)
    return found


def prepare(payload):
    if payload['input']['parser_profile'] != 'community-en/7':
        raise proposals.Invalid()
    return {**payload, 'system': SYSTEM, 'input': {**payload['input'], 'library': reference(payload)},
            'tool_schema': schema(payload['input']['units'])}


def prepare_json(payload):
    if payload['input']['parser_profile'] != 'community-en/7':raise proposals.Invalid()
    return {**payload, 'system': JSON_SYSTEM, 'input': {**payload['input'], 'proposal_version': 2,
            'work_options': {u['target']: offered(u,payload) for u in payload['input']['units']}}}


def check_json(payload):
    if (payload['input'].get('parser_profile') != 'community-en/7' or payload['system'] != JSON_SYSTEM
        or type(payload['input'].get('proposal_version')) is not int or payload['input']['proposal_version'] != 2
        or not _subset(payload['input'].get('work_options'),{u['target']: offered(u,payload) for u in payload['input']['units']})):
        raise proposals.Invalid()


def tool(payload):
    expected=reference(payload);actual=payload['input'].get('library')
    if isinstance(actual,dict) and isinstance(actual.get('placement_options'),dict):
        flags={target:opts.get('as_written') for target,opts in actual['placement_options'].items() if isinstance(opts,dict)}
        if _subset(flags,{target:opts['as_written'] for target,opts in expected['placement_options'].items()}):
            for target,flag in flags.items():expected['placement_options'][target]['as_written']=flag
    if payload.get('tool_schema') != schema(payload['input']['units']) or actual != expected or payload['system'] != SYSTEM:
        raise proposals.Invalid()
    return {'type': 'function', 'function': {'name': legacy.NAME, 'description': 'Organize source-linked native work and document details for review.',
                                          'strict': True, 'parameters': payload['tool_schema']}}


def proposal(raw, payload):
    tool(payload)
    plan = Plan.model_validate(legacy._arguments(raw))
    units = {u['target']: u for u in payload['input']['units']}
    if set(plan.entries) != set(units):
        raise proposals.Invalid()
    work = {}
    for target, step in plan.entries.items():
        if step is None or step.operation != 'as_written':
            continue
        if any(value is not None for value in (step.source_quote, step.chains, step.text, step.field)):
            raise proposals.Invalid()
        unit = units[target]
        work[target] = {'target': target, 'target_sha256': unit['target_sha256'], 'action': 'keep_work' if allowed(unit, payload) else 'keep',
                        'text': unit['text'], 'explanation': step.explanation,
                        'uncertainty': step.uncertainty or 'Follow the original wording; stitch counts for this work are not checked.'}
    old_reply = deepcopy(raw)
    entries = dict(work)
    # A well-shaped but unprovable builder (for example a join citing absent
    # words) keeps that source unchanged. It must not discard other valid work
    # in the same billed request. Wire-shape/target failures above still refuse
    # the entire reply. At most 32 bounded passages are delegated.
    for target, step in plan.entries.items():
        if target in work or step is None:
            continue
        old_arguments = {'format': 'stitch-native-plan/2', 'entries': {
            key: step.model_dump() if key == target else None for key in units}}
        old_reply['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = json.dumps(old_arguments)
        try:
            checked = previous.proposal(old_reply, payload)
            for item in checked['entries']:
                if item['action'] == 'keep_prose' and allowed(units[item['target']],payload):
                    item['action'] = 'keep_work'
                    item['uncertainty'] = item['uncertainty'] or 'Follow the original wording; stitch counts for this work are not checked.'
            entries.update({item['target']: item for item in checked['entries']})
        except proposals.Invalid:
            unit = units[target]
            entries[target] = {'target': target, 'target_sha256': unit['target_sha256'], 'action': 'keep', 'text': unit['text'],
                'explanation': 'Kept the original wording because this suggestion could not be checked against it.',
                'uncertainty': 'This passage still needs review.'}
    return proposals.validate({'schema': 'stitch-ai-proposal', 'version': 2,
                               'entries': [entries[target] for target in units if target in entries]}, list(units.values()), allow_work=True)
