"""Complete, selected single-mark techniques for the source-only preview.

Keep the author's name and parenthetical method together. This supplies wording,
never stitch arithmetic, to the explicit custom-work review. Model plan contracts
and their pinned compound-definition reader are unchanged.
"""
import hashlib
import re
import unicodedata

from app.ai_import import operator_slots,source_definitions,source_operations

_START=re.compile(r'^\s*(\S)\s+([A-Za-z][A-Za-z -]{0,39})\s*(\(.*)$')
_WORK=re.compile(r'\b(?:crochet|work|pull|insert|skip|draw|make|yarn)\b',re.I)
_STITCH=re.compile(r'\b(?:stitch(?:es)?|loops?|chains?|hook)\b',re.I)


def bindings(payload):
    found=source_definitions.bindings(payload);incomplete=set()
    primitives={entry['symbol'] for entry in source_operations.options(payload)}
    for index,record in enumerate(payload['images'],1):
        context=record.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        lines=context['lines']
        for at,line in enumerate(lines):
            match=_START.fullmatch(line['text'])
            if not match or unicodedata.category(match[1]) not in ('Co','So','Sm'):continue
            if line['partial']:incomplete.add(match[1]);continue
            text=(match[2].strip()+' '+match[3]).strip();kept=[line]
            # At most six contiguous lines; a cropped or interrupted definition
            # cannot be shortened into a plausible special stitch.
            for following in lines[at+1:at+6]:
                if _closed(text):break
                a,b=kept[-1]['box'],following['box']
                aligned=(0<=b[0]-line['box'][0]<=.25 if len(kept)==1
                         else abs(b[0]-kept[1]['box'][0])<=.025)
                if (following['partial'] or _START.fullmatch(following['text'])
                        or not aligned or not 0<=b[1]-a[3]<=1.5*(a[3]-a[1])):break
                text+=' '+following['text'].strip();kept.append(following)
            if not _closed(text) or len(text)>500 or not _WORK.search(text) or not _STITCH.search(text):
                incomplete.add(match[1]);continue
            sha=hashlib.sha256(text.encode()).hexdigest()
            found.append({'symbol':match[1],'text':text,'image':index,
                'line':'+'.join(l['id'] for l in kept),'sha256':sha})
    # Two different definitions of the same mark are not a licence to pick one.
    meanings={}
    for entry in found:meanings.setdefault(entry['symbol'],set()).add(entry['text'].casefold())
    return [entry for entry in found if len(meanings[entry['symbol']])==1
            and entry['symbol'] not in incomplete|primitives][:64]


def _closed(text):
    depth=0;closed=False
    for character in text:
        if closed and not character.isspace() and character!='.':return False
        if character=='(':depth+=1
        elif character==')':
            depth-=1
            if depth<0:return False
            if depth==0:closed=True
    return closed and depth==0


def template(unit,payload,frame,legend,definitions):
    """A complete special mark may occupy one whole source-delimited slot.

    Do not prefix it with a guessed multiplicity or treat the name 'decrease'
    as an arithmetic operation. Nested/mixed pieces still need a separate read.
    """
    if not frame or 'fragment' in unit:return None
    body=frame.get('body') if 'body' in frame else source_operations.source_body(unit,payload,frame)
    if body is None:return None
    parts=operator_slots._pieces(re.sub(r'(?:\s*\.\s*)+$','',body).strip())
    if not parts:return None
    by_mark={entry['symbol']:entry for entry in definitions};slots=[];used=False
    for index,piece in enumerate(parts):
        entry=by_mark.get(piece)
        if entry and len(entry['symbol'])==1:
            text=entry['text'];evidence=[f'i{entry["image"]}:{entry["line"]}:{entry["sha256"]}'];used=True
        else:
            made=operator_slots._literal(piece,payload,legend,definitions)
            if made is None:return None
            text,_unchecked,evidence=made
        slots.append({'id':f's{index+1}','source':piece,'text':text,'quantity':None,'choices':[],'evidence':evidence})
    return {'frame':frame,'slots':slots,'unchecked':True} if used else None
