"""Pinned community-en/12: multiple stitches in one starting chain or each stitch.

The operation retains both its multiplicity and its chain offset. Earlier
profiles deliberately leave these forms unread. No stitch chart is inferred.
"""
import re

from app.native import roles as previous, crochet_spaces, grammar as classic
from app.native.roles import statements, classify, resolve, heading_candidate, heading_title

PROFILE = 'community-en/12'
_NAME = crochet_spaces._NAME
_HOOK = re.compile(r'(?P<amount>' + classic._Q + r')\s+(?P<name>' + _NAME + r')\s+(?:in|into)\s+(?:the\s+)?'
                   r'(?P<from>2nd|3rd|4th|second|third|fourth)\s+ch(?:ain)?\s+from\s+(?:the\s+)?hook', re.I)
_EACH = re.compile(r'(?P<amount>' + classic._Q + r')\s+(?P<name>' + _NAME + r')\s+(?:in|into)\s+(?:the\s+)?'
                   r'each\s+(?:st|stitch|ch|chain)(?:\s+(?:across|around|to\s+end))?', re.I)


class _Clauses(previous._Clauses):
    def _crochet(self, text):
        if match := _HOOK.fullmatch(text):
            amount = classic.quantity(match['amount'])
            op = super()._crochet(f"{match['name']} in {match['from']} ch from hook")
            if amount is not None and op is not None:
                return {**op, 'into': amount}
            return None
        # Brackets alone add no second repetition to an instruction that already
        # says "each stitch". A separate outer repeat is handled by the grammar.
        each = text[1:-1].strip() if text.startswith('[') and text.endswith(']') else text
        if match := _EACH.fullmatch(each):
            amount = classic.quantity(match['amount'])
            op = super()._crochet(f"{match['name']} in each st")
            if amount is not None and op is not None:
                return {**op, 'into': amount}
            return None
        return super()._crochet(text)


def clauses(text, start, end, craft):
    return _Clauses(text, craft).read(start, end)
