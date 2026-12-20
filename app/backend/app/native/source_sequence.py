"""Source-only row labels; old model plan contracts keep their pinned framing.

A declared abbreviation may name one row or a continuous range. A pair names
only its two rows, so it is a range only when adjacent. Shortened or marked
labels are not ordinary rows: they need their own explicit work review.
"""
import re

from app.ai_import import grounded_plan,native_tools,source_operations,vision_plan

_DECLARATION=re.compile(r'([a-z]{1,6})\s+(.+?)\.?',re.I)
_LABEL=re.compile(r'^\s*(?P<first>[1-9]\d{0,3})\.?\s*'
    r'(?:(?P<join>[-\u2013\u2014+&]|to|and)\s*(?P<last>[1-9]\d{0,3})\.?\s*)?'
    r'(?P<alias>[a-z]{1,6})\.?\s*:\s*',re.I)


def aliases(payload):
    found={};conflicts=set()
    for index,record in enumerate(payload['images'],1):
        context=record.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        for line in context['lines']:
            if line['partial']:continue
            match=_DECLARATION.fullmatch(line['text'].strip())
            if not match:continue
            key=match[1].lower();meaning=' '.join(match[2].lower().split())
            if key in found and found[key]['unit']!=meaning:conflicts.add(key)
            found.setdefault(key,{'unit':meaning,'evidence':f'i{index}:{line["id"]}:{line["sha256"]}'})
    return {key:value for key,value in found.items() if key not in conflicts and value['unit'] in ('row','round')}


def construct(unit,payload,legend,declared):
    if len(unit['text'])>2000:return None
    if 'fragment' in unit:
        return source_operations.construct(unit,payload,None,legend)
    parser=native_tools._parser(payload)
    if parser.classify(unit['text'],'body',None)['type']=='row':
        return source_operations.construct(unit,payload,grounded_plan.frame(unit,payload,{}),legend)
    match=_LABEL.match(unit['text'])
    if not match:return None
    definition=declared.get(match['alias'].lower())
    if not definition:return None
    first=int(match['first']);last=int(match['last']) if match['last'] else first
    if last<first or match['join'] and match['join'].lower() in ('+','&','and') and last!=first+1:return None
    label=definition['unit'].capitalize()+('s' if first!=last else '')+' '+str(first)
    if first!=last:label+='-'+str(last)
    # Only the source-owned label changes here. The old literal legend builder
    # still owns every working operand, destination and printed total.
    normalized={**unit,'text':label+': '+unit['text'][match.end():]}
    frame=grounded_plan.frame(normalized,payload,{})
    made=source_operations.construct(normalized,payload,frame,legend)
    if made:
        return {**made,'evidence':[definition['evidence'],*made['evidence']]}
    # A spelled-out body needs no symbol substitution. Require complete parser
    # recognition; this is never a general prose rewrite or a repeat inference.
    text=vision_plan._total_notation(normalized['text'])
    if len(text)>2000 or not native_tools._recognized(text,normalized,payload):return None
    return {'text':text,'evidence':[definition['evidence']]}
