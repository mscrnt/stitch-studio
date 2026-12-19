"""Pinned community-en/3: round joins retain their destination and unknown count effect."""
import re

from app.native import crochet_spaces as previous, grammar as classic

PROFILE = 'community-en/3'
statements, classify, resolve = previous.statements, previous.classify, previous.resolve
_STITCH = r'(?:sl\s*st|slst|ss|slip\s+stitch)'
_JOIN = re.compile(r'(?:join\s+with\s+(?:a\s+)?'+_STITCH+r'|'+_STITCH+r'\s+to\s+join)', re.I)
_CHAIN = re.compile(r'join\s+with\s+(?:a\s+)?'+_STITCH+r'\s+(?:in|into|to)\s+(?:the\s+)?top\s+of\s+'
                    r'(?:the\s+)?(?:beg(?:inning)?\.?\s+)(?P<n>\d{1,6})\s*ch(?:ains?)?', re.I)


class _Clauses(previous._Clauses):
    def _crochet(self, text):
        match = _CHAIN.fullmatch(text)
        if match and 1 <= int(match['n']) <= classic.MOST_NUMBER:
            target = {'kind': 'join', 'where': 'beginning_chain', 'chains': int(match['n'])}
        elif _JOIN.fullmatch(text):
            target = {'kind': 'join', 'where': 'as_written', 'chains': None}
        else:
            return super()._crochet(text)
        return {'type': 'op', 'name': 'slst', 'stitch': None, 'n': {'n': 1}, 'target': target}


def clauses(text, start, end, craft):
    return _Clauses(text, craft).read(start, end)
