"""Pinned community-en/5: PDF line wraps do not split a bracketed instruction."""
import re

from app.native import community, crochet_groups as previous, grammar as classic

PROFILE = 'community-en/5'
classify, clauses, resolve, _Clauses = previous.classify, previous.clauses, previous.resolve, previous._Clauses
_DESTINATION = re.compile(r'(?:in|into)\b', re.I)


def _boundary(text):
    """A clear next statement can recover after an unclosed group."""
    line = text.split('\n', 1)[0].strip()
    return bool(classic.LABEL.match(line) or community._ORDINAL.match(line)
                or classic.MARKDOWN_HEADING.fullmatch(line) or classic._heading_word(line)
                or community._heading(line) or classic.CAST_ON.match(line) or classic.MAGIC.fullmatch(line))


def statements(text, region_kind):
    start = end = None
    stack = []
    for a, b in previous.statements(text, region_kind):
        continuing = stack or (end is not None and text[end - 1] in ')]'
                               and (_DESTINATION.match(text, a, b) or classic.TAIL.match(text, a, b)))
        if start is not None and (_boundary(text[a:b]) or not continuing):
            yield start, end
            start = None
            stack.clear()
        if start is None:
            start = a
        end = b
        for char in text[a:b]:
            if char in '([':
                stack.append(char)
            elif char in ')]' and stack:
                if stack[-1] == {')': '(', ']': '['}[char]:
                    stack.pop()
                # A mismatched bracket stays open until an explicit new boundary.

    if start is not None:
        yield start, end
