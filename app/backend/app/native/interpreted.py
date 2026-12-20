"""Bind chosen interpreted spans to real validated native nodes, without guessed ids."""
from copy import deepcopy
import hashlib

from app.native import document,grammar


class Changed(ValueError):pass


def review_of(doc,choices):
    review=deepcopy(doc['review']);parser=document.grammar_of(review)
    corrections={c['id']:c for c in review['corrections']}
    for choice in choices:
        correction=corrections.get(choice['correction'])
        if not correction:raise Changed()
        text=correction['text'];ranges=choice['ranges'];matched=0
        if not ranges or any(not (type(a) is int and type(b) is int and 0<=a<b<=len(text)) for a,b in ranges):raise Changed()
        items=[n for s in doc['sections'] for n in s['items'] if n.get('correction')==correction['id']]
        if len(items)!=1:raise Changed()
        item=items[0];unknown=[]
        stack=[item];applied=set()
        while stack:
            node=stack.pop()
            if node.get('decision'):applied.add(node['decision'])
            stack.extend(node.get('clauses',[])+node.get('body',[]))
        parent=correction['target'];rid,at=parent.rsplit(':',1);at=int(at)
        original=next(r['text'] for r in doc['source']['regions'] if r['id']==rid)
        ends=[b for a,b in parser.statements(original,'body') if a==at]
        stop=ends[0] if len(ends)==1 else len(original)
        for entry in review['classifications']:
            target=entry['target'];plain=target.split(':',1)[-1];prefix='unknown:'+rid+':'
            pos=target[len(prefix):] if target.startswith(prefix) else ''
            touches=(plain==parent or plain.startswith(parent+'~') or pos.isdecimal() and at<=int(pos)<stop)
            if touches and entry['as']=='work' and entry['id'] not in applied:raise Changed()
        if item['type'] in ('prose','work'):
            if item['text']!=text:raise Changed()
            unknown=[(item,0,len(text))]
        elif item['type'] in ('row','setup'):
            kind=parser.classify(text,'body',None)
            if kind['type']!=item['type']:raise Changed()
            total=grammar.STATED.search(text,kind['rest'])
            end=total.start() if total and grammar.quantity(total.group(1) or total.group(2)) else len(text)
            parsed=parser.clauses(text,kind['rest'],end,doc['settings']['craft'])
            def pair(native,nodes):
                kept=[]
                for source in nodes:
                    if source['type']=='note' and kept and kept[-1].get('turning') in ('counts','does_not_count'):continue
                    kept.append(source)
                nodes=kept
                if len(native)!=len(nodes):raise Changed()
                for built,source in zip(native,nodes):
                    if source['type']=='repeat':
                        if built['type']!='repeat':raise Changed()
                        pair(built['body'],source['body'])
                    elif source['type']!='op':
                        a,b=source['span']
                        if built['type'] not in ('unknown','work') or built['text']!=text[a:b]:raise Changed()
                        unknown.append((built,a,b))
            pair(item['clauses'],parsed)
        else:raise Changed()
        for node,a,b in unknown:
            overlaps=any(a<end and start<b for start,end in ranges)
            if not overlaps:continue
            if not any(start<=a<b<=end for start,end in ranges):raise Changed()
            prior=next((c for c in review['classifications'] if c['target']==node['id']),None)
            if prior:
                if prior['as']!='work':raise Changed()
            else:
                digest=hashlib.sha256(node['text'].encode()).hexdigest()
                ident='ai-work-'+hashlib.sha256((correction['id']+'\0'+node['id']+'\0'+digest).encode()).hexdigest()[:40]
                review['classifications'].append({'id':ident,'target':node['id'],'target_sha256':digest,
                    'as':'work','reason':None,'note':choice['note'][:500]})
            matched+=1
        if not matched:raise Changed()
    document.check_review(review)
    return review


def build(request,say):
    from pathlib import Path
    import json
    from app.native import run
    prepared={}
    run.parse(request,lambda **value:prepared.update(value))
    doc=json.loads((Path(request['folder'])/'result.json').read_bytes())
    try:review=review_of(doc,request['work_choices'])
    except (Changed,document.Invalid):raise run.Failed('review_invalid','interpreted_work') from None
    run.parse({**request,'review':review},say)
