"""Plan13: source-owned ranges and qualified work, without full-row arithmetic."""
import re
import hashlib
from typing import Literal

from pydantic import BaseModel,ConfigDict,Field

from app.ai_import import grounded_plan,interpret_plan,native_tools,proposals,reference_plan,source_definitions,source_operations,vision_plan
from app.native import grammar,source_sequence

MODE='source-images/6'
SYSTEM=interpret_plan.SYSTEM.replace('plan12','plan13')+(
    ' Sequence frames additionally own range boundaries, shortened-row meaning and printed * markers. '
    'Return only the working body with body/manual_body; never a replacement label or printed total. '
    'A shortened row or a marked row/round stays readable native work with unchecked counts, even when its stitches are known. '
    'Keep every turn, stopping condition and stitch-marker instruction. A * marker requires its complete selected source note; never silently remove it. '
    'Stitch Studio appends that source note to marked work. Return only the working body, never retype or summarize the note. '
    'The selected note evidence is context, not permission to invent or shorten its meaning. '
    'Read the body in its printed order, including its leading symbol. A compound mark is not interchangeable with a nearby primitive mark. '
    'An incomplete source passage must stay unread, including a continuation containing working stitches; never label that continuation a reference note. '
    'When sequence_restricted is true but no frame is proven, choose keep. '
    'For a complete simple range, use body and the native arithmetic when supported. No choice approves instructions.'
)
_LABEL=re.compile(r'^\s*(?P<first>[1-9]\d{0,3})\.?\s*'
    r'(?:(?P<join>[-\u2013\u2014+&]|to|and)\s*(?P<last>[1-9]\d{0,3})\.?\s*)?'
    r'(?P<alias>[a-z]{1,10})\.?\s*(?P<mark>\*{1,3})?\s*:\s*',re.I)
_FORWARD=re.compile(r'^\s*(?P<alias>shortened\s+rows?|short\s+rows?|rows?|rounds?|rnds?)\s+'
    r'(?P<first>[1-9]\d{0,3})(?:\s*[-\u2013\u2014]\s*(?P<last>[1-9]\d{0,3}))?'
    r'\s*(?P<mark>\*{1,3})?\s*:\s*',re.I)
_CONDITIONS=(r'\bturn\b',r'\b(?:until|till)\b',r'\binstead\b',r'\bunderneath\b',r'\bcontinue\b')


class Plan(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    format:Literal['stitch-native-plan/13']
    entries:dict[str,interpret_plan.Choice|None]=Field(max_length=proposals.MOST_PASSAGES)


def _aliases(payload):
    found={};conflicts=set()
    for index,record in enumerate(payload['images'],1):
        context=record.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        for line in context['lines']:
            match=source_sequence._DECLARATION.fullmatch(line['text'].strip()) if not line['partial'] else None
            if not match:continue
            key=match[1].lower();meaning=' '.join(match[2].lower().split())
            if key in found and found[key]['meaning']!=meaning:conflicts.add(key)
            found.setdefault(key,{'meaning':meaning,'evidence':f'i{index}:{line["id"]}:{line["sha256"]}'})
    return {k:v for k,v in found.items() if k not in conflicts and v['meaning'] in ('row','round','shortened row','short row')}


def source_notes(manifest,records):
    """Only whole extracted note regions contained in a selected, aligned crop."""
    pages={p['number']:p for p in manifest['pages']};found=[]
    for index,record in enumerate(records,1):
        page=pages[record['page']];context=record.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        width,height=page.get('width'),page.get('height')
        if (width,height)!=(context['frame']['width'],context['frame']['height']):continue
        left,top,right,bottom=record['crop']
        for region in page['regions']:
            text=region['text'];box=region.get('bbox')
            if not re.match(r'^\*{1,3}(?!\*)\s*[A-Za-z]',text) or not box or len(text)>2000:continue
            a,b,c,d=box
            if not (left*width<=a<=c<=right*width and top*height<=b<=d<=bottom*height):continue
            y0=(b/height-top)/(bottom-top);y1=(d/height-top)/(bottom-top)
            lines=[line for line in context['lines'] if y0-1e-5<=(line['box'][1]+line['box'][3])/2<=y1+1e-5]
            if not lines or any(line['partial'] for line in lines):continue
            if ' '.join(text.split())!=' '.join(' '.join(line['text'].split()) for line in lines):continue
            found.append({'image':index,'page':record['page'],'region':region['id'],'sha256':region['sha256'],
                          'text':text,'lines':[line['id'] for line in lines]})
            if len(found)==8:return found
    return found


def _notes(payload,mark):
    found=[]
    notes=payload['input'].get('source_notes',[])
    if not isinstance(notes,list) or len(notes)>8:raise proposals.Invalid()
    for note in notes:
        if (not isinstance(note,dict) or set(note)!={'image','page','region','sha256','text','lines'}
            or type(note['image']) is not int or not 1<=note['image']<=len(payload['images'])
            or type(note['page']) is not int or not isinstance(note['region'],str) or not 1<=len(note['region'])<=128
            or not isinstance(note['text'],str) or not 1<=len(note['text'])<=2000
            or hashlib.sha256(note['text'].encode()).hexdigest()!=note['sha256']):raise proposals.Invalid()
        record=payload['images'][note['image']-1];context=record['context'];lines={line['id']:line for line in context['lines']}
        if (note['page']!=record['page'] or not isinstance(note['lines'],list) or not note['lines']
            or len(note['lines'])>80 or any(not isinstance(k,str) for k in note['lines'])
            or len(set(note['lines']))!=len(note['lines']) or any(k not in lines or lines[k]['partial'] for k in note['lines'])
            or context['status']!='text' or context['truncated']):raise proposals.Invalid()
        if [line['id'] for line in context['lines'] if line['id'] in note['lines']]!=note['lines']:raise proposals.Invalid()
        if ' '.join(note['text'].split())!=' '.join(' '.join(lines[k]['text'].split()) for k in note['lines']):raise proposals.Invalid()
        if re.match(re.escape(mark)+r'(?!\*)\s*[A-Za-z]',note['text']):found.append(note)
    return found[:1] if len({n['text'] for n in found})==1 else []


def _frame(unit,payload,declared):
    if not _balanced(unit['text']):return True,None
    if 'fragment' in unit:return False,None
    raw=unit['text'];match=_LABEL.match(raw);forward=False
    if not match:match=_FORWARD.match(raw);forward=True
    if not match:
        label=raw.split(':',1)[0]
        restricted=len(label)<=80 and bool(re.search(r'\d',label)) and bool('*' in label or re.search(r'\b(?:sr|short(?:ened)?\s+rows?)\b',label,re.I))
        return restricted,None
    alias=match['alias'].lower();mark=match['mark'] or ''
    special=bool(mark or match['last'] or alias in ('sr','srs') or alias.startswith(('short ','shortened '))
                 or declared.get(alias,{}).get('meaning') in ('short row','shortened row'))
    if not special:return False,None
    definition=declared.get(alias)
    if forward:
        meaning='shortened row' if alias.startswith(('short ','shortened ')) else 'round' if alias.startswith(('round','rnd')) else 'row'
        definition={'meaning':meaning,'evidence':'source_label'}
    if definition is None:return True,None
    meaning=definition['meaning'];first=int(match['first']);last=int(match['last']) if match['last'] else first
    pair=not forward and match['join'] and match['join'].lower() in ('+','&','and')
    if last<first or pair and last!=first+1:return True,None
    qualified=bool(mark or meaning in ('short row','shortened row'))
    name='Shortened row' if meaning in ('short row','shortened row') else meaning.capitalize()
    label=name+('s' if first!=last else '')+' '+str(first)+(('-'+str(last)) if first!=last else '')+mark+':'
    normalized=vision_plan._total_notation(raw);total=grammar.STATED.search(normalized)
    suffix=total.group(0).strip() if total and grammar.quantity(total.group(1) or total.group(2)) is not None else None
    body=normalized[match.end():total.start() if suffix else len(normalized)].strip()
    notes=_notes(payload,mark) if mark else []
    if mark and not notes:return True,None
    return True,{'label':label,'total':suffix,'original_label':raw[:match.end()].strip(),'body':body,
        'qualified':qualified,'meaning':meaning,'marker':mark,'notes':notes[:8],
        'origin':{'kind':'selected_source','evidence':definition['evidence']}}


def _balanced(text):
    stack=[];pairs={')':'(',']':'[','}':'{'}
    for character in text:
        if character in '([{':stack.append(character)
        elif character in pairs:
            if not stack or stack.pop()!=pairs[character]:return False
    return not stack


def _frames(payload):
    declared=_aliases(payload)
    return {u['target']:_frame(u,payload,declared) for u in payload['input']['units']}


def available(payload):
    return interpret_plan.available(payload) and any(restricted for restricted,frame in _frames(payload).values())


def _compose(body,frame):
    return frame['label']+' '+body.strip()+(' '+frame['total'] if frame['total'] else '')+_note_suffix(frame)


def _note_suffix(frame):
    return '\n'+frame['notes'][0]['text'] if frame['notes'] else ''


def _constructed(unit,payload,frame,legend):
    # The existing literal builder sees a temporary canonical label. Only its
    # body is reused: a qualified source never acquires ordinary row arithmetic.
    surrogate={**unit,'text':'Row 1: '+frame['body']+(' '+frame['total'] if frame['total'] else '')}
    simple=grounded_plan.frame(surrogate,payload,{})
    made=source_operations.construct(surrogate,payload,simple,legend)
    body=grounded_plan._composed_body(made['text'],simple) if made else frame['body']
    if not made and not native_tools._recognized(surrogate['text'],surrogate,payload):return None
    text=_compose(body,frame)
    if len(text)>2000:return None
    return {'text':text,'evidence':[frame['origin']['evidence'],*(made['evidence'] if made else [])]}


def reference(payload):
    library=interpret_plan.reference(payload);frames=_frames(payload)
    library.update(schema='stitch-import-library/13',sequence_restricted={t:v[0] for t,v in frames.items()},
                   sequence_frames={t:v[1] for t,v in frames.items()})
    library['sequence_boundaries']={u['target']:'incomplete_source' for u in payload['input']['units'] if not _balanced(u['text'])}
    for target,(restricted,frame) in frames.items():
        if not restricted:continue
        library['source_frames'][target]=frame;library['placement_options'][target]=dict.fromkeys(('as_written','reference','heading'),False)
        unit=next(u for u in payload['input']['units'] if u['target']==target)
        library['source_constructions'][target]=_constructed(unit,payload,frame,library['symbol_options']) if frame else None
        library['manual_options'][target]=bool(frame)
    return library


def schema(payload):
    found=interpret_plan.schema(payload);found['title']='SequencePlan'
    found['properties']['format']={'type':'string','const':'stitch-native-plan/13'}
    library=reference(payload)
    for target,restricted in library['sequence_restricted'].items():
        if not restricted:continue
        variants=[{'$ref':'#/$defs/keep'}]
        if library['sequence_frames'][target]:variants=[{'$ref':'#/$defs/body'},{'$ref':'#/$defs/manual_body'},*variants]
        if library['source_constructions'][target]:variants=[{'$ref':'#/$defs/symbols'},*variants,{'type':'null'}]
        found['properties']['entries']['properties'][target]={'anyOf':variants}
    return found


def prepare(payload,json_mode=False):
    result={**payload,'system':SYSTEM,'input':{**payload['input'],'vision_mode':MODE,'library':reference(payload)}}
    if json_mode:
        result.pop('tool_schema',None);result['input']['proposal_version']=10
        result['system']+=' Return only stitch-native-plan/13 JSON, with every target key. Null supplies no model wording.'
    else:
        result['input'].pop('proposal_version',None);result['tool_schema']=schema(payload)
        result['system']+=' Call plan_native_import once with stitch-native-plan/13 and every target key. Null supplies no model wording.'
    return result


def check(payload):
    plain=payload['input'].get('proposal_version')==10;expected=prepare(payload,plain)
    if (payload['system']!=expected['system'] or payload['input'].get('vision_mode')!=MODE
        or payload['input'].get('library')!=expected['input']['library']
        or not plain and payload.get('tool_schema')!=expected['tool_schema']):raise proposals.Invalid()


def tool(payload):
    check(payload)
    return {'type':'function','function':{'name':native_tools.NAME,'description':
        'Read working bodies while retaining source ranges, shortened-row labels, markers and printed totals.',
        'strict':True,'parameters':schema(payload)}}


def _supported(text,unit,payload,frame):
    if not frame or len(text)>2000:return None
    suffix=_note_suffix(frame)
    if suffix and not text.endswith(suffix):return None
    body=grounded_plan._composed_body(text[:-len(suffix)] if suffix else text,frame)
    if not grounded_plan._body(body) or not _balanced(body) or not interpret_plan._readable_words(body,payload):return None
    restored,quotes=source_definitions.canonical(body,frame['body'],payload['input']['library']['source_definitions'])
    if body!=restored:return None
    if not (reference_plan.faithful_numbers(body,{'text':frame['body']+'\n'+'\n'.join(quotes)})
            and reference_plan.faithful_numbers(frame['body'],{'text':body})):return None
    if any(len(re.findall(condition,frame['body'],re.I))>len(re.findall(condition,body,re.I)) for condition in _CONDITIONS):return None
    before=grounded_plan._EACH_DESTINATION.search(frame['body']);after=grounded_plan._EACH_DESTINATION.search(body)
    if bool(before)!=bool(after) or before and before['kind'].lower().startswith('ch')!=after['kind'].lower().startswith('ch'):return None
    if frame['qualified']:return 'rewrite_work'
    if native_tools._recognized(text,unit,payload):return 'rewrite'
    made=payload['input']['library']['source_constructions'][unit['target']]
    if made and native_tools._recognized(made['text'],unit,payload):return None
    return 'rewrite_work'


def for_payload(value,payload):
    check(payload);proposals.validate(value,payload['input']['units'],allow_roles=True)
    if value['version']!=10:raise proposals.Invalid()
    old=interpret_plan.prepare(payload);units={u['target']:u for u in payload['input']['units']};library=payload['input']['library']
    for entry in value['entries']:
        target=entry['target']
        if not library['sequence_restricted'][target]:
            interpret_plan.for_payload({'schema':'stitch-ai-proposal','version':9,'entries':[entry]},old);continue
        if entry['action']=='keep':
            if entry['origin']!='model':raise proposals.Invalid()
            continue
        frame=library['sequence_frames'][target];made=library['source_constructions'][target]
        if entry['origin']=='source_legend':
            if not made or entry['text']!=made['text']:raise proposals.Invalid()
        if entry['action']!=_supported(entry['text'],units[target],payload,frame):raise proposals.Invalid()
    return value


def normalize(value,payload):
    check(payload);plan=Plan.model_validate(value);units={u['target']:u for u in payload['input']['units']};library=payload['input']['library']
    if set(plan.entries)!=set(units):raise proposals.Invalid()
    delegated={'format':'stitch-native-plan/12','entries':{t:
        {'operation':'keep','text':None,'explanation':'Source sequence handled by plan13.','uncertainty':None}
        if library['sequence_restricted'][t] else c.model_dump() if c else None for t,c in plan.entries.items()}}
    entries={e['target']:e for e in interpret_plan.normalize(delegated,interpret_plan.prepare(payload))['entries']}
    for target,choice in plan.entries.items():
        if not library['sequence_restricted'][target]:continue
        if choice and (choice.operation in ('symbols','keep','as_written','reference','heading'))!=(choice.text is None):raise proposals.Invalid()
        unit=units[target];frame=library['sequence_frames'][target];made=library['source_constructions'][target]
        text=unit['text'];action='keep';origin='model';explanation=choice.explanation if choice else 'Built by Stitch Studio from the source quantities and selected legend; AI supplied no wording.'
        uncertainty=choice.uncertainty if choice else 'AI did not review this reading. Compare it with the source before choosing it.'
        if choice is None or choice.operation=='symbols':
            if choice and choice.text is not None:raise proposals.Invalid()
            if made:text=made['text'];origin='source_legend';action=_supported(text,unit,payload,frame) or 'keep'
            elif choice is None:raise proposals.Invalid()
        elif choice.operation in ('body','manual_body') and choice.text is not None and frame and grounded_plan._body(choice.text):
            body,_=source_definitions.canonical(choice.text,frame['body'],library['source_definitions'])
            text=_compose(body,frame);action=_supported(text,unit,payload,frame) or 'keep'
        if action=='keep':text=unit['text'];origin='model';uncertainty=uncertainty or 'This working sequence still needs a faithful source reading.'
        elif action=='rewrite_work':uncertainty=(interpret_plan.UNCHECKED+' '+(uncertainty or ''))[:500]
        entries[target]={'target':target,'target_sha256':unit['target_sha256'],'origin':origin,'action':action,'text':text,
            'explanation':explanation,'uncertainty':uncertainty}
    return for_payload({'schema':'stitch-ai-proposal','version':10,'entries':[entries[t] for t in units if t in entries]},payload)


def proposal(raw,payload):
    return normalize(native_tools._arguments(raw),payload)
