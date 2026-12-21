"""Written-pattern drafts (ADR-030, ST-101B): the stitch-native/1 contract and its negative cases, the declared written
subset, the per-size checks and the review rules on invented patterns; the drafts, approval, replay, privacy and cleanup in
a fresh process; and the upgrade from version 17.

Pure tests need nothing but Python; the PDF ones need Poppler and reportlab, which the app's image has."""
import copy
import hashlib
import json
import tempfile
import time
import unittest
import unicodedata
from pathlib import Path

import extraction_fixtures as fx
import native_fixtures as nf
from app.extraction import extract, manifest
from app.native import checks, document, grammar
from test_extraction import RELEASED as RELEASED_16
from test_projects import BACKEND, NEWEST, PRELUDE, StorageCase

RELEASED = {**RELEASED_16, "v0017_extraction": "aa5984dd25885881426602d21da7438d30154841df5446a582fbd9317d55589b"}
NEW = ("native_drafts", "native_draft_versions", "native_requests", "pattern_revision_native")
EXAMPLES = BACKEND / "tests" / "fixtures" / "native"


def derived(text: str, craft="knitting", terms="unknown", review=None, **info):
    source = nf.manifest_of(text)
    known = nf.info_of(source, **info)
    made = document.derive(source, known, review or document.empty_review(craft, "en", terms))
    document.validate(made, source, known)
    return made, source, known


def items(made: dict, kind: str | None = None) -> list[dict]:
    return [item for section in made["sections"] for item in section["items"] if kind is None or item["type"] == kind]


def codes(made: dict, severity: str | None = None) -> list[str]:
    return [d["code"] for d in made["diagnostics"] if severity is None or d["severity"] == severity]


def node(made: dict, node_id: str) -> dict:
    stack = [item for section in made["sections"] for item in section["items"]]
    while stack:
        item = stack.pop()
        if item["id"] == node_id:
            return item
        stack += item.get("clauses", []) + item.get("body", [])
    raise KeyError(node_id)


def statement(made: dict, node_id: str) -> tuple[str, str]:
    """The statement id and original text of a row, setup or prose item, as the grammar cuts it."""
    _kind, region, start = node_id.split(":")
    found = next(r for r in made["source"]["regions"] if r["id"] == region)
    a, b = next((a, b) for a, b in grammar.statements(found["text"], found["kind"]) if a == int(start))
    return f"{region}:{a}", found["text"][a:b]


def invalid(case: unittest.TestCase, made: dict, source: dict, known: dict, change, code: str):
    forged = copy.deepcopy(made)
    change(forged)
    with case.assertRaises(document.Invalid) as raised:
        document.validate(forged, source, known)
    case.assertEqual(raised.exception.code, code, raised.exception.path)


class CommunityProfile(unittest.TestCase):
    def test_multiple_stitches_keep_their_starting_chain_and_each_stitch_counts(self):
        from app.native import crochet_foundations, roles, transfer
        text=('Sizes: S (M)\nUS terms.\nCh 2.\n'
              'Round 1: 6 (8) sc in second ch from hook (6 (8) sts).\n'
              'Round 2: [2 sc in each st around] (12 (16) sts).\n')
        doc,source,info=derived(text,review=document.empty_review('crochet','en','us',profile=crochet_foundations.PROFILE))
        self.assertTrue(doc['summary']['approvable'],doc['diagnostics'])
        first,second=items(doc,'row')
        self.assertEqual([first['computed'],second['computed']],[[6,8],[12,16]])
        self.assertEqual((first['clauses'][0]['n'],first['clauses'][0]['skip'],first['clauses'][0]['into']),
                         ({'n':1},1,{'per_size':[6,8]}))
        self.assertEqual((second['clauses'][0]['n'],second['clauses'][0]['into']),('to_end',{'n':2}))
        passed=transfer.from_approved(doc,{});transfer.validate(passed)
        self.assertEqual(passed['sections'],doc['sections'])
        old,_,_=derived(text,review=document.empty_review('crochet','en','us',profile=roles.PROFILE))
        self.assertGreater(old['summary']['blocking'],0)
        self.assertIn('unresolved_text',codes(old))
        # A different starting chain must still fail its consumption check.
        bad,_,_=derived(text.replace('second ch','third ch'),review=document.empty_review('crochet','en','us',profile=crochet_foundations.PROFILE))
        self.assertIn('consumption_mismatch',codes(bad))
        for words in ('2 sc in second ch from hook and in each ch across', '[2 sc in each st] twice', '2 sc in each two sts'):
            result=crochet_foundations.clauses(words,0,len(words),'crochet')
            self.assertEqual(result[0]['type'],'unknown',words)

    def test_loop_placement_and_hook_position_survive_counts_transfer_and_validation(self):
        from app.native import crochet_loops,passages,transfer
        doc,source,info=derived(nf.LOOP_WORK,review=document.empty_review('crochet','en','us',profile=crochet_loops.PROFILE))
        self.assertTrue(doc['summary']['approvable'],doc['diagnostics'])
        rows=items(doc,'row');self.assertEqual([r['computed'] for r in rows],[[8,12]]*4)
        self.assertEqual(rows[0]['clauses'][0]['skip'],1)
        self.assertEqual(rows[1]['clauses'][0]['loop'],'back')
        self.assertEqual([c['loop'] for c in rows[2]['clauses']],['front','back'])
        self.assertEqual([c['n'] for c in rows[2]['clauses']],[{'per_size':[4,6]}]*2)
        self.assertEqual([c['loop'] for c in rows[3]['clauses'][0]['body']],['back','front'])
        self.assertEqual(doc['summary']['characters']['unresolved'],0)
        passed=transfer.from_approved(doc,{});transfer.validate(passed)
        self.assertEqual(passed['sections'],doc['sections'])
        for words,loop in (('sc in the back loop only across','back'),('4 sc through front loops only','front'),('sc 4 blo','back')):
            op,=crochet_loops.clauses(words,0,len(words),'crochet');self.assertEqual(op.get('loop'),loop,words)
        for words in ('ch 3 blo','sc blo flo','sc blo in next ch-2 space','2 sc in same st blo',
                      'sc in both loops','[3 sc blo, ch 2] in each ch-2 space','2 sc blo to end',
                      '2 sc in second ch from hook and in each ch to end'):
            op,=crochet_loops.clauses(words,0,len(words),'crochet');self.assertEqual(op['type'],'unknown',words)
        for value in (True,None,'both',{},[]):
            invalid(self,doc,source,info,lambda d:items(d,'row')[1]['clauses'][0].update(loop=value),'schema_invalid')
        invalid(self,doc,source,info,lambda d:d['review'].update(profile=passages.PROFILE),'schema_invalid')
        invalid(self,doc,source,info,lambda d:items(d,'row')[1]['clauses'][0].update(ring=True),'schema_invalid')
        invalid(self,doc,source,info,lambda d:items(d,'row')[1]['clauses'][0].pop('loop'),'derived_mismatch')
        older,_,_=derived(nf.LOOP_WORK,review=document.empty_review('crochet','en','us',profile=passages.PROFILE))
        self.assertGreater(older['summary']['blocking'],0)

    def test_wrapped_groups_stay_one_instruction_and_broken_groups_do_not_swallow_the_next_row(self):
        from app.native import passages,crochet_groups,transfer
        crochet='US terms.\nMagic ring.\nRound 1: [2 dc(tr),\nch 2, 3 dc(tr)]\nin each ch-2 space.\nRound 2: 6 sc in ring (6 sts).'
        knit='Sizes: S (M)\nCast on 8 (12) sts.\nRow 1: [k2 (3)\n, p2 (3)]\n2 times (8 (12) sts).\nRow 2: k8 (12) (8 (12) sts).'
        for text,craft in ((crochet,'crochet'),(knit,'knitting')):
            with self.subTest(craft=craft):
                new,source,info=derived(text,review=document.empty_review(craft,'en','us',profile=passages.PROFILE))
                self.assertTrue(new['summary']['approvable'],new['diagnostics'])
                self.assertEqual([row['from'] for row in items(new,'row')],[1,2])
                group=items(new,'row')[0]['clauses'][0];self.assertEqual(group['type'],'repeat')
                self.assertEqual(new['summary']['characters']['unresolved'],0)
                self.assertEqual(sum(a['end']-a['start'] for a in new['accounting']),new['summary']['characters']['total'])
                self.assertEqual(document.encode(new),document.encode(document.derive(source,info,new['review'])))
                transfer.validate(transfer.from_approved(new,{}))
                old,_,_=derived(text,review=document.empty_review(craft,'en','us',profile=crochet_groups.PROFILE))
                self.assertGreater(old['summary']['blocking'],0)
        for broken in ('[k2,\np2','[k2),\np2','[k2,\nunsupported words] 2 times'):
            text='Cast on 4 sts.\nRow 1: '+broken+'\nRow 2: k4 (4 sts).'
            new,_,_=derived(text,review=document.empty_review('knitting','en','us',profile=passages.PROFILE))
            self.assertFalse(new['summary']['approvable'])
            self.assertEqual([r['from'] for r in items(new,'row')],[1,2])
            self.assertEqual(items(new,'row')[-1]['computed'],[4])

    def test_each_space_repeats_the_whole_group_in_order_without_guessing_space_counts(self):
        from app.native import crochet_groups,crochet_joins,transfer
        text='Sizes: S (M)\nUS terms.\nMagic ring.\nRound 1: [2 (3) dc(tr), ch 2, 3 (4) dc(tr)] in each 2chsp around (30 (40) sts).'
        doc,source,info=derived(text,review=document.empty_review('crochet','en','us',profile=crochet_groups.PROFILE))
        self.assertTrue(doc['summary']['approvable'],doc['diagnostics'])
        row,=items(doc,'row');group,=row['clauses'];body=group['body']
        self.assertEqual((group['type'],group['mode'],group['count']),('repeat','to_end',None))
        self.assertEqual([op['name'] for op in body],['dc(tr)','ch','dc(tr)'])
        self.assertEqual([body[0]['into'],body[1]['n'],body[2]['into']],[{'per_size':[2,3]},{'n':2},{'per_size':[3,4]}])
        self.assertEqual([body[0]['target'],body[2]['target']],[{'kind':'space','where':'next','chains':2},{'kind':'space','where':'same','chains':2}])
        self.assertEqual(row['computed'],[None,None]);self.assertEqual(row['stated'],{'per_size':[30,40]})
        self.assertEqual(doc['summary']['characters']['unresolved'],0)
        self.assertEqual(sum(c['end']-c['start'] for c in doc['accounting']),doc['summary']['characters']['total'])
        transfer.validate(transfer.from_approved(doc,{}))
        older,_,_=derived(text,review=document.empty_review('crochet','en','us',profile=crochet_joins.PROFILE))
        self.assertGreater(older['summary']['blocking'],0)
        for words in ('[3 sc, ch 1] into each space','(3 dc(tr), ch 2) in each ch-2 space'):
            group,=crochet_groups.clauses(words,0,len(words),'crochet')
            self.assertEqual(group['type'],'repeat',words)
        for words in ('[3 dc, turn] in each 2chsp','[ch 2] in each space','[dc in next st, ch 2] in each space',
                      '[3 dc, join yarn] in each space','[3 dc, ch 2] in each 2 spaces','[dc to end, ch 2] in each space',
                      '[3 dc, ch 2] in each ch-0 space'):
            found=crochet_groups.clauses(words,0,len(words),'crochet')
            self.assertEqual(found[0]['type'],'unknown',words)

    def test_joins_keep_their_destination_without_assuming_a_stitch_count_or_changing_old_profiles(self):
        from app.native import crochet_joins,crochet_spaces,transfer
        cases=json.loads((EXAMPLES/'join-clauses.json').read_text(encoding='utf-8'))
        for case in cases:
            for text in (case['written'],case['said']):
                clauses=crochet_joins.clauses(text,0,len(text),'crochet');crochet_joins.resolve(clauses,'crochet','us')
                self.assertEqual([{k:v for k,v in c.items() if k!='span'} for c in clauses],[case['op']],text)
                self.assertEqual(crochet_spaces.clauses(text,0,len(text),'crochet')[0]['type'],'unknown')
        text='# Invented Round Joins\n\nUS terms.\nMagic ring.\n'+'\n'.join(f"Round {n}: 4 sc in ring, {case['said']}." for n,case in enumerate(cases,1))
        doc,source,info=derived(text,review=document.empty_review('crochet','en','us',profile=crochet_joins.PROFILE))
        self.assertTrue(doc['summary']['approvable'],doc['diagnostics'])
        self.assertTrue(all(r['computed']==[None] for r in items(doc,'row')))
        self.assertEqual(doc['summary']['characters']['unresolved'],0)
        projected=transfer.from_approved(doc,{})
        transfer.validate(projected)
        self.assertEqual(projected['grammar']['profile'],crochet_joins.PROFILE)
        join=items(doc,'row')[-1]['clauses'][-1]
        for changes in ({'target':{**join['target'],'chains':True}},{'target':{**join['target'],'where':'first_stitch'}},
                        {'n':{'n':2}},{'into':{'n':1}},{'name':'sc'}):
            invalid(self,doc,source,info,lambda d:node(d,join['id']).update(changes),'schema_invalid')
        for words in ('join yarn in corner chsp','join with slst in top of beginning 0 ch','join with slst in top of beginning 100001 ch',
                      'join with slst in first dc','join with slst in top of beginning ch','join with dc'):
            self.assertEqual(crochet_joins.clauses(words,0,len(words),'crochet')[0]['type'],'unknown',words)
        self.assertNotIn('target',crochet_joins.clauses('slst in next st',0,len('slst in next st'),'crochet')[0])

    def test_spaces_keep_their_destinations_and_never_consume_stitch_counts(self):
        from app.native import crochet_spaces
        cases = json.loads((BACKEND / 'tests/fixtures/native/space-clauses.json').read_text(encoding='utf-8'))
        for case in cases:
            for words in (case['written'], case['said']):
                clauses = crochet_spaces.clauses(words, 0, len(words), 'crochet')
                crochet_spaces.resolve(clauses, 'crochet', 'us')
                self.assertEqual([{k:v for k,v in c.items() if k != 'span'} for c in clauses], [case['op']], words)
        text = '# Invented Space Swatch\n\nUS terms.\n' + '\n'.join(f"Round {n}: {case['written']}." for n,case in enumerate(cases, 1))
        review = document.empty_review('crochet', 'en', 'us', profile='community-en/2')
        doc, source, info = derived(text, review=review)
        document.validate(doc, source, info)
        rows = [item for section in doc['sections'] for item in section['items'] if item['type']=='row']
        self.assertEqual(len(rows), len(cases))
        self.assertTrue(doc['summary']['approvable'], doc['diagnostics'])
        self.assertTrue(all(row['computed'] == [None] for row in rows))
        self.assertEqual(doc['summary']['characters']['unresolved'], 0)
        invalid(self, doc, source, info, lambda d: node(d, rows[0]['clauses'][0]['id'])['target'].update(where='somewhere'), 'schema_invalid')
        invalid(self, doc, source, info, lambda d: node(d, rows[0]['clauses'][0]['id'])['target'].update(chains=True), 'schema_invalid')
        for words in ('dc in next ch-0 space', 'dc in same 3 spaces', 'dc in each 2 spaces', '3 dc on the edge', '(3 dc, ch 2) in next space'):
            clauses = crochet_spaces.clauses(words, 0, len(words), 'crochet')
            self.assertTrue(any(c['type']=='unknown' for c in clauses), words)

    def test_ordinal_rows_paired_terms_and_a_size_header_keep_their_source_and_counts(self):
        review = document.empty_review('crochet', 'en', 'unknown', profile='community-en/1')
        doc, source, info = derived(nf.COMMUNITY, 'crochet', review=review)
        self.assertTrue(doc['summary']['approvable'], doc['diagnostics'])
        self.assertEqual([s['label'] for s in doc['sizes']['labels']], ['XS', 'S', 'M', 'L', '2XL'])
        rows = items(doc, 'row')
        self.assertEqual([(r['from'], r['unit'], r['computed']) for r in rows],
                         [(1, 'round', [6]*5), (2, 'round', [12]*5), (3, 'round', [12]*5)])
        self.assertEqual(rows[0]['clauses'][0]['name'], 'dc(tr)')
        self.assertEqual(rows[0]['clauses'][0]['stitch'], 'dc')
        ref, zero = items(doc, 'ref')
        self.assertEqual((ref['unit'], ref['rows']['unit'], ref['computed']), ('round', 'round', [12]*5))
        from app.native.places import Document
        reader = Document('0'*64, doc)
        self.assertEqual(reader.length(ref, 0), (1, True))
        self.assertEqual(reader.length(zero, 0), (0, True))
        self.assertEqual(doc['summary']['characters']['unresolved'], 0)
        self.assertEqual(doc['review']['profile'], 'community-en/1')
        from app.native import community
        note = 'ch 3 (counts as 1 dc(tr) here and throughout)'
        [chain] = community.clauses(note, 0, len(note), 'crochet')
        self.assertEqual((chain['type'], chain['stitch'], chain['turning'], chain['span']), ('op', 'turning-ch', 'counts', (0, len(note))))
        [wrong] = community.clauses('sc(tr)', 0, len('sc(tr)'), 'crochet')
        self.assertEqual(wrong['type'], 'unknown')
        for unsupported in ('future-profile', [], {}, True, None):
            invalid(self, doc, source, info, lambda d: d['review'].update(profile=unsupported), 'grammar_unsupported')

    def test_an_ambiguous_sizes_column_is_not_a_list_of_sizes_or_a_license_to_skip_instructions(self):
        text = ('Sizes\n\nTo fit\n\nM\n\n32 36 40\n\nGOOD TO KNOW\n\nCast on 4 sts.\n1st row: k4 (4 sts).\n\n11st row: k4.'
                '\n\nSLEEVE ROWS\nKeep this construction instruction unresolved.\n1st row: k4 (4 sts).')
        doc, _, _ = derived(text, review=document.empty_review('knitting', 'en', 'unknown', profile='community-en/1'))
        self.assertFalse(doc['sizes']['declared'])
        self.assertNotIn('sizes_conflict', codes(doc))
        self.assertFalse(doc['summary']['approvable'])
        self.assertEqual(len(items(doc, 'setup')), 1)
        self.assertEqual([r['from'] for r in items(doc, 'row')], [1, 1])
        self.assertNotIn('row_overlap', codes(doc))
        self.assertTrue(any(s['title'] == 'SLEEVE ROWS' and any(n['type'] == 'row' for n in s['items']) for s in doc['sections']))
        self.assertTrue(any('To fit' in p['text'] for p in items(doc, 'prose')))
        self.assertTrue(any('11st row' in p['text'] for p in items(doc, 'prose')))
        from app.native import community
        self.assertEqual(community.classify('Join the two pieces.', 'heading', None)['type'], 'prose')
        self.assertEqual(community.classify('THE SLEEVE IS WORKED IN ROWS', 'heading', None)['type'], 'prose')

    def test_existing_classic_bytes_stay_the_same(self):
        doc, _, _ = derived(nf.ROUNDS, 'crochet')
        self.assertEqual(hashlib.sha256(document.encode(doc)).hexdigest(),
                         'c88cc85ed67c398b097cb8946b7e0618b6a628f8ff9f3da13e2365aed045cb02')


class Contract(unittest.TestCase):
    """stitch-native/1 is exact: what derive() makes validates, and nothing else does."""

    def test_every_fixture_makes_a_valid_deterministic_document(self):
        for name in ("KNIT", "CROCHET_UK", "CROCHET_UNDECLARED", "ROUNDS", "PROBLEMS", "UNICODE"):
            craft = "crochet" if name in ("CROCHET_UK", "CROCHET_UNDECLARED", "ROUNDS") else "knitting"
            made, source, known = derived(getattr(nf, name), craft)
            again = document.derive(source, known, made["review"])
            self.assertEqual(document.encode(again), document.encode(made), name)
            text = json.dumps(made)
            for private in ("recipe-1", "revision-1", "asset-1", "extraction-1", "invented.md"):   # ids and names stay in the private envelope
                self.assertNotIn(private, text, name)

    def test_the_shipped_examples_hold(self):
        source = json.loads((EXAMPLES / "rounds.stitch-source.json").read_text(encoding="utf-8"))
        known = json.loads((EXAMPLES / "rounds.info.json").read_text(encoding="utf-8"))
        valid = json.loads((EXAMPLES / "rounds.stitch-native.json").read_text(encoding="utf-8"))
        document.validate(valid, source, known)
        self.assertTrue(valid["summary"]["approvable"])
        for case in json.loads((EXAMPLES / "invalid.json").read_text(encoding="utf-8")):
            forged = copy.deepcopy(valid)
            target = forged
            *path, last = case["pointer"]
            for step in path:
                target = target[step]
            if case.get("delete"):
                del target[last]
            else:
                target[last] = case["value"]
            with self.assertRaises(document.Invalid, msg=case["name"]) as raised:
                document.validate(forged, source, known)
            self.assertEqual(raised.exception.code, case["code"], case["name"])

    def test_unknown_or_malformed_fields_are_refused_everywhere(self):
        made, source, known = derived(nf.KNIT)   # with diagnostics, so that leaving one out is a change
        self.assertTrue(made["diagnostics"])
        op = next(c for item in items(made, "row") for c in item["clauses"] if c["type"] == "op")
        row = items(made, "row")[0]
        cases = {
            "extra top-level field": (lambda d: d.__setitem__("chart", {}), "schema_invalid"),
            "extra field in an op": (lambda d: node(d, op["id"]).__setitem__("program", "x"), "schema_invalid"),
            "a boolean for a number": (lambda d: node(d, row["id"]).__setitem__("from", True), "schema_invalid"),
            "a float count": (lambda d: node(d, row["id"]).__setitem__("stated", {"n": 6.0}), "schema_invalid"),
            "an unknown stitch": (lambda d: node(d, op["id"]).__setitem__("stitch", "magic"), "schema_invalid"),
            "an unknown disposition": (lambda d: d["accounting"][0].__setitem__("disposition", "maybe"), "schema_invalid"),
            "another schema": (lambda d: d.__setitem__("version", 2), "schema_invalid"),
            "changed conventions": (lambda d: d["conventions"].__setitem__("offsets", "utf16"), "schema_invalid"),
            "a diagnostic left out": (lambda d: d.__setitem__("diagnostics", []), "derived_mismatch"),
            "a changed count": (lambda d: node(d, row["id"]).__setitem__("computed", [7] * 6), "derived_mismatch"),
            "a greener summary": (lambda d: d["summary"].update(blocking=0, approvable=True), "derived_mismatch"),
            "a review entry with an extra field": (lambda d: d["review"]["settings"].__setitem__("model", "x"), "schema_invalid"),
        }
        for name, (change, code) in cases.items():
            with self.subTest(name):
                invalid(self, made, source, known, change, code)

    def test_every_character_of_every_region_is_accounted_for_once(self):
        made, source, known = derived(nf.KNIT)
        for region in made["source"]["regions"]:
            entries = [e for e in made["accounting"] if e["region"] == region["id"]]
            self.assertEqual(sum(e["end"] - e["start"] for e in entries), region["length"], region["id"])
            self.assertEqual([(a["end"], b["start"]) for a, b in zip(entries, entries[1:])], [(a["end"], a["end"]) for a in entries[:-1]])
        totals = made["summary"]["characters"]
        self.assertEqual(totals["total"], sum(r["length"] for r in made["source"]["regions"]))

    def test_forged_coverage_is_refused(self):
        made, source, known = derived(nf.KNIT)
        row = items(made, "row")[0]
        region = row["id"].split(":")[1]

        def one_character(d):   # the whole region claimed by one represented character
            entries = [e for e in d["accounting"] if e["region"] == region]
            first = d["accounting"].index(entries[0])
            d["accounting"][first:first + len(entries)] = [{"region": region, "start": 0, "end": 1, "disposition": "represented", "node": row["id"]}]

        def suffix_dropped(d):   # the end of the region simply left out
            last = max(i for i, e in enumerate(d["accounting"]) if e["region"] == region)
            del d["accounting"][last]

        def excluded_instructions(d):   # instructions called whitespace
            entry = next(e for e in d["accounting"] if e["region"] == region and e["disposition"] == "represented")
            entry.pop("node")
            entry.update(disposition="excluded", reason="whitespace")

        def unresolved_called_represented(d):
            entry = next(e for e in d["accounting"] if e["disposition"] == "unresolved")
            entry["disposition"] = "represented"

        def stretched_span(d):   # a node claiming more than its text
            span = node(d, row["id"])["source"][0]
            span[1] += 1

        def forged_source(d):
            d["source"]["file_sha256"] = "0" * 64

        def forged_region_text(d):
            d["source"]["regions"][0]["text"] = "Row 1: k2."

        def size_left_out(d):
            d["sizes"]["labels"].pop()

        for change, code in ((one_character, "coverage_unlinked"), (suffix_dropped, "coverage_gap"), (excluded_instructions, "coverage_exclusion"),
                             (unresolved_called_represented, "coverage_unlinked"), (stretched_span, "coverage_unlinked"), (forged_source, "source_mismatch"),
                             (forged_region_text, "source_mismatch"), (size_left_out, "schema_invalid")):
            with self.subTest(change.__name__):
                invalid(self, made, source, known, change, code)

    def test_offsets_are_code_points_and_never_split_a_combining_mark(self):
        made, source, known = derived(nf.UNICODE)
        regions = {r["id"]: r["text"] for r in made["source"]["regions"]}
        for entry in made["accounting"]:
            text = regions[entry["region"]]
            for at in (entry["start"], entry["end"]):
                self.assertFalse(at < len(text) and unicodedata.category(text[at]).startswith("M"), entry)
        prose = [item for item in items(made, "prose") if "café" in item["text"]]
        self.assertEqual(len(prose), 1)
        [(region, start, end)] = [(made_region, *span) for made_region in [prose[0]["id"].split(":")[1]] for span in prose[0]["source"]]
        self.assertEqual(regions[region][start:end], prose[0]["text"])
        self.assertIn("👩🏽‍🦰", prose[0]["text"])
        combining = nf.manifest_of("Row 1: k2́, p2.\n")
        known = nf.info_of(combining)
        made = document.derive(combining, known, document.empty_review("knitting", "en", "us"))
        document.validate(made, combining, known)
        vectors = json.loads((EXAMPLES / "offsets.json").read_text(encoding="utf-8"))
        for vector in vectors:   # the same vectors are read by the browser code with Array.from
            self.assertEqual(vector["text"][vector["start"]:vector["end"]], vector["expected"])


class Grammar(unittest.TestCase):
    """The declared subset: what it reads, and that it reads nothing half."""

    def test_statements_start_where_top_level_nodes_start(self):
        # The browser finds the statement to correct from node ids alone (native.ts statementOf): this is what it relies on.
        for name in ("KNIT", "CROCHET_UK", "CROCHET_UNDECLARED", "ROUNDS", "PROBLEMS", "UNICODE"):
            made, _s, _k = derived(getattr(nf, name), "crochet" if name in ("CROCHET_UK", "CROCHET_UNDECLARED", "ROUNDS") else "knitting")
            ids = [s["id"] for s in made["sections"]] + [n["id"] for n in items(made)]
            starts = {(i.split(":")[1], int(i.split(":")[2])) for i in ids if i.count(":") == 2}
            cut = {(r["id"], a) for r in made["source"]["regions"] for a, _b in grammar.statements(r["text"], r["kind"])}
            self.assertEqual(starts, cut, name)

    def test_six_sizes_metadata_and_per_size_counts_are_kept(self):
        made, _s, _k = derived(nf.KNIT)
        self.assertEqual([label["label"] for label in made["sizes"]["labels"]], ["XS", "S", "M", "L", "XL", "2XL"])
        yarn = next(item for item in items(made, "meta") if item["field"] == "yarn")
        self.assertEqual(yarn["per_size"], {"per_size": [4, 5, 5, 6, 7, 8]})
        self.assertEqual(next(item for item in items(made, "meta") if item["field"] == "needles")["per_size"], None)   # only where stated
        self.assertEqual(made["settings"]["terminology"], "us")
        self.assertEqual(made["settings"]["terminology_from"], "source")
        setup = items(made, "setup")[0]
        self.assertEqual(setup["computed"], [72, 80, 88, 96, 104, 112])

    def test_a_count_that_differs_for_one_size_is_reported_and_never_repaired(self):
        made, _s, _k = derived(nf.KNIT)
        row7 = next(item for item in items(made, "row") if item["from"] == 7)
        self.assertEqual(row7["stated"], {"per_size": [69, 77, 85, 93, 100, 109]})   # as the author wrote it
        self.assertEqual(row7["computed"], [69, 77, 85, 93, 101, 109])
        [mismatch] = [d for d in made["diagnostics"] if d["code"] == "count_mismatch"]
        self.assertEqual((mismatch["size"], mismatch["values"], mismatch["severity"]), (4, {"stated": 100, "computed": 101}, "blocking"))

    def test_repeats_more_times_ranges_and_references(self):
        made, _s, _k = derived(nf.KNIT)
        refs = items(made, "ref")
        self.assertEqual((refs[0]["from"], refs[0]["to"], refs[0]["rows"], refs[0]["computed"]), (3, 6, {"from": 1, "to": 2, "unit": "row"}, [72, 80, 88, 96, 104, 112]))
        # Rows 7-8 decrease 3 stitches; '1 more times' works them once more: 3 fewer again (from the stated XL count of 100)
        self.assertEqual((refs[1]["mode"], refs[1]["computed"]), ("more_times", [66, 74, 82, 90, 97, 106]))
        times = derived("Cast on 6 sts.\nRow 1: [k1, p1] 3 times (6 sts).\n")[0]
        more = derived("Cast on 6 sts.\nRow 1: *k1, p1; rep from * 2 more times (6 sts).\n")[0]
        wrong = derived("Cast on 6 sts.\nRow 1: *k1, p1; rep from * 3 more times (6 sts).\n")[0]
        self.assertEqual((items(times, "row")[0]["computed"], items(more, "row")[0]["computed"]), ([6], [6]))
        self.assertIn("consumption_mismatch", codes(wrong, "blocking"))   # 3 more times is 4 times: 8 stitches of 6

    def test_rounds_rings_and_nested_brackets(self):
        made, _s, _k = derived(nf.ROUNDS, "crochet")
        self.assertEqual([item["computed"] for item in items(made, "row")], [[6], [12], [18], [24]])
        self.assertEqual(codes(made), [])
        self.assertTrue(made["summary"]["approvable"])

    def test_crochet_terms_are_declared_or_reported(self):
        uk, _s, _k = derived(nf.CROCHET_UK, "crochet")
        self.assertEqual(uk["settings"]["terminology"], "uk")
        ops = [c for item in items(uk, "row") for c in item["clauses"] if c["type"] == "op"]
        self.assertEqual({(c["name"], c["stitch"]) for c in ops}, {("dc", "sc"), ("ch", "turning-ch"), ("turn", "turn")})
        self.assertEqual([item["computed"] for item in items(uk, "row")], [[10], [10]])
        self.assertEqual(items(uk, "ref")[0]["computed"], [10])
        undeclared, _s, _k = derived(nf.CROCHET_UNDECLARED, "crochet")
        self.assertIn("terminology_undeclared", codes(undeclared, "blocking"))
        self.assertIsNone(items(undeclared, "row")[0]["computed"][0])
        conflict, _s, _k = derived(nf.CROCHET_UK, "crochet", terms="us")
        self.assertIn("terminology_conflict", codes(conflict, "blocking"))

    def test_problems_stay_diagnostics(self):
        made, _s, _k = derived(nf.PROBLEMS)
        found = codes(made, "blocking")
        for code in ("repeat_remainder", "size_cardinality", "row_gap", "reference_unresolved", "repeat_count_ambiguous"):
            self.assertIn(code, found)
        remainder = next(d for d in made["diagnostics"] if d["code"] == "repeat_remainder")
        self.assertEqual((remainder["size"], remainder["values"]), (1, {"left": 40, "per_repeat": 6}))   # the adult size only
        self.assertEqual(items(made, "row")[0]["computed"], [30, None])   # unknown, never 0

    def test_nothing_is_half_read(self):
        made, _s, _k = derived("Cast on 8 sts.\nRow 1: k4, then knit as you like to the end (8 sts).\nRow 2: purl.\n")
        row = items(made, "row")[0]
        self.assertEqual([c["type"] for c in row["clauses"]], ["op", "unknown"])
        self.assertEqual(row["clauses"][1]["text"], "then knit as you like to the end")
        self.assertIsNone(row["computed"][0])
        self.assertIn("unresolved_text", codes(made, "blocking"))
        self.assertIn("count_unknown", codes(made, "advisory"))
        finishing, _s, _k = derived(nf.KNIT)
        prose = items(finishing, "prose")
        self.assertEqual((prose[0]["class"], prose[0]["status"]), ("finishing", "unresolved"))
        self.assertTrue(prose[0]["text"].startswith("Sew the side seams"))

    def test_bounds_hold_without_expanding(self):
        started = time.monotonic()
        made, _s, _k = derived("Cast on 4 sts.\nRow 1: k4.\nRep rows 1-1 99999 more times.\n")
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(items(made, "ref")[0]["computed"], [4])
        deep = "Cast on 4 sts.\nRow 1: " + "[" * 6 + "k1" + "] 1 times" * 6 + ", k3.\n"
        nested, _s, _k = derived(deep)
        self.assertIn("unresolved_text", codes(nested))   # deeper than declared: kept as unknown text
        flood = "Cast on 2 sts.\n" + "Rows 1-9999: k2.\n" + "".join(f"Rep rows 1-9999 9999 more times.\n" for _ in range(3))
        limited, _s, _k = derived(flood)
        self.assertIn("evaluation_limit", codes(limited, "blocking"))
        self.assertEqual(checks.BUDGET, 2_000_000)


    def test_metadata_headings_keep_facts_and_never_swallow_instructions(self):
        facts = {"Materials": ["2 skeins of worsted weight yarn", "Stitch markers and a tapestry needle", "- 3 buttons, 15 mm"],
                 "Yarn": ["400 m of DK wool"], "Needles": ["4 mm (US 6) circular needle, 80 cm"], "Hook": ["4 mm hook"],
                 "Gauge": ["22 sts and 30 rows = 10 cm worked in stockinette"], "Notions": ["Fiberfill for stuffing"]}
        for heading, lines in facts.items():
            made, _s, _k = derived(f"# {heading}\n" + "\n".join(lines) + "\n")
            self.assertEqual({i["type"] for i in items(made)}, {"meta"}, heading)   # one statement per paragraph
            self.assertEqual(codes(made, "blocking"), [], heading)
        # Instructions that the subset reads are instructions under any heading: no 'Pattern' heading is needed.
        setup, _s, _k = derived("# Materials\n2 skeins of yarn.\nCast on 8 sts.\nRow 1: k8 (8 sts).\nRep row 1 1 more times.\n")
        self.assertEqual([i["type"] for i in items(setup)], ["meta", "setup", "row", "ref"])
        self.assertEqual((items(setup, "ref")[0]["computed"], codes(setup)), ([8], []))
        chain, _s, _k = derived("# Hook\n4 mm hook\nCh 11.\nRow 1: sc in 2nd ch from hook and in each ch across (10 sts).\n", "crochet", "us")
        self.assertEqual([i["type"] for i in items(chain)], ["meta", "setup", "row"])
        # What it does not read stays unresolved, linked to its source, whole, under every kind of metadata heading.
        for heading in ("Materials", "Yarn", "Needles", "Hook", "Gauge", "Notions"):
            for line in ("Shape the neck as for the front, reversing the shaping.", "Sew the buttons on the left front.",
                         "Knit all pieces with two strands held together.", "Work even until the piece measures 20 cm, then bind off."):
                made, _s, _k = derived(f"# {heading}\n{line}\n")
                [prose] = items(made, "prose")
                self.assertEqual((prose["text"], prose["status"]), (line, "unresolved"), (heading, line))
                self.assertEqual(items(made, "meta"), [], (heading, line))
                self.assertIn("unresolved_text", codes(made, "blocking"))
                self.assertFalse(made["summary"]["approvable"])
                region = made["source"]["regions"][-1]
                covered = sum(e["end"] - e["start"] for e in made["accounting"] if e["region"] == region["id"])
                self.assertEqual(covered, region["length"])   # every character once, nothing lost after the heading

    def test_unlabelled_facts_are_complete_forms_and_everything_else_waits_for_a_person(self):
        # Complete forms, with the endings the subset declares (docs/EXPORT_FORMAT.md).
        facts = {"Gauge": ["20 sts to 10 cm.", "22 sts and 30 rows = 10 cm worked in stockinette", "18 sts and 24 rows to 10 cm (4\") over st st, after blocking.",
                           "14 sc and 16 rows = 10 cm on a 4 mm hook", "30 rnds = 10 cm"],
                 "Materials": ["2 skeins of worsted weight yarn", "Stitch markers and a tapestry needle", "Row counter", "Stitch holder"],
                 "Needles": ["4 mm (US 6) circular needle, 80 cm"], "Notions": ["Fiberfill for stuffing"]}
        for heading, lines in facts.items():
            for line in lines:
                made, _s, _k = derived(f"# {heading}\n{line}\n")
                self.assertEqual([i["type"] for i in items(made)], ["meta"], line)
        # A number, a measure or a material noun inside a sentence is not a fact: the whole line waits, whatever comes first or after.
        refused = {"Gauge": ["After 8 rows, put 4 stitches on a holder.", "At the neck, move 4 stitches to a holder.",
                             "20 sts to 10 cm, measured after washing.", "If you get 22 sts to 10 cm, use 3.5 mm needles.",
                             "20 sts and 28 rows to 10 cm; slip 4 stitches to a holder"],
                   "Materials": ["Hold 2 strands of yarn together throughout.", "2 skeins of yarn, then cast on 8 sts",
                                 "When the piece measures 10 cm, change to 4 mm needles.", "Leave 4 stitches on the holder at the neck."],
                   "Notions": ["Put 4 stitches on a holder.", "2 buttons sewn to the left front"]}
        for heading, lines in refused.items():
            for line in lines:
                made, _s, _k = derived(f"# {heading}\n20 sts to 10 cm.\n{line}\n" if heading == "Gauge" else f"# {heading}\n{line}\n")
                [prose] = items(made, "prose")
                self.assertEqual((prose["text"], prose["status"]), (line, "unresolved"), line)
                self.assertEqual([e["disposition"] for e in made["accounting"] if e.get("node") == prose["id"]], ["unresolved"], line)
                self.assertEqual(made["summary"]["characters"]["unresolved"], len(line), line)
                self.assertIn("unresolved_text", codes(made, "blocking"))
                self.assertFalse(made["summary"]["approvable"], line)

    def test_a_size_without_a_number_blocks_where_working_needs_one(self):
        cases = {"Cast on 4 (-, 8) sts.\nRow 1: knit.\n": [1], "Cast on - (6, 8) sts.\nRow 1: knit.\n": [0],
                 "Cast on 4 (6, -) sts.\nRow 1: knit.\n": [2], "Cast on 4 (6, 8) sts.\nRow 1: [k1, p1] 2 (-, 4) times.\n": [1],
                 "Cast on 4 (6, 8) sts.\nRow 1: knit.\nRep row 1 - (2, -) more times.\n": [0, 2]}
        for body, missing in cases.items():
            made, _s, _k = derived("Sizes: S (M, L)\n" + body)
            found = [d for d in made["diagnostics"] if d["code"] == "size_value_missing"]
            self.assertEqual([d["size"] for d in found], missing, body)
            self.assertTrue(all(d["severity"] == "blocking" and node(made, d["node"]) for d in found), body)
            self.assertFalse(made["summary"]["approvable"], body)
        complete, _s, _k = derived("Sizes: S (M, L)\nCast on 4 (6, 8) sts.\nRow 1: knit (4 (6, 8) sts).\n")
        scalar, _s, _k = derived("Sizes: S (M, L)\nCast on 4 sts.\nRow 1: knit (4 sts).\n")
        for made in (complete, scalar):
            self.assertEqual(codes(made), [])
        # A stated count may leave a size out: the count it cannot compare stays an advisory unknown, never a blocker.
        unstated, _s, _k = derived("Sizes: S (M, L)\nCast on 4 (6, 8) sts.\nRow 1: knit, then knit as you like (4 (-, 8) sts).\n")
        self.assertNotIn("size_value_missing", codes(unstated))
        self.assertIn("count_unknown", codes(unstated, "advisory"))

    def test_row_numbers_start_again_only_at_a_new_part_or_cast_on(self):
        again, _s, _k = derived("Cast on 4 sts.\nRow 1: k4.\nRow 1: p4.\nRow 2: k4.\n")
        self.assertIn("row_overlap", codes(again, "blocking"))
        self.assertFalse(again["summary"]["approvable"])
        ranges, _s, _k = derived("Cast on 4 sts.\nRows 1-4: k4.\nRows 1-4: p4.\n")
        self.assertIn("row_overlap", codes(ranges, "blocking"))
        parts, _s, _k = derived("# Back\nCast on 4 sts.\nRows 1-2: k4.\n# Sleeve\nRow 1: p4.\nRow 2: k4.\n")
        recast, _s, _k = derived("Cast on 4 sts.\nRows 1-2: k4.\nCast on 6 sts.\nRow 1: p6.\nRow 2: k6.\n")
        for made in (parts, recast):
            self.assertNotIn("row_overlap", codes(made))
            self.assertTrue(made["summary"]["approvable"])

    def test_a_reference_works_the_rows_or_rounds_it_names(self):
        rounds, _s, _k = derived("US terms.\nMagic ring.\nRnd 1: 6 sc in magic ring (6 sts).\nRnd 2: inc in each st around (12 sts).\n"
                                 "Rep round 2 1 more times.\n", "crochet")
        [ref] = items(rounds, "ref")
        self.assertEqual((ref["unit"], ref["rows"], ref["computed"]), ("round", {"from": 2, "to": 2, "unit": "round"}, [24]))
        self.assertEqual(codes(rounds), [])
        # Rows and rounds both numbered: each reference works its own.
        both, _s, _k = derived("Cast on 4 sts.\nRow 1: k4.\nRow 2: k1, m1, k to end (5 sts).\nRnd 1: knit.\nRnd 2: k1, m1, k to end (6 sts).\n"
                               "Rep row 2 1 more times.\nRep rnd 2 1 more times.\nRnd 5: rep rnd 1.\n")
        refs = items(both, "ref")
        self.assertEqual([(r["unit"], r["rows"]["unit"], r["computed"]) for r in refs], [("row", "row", [7]), ("round", "round", [8]), ("round", "round", [8])])
        self.assertNotIn("reference_unresolved", codes(both))


class SourceCards(unittest.TestCase):
    def card(self,region,a,b,choice='card',ident='c1',label=None):
        return {'id':ident,'target':f"prose:{region['id']}:{a}",'target_sha256':document._sha(region['text'][a:b]),
            'as':choice,'reason':None,'note':'My private grouping note','span':[a,b],'label':label}

    def test_source_cards_keep_original_ranges_and_need_review_before_working_as_written(self):
        text='Fold the left side to the marker.\nJoin it to the right edge.\nLeave the final opening unsewn.'
        review=document.empty_review('knitting','en','unknown',profile='source-cards/1')
        source=nf.manifest_of(text);info=nf.info_of(source);region=source['pages'][0]['regions'][0]
        cut=region['text'].index('Leave')
        end=cut
        while region['text'][end-1].isspace():end-=1
        review['classifications']=[self.card(region,0,end,label='Join the sides')]
        before=document.derive(source,info,review);document.validate(before,source,info)
        self.assertIn('unresolved_text',codes(before,'blocking'))
        self.assertEqual(items(before)[0]['text'],region['text'][:end])
        self.assertEqual(items(before)[0]['label'],'Join the sides')
        review['classifications'][0]['as']='work'
        after=document.derive(source,info,review);document.validate(after,source,info)
        self.assertEqual(items(after,'work')[0]['text'],region['text'][:end])
        self.assertIn('work_as_written',codes(after));self.assertIn('unresolved_text',codes(after,'blocking'))
        self.assertEqual(after['source'],before['source'])
        self.assertEqual(sum(e['end']-e['start'] for e in after['accounting']),region['length'])
        # A card correction changes only its body; its original span and tail remain.
        review['corrections']=[{'id':'fix','target':f"{region['id']}:0",'target_sha256':document._sha(region['text'][:end]),
            'text':'Join the two side edges, stopping at the marker.','reason':''}]
        corrected=document.derive(source,info,review);document.validate(corrected,source,info)
        self.assertEqual(items(corrected,'work')[0]['text'],review['corrections'][0]['text'])
        self.assertEqual(corrected['source'],after['source'])
        self.assertTrue(any(n['text'].startswith('Leave') for n in items(corrected,'prose')))
        checked=copy.deepcopy(review);checked['corrections']=[];checked['classifications']=[]
        badmath,ms,mi=derived('Cast on 4 sts.\nRow 1: k4 (5 sts).\n\nFold the sides together.',review=checked)
        tail=badmath['source']['regions'][-1]
        checked['classifications']=[self.card(tail,0,tail['length'],'work')]
        self.assertIn('count_mismatch',codes(document.derive(ms,mi,checked),'blocking'),'ungrouped arithmetic is still checked')
        long_text='Fold '+('x'*7995)
        long_source=nf.manifest_of(long_text);long_info=nf.info_of(long_source);long_region=long_source['pages'][0]['regions'][0]
        long_review=document.empty_review('knitting','en','unknown',profile='source-cards/1')
        long_review['classifications']=[self.card(long_region,0,8000,'work')]
        long_doc=document.derive(long_source,long_info,long_review);document.validate(long_doc,long_source,long_info)
        self.assertEqual(items(long_doc,'work')[0]['text'],long_text)

    def test_invalid_card_spans_are_refused_and_legacy_profiles_do_not_gain_grouping(self):
        source=nf.manifest_of('Join the sides. Keep the e\u0301dge open.');info=nf.info_of(source);region=source['pages'][0]['regions'][0]
        review=document.empty_review('knitting','en','unknown',profile='source-cards/1')
        good=self.card(region,0,15)
        for changes in ({'span':[False,15]},{'span':[0,9999]},{'span':[5,2]},
                {'span':[0,region['text'].index('\u0301')]},{'target_sha256':'0'*64},{'target':'prose:unknown:0'},
                {'label':'x'*121}):
            bad=copy.deepcopy(review);bad['classifications']=[{**good,**changes}]
            with self.subTest(changes=changes),self.assertRaises(document.Invalid):document.derive(source,info,bad)
        overlap=copy.deepcopy(review);overlap['classifications']=[good,self.card(region,5,20,ident='c2')]
        with self.assertRaises(document.Invalid):document.derive(source,info,overlap)
        old=copy.deepcopy(review);old['profile']='community-en/12';old['classifications']=[{**good,'as':'work'}]
        with self.assertRaises(document.Invalid):document.check_review(old)
        large=nf.manifest_of('Fold '+('x'*7996));known=nf.info_of(large);region=large['pages'][0]['regions'][0]
        review['classifications']=[self.card(region,0,8001,'work')]
        with self.assertRaises(document.Invalid):document.derive(large,known,review)

    def test_source_card_transfers_keep_bounds_and_labels_and_remove_private_notes(self):
        from app.native import places,transfer
        source=nf.manifest_of('Fold the two pieces together.\nSew around the edges.');info=nf.info_of(source);region=source['pages'][0]['regions'][0]
        review=document.empty_review('knitting','en','unknown',profile='source-cards/1')
        review['classifications']=[self.card(region,0,region['length'],'work',label='Finish the seam')]
        made=document.derive(source,info,review);document.validate(made,source,info)
        self.assertTrue(made['summary']['approvable'],made['diagnostics'])
        passed=transfer.from_approved(made,{});transfer.validate(passed)
        self.assertEqual(passed['sections'],made['sections'])
        self.assertEqual(passed['decisions']['classifications'][0]['span'],[0,region['length']])
        self.assertNotIn('My private grouping note',json.dumps(passed))
        self.assertEqual(places.Document('a'*64,passed).steps[0]['text'],region['text'])


class Review(unittest.TestCase):
    def test_reviewed_section_headings_split_wrapped_prose_without_hiding_work_or_real_count_errors(self):
        from app.native import sections,transfer
        text='Cast on 4 sts.\nRow 1: k4 (4 sts).\nSHOULDER STRIP\nWork until the piece measures 20 cm.\nRow 1: p4 (4 sts).'
        review=document.empty_review('knitting','en','unknown',profile=sections.PROFILE)
        before,source,info=derived(text,review=review)
        heading=next(n for n in items(before,'prose') if n['text']=='SHOULDER STRIP')
        work=next(n for n in items(before,'prose') if n['text'].startswith('Work until'))
        self.assertIn('row_overlap',codes(before))
        for ident,item,choice in (('phase',heading,'heading'),('work',work,'work')):
            review['classifications'].append({'id':ident,'target':item['id'],'target_sha256':hashlib.sha256(item['text'].encode()).hexdigest(),
                'as':choice,'reason':None,'note':'Checked against the source: a new part begins here.'})
        after=document.derive(source,info,review);document.validate(after,source,info)
        self.assertTrue(after['summary']['approvable'],after['diagnostics'])
        self.assertEqual(after['source'],before['source'])
        part=next(s for s in after['sections'] if s['title']=='SHOULDER STRIP')
        self.assertEqual([n['type'] for n in part['items']],['work','row'])
        self.assertEqual(part['items'][0]['text'],work['text'])
        self.assertEqual(items(after,'row')[0]['computed'],[4])
        self.assertEqual(sum(a['end']-a['start'] for a in after['accounting']),after['summary']['characters']['total'])
        received=transfer.from_approved(after,{});transfer.validate(received)
        self.assertEqual(received['sections'],after['sections'])
        removed=copy.deepcopy(review);removed['classifications'].pop(0)
        self.assertIn('row_overlap',codes(document.derive(source,info,removed)))
        wrong,_,_=derived(text.replace('k4 (4 sts)','k4 (5 sts)'),review=review)
        self.assertIn('count_mismatch',codes(wrong))
        for words in ('WORK TO 20 CM','ROW 1: K4','S M L','4 (6) STS','2 BALLS OF WOOL'):
            self.assertFalse(sections.heading_candidate(words),words)
        command,cs,ci=derived('WORK TO A LENGTH OF 20 CM.\n',review=document.empty_review('knitting','en','unknown',profile=sections.PROFILE))
        item=items(command,'prose')[0];bad=copy.deepcopy(command['review'])
        bad['classifications'].append({'id':'bad','target':item['id'],'target_sha256':hashlib.sha256(item['text'].encode()).hexdigest(),
            'as':'heading','reason':None,'note':'An instruction must not disappear into a heading.'})
        refused=document.derive(cs,ci,bad);document.validate(refused,cs,ci)
        self.assertIn('decision_stale',codes(refused));self.assertIn('unresolved_text',codes(refused))
        old,_,_=derived(text,review=document.empty_review('knitting','en','unknown',profile='community-en/8'))
        self.assertNotIn('SHOULDER STRIP',[s['title'] for s in old['sections']])
        self.assertIn('row_overlap',codes(old))
        legacy=copy.deepcopy(review);legacy['profile']='community-en/8'
        with self.assertRaises(document.Invalid):document.check_review(legacy)

    """A person's corrections and classifications: kept with the evidence, checked again, never an acknowledgement."""

    def test_reference_notes_keep_source_and_counts_without_becoming_work_or_a_pattern_on_their_own(self):
        from app.native import places, transfer
        text=('Finished width 80 (90) cm.\n\nCast on 4 sts.\nRow 1: k4 (4 sts).\n\n'
              'This sample uses a smooth yarn so the stitches are easier to see.\n\nRow 2: p4 (4 sts).\n')
        review=document.empty_review('knitting','en','unknown',profile='community-en/8')
        made,source,known=derived(text,review=review)
        notes=items(made,'prose')
        self.assertEqual(len(notes),2)
        review['classifications']=[{'id':f'r{i}','target':n['id'],'target_sha256':document._sha(n['text']),
            'as':'reference','reason':None,'note':'Keep this exact sizing or background note beside the working instructions.'} for i,n in enumerate(notes)]
        kept=document.derive(source,known,review);document.validate(kept,source,known)
        self.assertTrue(kept['summary']['approvable'],kept['diagnostics'])
        self.assertEqual([(n['id'],n['text'],n['source']) for n in items(kept,'reference')],[(n['id'],n['text'],n['source']) for n in notes])
        self.assertEqual([n['computed'] for n in items(kept,'row')],[[4],[4]])
        self.assertTrue(all(a['disposition']=='represented' for a in kept['accounting'] if a.get('node') in {n['id'] for n in notes}))
        passed=transfer.project(kept,{});transfer.validate(passed)
        self.assertEqual(items(passed,'reference'),items(kept,'reference'))
        self.assertNotIn('Keep this exact',json.dumps(passed))
        for doc in (kept,passed):
            indexed=places.Document('a'*64,doc)
            self.assertTrue(all(n['type']!='reference' for n in indexed.steps))
        # A known wrong row cannot be hidden by a reference decision.
        wrong,_,_=derived(text.replace('Row 2: p4 (4 sts).','Row 2: p99 (99 sts).'),review=review)
        self.assertIn('consumption_mismatch',codes(wrong,'blocking'))
        work,ws,wi=derived('Work until the piece measures 20 cm.\n',review=document.empty_review('knitting','en','unknown',profile='community-en/8'))
        n,=items(work,'prose')
        wr=work['review'];wr['classifications']=[{'id':'not-a-note','target':n['id'],'target_sha256':document._sha(n['text']),
            'as':'reference','reason':None,'note':'This is an instruction, not reference material.'}]
        self.assertIn('decision_stale',codes(document.derive(ws,wi,wr),'blocking'))
        listing,ls,li=derived('Finished width 80 cm.\n',review=document.empty_review('knitting','en','unknown',profile='community-en/8'))
        n,=items(listing,'prose');lr=listing['review']
        lr['classifications']=[{'id':'listing','target':n['id'],'target_sha256':document._sha(n['text']),'as':'reference','reason':None,'note':'Only pattern information.'}]
        self.assertIn('instructions_missing',codes(document.derive(ls,li,lr),'blocking'))
        lr['classifications'][0]['as']='prose'
        self.assertIn('instructions_missing',codes(document.derive(ls,li,lr),'blocking'))
        old=copy.deepcopy(review);old['profile']='community-en/7'
        with self.assertRaises(document.Invalid):document.derive(source,known,old)

    def test_as_written_work_keeps_sizes_source_and_real_count_errors(self):
        text = ('Sizes: S (M)\nCast on 8 (10) sts.\nRow 1: k8 (10) (8 (10) sts).\n'
                'Work in the established stitch pattern until the piece measures 20 (24) cm.\n'
                'Row 2: k2, place the remaining stitches on a holder (6 (8) sts).\n'
                'Row 3: k99 (99 sts).\n')
        review = document.empty_review('knitting', 'en', 'unknown', profile='community-en/7')
        made, source, known = derived(text, review=review)
        passage, = items(made, 'prose')
        row2 = next(i for i in items(made, 'row') if i['from'] == 2)
        fragment, = [c for c in row2['clauses'] if c['type'] == 'unknown']
        for target in (passage, fragment):
            review['classifications'].append({'id': f'w{len(review["classifications"])}', 'target': target['id'],
                'target_sha256': document._sha(target['text']), 'as': 'work', 'reason': None,
                'note': 'Follow the original instruction; its stitch effect is not calculated.'})
        decided = document.derive(source, known, review)
        document.validate(decided, source, known)
        work, = items(decided, 'work')
        self.assertEqual((work['id'], work['text'], work['source']), (passage['id'], passage['text'], passage['source']))
        self.assertEqual(node(decided, fragment['id'])['type'], 'work')
        self.assertEqual(next(i for i in items(decided, 'row') if i['from'] == 2)['computed'], [None, None])
        self.assertEqual([d['node'] for d in decided['diagnostics'] if d['code'] == 'work_as_written'], [passage['id'], fragment['id']])
        self.assertNotIn('unresolved_text', codes(decided))
        self.assertIn('consumption_mismatch', codes(decided, 'blocking'))  # the known third row still cannot consume 99
        self.assertFalse(decided['summary']['approvable'])
        row3 = next(i for i in items(decided, 'row') if i['from'] == 3)
        review['classifications'].append({'id': 'hide-math', 'target': row3['id'], 'target_sha256': document._sha('k99'),
                                         'as': 'work', 'reason': None, 'note': 'Cannot hide a parsed row.'})
        self.assertIn('decision_stale', codes(document.derive(source, known, review), 'blocking'))
        reference_fragment=copy.deepcopy(review);reference_fragment['profile']='community-en/8'
        next(c for c in reference_fragment['classifications'] if c['target']==fragment['id'])['as']='reference'
        refused=document.derive(source,known,reference_fragment)
        self.assertIn('unresolved_text',codes(refused,'blocking'))
        self.assertIn('decision_stale',codes(refused,'blocking'))
        review['profile'] = 'community-en/6'
        with self.assertRaises(document.Invalid):
            document.derive(source, known, review)

    def test_a_correction_keeps_the_author_value_and_resolves_the_problem(self):
        made, source, known = derived(nf.KNIT)
        row7 = next(item for item in items(made, "row") if item["from"] == 7)
        target, original = statement(made, row7["id"])
        review = copy.deepcopy(made["review"])
        review["corrections"].append({"id": "c1", "target": target, "target_sha256": hashlib.sha256(original.encode()).hexdigest(),
                                      "text": "Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 101, 109) sts).", "reason": "XL by arithmetic"})
        prose = items(made, "prose")[0]
        review["classifications"].append({"id": "k1", "target": prose["id"], "target_sha256": hashlib.sha256(prose["text"].encode()).hexdigest(),
                                          "as": "prose", "reason": None, "note": "finishing as written"})
        fixed = document.derive(source, known, review)
        document.validate(fixed, source, known)
        row7 = next(item for item in items(fixed, "row") if item["from"] == 7)
        self.assertEqual((row7["stated"]["per_size"][4], row7["corrected_stated"]["per_size"][4], row7["correction"]), (100, 101, "c1"))
        self.assertEqual(codes(fixed, "blocking"), [])
        self.assertEqual(codes(fixed, "advisory"), ["prose_not_interpreted"])
        self.assertTrue(fixed["summary"]["approvable"])
        entry = next(e for e in fixed["accounting"] if e.get("node") == row7["id"])
        self.assertEqual(entry["disposition"], "represented")   # the original span stays, linked to the corrected row

        stale = copy.deepcopy(review)
        stale["corrections"][0]["target_sha256"] = "0" * 64   # made on other text
        later = document.derive(source, known, stale)
        self.assertIn("decision_stale", codes(later, "blocking"))
        self.assertIn("count_mismatch", codes(later, "blocking"))

    def test_a_correction_supplies_a_missing_size_and_keeps_every_size(self):
        made, source, known = derived("Sizes: S (M, L)\nCast on 4 (-, 8) sts.\nRow 1: knit.\n")
        [missing] = [d for d in made["diagnostics"] if d["code"] == "size_value_missing"]
        target, original = statement(made, missing["node"])
        self.assertEqual(original, "Cast on 4 (-, 8) sts.")   # the diagnostic leads to the passage
        self.assertEqual(node(made, missing["node"])["count"], {"per_size": [4, None, 8]})   # never guessed
        review = copy.deepcopy(made["review"])
        review["corrections"].append({"id": "c1", "target": target, "target_sha256": hashlib.sha256(original.encode()).hexdigest(),
                                      "text": "Cast on 4 (6, 8) sts.", "reason": "M from the chart"})
        fixed = document.derive(source, known, review)
        document.validate(fixed, source, known)
        self.assertEqual(codes(fixed), [])
        self.assertEqual(len(fixed["sizes"]["labels"]), 3)
        self.assertEqual(items(fixed, "row")[0]["computed"], [4, 6, 8])

    def test_text_under_a_metadata_heading_is_decided_by_a_person(self):
        line = "Shape the neck as for the front, reversing the shaping."
        made, source, known = derived(f"# Gauge\n22 sts and 30 rows = 10 cm.\n{line}\n")
        [prose] = items(made, "prose")
        self.assertEqual([e["disposition"] for e in made["accounting"] if e.get("node") == prose["id"]], ["unresolved"])
        kept = copy.deepcopy(made["review"])
        kept["classifications"].append({"id": "k1", "target": prose["id"], "target_sha256": hashlib.sha256(line.encode()).hexdigest(),
                                        "as": "prose", "reason": None, "note": "shaping as written"})
        decided = document.derive(source, known, kept)
        self.assertEqual((codes(decided, "blocking"), codes(decided, "advisory")), ([], ["prose_not_interpreted"]))
        target, original = statement(made, prose["id"])
        fact = copy.deepcopy(made["review"])
        fact["corrections"].append({"id": "c1", "target": target, "target_sha256": hashlib.sha256(original.encode()).hexdigest(),
                                    "text": "24 sts and 32 rows = 10 cm in pattern.", "reason": "the second gauge"})
        corrected = document.derive(source, known, fact)
        document.validate(corrected, source, known)
        self.assertEqual([(i["type"], i.get("field")) for i in items(corrected)], [("meta", "gauge"), ("meta", "gauge")])
        self.assertTrue(corrected["summary"]["approvable"])

    def test_exclusions_need_a_reason_and_prose_never_takes_one(self):
        made, source, known = derived(nf.KNIT)
        prose = items(made, "prose")[0]
        base = {"id": "k1", "target": prose["id"], "target_sha256": hashlib.sha256(prose["text"].encode()).hexdigest(), "note": "x"}
        for entry in ({**base, "as": "excluded", "reason": None}, {**base, "as": "excluded", "reason": "because"}, {**base, "as": "prose", "reason": "decoration"},
                      {**base, "as": "excluded", "reason": "decoration", "note": " "}, {**base, "as": "acknowledged", "reason": None}):
            review = copy.deepcopy(made["review"])
            review["classifications"].append(entry)
            with self.assertRaises(document.Invalid):
                document.derive(source, known, review)
        review = copy.deepcopy(made["review"])
        review["classifications"].append({**base, "as": "excluded", "reason": "not_instructions"})
        excluded = document.derive(source, known, review)
        document.validate(excluded, source, known)
        self.assertIn("excluded_by_review", codes(excluded, "advisory"))

    def test_pages_that_need_ocr_or_show_graphics_block_until_a_reasoned_decision(self):
        with tempfile.TemporaryDirectory() as folder:
            data = fx.pdf(nf.written_page(nf.KNIT_PDF_LINES, picture=True), nf.written_page(nf.KNIT_PDF_FINISHING), fx.scan)
            path = Path(folder) / "source"
            path.write_bytes(data)
            identity = {"extraction_id": "extraction-1", "created_at": "2026-12-18T00:00:00+00:00", "kind": "pdf",
                        "source": {"recipe_id": "r", "revision_id": "v", "revision_number": 1, "asset_id": "a", "role": "pdf", "filename": "f",
                                   "media_type": "application/pdf", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
                        "extractor_version": manifest.EXTRACTOR_VERSION, "settings_sha256": manifest.settings_sha256("pdf")}
            source = extract.run(identity, path, lambda done, total: None, time.monotonic() + 60)
        known = nf.info_of(source, media_type="application/pdf")
        made = document.derive(source, known, document.empty_review("knitting", "en", "us"))
        document.validate(made, source, known)
        found = codes(made, "blocking")
        self.assertIn("page_needs_ocr", found)
        self.assertIn("graphics_not_interpreted", found)
        self.assertEqual([item["computed"] for item in items(made, "row")], [[24, 32], [24, 32]])
        # The header candidate is only a suggestion: it stays unresolved until a person decides.
        header = next(r for r in made["source"]["regions"] if r["kind"] == "header_candidate")
        self.assertTrue(any(e["region"] == header["id"] and e["disposition"] == "unresolved" for e in made["accounting"]))
        review = copy.deepcopy(made["review"])
        review["pages"] = [{"id": "p1", "page": 3, "decision": "not_instructions", "note": "the photo of the scarf"},
                           {"id": "p2", "page": 1, "decision": "graphics_photo", "note": "a photograph"}]
        decided = document.derive(source, known, review)
        self.assertNotIn("page_needs_ocr", codes(decided))
        self.assertNotIn("graphics_not_interpreted", codes(decided))
        review["pages"].append({"id": "p3", "page": 9, "decision": "order_reviewed", "note": "x"})
        self.assertIn("decision_stale", codes(document.derive(source, known, review)))   # a page that is not there


class NativeTests(StorageCase):
    def test_native_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "native_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_row_and_adds_only_empty_tables(self):
        self.run_step(SEVENTEEN)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0018_native")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions", "extraction_jobs"}:
            # the columns that version 17 had: later upgrades (v0019) may add one with its default
            old = [{key: row[key] for key in (before[1][table][0] if before[1][table] else row)} for row in after[table]]
            self.assertEqual(old, before[1][table], table)
        self.assertEqual(after["schema_migrations"][:17], before[1]["schema_migrations"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][17]["report_json"]), {"patterns_kept": 1, "drafts": 0})
        self.assertEqual({table: after[table] for table in NEW}, {table: [] for table in NEW})
        [snapshot] = (self.data / "backups").glob("before-v0018-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER))


# A database of version 17 made by the app: one member with a text pattern, a project on it and a finished extraction.
SEVENTEEN = """
import time
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:17]
upgrade.available = lambda: earlier
""" + PRELUDE + """
from app.core.database import database
from app.projects import service as projects
# Version 17 has no written places (v0019): the code of that time read the reading place without one.
projects._position = lambda conn, project_id: dict(conn.execute("SELECT source, page, page_offset, scroll_y, zoom, section, cue, revision "
                                                                "FROM project_positions WHERE project_id=?", (project_id,)).fetchone())
owner = setup()
assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
ana = sign_in(TestClient(app), 'ana')
waiting = ana.post('/api/import/text', json={'text': 'Cast on 4 sts.\\nRow 1: k4 (4 sts).\\n', 'title': 'Invented strip', 'format': 'plain'}).json()
recipe = ana.post(f"/api/import/confirm/{waiting['recipe_id']}", json={'title': 'Invented strip'}).json()['recipe_id']
assert ana.post('/api/projects', json={'recipe_id': recipe}).status_code == 200
revision = ana.get(f'/api/recipes/{recipe}/extraction-sources').json()['revisions'][0]
[text] = [item for item in revision['files'] if item['kind'] == 'text']
made = ana.post(f'/api/recipes/{recipe}/extractions', json={'operation_id': 'upgrade-op-17', 'revision_id': revision['id'], 'asset_id': text['asset_id']}).json()
for _ in range(200):
    if ana.get(f"/api/extractions/{made['id']}").json()['status'] == 'complete':
        break
    time.sleep(0.05)
with database(write=True) as conn:
    conn.execute('DELETE FROM sessions')
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 18))
"""
# After the upgrade the earlier extraction can be read into a draft and approved; nothing was converted by itself.
AFTER = """
import time
ana = sign_in(TestClient(app), 'ana')
[recipe] = [item['id'] for item in ana.get('/api/recipes').json()['recipes']]
[extraction] = ana.get(f'/api/recipes/{recipe}/extractions').json()['items']
made = ana.post(f'/api/recipes/{recipe}/native-drafts', json={'operation_id': 'upgrade-op-18', 'extraction_id': extraction['id'], 'craft': 'knitting',
                                                              'language': 'en', 'terminology': 'us'})
assert made.status_code == 200, made.text
for _ in range(200):
    seen = ana.get(f"/api/native-drafts/{made.json()['id']}").json()
    if seen['status'] not in ('queued', 'running'):
        break
    time.sleep(0.05)
assert seen['status'] == 'open' and seen['blocking'] == 0, seen
approved = ana.post(f"/api/native-drafts/{seen['id']}/approve", json={'operation_id': 'upgrade-op-19', 'version': 1, 'document_sha256': seen['document_sha256'],
                    'source_revision_id': seen['revision_id'], 'manifest_sha256': seen['manifest_sha256'], 'source_reviewed': True})
assert approved.status_code == 200, approved.text
print('after-ok')
"""


if __name__ == "__main__":
    unittest.main()
