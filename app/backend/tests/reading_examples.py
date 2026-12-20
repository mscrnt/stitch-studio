"""Invented written patterns for reading them in a project (ADR-031, ST-101C1): steps that a size works no times, and
corrections in every shape of clause that the reader must say again. No real pattern, designer or publication.

The approved documents made from them are in fixtures/native/<name>.stitch-native.json, and what the reader says for each
corrected clause in fixtures/native/corrected-clauses.json: app/frontend/src/projects/nativeNav.test.mjs reads both, and
test_reading.py checks that they are what the server makes and that the grammar reads those words back as the same clauses.
Run as a script to write them again: python tests/reading_examples.py (from app/backend, PYTHONPATH=.).
"""
import hashlib
import json
from pathlib import Path

import native_fixtures as nf
from app.native import document

EXAMPLES = Path(__file__).resolve().parent / "fixtures" / "native"

EACH_SPACE = """# Invented Shell Study

US terms.
Magic ring.
Round 1: [2 dc(tr), ch 2, 3 dc(tr)] in each 2chsp around (30 sts).
"""


def each_space():
    from app.native import crochet_groups
    source=nf.manifest_of(EACH_SPACE);info=nf.info_of(source)
    built=document.derive(source,info,document.empty_review('crochet','en','us',profile=crochet_groups.PROFILE))
    document.validate(built,source,info)
    return built

# A reference and an inner repeat that one size works no times, and a row of repeats that make nothing at all.
ZERO = """# Invented Slate Scarf

Sizes: S (M)

## Body
Cast on 4 (6) sts.
Row 1: k4 (6).
Rep row 1 0 more times.
Row 2: p4 (6).
Rep rows 1-2 0 (2) more times.
Row 3: k1, [k1, p1] 0 (2) times, k to end.
Row 4: [[[k1] 0 times] 100 times] 100 times, k to end.
Row 5: purl.
"""

# Corrections in knitting: 'to last', 'to end', per size, every kind of repeat; a range and references to corrected rows.
CORRECTED = """# Invented Reed Cowl

Sizes: S (M)
US terms.

## Body
Cast on 20 (24) sts.
Row 1: k20 (24).
Row 2: purl.
Rows 3-4: Rep rows 1-2.
Row 5: k20 (24).
Row 6: purl.
Row 7: k20 (24).
Row 8: p18 (22).
Rows 9-11: k1, m1, k to end (21 (25) sts).
Rep rows 9-10 1 more times.
Row 14: p23 (27).
"""
CORRECTED_FIXES = [
    ("Row 1: k20 (24).", "Row 1: k to last 2 sts, p2."),
    ("Row 2: purl.", "Row 2: [k1, p1] to end."),
    ("Row 5: k20 (24).", "Row 5: k2, [k2tog, yo] 8 (10) times, k2 (20 (24) sts)."),
    ("Row 6: purl.", "Row 6: [p2, k2] 3 (4) more times, p4."),
    ("Row 7: k20 (24).", "Row 7: knit 2, [p1, sl 1] to last 4 sts, k2tog 2 times (18 (22) sts)."),
    ("Row 14: p23 (27).", "Row 14: purl to end."),
]

# Corrections in US crochet: the chain from the hook, turning chains that count and do not, 'into', skips and groups.
CORRECTED_US = """# Invented Pebble Pouch

US terms.
Ch 5.
Row 1: sc in 2nd ch from hook and in each ch across (4 sts).
Row 2: ch 1, turn, sc in each st across (4 sts).
Row 3: ch 1, turn, sc in each st across (4 sts).
Row 4: ch 1, turn, 2 sc in next st (2 sts).
Row 5: ch 1, turn, sc in each st across (2 sts).
Row 6: ch 1, turn, sc in each st across (4 sts).
"""
CORRECTED_US_FIXES = [
    ("Row 1: sc in 2nd ch from hook and in each ch across (4 sts).", "Row 1: sc in 3rd ch from hook and in each ch across (3 sts)."),
    ("Row 2: ch 1, turn, sc in each st across (4 sts).", "Row 2: ch 1, (does not count as a st), turn, 3 sc in next st, sc in next 2 sts (5 sts)."),
    ("Row 3: ch 1, turn, sc in each st across (4 sts).", "Row 3: ch 2, (counts as a st), turn, sc2tog, sc in next st (4 sts)."),
    ("Row 4: ch 1, turn, 2 sc in next st (2 sts).", "Row 4: ch 1, turn, sk 1, sc in next st, inc, sc in next st (4 sts)."),
    ("Row 5: ch 1, turn, sc in each st across (2 sts).", "Row 5: ch 2, turn, [sc in next st] 4 times (4 sts)."),
]

# Corrections in UK crochet, in rounds: the names stay the author's ('dc'), a ring, 'into' within a repeat, 'to last'.
CORRECTED_UK = """# Invented Tide Mat

UK terms.
Magic ring.
Rnd 1: 6 dc in magic ring (6 sts).
Rnd 2: dc in each st around (6 sts).
Rnd 3: [dc, htr] 3 times (6 sts).
Rnd 4: htr in each st around (7 sts).
"""
CORRECTED_UK_FIXES = [
    ("Rnd 1: 6 dc in magic ring (6 sts).", "Rnd 1: 8 dc in ring (8 sts)."),
    ("Rnd 2: dc in each st around (6 sts).", "Rnd 2: [dc in next st, 2 htr in next st] 4 times (12 sts)."),
    ("Rnd 3: [dc, htr] 3 times (6 sts).", "Rnd 3: [htr2tog] to last 2 sts, 2 dc (7 sts)."),
    ("Rnd 4: htr in each st around (7 sts).", "Rnd 4: dc in each st around (7 sts)."),
]

# One pattern corrected twice, the same but for 'next' and 'same' stitch, in a row of several clauses and in a repeat.
# What is read keeps no difference between them, so the reader must not say either: it defers to the corrected words.
PLACEMENT = """# Invented Pebble Strip

US terms.
Ch 4.
Row 1: sc in 2nd ch from hook and in each ch across (3 sts).
Row 2: ch 1, turn, sc in each st across (3 sts).
Row 3: ch 1, turn, sc in each st across (3 sts).
"""
PLACEMENT_FIXES = {
    word: [("Row 2: ch 1, turn, sc in each st across (3 sts).", f"Row 2: ch 1, turn, 3 sc in {word} st, sc in next 2 sts (5 sts)."),
           ("Row 3: ch 1, turn, sc in each st across (3 sts).", f"Row 3: ch 1, turn, [sc in next st, 2 sc in {word} st] 2 times, sc in next st (7 sts).")]
    for word in ("next", "same")
}

EXAMPLES_MADE = {
    "zero": (ZERO, "knitting", "unknown", []),
    "corrected": (CORRECTED, "knitting", "us", CORRECTED_FIXES),
    "corrected-us": (CORRECTED_US, "crochet", "us", CORRECTED_US_FIXES),
    "corrected-uk": (CORRECTED_UK, "crochet", "uk", CORRECTED_UK_FIXES),
    "placement-next": (PLACEMENT, "crochet", "us", PLACEMENT_FIXES["next"]),
    "placement-same": (PLACEMENT, "crochet", "us", PLACEMENT_FIXES["same"]),
}


def review_of(source: dict, craft: str, terms: str, fixes) -> dict:
    """A review that corrects each statement as a person would: the statement found in its region, with the hash of its words."""
    review = document.empty_review(craft, "en", terms)
    for number, (old, new) in enumerate(fixes, 1):
        region = next(r for page in source["pages"] for r in page["regions"] if old in r["text"])
        review["corrections"].append({"id": f"c{number}", "target": f"{region['id']}:{region['text'].index(old)}",
                                      "target_sha256": hashlib.sha256(old.encode()).hexdigest(), "text": new,
                                      "reason": "Invented correction for the reader"})
    return review


def made(name: str) -> dict:
    text, craft, terms, fixes = EXAMPLES_MADE[name]
    source = nf.manifest_of(text)
    built = document.derive(source, nf.info_of(source), review_of(source, craft, terms, fixes))
    document.validate(built, source, nf.info_of(source))
    assert built["summary"]["approvable"], (name, built["diagnostics"])
    return built


def loop_work() -> dict:
    from app.native import crochet_loops
    fixes=[('Row 2: Work this row through the back loops only (8 (12) sts).','Row 2: sc(dc) blo to end (8 (12) sts).'),
           ('Row 3: Work half in front loops, then half in back loops (8 (12) sts).','Row 3: 4 (6) sc(dc) flo, 4 (6) sc(dc) blo (8 (12) sts).')]
    text=nf.LOOP_WORK.replace(fixes[0][1],fixes[0][0]).replace(fixes[1][1],fixes[1][0])
    source=nf.manifest_of(text);info=nf.info_of(source)
    review=review_of(source,'crochet','us',fixes);review['profile']=crochet_loops.PROFILE
    built=document.derive(source,info,review);document.validate(built,source,info)
    assert built['summary']['approvable'],built['diagnostics']
    return built


REFERENCE_NOTES = ('# Invented Reed Swatch\n\nFinished width 80 (90) cm.\n\nCast on 4 sts.\nRow 1: k4 (4 sts).\n\n'
                   'This sample uses a smooth yarn so the stitches are easier to see.\n\nRow 2: p4 (4 sts).\n')


def reference_notes() -> dict:
    source=nf.manifest_of(REFERENCE_NOTES);info=nf.info_of(source)
    review=document.empty_review('knitting','en','unknown',profile='community-en/8')
    draft=document.derive(source,info,review)
    for item in (i for s in draft['sections'] for i in s['items'] if i['type']=='prose'):
        review['classifications'].append({'id':f'r{len(review["classifications"])}','target':item['id'],
            'target_sha256':document._sha(item['text']),'as':'reference','reason':None,'note':'Keep this exact reference note.'})
    built=document.derive(source,info,review);document.validate(built,source,info)
    assert built['summary']['approvable'],built['diagnostics']
    return built


def section_headings() -> dict:
    text='Cast on 4 sts.\nRow 1: k4 (4 sts).\nRepeated source notice.\nSHOULDER STRIP\nRow 1: p4 (4 sts).\nFooter kept only in the source.\n'
    source=nf.manifest_of(text);info=nf.info_of(source)
    review=document.empty_review('knitting','en','unknown',profile='community-en/9')
    draft=document.derive(source,info,review)
    item=next(i for s in draft['sections'] for i in s['items'] if i.get('heading_candidate'))
    review['classifications'].append({'id':'phase','target':item['id'],'target_sha256':document._sha(item['text']),
        'as':'heading','reason':None,'note':'The source begins a separate part here.'})
    for item in (i for s in draft['sections'] for i in s['items'] if i['type']=='prose' and not i.get('heading_candidate')):
        review['classifications'].append({'id':f'left-out-{len(review["classifications"])}','target':item['id'],'target_sha256':document._sha(item['text']),
            'as':'excluded','reason':'page_furniture','note':'This notice belongs only in the original source.'})
    built=document.derive(source,info,review);document.validate(built,source,info)
    assert built['summary']['approvable'],built['diagnostics']
    return built


def source_roles() -> dict:
    from app.native import roles
    text=('## Stitch Abbreviations\n\n• K Knit\n\n• Rep Repeat\n\n## Supplies\n\n'
          '• Yarn: smooth wool for practising.\n\nUsing a larger hook is intentional. It helps reduce curling.\n\n'
          '• Cast on 4 sts.\n\n## Row 1: k4 (4 sts).\n\n### Bind Off\n\nBind off 4 sts.')
    source=nf.manifest_of(text);info=nf.info_of(source)
    review=document.empty_review('knitting','en','unknown',profile=roles.PROFILE)
    before=document.derive(source,info,review)
    for item in (n for s in before['sections'] for n in s['items'] if n['type']=='prose'):
        kind='heading' if roles.heading_candidate(item['text']) else 'reference' if roles.reference(item['text'],'Stitch Abbreviations') else 'work'
        review['classifications'].append({'id':f'role-{len(review["classifications"])}','target':item['id'],
            'target_sha256':document._sha(item['text']),'as':kind,'reason':None,'note':'Checked this role against the source.'})
    after=document.derive(source,info,review);document.validate(after,source,info)
    assert after['summary']['approvable'],after['diagnostics']
    return after


def reference_figures() -> dict:
    from app.extraction import manifest
    from app.native import figures
    from test_native_figures import image_bytes
    source=nf.manifest_of('Cast on 4 sts.\nRow 1: k4 (4 sts).')
    source['kind']='pdf';source['pages'][0]['diagnostics'].append({'code':'graphics_not_interpreted'})
    source['extractor']['settings_sha256']=manifest.settings_sha256('pdf',source['extractor']['version'])
    info=nf.info_of(source);info['media_type']='application/pdf';info['figures']={}
    review=document.empty_review('knitting','en','unknown',profile='community-en/10')
    for index,colour in enumerate(('red','blue')):
        entry={'id':f'drawing-{index+1}','page':1,'crop':[.1,.2,.9,.8],'caption':f'Invented assembly drawing {index+1}',
               'file_sha256':info['file_sha256'],'note':'Private source check.'}
        review['figures'].append(entry);info['figures'][entry['id']]=figures.record(entry,figures.png_record(image_bytes(colour)))
    review['pages'].append({'id':'graphics','page':1,'decision':'graphics_schematic','note':'Checked the supporting diagrams.'})
    built=document.derive(source,info,review);document.validate(built,source,info)
    assert built['summary']['approvable'],built['diagnostics']
    return built


def as_written() -> dict:
    text = ('# Invented Alder Vest\nSizes: S (M)\nCast on 8 (10) sts.\n'
            'Row 1: k8 (10) (8 (10) sts).\n'
            'Work in the established stitch pattern until the piece measures 20 (24) cm.\n'
            'Row 2: k2, place the remaining stitches on a holder (6 (8) sts).\n')
    source=nf.manifest_of(text);info=nf.info_of(source)
    review=document.empty_review('knitting','en','us',profile='community-en/7')
    draft=document.derive(source,info,review)
    stack=[i for s in draft['sections'] for i in s['items']]
    while stack:
        item=stack.pop();stack.extend(item.get('clauses',[])+item.get('body',[]))
        if item['type'] in ('prose','unknown'):
            review['classifications'].append({'id':f'w{len(review["classifications"])}','target':item['id'],
                'target_sha256':document._sha(item['text']),'as':'work','reason':None,'note':'Keep the original work; no count calculation.'})
    built=document.derive(source,info,review);document.validate(built,source,info)
    assert built['summary']['approvable'],built['diagnostics']
    return built


def foundations() -> dict:
    text=('Sizes: S (M)\nUS terms.\nCh 2.\n'
          'Round 1: make six (eight) single crochet stitches in the second chain from the hook (6 (8) sts).\n'
          'Round 2: double the stitches by working two single crochets in every stitch (12 (16) sts).\n')
    source=nf.manifest_of(text);info=nf.info_of(source)
    review=document.empty_review('crochet','en','us',profile='community-en/12')
    before=document.derive(source,info,review)
    corrections=('Round 1: 6 (8) sc in second ch from hook (6 (8) sts).',
                 'Round 2: [2 sc in each st around] (12 (16) sts).')
    for row,words in zip((n for s in before['sections'] for n in s['items'] if n['type']=='row'),corrections):
        region,start=row['id'].split(':')[1:];a=int(start)
        original=next(r['text'] for r in before['source']['regions'] if r['id']==region)
        b=next(b for first,b in document.grammar_of(review).statements(original,'body') if first==a)
        review['corrections'].append({'id':f'working-{row["from"]}','target':f'{region}:{a}',
            'target_sha256':document._sha(original[a:b]),'text':words,'reason':'Retain the same quantity and stitch destination.'})
    made=document.derive(source,info,review);document.validate(made,source,info)
    assert made['summary']['approvable'],made['diagnostics']
    return made


def write() -> None:
    for name in EXAMPLES_MADE:
        (EXAMPLES / f"{name}.stitch-native.json").write_text(json.dumps(made(name), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (EXAMPLES/'each-space.stitch-native.json').write_text(json.dumps(each_space(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    (EXAMPLES/'loop-work.stitch-native.json').write_text(json.dumps(loop_work(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    (EXAMPLES/'as-written.stitch-native.json').write_text(json.dumps(as_written(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    (EXAMPLES/'reference-notes.stitch-native.json').write_text(json.dumps(reference_notes(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    (EXAMPLES/'section-headings.stitch-native.json').write_text(json.dumps(section_headings(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    (EXAMPLES/'reference-figures.stitch-native.json').write_text(json.dumps(reference_figures(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    (EXAMPLES/'source-roles.stitch-native.json').write_text(json.dumps(source_roles(),indent=1,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')


if __name__ == "__main__":
    write()
