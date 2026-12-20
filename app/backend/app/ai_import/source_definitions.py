"""Complete source definitions for compound marks, not inferred stitch arithmetic.

An exact compound key must occur in the target. Full defined wording can then
be retained in a manual interpretation, including numbers declared by the key.
This never licenses quantities from unrelated rows, captions or nearby prose.
"""
import re
import unicodedata

from app.ai_import import images

_WORD=re.compile(r'[A-Za-z]+|\d+(?:[.,]\d+)?')


def bindings(payload):
    images.for_payload(payload);found={};ambiguous=set()
    for index,image in enumerate(payload['images'],1):
        context=image.get('context')
        if not context or context['status']!='text' or context['truncated']:continue
        for line in context['lines']:
            if line['partial']:continue
            word=re.search(r'[A-Za-z]',line['text'])
            if not word:continue
            lead=line['text'][:word.start()]
            marks=[i for i,c in enumerate(lead) if unicodedata.category(c) in ('Co','So','Sm')]
            if len(marks)<2:continue
            prefix=lead[:marks[-1]+1]
            if any(not (c.isspace() or c.isdecimal() or unicodedata.category(c) in ('Co','So','Sm')) for c in prefix):continue
            key=''.join(prefix.split());meaning=line['text'][marks[-1]+1:].strip().rstrip('.').strip()
            if not 2<=len(key)<=24 or len(_WORD.findall(meaning))<5:continue
            item={'symbol':key,'text':meaning,'image':index,'line':line['id'],'sha256':line['sha256']}
            if key in found and found[key]['text'].casefold()!=meaning.casefold():ambiguous.add(key)
            found.setdefault(key,item)
    return [entry for key,entry in found.items() if key not in ambiguous][:64]


def _stem(word):
    word=word.casefold()
    return word[:-1] if len(word)>3 and word.endswith('s') else word


def canonical(text,original,definitions):
    """Restore the source's full definition, even its spelling, before licensing numbers.

    Simple plural variants only locate a possible span. They are replaced with
    the complete original words, so a singular paraphrase cannot change scope.
    A partial definition or a different compound key supplies no source quote.
    """
    words=list(_WORD.finditer(text));tokens=[_stem(w[0]) for w in words];found=[]
    for entry in definitions:
        key=re.compile(r'\s*'.join(re.escape(c) for c in entry['symbol']))
        if not key.search(original):continue
        source=list(_WORD.finditer(entry['text']));wanted=[_stem(w[0]) for w in source]
        for start in range(len(tokens)):
            # A different explicit multiplicity cannot be hidden by matching
            # only the following definition and leaving its prefix behind.
            if start>=2 and tokens[start-2]=='make':continue
            at=start
            for index,token in enumerate(wanted):
                named_count=(source[index][0].isdigit() and entry['text'][source[index].end():].startswith('-'))
                if named_count and tokens[at:at+2] in (['make','1'],['make','one'],['make','a']):
                    at+=2   # an explicit single named technique, not a new repeat
                if at>=len(tokens) or tokens[at]!=token:break
                at+=1
            else:found.append((words[start].start(),words[at-1].end(),entry['text']))
    found=sorted(set(found))
    if any(a[1]>b[0] for a,b in zip(found,found[1:])):return text,[]
    result=text
    for start,end,meaning in reversed(found):result=result[:start]+meaning+result[end:]
    return result,list(dict.fromkeys(meaning for _,_,meaning in found))
