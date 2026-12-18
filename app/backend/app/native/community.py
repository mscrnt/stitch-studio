"""Pinned community-en/1 syntax. The classic grammar remains unchanged for older documents.

Only declared syntactic forms are recognized. Geometry-dependent size tables,
stitch spaces, construction prose and unknown notation remain unresolved.
"""
import re

from app.native import grammar as classic

PROFILE = 'community-en/1'
META_FIELDS, STATED, quantity = classic.META_FIELDS, classic.STATED, classic.quantity
_ORDINAL = re.compile(r'(?P<first>\d{1,4})(?P<suffix>st|nd|rd|th)(?:\s*(?P<join>[-–]|to|and)\s*'
                      r'(?P<last>\d{1,4})(?P<last_suffix>st|nd|rd|th))?\s+(?P<unit>rows?|rounds?|rnds?)\b'
                      r'\s*(?:\((?P<side>RS|WS)\)\s*)?:?\s*', re.I)
_ORDINAL_REF = re.compile(r'rep(?:eat)?\s+(?P<first>\d{1,4})(?P<suffix>st|nd|rd|th)(?:\s*(?P<join>[-–]|to|and)\s*'
                          r'(?P<last>\d{1,4})(?P<last_suffix>st|nd|rd|th))?\s+(?P<unit>rows?|rounds?|rnds?)'
                          r'(?:\s+(?P<times>'+classic._Q+r')\s+(?P<more>more\s+)?times?)?\.?', re.I)
_SIZE = re.compile(r'(?:[2-9]X[SL]|X{1,4}[SL]|[SML]|small|medium|large)', re.I)
_HEADINGS = {'good to know', 'to make', 'joining', 'measurements', 'finished measurements', 'notes', 'pattern notes'}
_SECTION_WORDS = {'sleeve', 'sleeves', 'front', 'back', 'neck', 'neckline', 'body', 'bottom', 'top', 'side', 'left', 'right',
                  'centre', 'center', 'and', 'edge', 'widening', 'lengthening', 'extra', 'upper', 'lower', 'section', 'rows', 'edging'}
_PAIR_NAME = r'(?:sc[23]tog|hdc2tog|htr2tog|dc[23]tog|tr2tog|sl\s*st|slst|ss|sc|hdc|htr|dc|dtr|ttr|tr)'
_PAIR = re.compile(r'\b(?P<a>'+_PAIR_NAME+r')\s*\(\s*(?P<b>'+_PAIR_NAME+r')\s*\)', re.I)
_PAIRS = {}
for _uk, _us in classic.UK_TO_US.items():
    if _uk != _us:
        _PAIRS[_us, _uk] = _us
_NOTE = re.compile(r"\(\s*(?P<no>does\s+not|doesn['’]t)?\s*counts?\s+as\s+(?:a|1|first)\s+"
                   r'(?:st|stitch|'+_PAIR_NAME+r'(?:\s*\(\s*'+_PAIR_NAME+r'\s*\))?)'
                   r'(?:\s+here\s+and\s+throughout)?\s*\)$', re.I)


def _heading(text):
    if '\n' in text or len(text) > 120:
        return False
    if text.lower() in _HEADINGS:
        return True
    core = re.sub(r'\s*\(MAKE\s+[1-9]\d?\)$', '', text)
    return (text.isupper() and bool(re.fullmatch(r'[A-Z ]+\b(?:SECTION|ROWS|EDGING)', core))
            and all(word in _SECTION_WORDS for word in core.lower().split()))


def statements(text, region_kind):
    # Add statement boundaries, never rewrite source words. Keep a label-only line with its body.
    cuts = [0]
    for match in re.finditer(r'\n', text):
        at = match.end()
        line_end = text.find('\n', at)
        line = text[at:line_end if line_end >= 0 else len(text)].strip()
        previous_start = max(cuts[-1], text.rfind('\n', cuts[-1], match.start())+1)
        previous = text[previous_start:match.start()].strip()
        before_end = match.start()
        while before_end > cuts[-1] and text[before_end-1].isspace():
            before_end -= 1
        heading = _heading(previous) or classic._heading_word(previous) or classic.MARKDOWN_HEADING.fullmatch(previous)
        label_only = _ORDINAL.fullmatch(text, cuts[-1], before_end)
        if label_only and not (_ORDINAL.match(line) or _heading(line) or classic._heading_word(line)):
            continue
        if line and (heading or classic._starts(text, at) or _ORDINAL.match(line) or _ORDINAL_REF.match(line)
                     or _heading(line) or (before_end > cuts[-1] and text[before_end-1] in '.!?)]')):
            cuts.append(at)
    for start, end in zip(cuts, cuts[1:] + [len(text)]):
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end-1].isspace():
            end -= 1
        if start < end:
            yield start, end


def _suffix(number):
    return 'th' if 10 <= number % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')


def _labels(text):
    if re.fullmatch(r'one[- ]size', text, re.I):
        return [(text, 0, len(text))]
    found = [(m.group(), m.start(), m.end()) for m in re.finditer(r'[^\s,()]+', text)]
    if not 2 <= len(found) <= 12 or any(not _SIZE.fullmatch(label) for label, _, _ in found):
        return None
    return found


def _reference(text):
    match = _ORDINAL_REF.fullmatch(text.strip())
    if not match:
        return None
    first, last = int(match['first']), int(match['last'] or match['first'])
    if (not 1 <= first <= last <= classic.MOST_ROW or match['suffix'].lower() != _suffix(first)
            or (match['last_suffix'] and match['last_suffix'].lower() != _suffix(last))
            or (match['join'] == 'and' and last != first+1)):
        return None
    times = quantity(match['times']) if match['times'] else None
    if match['times'] and times is None:
        return None
    return {'type': 'ref', 'rows': (first,last), 'ref_unit': 'row' if match['unit'].lower().startswith('row') else 'round',
            'times': times, 'mode': 'more_times' if match['more'] else 'times' if times else None, 'label': None}


def classify(text, region_kind, section_field):
    if match := _ORDINAL.match(text):
        first, last = int(match['first']), int(match['last'] or match['first'])
        if (not 1 <= first <= last <= classic.MOST_ROW or match['suffix'].lower() != _suffix(first)
                or (match['last_suffix'] and match['last_suffix'].lower() != _suffix(last))
                or (match['join'] == 'and' and last != first + 1) or match.end() == len(text)):
            return {'type': 'prose'}
        unit = 'row' if match['unit'].lower().startswith('row') else 'round'
        side = match['side'].lower() if match['side'] else None
        offset = match.end()
        if ref := _reference(text[offset:]):
            if ref['times'] is None:
                lead = len(text[offset:]) - len(text[offset:].lstrip())
                return {**ref, 'label': (first,last,unit,side,(0,offset)), 'body': (offset+lead,len(text))}
        if (ref := classic.REF.fullmatch(text[offset:].strip())) and not ref['times']:
            lead = len(text[offset:]) - len(text[offset:].lstrip())
            return {'type': 'ref', 'rows': (int(ref['first']), int(ref['last'] or ref['first'])), 'ref_unit': classic._unit(ref['unit']),
                    'times': None, 'mode': None, 'label': (first, last, unit, side, (0, offset)), 'body': (offset+lead, len(text))}
        return {'type': 'row', 'unit': unit, 'from': first, 'to': last, 'side': side, 'label': (0, offset), 'rest': offset}
    if ref := _reference(text):
        return ref
    if _heading(text):
        return {'type': 'heading', 'title': text}
    # An instruction wins over both a sizes context and a tool's heading guess.
    if classic.START.match(text):
        return classic.classify(text, 'body', None)
    if classic.TERMS.fullmatch(text):
        return classic.classify(text, 'body', None)
    # A large font alone is not evidence that unknown wording is only a heading.
    if region_kind == 'heading':
        region_kind = 'body'
    if section_field == 'sizes':
        if labels := _labels(text):
            return {'type': 'sizes', 'labels': labels}
        return classic.classify(text, region_kind, None)
    return classic.classify(text, region_kind, section_field)


def _pair(match):
    return tuple(re.sub(r'\s+', '', match[name]).lower() for name in ('a', 'b'))


class _Clauses(classic._Clauses):
    def clause(self, a, b, depth):
        text = self.s[a:b]
        note = _NOTE.search(text)
        if self.craft == 'crochet' and note and all(_pair(m) in _PAIRS for m in _PAIR.finditer(note.group())):
            op = super()._crochet(text[:note.start()].strip())
            if op and op['name'] == 'ch':
                return {**op, 'stitch': 'turning-ch', 'turning': 'does_not_count' if note['no'] else 'counts', 'span': (a,b)}
        return super().clause(a, b, depth)

    def _crochet(self, text):
        pairs = list(_PAIR.finditer(text))
        if not pairs:
            return super()._crochet(text)
        if any(_pair(m) not in _PAIRS for m in pairs):
            return None
        normalized = _PAIR.sub(lambda m: _PAIRS[_pair(m)], text)
        op = super()._crochet(normalized)
        if op:
            first = pairs[0]
            prefix = text[:first.start()].strip()
            if not prefix or classic.Q.fullmatch(prefix):
                left, right = _pair(first)
                op['name'] = f'{left}({right})'
        return op


def clauses(text, start, end, craft):
    return _Clauses(text, craft).read(start, end)


def resolve(items, craft, terminology):
    for item in items:
        if item['type'] == 'repeat':
            resolve(item['body'], craft, terminology)
        elif item['type'] == 'op' and craft == 'crochet' and (pair := _PAIR.fullmatch(item['name'])):
            item['stitch'] = _PAIRS.get(_pair(pair))
        else:
            classic.resolve([item], craft, terminology)
