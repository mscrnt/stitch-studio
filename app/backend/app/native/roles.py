"""Pinned community-en/11: source list roles and explicit marked phase headings.

The words and their offsets stay in the source. List/heading punctuation is
interpreted only here; earlier profiles keep their original interpretation.
"""
from copy import deepcopy
import re

from app.native import illustrations as previous, references
from app.native.illustrations import statements, resolve, clauses, _Clauses

PROFILE='community-en/11'
_LIST=re.compile(r'^\s*(?:[•●-]|\d{1,3}[.)])\s+')
_MARK=re.compile(r'^(#{1,6})[ \t]+([^\n]+)$')
_PHASE=re.compile(r'^(?:(?:row|round)\s+[1-9]\d{0,3}\s*(?:[-–—:]\s*)?)?(?:forward|return)\s+pass\s*:?',re.I)
_RESOURCE=re.compile(r'^for\s+(?:more|further|additional)\s+(?:information|details|help)\s*,?\s*(?:please\s+)?(?:see|read|check(?:\s+out)?|visit|refer)\b',re.I)


def unlisted(text):
    # An asterisk can begin a stitch repeat; it is never removed here.
    return _LIST.sub('',text,count=1)


def _kind(text,region_kind,section_field):
    bare=unlisted(text);offset=len(text)-len(bare)
    marked=_MARK.fullmatch(bare)
    if marked:
        offset+=marked.start(2);bare=marked[2]
    kind=previous.classify(bare,region_kind if not offset else 'body',section_field)
    return kind,bare,offset,marked


def classify(text,region_kind,section_field):
    kind,bare,offset,marked=_kind(text,region_kind,section_field)
    if marked and kind['type']=='prose' and (not references.work_hint(bare) or _PHASE.fullmatch(bare)):
        return {'type':'heading','title':bare}
    kind=deepcopy(kind)
    if offset:
        if 'head' in kind:kind['head']=(0,kind['head'][1]+offset)
        if 'body' in kind:kind['body']=tuple(n+offset for n in kind['body'])
        if 'rest' in kind:kind['rest']+=offset
        if kind.get('label'):
            label=kind['label']
            kind['label']=(0,label[1]+offset) if len(label)==2 else (*label[:4],(0,label[4][1]+offset))
        if 'labels' in kind:kind['labels']=[(name,a+offset,b+offset) for name,a,b in kind['labels']]
    return kind


def heading_candidate(text):
    if previous.heading_candidate(text):return True
    kind,bare,_offset,marked=_kind(text,'body',None)
    if marked and classify(text,'body',None)['type']!='prose':return False
    return bool(marked and kind['type']=='prose' and 3<=len(bare)<=80 and len(bare.split())<=8
                and not re.search(r'[.!?\n\d]',bare) and not references._OPERANDS.search(bare))


def heading_title(text):
    marked=_MARK.fullmatch(text)
    return marked[2] if marked else text


def definition(text,section):
    return references.definition('\n'.join(unlisted(line) for line in text.splitlines()),section)


def work_hint(text):
    if references._ROWS.search(text) or references._OPERANDS.search(text) or references._ROW_WORK.search(text):return True
    for line in re.split(r'(?<=[.!?;])\s+|[\r\n]+',text):
        line=unlisted(line)
        if references._START.search(line) or references._STITCH.search(line) or re.match(r'^working\b',line,re.I):return True
        if any(references._START.search(part) or references._STITCH.search(part) for part in line.split(',')[1:]):return True
        if _RESOURCE.search(line):
            if re.search(r'\b(?:and|then|next|now)\s+'+references._ACTION,line,re.I):return True
            continue
        if references._CONTEXT.search(line) and references._INSTRUCTION.search(line):return True
    return False


def reference(text,section=None):
    return (classify(text,'body',None)['type']=='prose' and not heading_candidate(text)
            and (definition(text,section) or not work_hint(heading_title(text))))
