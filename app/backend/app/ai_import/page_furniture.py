"""Omit conservative PDF page furniture from AI context, never from the source."""
import re

_CANDIDATES={'header_candidate','footer_candidate','page_number_candidate'}
_PAGE=re.compile(r'(?:page|seite|p[áa]gina|oldal|side)?\s*[-–—]?\s*(\d{1,4})\s*'
                 r'(?:[-–—]|(?:of|von|de|/|av)\s*\d{1,4})?',re.I)
_WORK=re.compile(r'^\s*[*•-]?\s*(?:(?:rows?|rounds?|rnds?|steps?|reihen?|runden?|rangs?|tours?|filas?|vueltas?|sor|kör|rader?|omganger?)\s+\d'
                 r'|\d+(?:st|nd|rd|th)\s+(?:rows?|rounds?)\b'
                 r'|(?:cast\s+on|bind\s+off|fasten\s+off|join|turn|rep(?:eat)?|work|make)\b'
                 r'|(?:ch(?:ain)?|knit|purl|[kp])\s*\d'
                 r'|(?:sc|dc|tr|hdc|sl\s*st)\b)',re.I|re.M)
_FACT=re.compile(r'^\s*(?:(?:sizes?|to\s+fit|finished\s+measurements|measurements|gauge|tension)\b'
                 r'|(?:yarn|hook|needles|materials|notions|terminology|terms)\s*:'
                 r'|(?:u\.?s\.?|u\.?k\.?|american|british)\s+(?:crochet\s+)?(?:terms|terminology)\b)',re.I|re.M)
_SECTION=re.compile(r'(?:pattern|instructions|body|back|front|sleeves?|neckline|edging|assembly|finishing|notes|abbreviations|legend|key)\s*:?',re.I)
_QUANTITIES=re.compile(r'[\d\s,()./x×–-]+\s*(?:cm|mm|in|g|m|yd|oz)?',re.I)


def omitted(region,page_number):
    kind=region['kind'];text=region['text'].strip()
    if kind not in _CANDIDATES or _WORK.search(text) or _FACT.search(text) or _SECTION.fullmatch(text):return False
    if kind=='page_number_candidate':
        match=_PAGE.fullmatch(text)
        return bool(match and int(match[1])==page_number)
    if _QUANTITIES.fullmatch(text):return False
    return True


def select(regions):
    kept=[];count=0
    for region in regions:
        if omitted(region,region['page']):count+=1
        else:kept.append(region)
    return kept,count
