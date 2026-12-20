"""Pinned community-en/6: loop placement is part of the instruction, never discarded."""
import re

from app.native import passages as previous, crochet_spaces, grammar as classic

PROFILE = 'community-en/6'
statements, classify, resolve = previous.statements, previous.classify, previous.resolve
_NAME = crochet_spaces._NAME
_BARE = re.compile(r'(?:' + classic._Q + r'\s+' + _NAME + r'|' + _NAME + r'(?:\s*' + classic._Q + r')?)', re.I)
_LOOP = re.compile(r'\b(?:(?:in|through)\s+(?:the\s+)?)?(?P<loop>blo|flo|(?:back|front)\s+loops?\s+only)\b', re.I)
_ACROSS = re.compile(r'(?:to\s+end|across|around|(?:in\s+)?each\s+(?:st|stitch)(?:\s+(?:across|around))?)', re.I)
_HOOK = re.compile(r'(?:1\s+)?(?P<name>' + _NAME + r')\s+in\s+(?:the\s+)?'
                   r'(?P<from>2nd|3rd|4th|second|third|fourth)\s+ch\s+from\s+hook'
                   r'(?P<each>\s+and\s+in\s+each\s+ch\s+(?:across|to\s+end))?', re.I)


class _Clauses(previous._Clauses):
    def _crochet(self, text):
        if match := _HOOK.fullmatch(text):
            normalized = f"{match['name']} in {match['from']} ch from hook" + (' and in each ch across' if match['each'] else '')
            return super()._crochet(normalized)
        matches = list(_LOOP.finditer(text))
        if len(matches) == 1:
            match = matches[0]
            head, tail = text[:match.start()].strip(), text[match.end():].strip()
            if _BARE.fullmatch(head) and (not tail or _ACROSS.fullmatch(tail)):
                op = super()._crochet(head)
                if op and op['name'] not in ('ch', 'sk', 'turn') and not {'target', 'into', 'ring', 'skip', 'turning'} & op.keys():
                    if tail:
                        if op['n'] != {'n': 1}:
                            return None
                        op['n'] = 'to_end'
                    op['loop'] = 'back' if match['loop'].lower().startswith(('blo', 'back')) else 'front'
                    return op
        return super()._crochet(text)

    def _place(self, body, chains):
        # Working into a space is not working into a stitch's front/back loop.
        return False if any('loop' in op for op in body) else super()._place(body, chains)


def clauses(text, start, end, craft):
    return _Clauses(text, craft).read(start, end)
