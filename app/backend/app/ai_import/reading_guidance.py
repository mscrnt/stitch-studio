"""Versioned, self-contained guidance for consented pattern import requests.

Factual terminology from the owner's CYC Standards & Guidelines (2018) reference
and supplied crochet glossary; interpretation advice is paraphrased for import.
No book artwork or remote reading is supplied. V1 stays byte-compatible.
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

COMMON_RULES=(
    'The glossary is a fallback, not a replacement for this pattern\'s own definitions. Preserve its wording and terminology; do not infer the dialect from country alone.',
    'Do not invent a missing technique, stitch count, repeat, size value or measurement. A named cluster, puff, bobble, popcorn, shell, increase or decrease needs the pattern\'s method before it can be expanded.',
    'Use only the offered native operations. Keep unsupported instructions as source-linked work for review; a glossary name does not make an unsupported technique countable.',
    'Abbreviations depend on craft and context: crochet bo can mean bobble, knitting BO bind off; m can mean a marker or metres. Preserve an ambiguous source rather than choosing silently.',
    'Retain the source\'s units and gauge. Standard yarn categories are guidelines, not a way to fill missing gauge, yarn quantity or tool size. Do not infer category from ply alone.',
    'Do not substitute standard body measurements for finished garment dimensions or ease. Preserve the pattern\'s size labels, value order and missing values.',
    'Keep stated millimetres and hook/needle labels together. Letter and number mappings vary; steel crochet hooks reverse the usual numbering direction. Do not guess a missing conversion.',
    'Chart symbols need the source legend, construction, side and reading direction. Keep an unidentified mark or schematic as an original reference; never infer a stitch from its shape or expected total alone.',
)
CROCHET_RULES=(
    'The crochet_us glossary names US stitches. US sc corresponds to UK dc; US hdc to UK htr; US dc to UK tr; US tr to UK dtr; US dtr to UK trtr; US sl st to UK ss. These describe equivalent names, not permission to change the pattern\'s dialect.',
    'A ch-1 space is a previously made chain space, not an instruction to chain one. FLO/BLO select a loop; FP/BP select a post. Preserve the destination and the pattern\'s special definitions.',
    'Tunisian rows have distinct forward and return passes. Keep both phases and their repeats; do not read the live loops as ordinary crochet stitch totals or invent an unstated return pass.',
)
KNITTING_RULES=(
    'Keep cast on, working rows, bind off, finishing and assembly as separate source-linked instructions. Row ranges, repeats and simultaneous shaping retain their scope.',
    'Preserve knitwise/purlwise slipping, yarn in front/back, front/back-loop work, decrease lean and cable directions. A similar stitch count does not make two techniques interchangeable.',
    'Repeat markers and brackets can group work or size alternatives. Preserve which is meant; stated row-end counts are checks, not extra operations.',
)
COMMON_TERMS={
    'alt':'alternate','approx':'approximately','beg':'begin or beginning','bet':'between',
    'CC':'contrasting colour','MC':'main colour','cont':'continue','foll':'following',
    'pat/patt':'pattern','pm':'place marker','prev':'previous','rem':'remaining','rep':'repeat',
    'rnd':'round','RS':'right side','WS':'wrong side','st/sts':'stitch or stitches','tog':'together',
}
MEASUREMENTS={'in/"':'inch','cm':'centimetre','g':'gram','m':'metre (measurement context)',
    'mm':'millimetre','oz':'ounce','yd':'yard'}
CROCHET_TERMS={
    'BL/BLO':'back loop only','bo':'bobble','BP':'back post','BPdc':'back post double crochet',
    'BPdtr':'back post double treble crochet','BPhdc':'back post half double crochet',
    'BPsc':'back post single crochet','BPtr':'back post treble crochet','ch':'chain stitch',
    'ch-':'previously made chain or chain space','ch-sp':'chain space','CL':'cluster',
    'dc':'double crochet','dc2tog':'double crochet two stitches together','dec':'decrease',
    'dtr':'double treble crochet','edc':'extended double crochet','ehdc':'extended half double crochet',
    'esc':'extended single crochet','etr':'extended treble crochet','FL/FLO':'front loop only',
    'FP':'front post','FPdc':'front post double crochet','FPdtr':'front post double treble crochet',
    'FPhdc':'front post half double crochet','FPsc':'front post single crochet','FPtr':'front post treble crochet',
    'hdc':'half double crochet','hdc2tog':'half double crochet two stitches together','inc':'increase',
    'lp':'loop','m':'marker (stitch context)','pc':'popcorn stitch','ps/puff':'puff stitch',
    'sc':'single crochet','sc2tog':'single crochet two stitches together','sh':'shell','sk':'skip',
    'sl st':'slip stitch','sm/sl m':'slip marker','sp':'space','tbl':'through back loop',
    'tch/t-ch':'turning chain','tr':'treble crochet','tr2tog':'treble crochet two stitches together',
    'trtr':'triple treble crochet','yo':'yarn over','yoh':'yarn over hook',
}
TUNISIAN_TERMS={
    'etss':'extended Tunisian simple stitch','FwP':'forward pass','RetP':'return pass',
    'tdc':'Tunisian double crochet','tfs':'Tunisian full stitch','thdc':'Tunisian half double crochet',
    'tks':'Tunisian knit stitch','tps':'Tunisian purl stitch','trs':'Tunisian reverse stitch',
    'tsc':'Tunisian single crochet','tss':'Tunisian simple stitch','tslst':'Tunisian slip stitch',
    'ttr':'Tunisian treble crochet','ttw':'Tunisian twisted',
}
KNITTING_TERMS={
    'BO':'bind off','CO':'cast on','cn':'cable needle','dpn':'double-pointed needles',
    'k':'knit','p':'purl','k1B':'knit into the stitch in the row below',
    'kfb':'knit into front and back of one stitch','pfb':'purl into front and back of one stitch',
    'k2tog':'knit two stitches together','p2tog':'purl two stitches together',
    'kwise':'knitwise','pwise':'purlwise','LH':'left hand','RH':'right hand',
    'psso':'pass slipped stitch over','p2sso':'pass two slipped stitches over',
    'St st':'stockinette stitch','rev St st':'reverse stockinette stitch',
    'tbl':'through back loop','tfl':'through front loop','w&t':'wrap and turn',
    'wyib':'with yarn in back','wyif':'with yarn in front','yb':'yarn back',
    'yfwd/yf':'yarn forward','yo':'yarn over','yon':'yarn over needle','yrn':'yarn round needle',
    'inc':'increase (method as defined in the pattern)','dec':'decrease (method as defined in the pattern)',
}


def reference(settings,*,version=2):
    if type(version) is not int or version not in (1,2):raise proposals.Invalid()
    craft=settings.get('craft')
    if version==1:
        if craft!='crochet':return None
        return {'schema':'stitch-reading-guidance/1','terminology':settings.get('terminology'),'rules':list(RULES)}
    if craft not in ('crochet','knitting'):return None
    groups={'common':COMMON_TERMS,'measurements':MEASUREMENTS}
    if craft=='crochet':groups.update(crochet_us=CROCHET_TERMS,tunisian=TUNISIAN_TERMS)
    else:groups['knitting']=KNITTING_TERMS
    rules=(*RULES,*COMMON_RULES,*CROCHET_RULES) if craft=='crochet' else (*COMMON_RULES,*KNITTING_RULES)
    return {'schema':'stitch-reading-guidance/2','craft':craft,'terminology':settings.get('terminology'),
        'rules':list(rules),'glossary':{name:dict(terms) for name,terms in groups.items()}}


def _checked(payload):
    guide=payload['input']['reading_guidance']
    if not isinstance(guide,dict):raise proposals.Invalid()
    schema=guide.get('schema')
    if not isinstance(schema,str):raise proposals.Invalid()
    version={'stitch-reading-guidance/1':1,'stitch-reading-guidance/2':2}.get(schema)
    if version is None or guide!=reference(payload['input'].get('settings',{}),version=version):raise proposals.Invalid()
    return guide


def attach(payload,*,version=2):
    if 'reading_guidance' in payload['input']:
        _checked(payload)
        return payload
    guide=reference(payload['input']['settings'],version=version)
    return {**payload,'input':{**payload['input'],'reading_guidance':guide}} if guide else payload


def system(payload):
    if 'reading_guidance' not in payload['input']:return payload['system']
    guide=_checked(payload)
    if guide['schema']=='stitch-reading-guidance/1':
        return payload['system']+'\nCrochet pattern interpretation rules (stitch-reading-guidance/1):\n'+'\n'.join(RULES)
    glossary='\n'.join(name+':\n'+'; '.join(term+': '+meaning for term,meaning in terms.items())
        for name,terms in guide['glossary'].items())
    return payload['system']+'\nPattern interpretation rules (stitch-reading-guidance/2):\n'+'\n'.join(guide['rules'])+'\nGlossary (pattern definitions take priority):\n'+glossary
