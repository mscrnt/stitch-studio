"""Conservative cues for unread work, not an instruction parser or a count claim."""
import re

_ACTION = r'(?:work|continue|repeat|rep|knit|purl|crochet|ch(?:ain)?|cast|bind|pick|slip|sl|decrease|dec|increase|inc|place|put|leave|keep|hold|transfer|move|remove|insert|pull|draw|wrap|yarn\s+over|yo(?=\s*(?:$|[,;:]|\b(?:and|then|pull|draw|through)\b))|turn|rotate|join|attach|sew|weave|darn|fold|fasten|cut|break|block|make|shape|finish|start|begin|end|stop)\b'
_START = re.compile(r'^\s*(?:(?:now|then|next|finally)\s*[,;:]?\s+)?' + _ACTION, re.I)
_CONTEXT = re.compile(r'^\s*(?:with|using|at|after|before|when|on|for|from|keeping)\b', re.I)
_INSTRUCTION = re.compile(r'\b' + _ACTION, re.I)


def work_hint(text):
    # Keep the source untouched; the cue alone ignores an ordinary list marker.
    lead = re.sub(r'^\s*(?:\d{1,3}[.)]|[-*•])\s+', '', text)
    return bool(_START.search(lead) or _CONTEXT.search(lead) and _INSTRUCTION.search(lead))
