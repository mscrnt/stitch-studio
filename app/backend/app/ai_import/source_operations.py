"""Source-bound legend operations. No model text, operands or native AST is trusted.

Only complete, unambiguous selected definitions can name a symbol. Construction
replaces those literal marks and recognizes a small explicit grouping/each form;
everything else must still be readable by the person's pinned native parser.
"""
import re

from app.ai_import import grounded_plan,images,native_tools,vision_plan
from app.native import grammar

_SIMPLE={
    'crochet':{'chain':'ch','slip stitch':'slst','single crochet':'sc','half double crochet':'hdc',
               'double crochet':'dc','treble crochet':'tr','double treble crochet':'dtr'},
    'knitting':{'knit':'k','purl':'p','yarn over':'yo','knit two together':'k2tog',
                'purl two together':'p2tog','slip slip knit':'ssk'},
}
_INC=re.compile(r'(?:2|two)\s+st(?:itches|s)\s+(?:in|into)\s+(?:1|one)\s+st(?:itch)?'
                r'(?:\s+(?:of|in|from)\s+(?:the\s+)?(?:(?:previous|preceding|last)\s+(?:row|round)|(?:row|round)\s+before))?')
_TOGETHER=re.compile(r'(?:2|two)\s+(single|half double|double|treble)\s+crochets\s+together')
_GROUP=re.compile(r'\(([^()]*)\)\s*[^\w\s.,()\[\]]?\s*('+grammar._Q+r')\s+(more\s+)?times\b',re.I)
_EACH=re.compile(r'(?:in|into)\s+(?:each|every)\s+(st(?:itch)?|ch(?:ain)?)'
                 r'(?:\s+of\s+(?:the\s+)?(?:(?:previous|preceding|last)\s+(?:row|round)|(?:row|round)\s+before))?'
                 r'\s+('+grammar._Q+r')\s+(sc|hdc|dc|tr|dtr|slst)\s*',re.I)
_ORDINAL=r'(?:2(?:nd|\.)?|3(?:rd|\.)?|4(?:th|\.)?|second|third|fourth)'
_HOOK_FIRST=re.compile(r'(?:work|crochet)\s+('+grammar._Q+r')\s+(sc|hdc|dc|tr|dtr|slst)\s+'
                       r'(?:in|into)\s+(?:the\s+)?('+_ORDINAL+r')\s+ch\s+from\s+(?:the\s+)?hook',re.I)
_HOOK_INVERTED=re.compile(r'(?:in|into)\s+(?:the\s+)?('+_ORDINAL+r')\s+ch\s+counted\s+'
                          r'(?:by|from)\s+(?:the\s+)?hook\s+(?:from|work|crochet)\s+('
                          +grammar._Q+r')\s+(sc|hdc|dc|tr|dtr|slst)',re.I)


def _meaning(text,craft):
    text=' '.join(text.strip().rstrip('.').lower().split())
    if text in _SIMPLE[craft]:return _SIMPLE[craft][text]
    if craft=='crochet':
        if _INC.fullmatch(text):return 'inc'
        if match:=_TOGETHER.fullmatch(text):
            return {'single':'sc2tog','half double':'hdc2tog','double':'dc2tog','treble':'tr2tog'}[match[1]]
    return None


def _symbol(text):
    return (1<=len(text)<=6 and not any(c.isspace() or c.isdecimal() or c in '()[]{},.;:/-*' for c in text)
            and (len(text)==1 or not any(c.isalnum() or c=='_' for c in text)))


def _beside(mark,definition,record):
    a,b=mark['box'],definition['box']
    overlap=min(a[3],b[3])-max(a[1],b[1])
    height=max(a[3]-a[1],b[3]-b[1])*record['image']['height']
    gap=(b[0]-a[2])*record['image']['width']
    return 0<=gap<=4*height and overlap>=.6*min(a[3]-a[1],b[3]-b[1])


def options(payload):
    images.for_payload(payload);craft=payload['input']['settings']['craft']
    if craft not in _SIMPLE:return []
    found=[]
    for index,record in enumerate(payload['images'],1):
        context=record.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        lines=[line for line in context['lines'] if not line['partial']]
        for definition in lines:
            parts=definition['text'].split(maxsplit=1)
            candidates=[]
            if len(parts)==2 and _symbol(parts[0]) and (meaning:=_meaning(parts[1],craft)):
                candidates=[(parts[0],meaning,definition)]
            elif meaning:=_meaning(definition['text'],craft):
                candidates=[(mark['text'],meaning,mark) for mark in lines
                            if _symbol(mark['text']) and _beside(mark,definition,record)]
                # Several marks on the same legend row are ambiguous, even if
                # the nearest one happens to resemble a familiar stitch.
                if len(candidates)!=1:continue
            for symbol,meaning,mark in candidates:
                found.append({'id':f'i{index}:{definition["id"]}:{mark["id"]}',
                    'symbol':symbol,'native':meaning,'image':index,'definition':definition['id'],
                    'definition_sha256':definition['sha256'],'mark':mark['id'],'mark_sha256':mark['sha256']})
    meanings={}
    for option in found:meanings.setdefault(option['symbol'],set()).add(option['native'])
    return [option for option in found if len(meanings[option['symbol']])==1][:64]


def source_body(unit,payload,frame):
    text=vision_plan._total_notation(unit['text'])
    if not frame:return text if 'fragment' in unit else None
    kind=native_tools._parser(payload).classify(text,'body',None);label=grounded_plan._LABEL.match(text)
    start=kind['rest'] if kind['type']=='row' else label.end() if label else None
    if start is None:return None
    total=grammar.STATED.search(text)
    end=total.start() if total and grammar.quantity(total.group(1) or total.group(2)) is not None else len(text)
    return text[start:end]


def _readable(body,parser,craft):
    stack=list(parser.clauses(body,0,len(body),craft))
    if not stack:return False
    while stack:
        node=stack.pop()
        if node['type']=='unknown':return False
        stack.extend(node.get('body',[]))
    return True


def construct(unit,payload,frame,legend):
    original=source_body(unit,payload,frame)
    if original is None or len(original)>2000:return None
    symbols={option['symbol']:option for option in legend};used=[]
    if not symbols:return None
    craft=payload['input']['settings']['craft']
    pattern=re.compile(r'(?P<quantity>'+grammar._Q+r')?\s*(?P<symbol>'+
                       '|'.join(re.escape(symbol) for symbol in sorted(symbols,key=len,reverse=True))+')')
    def replace(match):
        # An ASCII letter is a mark only outside an English word, never the x
        # inside "next" or the o inside "hook".
        symbol=match['symbol'];a,b=match.span('symbol')
        if symbol.isascii() and symbol.isalpha():
            if (a and original[a-1].isalpha() or b<len(original) and original[b].isalpha()):return match[0]
        option=symbols[symbol];used.append(option['id']);name=option['native'];quantity=match['quantity']
        if craft=='knitting':
            amount=quantity if quantity is not None else '1'
            return ' '+name+' '+amount+(' times' if name not in ('k','p') else '')+' '
        return ' '+(quantity+' ' if quantity is not None else '')+name+' '
    body=pattern.sub(replace,original)
    if not used:return None
    body=re.sub(r'(?:\s*\.\s*)+$','',body).strip()
    body=body.replace('\u00b7',',')
    body=' '.join(body.split())
    if len(body)>2000:return None
    parser=native_tools._parser(payload)
    for _ in range(6):
        def grouped(match):
            inside=match[1].strip()
            if not _readable(inside,parser,craft):return match[0]
            return '['+inside+'] '+match[2]+(' more' if match[3] else '')+' times'
        changed=_GROUP.sub(grouped,body)
        if changed==body:break
        body=changed
    if craft=='crochet' and (each:=_EACH.fullmatch(body)):
        where='ch' if each[1].lower().startswith('ch') else 'st'
        body=each[2]+' '+each[3].lower()+' in each '+where
    if craft=='crochet':
        hook=_HOOK_FIRST.fullmatch(body)
        inverted=_HOOK_INVERTED.fullmatch(body)
        if hook or inverted:
            amount,name,ordinal=(hook[1],hook[2],hook[3]) if hook else (inverted[2],inverted[3],inverted[1])
            ordinal=ordinal.lower().rstrip('.')
            ordinal={'2':'second','2nd':'second','3':'third','3rd':'third','4':'fourth','4th':'fourth'}.get(ordinal,ordinal)
            body=amount+' '+name.lower()+' in '+ordinal+' ch from hook'
    if not _readable(body,parser,craft):return None
    body=' '.join(body.split())
    body=re.sub(r'\s+([,\]])',r'\1',body)
    body=re.sub(r'(\[)\s+',r'\1',body)
    text=(frame['label']+' '+body+(' '+frame['total'] if frame['total'] else '')) if frame else body
    if len(text)>2000:return None
    if not native_tools._recognized(text,unit,payload):return None
    return {'text':text,'evidence':list(dict.fromkeys(used))}
