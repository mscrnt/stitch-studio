"""Pinned app guidance, supplied with new consented crochet requests.

Craft Yarn Council's crochet-reading conventions, paraphrased for conversion.
No remote reading or model/tool access is needed to use these instructions.
"""
from app.ai_import import proposals

RULES=(
    'Use the pattern\'s stated terminology and definitions; US and UK stitch names differ.',
    'Treat end-of-row stitch totals as checks, never extra stitches; retain conflicting totals for review.',
    'A foundation chain may stand alone or begin row 1. Preserve the first working chain\'s index.',
    'Under US terminology, single-crochet turning chains normally do not count. Taller-stitch turning chains commonly count, unless this pattern says otherwise; expose uncertain conventions.',
    'A chain and turn may end one row or begin the next. Keep their placement. Do not duplicate them.',
    'Repeat asterisked steps in order. A second stopping marker can shorten only the final repetition; preserve that exception.',
    'Brackets or parentheses may group a repeat, size alternatives, or stitches sharing one destination. Resolve their scope before translating.',
    'Keep chains, chain spaces, stitches, loops and rings distinct. Joining a chain into a ring differs from stitching into a chain.',
    'Keep simultaneous shaping and mirrored pieces explicit; request review rather than inventing their expanded sequence.',
)


def reference(settings):
    if settings.get('craft')!='crochet':return None
    return {'schema':'stitch-reading-guidance/1','terminology':settings.get('terminology'),'rules':list(RULES)}


def attach(payload):
    guide=reference(payload['input']['settings'])
    return {**payload,'input':{**payload['input'],'reading_guidance':guide}} if guide else payload


def system(payload):
    if 'reading_guidance' not in payload['input']:return payload['system']
    guide=payload['input']['reading_guidance']
    if not guide or guide!=reference(payload['input'].get('settings',{})):raise proposals.Invalid()
    return payload['system']+'\nCrochet pattern interpretation rules (stitch-reading-guidance/1):\n'+'\n'.join(RULES)
