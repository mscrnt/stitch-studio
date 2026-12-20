"""Pinned community-en/9: reviewable source headings inside wrapped prose.

Candidate labels are separated, never silently accepted as section boundaries.
All stitch syntax and reference-note rules remain those of profile 8.
"""
import re

from app.native import references as previous
from app.native.references import classify, resolve, clauses, _Clauses

PROFILE = 'community-en/9'


def heading_candidate(text):
    return (isinstance(text,str) and 3<=len(text)<=80 and text==text.strip()
            and bool(re.fullmatch(r'[A-Z][A-Z &-]*[A-Z]',text))
            and len(text.split())<=8 and any(len(word)>=3 for word in text.split())
            and classify(text,'body',None)['type']=='prose' and not previous.work_hint(text))


def statements(text,region_kind):
    for a,b in previous.statements(text,region_kind):
        cursor=a;stack=[]
        for line in re.finditer(r'[^\n]+',text[a:b]):
            start,end=a+line.start(),a+line.end()
            if not stack and heading_candidate(line.group().strip()):
                for left,right in ((cursor,start),(start,end)):
                    while left<right and text[left].isspace():left+=1
                    while right>left and text[right-1].isspace():right-=1
                    if left<right:yield left,right
                cursor=end
            else:
                for char in line.group():
                    if char in '([':stack.append(char)
                    elif char in ')]' and stack and stack[-1]=={')':'(',']':'['}[char]:stack.pop()
        while cursor<b and text[cursor].isspace():cursor+=1
        if cursor<b:yield cursor,b
