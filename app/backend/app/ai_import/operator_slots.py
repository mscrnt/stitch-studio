"""Source-owned operation order for plan14; models name only unread symbol slots.

This does not identify an unencoded mark by its neighbours or calculate custom
stitch counts. A selected image and a source definition still need human review.
"""
import hashlib
import re

from app.ai_import import grounded_plan,native_tools,source_definitions,source_operations,vision_plan
from app.native import grammar

MOST_SLOTS=64
_PRIMITIVE=re.compile(r'(?:chain|slip stitch|single crochet|half double crochet|double crochet|treble crochet)',re.I)
_TECHNIQUE=re.compile(r'(?:crochet|work|make|skip)\b.+\b(?:stitch|stitches|chain|chains|popcorn)\b.*',re.I)


def techniques(payload):
    found={}
    for index,record in enumerate(payload['images'],1):
        context=record.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        for at,line in enumerate(context['lines']):
            if line['partial']:continue
            match=re.search(r'[A-Za-z]',line['text'])
            if not match:continue
            lead=line['text'][:match.start()]
            # Leading numbers may belong to the meaning, not to a legend key.
            if any(c.isdecimal() for c in lead):continue
            text=line['text'][match.start():].strip().rstrip('.').strip()
            primitive=bool(_PRIMITIVE.fullmatch(text))
            lines=[line]
            # A simple legend name can carry a wrapped parenthetical detail.
            # Retain its whole wording rather than stripping a qualifier or
            # licensing a definition from a crop that cuts the detail off.
            name=_PRIMITIVE.match(text)
            if name and text[name.end():].lstrip().startswith('('):
                for following in context['lines'][at+1:at+5]:
                    if text.count('(')==text.count(')'):break
                    a,b=lines[-1]['box'],following['box']
                    if following['partial'] or abs(b[0]-line['box'][0])>.025 or b[1]-a[3]>1.5*(a[3]-a[1]):break
                    text+=' '+following['text'].strip();lines.append(following)
                primitive=text.endswith(')') and text.count('(')==text.count(')')
            if not primitive and not _TECHNIQUE.fullmatch(text):continue
            if not 2<=len(text)<=500:continue
            sha=hashlib.sha256(text.encode()).hexdigest() if len(lines)>1 else line['sha256']
            ident=f'i{index}:'+('+'.join(l['id'] for l in lines))+':'+sha
            found[ident]={'id':ident,'text':text,'primitive':primitive,'image':index,
                          'line':line['id'],'lines':[l['id'] for l in lines],'sha256':sha}
    return list(found.values())[:64]


def _pieces(text):
    stack=[];pairs={')':'(',']':'[','}':'{'};start=0;parts=[]
    for index,character in enumerate(text):
        if character in '([{':stack.append(character)
        elif character in pairs:
            if not stack or stack.pop()!=pairs[character]:return None
        elif character=='\u00b7' and not stack:
            parts.append(text[start:index].strip());start=index+1
    if stack:return None
    parts.append(text[start:].strip())
    return parts if 2<=len(parts)<=MOST_SLOTS else None


def _literal(piece,payload,legend,definitions):
    parser=native_tools._parser(payload);craft=payload['input']['settings']['craft']
    if source_operations._readable(piece,parser,craft):return ' '.join(piece.split()),False,[]
    # Reuse the pinned arithmetic builder when it knows the whole piece.
    surrogate={'text':'Row 1: '+piece}
    frame={'label':'Row 1:','total':None}
    made=source_operations.construct(surrogate,payload,frame,legend)
    if made:return grounded_plan._composed_body(made['text'],frame),False,made['evidence']
    marks=[]
    for definition in definitions:
        marks.append(('definition',definition,r'\s*'.join(re.escape(c) for c in definition['symbol'])))
    marks.extend(('primitive',entry,re.escape(entry['symbol'])) for entry in legend)
    marks.sort(key=lambda entry:len(entry[1]['symbol']),reverse=True)
    if not marks:return None
    pattern=re.compile('|'.join((f'(?P<q{i}>{grammar._Q})?\\s*' if kind=='primitive' else '')+
        f'(?P<m{i}>{expression})' for i,(kind,_,expression) in enumerate(marks)))
    result=[];last=0;used=[];custom=False
    for match in pattern.finditer(piece):
        index=int(match.lastgroup[1:]);kind,entry,_=marks[index]
        a,b=match.span();symbol=entry['symbol'];ma,mb=match.span('m'+str(index))
        if symbol.isascii() and symbol.isalpha() and (ma and piece[ma-1].isalpha() or mb<len(piece) and piece[mb].isalpha()):continue
        result.append(piece[last:a]);last=b
        if kind=='definition':
            if re.search(r'\d\s*$',piece[:a]):return None
            result.append(entry['text']);custom=True
            used.append(f'i{entry["image"]}:{entry["line"]}:{entry["sha256"]}')
        else:
            quantity=match['q'+str(index)];name=entry['native']
            result.append(' '+(name+' '+quantity if name=='ch' and quantity else (quantity+' ' if quantity else '')+name)+' ')
            used.append(entry['id'])
    result.append(piece[last:]);text=' '.join(''.join(result).split())
    # Parenthetic author wording stays verbatim; it is not discarded or turned
    # into a reference note. Only its surrounding known work is arithmetic.
    conditions=[]
    def condition(match):
        inside=match[1]
        if len(re.findall(r'[A-Za-z]+',inside))<2 or re.search(r'[^A-Za-z\s,;:\-\u2019\'\".!?]',inside):return match[0]
        conditions.append(match[0]);return ' '
    check=re.sub(r'\(([^()]*)\)',condition,text)
    if custom:
        # Check the exact defined phrase as a unit, not its incidental numbers.
        for entry in definitions:
            if entry['text'] in check:check=check.replace(entry['text'],'sc')
    if not source_operations._readable(check,parser,craft):return None
    if not used and not conditions:return None
    return text,custom or bool(conditions),list(dict.fromkeys(used))


def template(unit,payload,frame,legend,definitions,offered):
    if not frame or 'fragment' in unit or len(unit['text'])>2000:return None
    body=frame.get('body') if 'body' in frame else source_operations.source_body(unit,payload,frame)
    if body is None:return None
    body=re.sub(r'(?:\s*\.\s*)+$','',body).strip()
    parts=_pieces(body)
    if not parts:return None
    slots=[];custom=False;unread=False
    for index,piece in enumerate(parts):
        ident=f's{index+1}'
        if not piece or re.fullmatch(r'[1-9]\d{0,3}',piece):
            # A bare printed count can prefix a primitive definition only. A
            # compound definition has its own operands and cannot acquire a
            # guessed repeat from that count.
            allowed=[entry['id'] for entry in offered if not piece or entry['primitive']]
            if not allowed:return None
            slots.append({'id':ident,'source':piece,'text':None,'quantity':piece or None,'choices':allowed,'evidence':[]})
            unread=True;continue
        made=_literal(piece,payload,legend,definitions)
        if made is None:return None
        text,unchecked,evidence=made;custom=custom or unchecked
        slots.append({'id':ident,'source':piece,'text':text,'quantity':None,'choices':[],'evidence':evidence})
    if not custom and not unread:return None
    return {'frame':frame,'slots':slots,'unchecked':custom or unread}


def construct(template,bindings,offered):
    gaps={slot['id']:slot for slot in template['slots'] if slot['text'] is None}
    if not isinstance(bindings,dict) or set(bindings)!=set(gaps):return None
    known={entry['id']:entry for entry in offered};pieces=[]
    for slot in template['slots']:
        text=slot['text']
        if text is None:
            selected=bindings[slot['id']]
            if not isinstance(selected,str) or selected not in slot['choices']:return None
            text=known[selected]['text']
            if slot['quantity']:text=slot['quantity']+' '+text
        pieces.append(text)
    frame=template['frame'];text=frame['label']+' '+', '.join(pieces)
    if frame['total']:text+=' '+frame['total']
    if frame.get('notes'):text+='\n'+frame['notes'][0]['text']
    return text if len(text)<=2000 else None
