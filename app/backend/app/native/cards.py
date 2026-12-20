"""Source-cards/1: explicit source ranges become editable native working cards.

Ungrouped text keeps community-en/12 recognition. No instruction is generated
from a label, and accepting a card as written never claims checked arithmetic.
"""
from app.native import crochet_foundations as previous
from app.native.crochet_foundations import statements, classify, clauses, resolve, heading_candidate, heading_title

PROFILE='source-cards/1'
MOST_CARD=8000
MOST_LABEL=120


def bound(source,review):
    """Bind closed review entries to exact original code-point ranges, once."""
    from app.native.document import _need,_mark,_sha
    regions={region['id']:region for region in source['regions']};found={}
    for entry in review['classifications']:
        if 'span' not in entry:continue
        parts=entry['target'].split(':')
        _need(len(parts)==3 and parts[0]=='prose' and parts[1] in regions,'span_invalid','review.classifications')
        region=regions[parts[1]];a,b=entry['span'];text=region['text']
        _need(parts[2]==str(a) and 0<=a<b<=len(text) and b-a<=MOST_CARD,'span_invalid','review.classifications.span')
        _need(not _mark(text,a) and not _mark(text,b) and text[a:b].strip()==text[a:b], 'span_invalid','review.classifications.span')
        _need((a==0 or text[a-1].isspace()) and (b==len(text) or text[b].isspace()),'span_invalid','review.classifications.span')
        _need(entry['target_sha256']==_sha(text[a:b]),'source_mismatch','review.classifications.target_sha256')
        _need(entry['as']!='heading' or b-a<=200,'span_invalid','review.classifications.span')
        found.setdefault(region['id'],[]).append(entry)
    for entries in found.values():
        entries.sort(key=lambda entry:entry['span'][0]);end=0
        for entry in entries:
            _need(entry['span'][0]>=end,'coverage_overlap','review.classifications.span');end=entry['span'][1]
    return found
