"""Pinned community-en/4: keep the ordered body of a group worked in each space."""
import re

from app.native import crochet_joins as previous, crochet_spaces, grammar as classic

PROFILE = 'community-en/4'
statements, classify, resolve = previous.statements, previous.classify, previous.resolve
_EACH = re.compile(r'\s*(?:in|into)\s+each\s+(?P<space>.+?)(?:\s+around)?\s*', re.I | re.S)
_DESTINATION = re.compile(r'\b(?:in|into)\b', re.I)


class _Clauses(previous._Clauses):
    def clause(self, a, b, depth):
        if self.craft == 'crochet' and depth < classic.MOST_DEPTH and self.s[a] in '[(':
            close = self._close(a, b)
            tail = _EACH.fullmatch(self.s[close + 1:b]) if close is not None else None
            space = crochet_spaces._SPACE.fullmatch(tail['space']) if tail else None
            if space is not None and not space['count']:
                chains = int(space['after'] or space['before']) if space['after'] or space['before'] else None
                if chains is None or 1 <= chains <= classic.MOST_NUMBER:
                    body = self.read(a + 1, close, depth + 1)
                    if self._place(body, chains):
                        return {'type': 'repeat', 'mode': 'to_end', 'count': None, 'last': None,
                                'body': body, 'span': (a, b)}
        return super().clause(a, b, depth)

    def _place(self, body, chains):
        placed = False
        # Refuse the whole group if any clause has a meaning this rule cannot retain.
        if not body or any(op['type'] != 'op' or not isinstance(op.get('n'), dict)
                           or 'to_last' in op['n'] or op['name'] in ('sk', 'turn')
                           or {'into', 'ring', 'target', 'skip', 'turning'} & op.keys()
                           # Older profiles normalize "dc in next st" to a bare op.
                           # Its written destination must not be replaced by the space.
                           or _DESTINATION.search(self.s[slice(*op['span'])]) for op in body):
            return False
        for op in body:
            if op['name'] == 'ch':
                continue
            amount = op['n']
            op['n'] = {'n': 1}  # one destination, with the original stitch quantity in it
            op['into'] = amount
            op['target'] = {'kind': 'space', 'where': 'same' if placed else 'next', 'chains': chains}
            placed = True
        return placed


def clauses(text, start, end, craft):
    return _Clauses(text, craft).read(start, end)
