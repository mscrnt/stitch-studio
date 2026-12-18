"""Pinned community-en/2: crochet space destinations, without treating spaces as stitches.

The first community profile stays unchanged. A space's placement and chain length
are preserved explicitly; this profile does not infer a space lattice or its count.
"""
import re

from app.native import community as previous, grammar as classic

PROFILE = 'community-en/2'
statements, classify, resolve = previous.statements, previous.classify, previous.resolve
_NAME = '(?:' + previous._PAIR_NAME + r'\s*\(\s*' + previous._PAIR_NAME + r'\s*\)|' + classic._CROCHET_NAMES + ')'
_HEAD = re.compile(r'(?:(?P<amount>' + classic._Q + r')\s+)?(?P<name>' + _NAME + r')\s+(?:in|into)\s+(?:the\s+)?'
                   r'(?:(?P<where>next|same|each)\s+)?(?P<destination>.+)', re.I | re.S)
_SPACE = re.compile(r'(?:(?P<count>' + classic._Q + r')\s+)?'
                    r'(?:(?:ch(?:ain)?[\s-]*(?P<after>\d{1,6})|(?P<before>\d{1,6})[\s-]*ch(?:ain)?)[\s-]*)?'
                    r'(?:sps?|spaces?)', re.I)


class _Clauses(previous._Clauses):
    def _crochet(self, text):
        head = _HEAD.fullmatch(text)
        space = _SPACE.fullmatch(head['destination']) if head else None
        if space is None:
            return super()._crochet(text)
        where = (head['where'] or 'as_written').lower()
        count = classic.quantity(space['count']) if space['count'] else {'n': 1}
        if count is None or (where in ('same', 'each') and count != {'n': 1}):
            return None
        chain = int(space['after'] or space['before']) if space['after'] or space['before'] else None
        if chain is not None and not 1 <= chain <= classic.MOST_NUMBER:
            return None
        pair = previous._PAIR.fullmatch(head['name'])
        if pair and previous._pair(pair) not in previous._PAIRS:
            return None
        name = '('.join(previous._pair(pair)) + ')' if pair else classic._crochet_name(head['name'])
        made = {'type': 'op', 'name': name, 'stitch': None, 'n': 'to_end' if where == 'each' else count,
                'target': {'kind': 'space', 'where': where, 'chains': chain}}
        if head['amount']:
            amount = classic.quantity(head['amount'])
            if amount is None:
                return None
            made['into'] = amount
        return made


def clauses(text, start, end, craft):
    return _Clauses(text, craft).read(start, end)
