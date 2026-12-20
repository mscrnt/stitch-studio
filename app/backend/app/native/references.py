"""Pinned community-en/8: exact, explicitly reviewed reference material beside work.

The stitch syntax is profile 7. Reference choices never reinterpret an instruction
or change stitch arithmetic, and reference-only documents cannot be approved.
"""
import re
from app.native.as_written import statements, classify, resolve, clauses, _Clauses

PROFILE = 'community-en/8'

# Frozen document semantics: changing the AI's live cues must never reinterpret
# an approved reference. A changed reference rule requires a new profile.
_ACTION = r'(?:work|continue|repeat|rep|knit|purl|crochet|ch(?:ain)?|cast|bind|pick|slip|sl|decrease|dec|increase|inc|place|put|leave|keep|hold|transfer|move|remove|insert|pull|draw|wrap|yarn\s+over|yo(?=\s*(?:$|[,;:]|\b(?:and|then|pull|draw|through)\b))|turn|rotate|rejoin|resume|join|attach|sew|weave|darn|fold|fasten|cut|break|block|make|shape|create|bring|pass|drop|skip|finish|start|begin|end|stop)\b'
_START = re.compile(r'^\s*(?:(?:now|then|next|finally)\s*[,;:]?\s+)?'+_ACTION,re.I)
_CONTEXT = re.compile(r'^\s*(?:with|using|at|after|before|when|on|for|from|keeping|to)\b',re.I)
_INSTRUCTION = re.compile(r'\b'+_ACTION,re.I)
_STITCH = re.compile(r'^\s*(?:k|p|sc|dc|hdc|tr|slst|tss|tps|tks)(?=\s*(?:\d|(?:in|into|to|through|across|around|flo|blo)\b))',re.I)
_ROWS = re.compile(r'^(?:(?:rows?|rounds?|rnds?)\s*(?:\d+(?:st|nd|rd|th)?|next|last|first|second|third)\b|'
                   r'(?:\d+(?:st|nd|rd|th)?|next|last|first|second|third)\b[\s\S]{0,160}\b(?:rows?|rounds?|rnds?)\b)',re.I|re.M)
_OPERANDS = re.compile(r'(?<![A-Za-z])(?:\d+\s*(?:ch|sc|dc|hdc|tr|k|p)\b|'
                       r'(?:ch|sc|dc|hdc|tr|k|p)(?:\([A-Za-z]+\))?(?:\d+(?:tog)?|\s+(?:\d+|in|into|to|through|across|around|each|flo|blo)\b))',re.I)
_ROW_WORK = re.compile(r'\b(?:rows?|rounds?)\s+(?:work|ch(?:ain)?|knit|purl|crochet|sc|dc|hdc|tr|slip|join)\b',re.I)


def work_hint(text):
    # Commands after a heading, sentence or list marker remain instructions.
    # Only the cue ignores an extraction replacement glyph; source is unchanged.
    leads=[re.sub(r'^[\s\uFFFD]*(?:(?:\d{1,3}[.)]|[-*•●])[\s\uFFFD]*)?','',part)
           for part in re.split(r'(?<=[.!?])\s+|[\r\n]+',text)]
    return bool(_ROWS.search('\n'.join(leads)) or _OPERANDS.search(text) or _ROW_WORK.search(text) or any(
        _START.search(lead) or _STITCH.search(lead) or _CONTEXT.search(lead) and _INSTRUCTION.search(lead)
        or re.match(r'^working\b',lead,re.I) for lead in leads))


def glossary(section):
    return isinstance(section,str) and bool(re.search(r'\b(?:abbreviations|glossary)\b',section,re.I))


def definition(text,section):
    if not glossary(section):return False
    meanings={'alt':('alternat',),'approx':('approx',),'beg':('begin',),'blo':('back loop',),'ch':('chain',),
        'chsp':('chain space',),'cm':('centimet',),'cont':('cont',),'dc':('double','treble'),
        'dc2tog':('double','work','decreas'),'dec':('decreas',),'dtr':('double treble',),'flo':('front loop',),
        'foll':('follow',),'g':('gram',),'hdc':('half double',),'htr':('half treble',),'in':('inch',),
        'inc':('increas',),'k':('knit',),'k2tog':('knit',),'m':('metr','meter'),
        'mm':('millimet',),'oz':('ounce',),'p':('purl',),'patt':('pattern',),'pm':('place marker',),'rem':('remain',),
        'rep':('repeat',),'rnd':('round',),'rs':('right side',),'sc':('single','double'),
        'sc2tog':('single','work','decreas'),'sk':('skip',),'sl':('slip',),'slst':('slip',),'sp':('space',),
        'ss':('slip',),'ssk':('slip',),'st':('stitch',),'st/s':('stitch',),'sts':('stitch',),
        'tog':('together',),'tr':('treble','double'),'tss':('tunisian simple',),
        'ws':('wrong side',),'yd':('yard',),'yo':('yarn over',),'yrh':('yarn round hook',)}
    for line in text.splitlines():
        if not line.strip():continue
        words=re.sub(r'^sl\s+st\b','slst',line.strip(),flags=re.I).split(None,1)
        if len(words)!=2:return False
        code=re.sub(r'\([^)]*\)','',words[0].lower()).strip(':.-').replace(' ','')
        if not any(words[1].lower().startswith(start) for start in meanings.get(code,())):return False
    return bool(text.strip())


def eligible(text,section=None):
    return classify(text, 'body', None)['type'] == 'prose' and (definition(text,section) or not work_hint(text))
