"""Private source-text extraction (ADR-029, ST-101A): reading order, conservation, the stitch-source/1 contract and its limits
on invented pages; the jobs, their owners and their cleanup in a fresh process; and the upgrade from version 16.

The PDF tests need Poppler and reportlab, which the app's image has."""
import copy
import hashlib
import json
import math
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import extraction_fixtures as fx
from app.extraction import extract, layout, manifest, tools
from app.extraction.tools import Stopped
from test_catalog import RELEASED as RELEASED_15
from test_projects import BACKEND, NEWEST, PRELUDE, StorageCase

RELEASED = {**RELEASED_15, "v0016_catalog": "f12c924c1547ef2bf86dca6a6a937bc860bc0d1712c276c401cc35305d6151c2"}
NEW = ("extraction_jobs", "extraction_requests")
VECTORS = json.loads((BACKEND / "tests" / "fixtures" / "source-offsets.json").read_text(encoding="utf-8"))


def job(data: bytes, kind="pdf", media="application/pdf") -> dict:
    return {"id": "extraction-1", "created_at": "2026-12-18T00:00:00+00:00", "recipe_id": "recipe-1", "revision_id": "revision-1",
            "revision_number": 1, "asset_id": "asset-1", "role": "pdf" if kind == "pdf" else "source", "filename": "invented",
            "media_type": media, "source_sha256": hashlib.sha256(data).hexdigest(), "source_size": len(data), "kind": kind}


def run(data: bytes, kind="pdf", media="application/pdf", seconds=60, version=None) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "source"
        path.write_bytes(data)
        source = job(data, kind, media)
        if version is not None:
            source.update(extractor_version=version, settings_sha256=manifest.settings_sha256(kind, version))
        return extract.run(manifest.identity(source), path, lambda done, total: None, time.monotonic() + seconds)


def texts(page: dict, order="proposed_order") -> list[str]:
    by_id = {item["id"]: item for item in page["regions"] + page["lines"]}
    return [by_id[item]["text"] for item in page[order]]


class Ordering(unittest.TestCase):
    """What the extractor proposes, and that every word stays accounted for."""

    def assert_conserved(self, document):
        manifest.validate(document)   # every word in one line, every line in one region, orders are permutations
        for page in document["pages"]:
            self.assertEqual([w["id"] for l in page["lines"] for w in ({"id": i} for i in l["words"])], [w["id"] for w in page["words"]])

    def test_one_column_keeps_reading_order_and_marks_page_numbers(self):
        document = run(fx.pdf(fx.single, fx.single))
        self.assert_conserved(document)
        page = document["pages"][0]
        self.assertEqual((document["status"], page["layout"], page["status"]), ("complete", "single", "ordered"))
        kinds = [r["kind"] for r in page["regions"]]
        self.assertIn("heading", kinds)
        self.assertEqual(kinds[-1], "page_number_candidate")
        self.assertEqual({r["kind"] for r in page["regions"] if r["text"].startswith("Invented Studio")}, {"header_candidate"})
        self.assertTrue(texts(page)[-2].startswith("1. "))

    def test_two_columns_read_left_then_right_between_spanning_lines(self):
        document = run(fx.pdf(fx.two_columns, fx.two_columns))
        self.assert_conserved(document)
        page = document["pages"][0]
        self.assertEqual(page["layout"], "two_column")
        kinds = {r["text"]: r["kind"] for r in page["regions"]}
        body = [t for t in texts(page) if kinds[t] in ("body", "heading") and (t[:1].isdigit() or t.startswith(("A spanning", "Wide")))]
        starts = [t.split(".")[0] if t[:1].isdigit() else t.split()[0] for t in body]
        self.assertEqual(starts, ["Wide", "10", "110", "A", "30", "130"])
        self.assertTrue(all(t.count("\n") >= 5 for t in body if t[:1].isdigit()))   # whole column paragraphs, not interleaved lines

    def test_three_columns_and_tables_keep_the_tool_order_and_say_so(self):
        for draw in (fx.three_columns, fx.table):
            page = run(fx.pdf(draw))["pages"][0]
            self.assertEqual((page["layout"], page["status"]), ("raw", "uncertain"), draw.__name__)
            self.assertIn("reading_order_uncertain", [d["code"] for d in page["diagnostics"]])
            undecorated = [r for r in page["proposed_order"] if not next(x for x in page["regions"] if x["id"] == r)["kind"].endswith("candidate")]
            lines = [next(x for x in page["regions"] if x["id"] == r)["lines"][0] for r in undecorated]
            self.assertEqual(lines, [l for l in page["original_order"] if l in lines])

    def test_pinned_layout_groups_tables_and_continued_instructions_without_hiding_uncertainty(self):
        data = fx.pdf(fx.table_beside_prose, fx.instructions_above_labels)
        classic = run(data)
        document = run(data, version="1.1")
        self.assert_conserved(classic)
        self.assert_conserved(document)
        self.assertEqual(classic['extractor']['version'], '1.0')
        self.assertEqual(document['extractor']['version'], '1.1')
        first, second = document['pages']
        self.assertEqual(first['status'], 'uncertain')  # table ordering is a proposal requiring review
        content = texts(first)
        self.assertIn('S\nM\nL\nXL', content)
        self.assertLess(content.index('S\nM\nL\nXL'), next(i for i, t in enumerate(content) if t.startswith('Guide 1:')))
        self.assertIn('1st row:\nKnit to the last two stitches,\nthen knit two together.\n2nd row: Purl every stitch.', texts(second))
        self.assertEqual(second['status'], 'uncertain')  # lower labels are not interpreted as instructions or a chart
        for old, new in zip(classic['pages'], document['pages']):
            self.assertEqual(old['words'], new['words'])
            self.assertEqual(old['lines'], new['lines'])
            self.assertEqual(old['original_order'], new['original_order'])
        broken = copy.deepcopy(document)
        broken['extractor']['version'] = '9.9'
        with self.assertRaises(manifest.Invalid):
            manifest.validate(broken)
        broken['extractor']['version'] = '1.0'  # a known version with another profile's settings is refused too
        with self.assertRaises(manifest.Invalid):
            manifest.validate(broken)

    def test_unequal_columns_keep_round_labels_and_values_together_before_photo_captions(self):
        data = fx.pdf(fx.uneven_columns, fx.table, fx.three_columns)
        old = run(data, version='1.1')
        made = run(data, version='1.3')
        self.assert_conserved(made)
        first = made['pages'][0]
        content = texts(first)
        self.assertEqual((first['layout'], first['status']), ('two_column', 'ordered'))
        for number in range(1, 7):
            match = next(t for t in content if t.startswith(f'{number}. rd:\nsc in each st across.'))
            self.assertNotIn('Picture', match)
            self.assertIn('(= 24 sts)', match)
        self.assertLess(next(i for i, t in enumerate(content) if t.startswith('6. rd:')),
                        next(i for i, t in enumerate(content) if t.startswith('Picture 1:')))
        self.assertIn('This full-width instruction closes both columns:', content[-2])
        self.assertFalse(any(t.startswith('1. rd:\nsc') for t in texts(old['pages'][0])))
        for page in made['pages'][1:]:
            self.assertEqual(page['status'], 'uncertain')
            self.assertIn('reading_order_uncertain', [d['code'] for d in page['diagnostics']])
        for a, b in zip(old['pages'], made['pages']):
            self.assertEqual(a['words'], b['words'])
            self.assertEqual(a['lines'], b['lines'])
            self.assertEqual(a['original_order'], b['original_order'])
        with self.assertRaises(manifest.Invalid):
            wrong = copy.deepcopy(made)
            wrong['extractor']['version'] = '1.1'
            manifest.validate(wrong)

    def test_continued_values_stay_with_their_source_row_beside_smaller_captions(self):
        expected={'1.0':'85393d32bf94a8c144373203eec77138546bf5b2ec08801664f8e57c7421879a',
            '1.1':'34b2027894fab0790613c3256bd953f0c66a402be16c1e4d5fcef7ab74c46f3f',
            '1.2-en':'e4c4d5595cb1a633d0de1ab662f62cebe8a4b7cf4c9112b9a2ae99e156703602',
            '1.3':'1cc65740329e57e961b62041bbe6d16fec35b9deb20b07ce300fdca8bd8285ed',
            '1.4-en':'9eae1a68c65fea69cdc08ca1038afd4d61954a9ed44cef56eb5c074616a870c5'}
        self.assertEqual({v:manifest.settings_sha256('pdf',v) for v in expected},expected)
        data=fx.pdf(fx.continued_rows_beside_captions,
                    lambda c,n,t:fx.continued_rows_beside_captions(c,n,t,offset=20,caption_lines=2),fx.table,fx.three_columns)
        old=run(data,version='1.3');made=run(data,version='1.5')
        self.assert_conserved(old);self.assert_conserved(made)
        for page,offset in zip(made['pages'][:2],(0,20)):
            content=texts(page)
            for row in range(3):
                instruction=next(t for t in content if t.startswith(f'Row {row+1+offset}:'))
                self.assertIn(f'{4+offset} sc (continue into the stitches\nbelow) {2+offset} sc',instruction)
                self.assertNotIn('Picture',instruction)
            for caption in range(3):
                match=next(t for t in content if t.startswith(f'Picture {caption+1+offset}:'))
                self.assertIn('another view of',match)
                if offset==0:self.assertIn('this invented work.',match)
                self.assertNotIn('sc',match)
            self.assertIn('Separate source paragraph.',content)
        self.assertFalse(any('below)' in t for t in texts(old['pages'][0]) if t.startswith('Row 1:')))
        for page in made['pages'][2:]:self.assertEqual(page['status'],'uncertain')
        for a,b in zip(old['pages'],made['pages']):
            self.assertEqual(a['words'],b['words']);self.assertEqual(a['lines'],b['lines'])
            self.assertEqual(a['original_order'],b['original_order'])

    def test_margins_are_kept_and_a_page_only_in_the_margin_works(self):
        page = run(fx.pdf(fx.margin_only))["pages"][0]
        self.assertEqual([r["kind"] for r in page["regions"]], ["margin"])
        self.assertEqual(page["regions"][0]["text"].split("\n"), [f"m{n}" for n in range(8)])
        noted = run(fx.pdf(fx.margin_note))["pages"][0]
        order = texts(noted)
        self.assertIn("note", order)
        self.assertLess(order.index("note"), len(order) - 1)   # beside its text, before the page number
        self.assertIn("margin_content", [d["code"] for d in noted["diagnostics"]])

    def test_pictures_scans_and_mixed_files_are_disclosed(self):
        picture = run(fx.pdf(fx.picture_and_text))
        self.assertIn("graphics_not_interpreted", [d["code"] for d in picture["pages"][0]["diagnostics"]])
        self.assertIn("text_layer_only", [d["code"] for d in picture["diagnostics"]])
        scan = run(fx.pdf(fx.scan))
        self.assertEqual((scan["status"], scan["pages"][0]["status"], scan["pages"][0]["regions"]), ("needs_ocr", "needs_ocr", []))
        mixed = run(fx.pdf(fx.single, fx.scan, fx.blank))
        self.assertEqual(mixed["status"], "partial")
        self.assertEqual([p["status"] for p in mixed["pages"]], ["ordered", "needs_ocr", "needs_ocr"])
        self.assertEqual((mixed["counts"]["needs_ocr_pages"], mixed["pages"][2]["number"]), (2, 3))

    def test_repeated_lines_stay_separate_and_rotated_text_is_uncertain(self):
        page = run(fx.pdf(fx.repeated_body))["pages"][0]
        repeated = [l for l in page["lines"] if l["text"].startswith("Repeat")]
        self.assertEqual(len(repeated), 5)
        self.assertEqual(len({l["id"] for l in repeated}), 5)
        turned = run(fx.pdf(fx.single, rotate=90))["pages"][0]
        self.assertEqual((turned["width"], turned["height"]), (841.89, 595.28))
        self.assertEqual(turned["diagnostics"][0], {"code": "reading_order_uncertain", "reason": "rotated_text"})

    def test_nothing_depends_on_the_words(self):
        """The same layout with other words orders the same way: the extractor knows no fixture text."""
        one, other = (run(fx.pdf(lambda c, n, t, seed=seed: fx.two_columns(c, n, t, seed=seed)))["pages"][0] for seed in (10, 40))
        shape = lambda page: [(r["kind"], len(r["lines"])) for r in (next(x for x in page["regions"] if x["id"] == i) for i in page["proposed_order"])]
        self.assertEqual(shape(one), shape(other))


class TextSources(unittest.TestCase):
    def test_text_is_kept_exactly_with_its_lines_pages_and_offsets(self):
        data = fx.TEXT.encode("utf-8")
        document = run(data, "text", "text/markdown")
        manifest.validate(document)
        self.assertEqual(layout.rebuild(document["pages"]), fx.TEXT)
        self.assertEqual(document["decoded_sha256"], hashlib.sha256(data).hexdigest())
        first, second = document["pages"]
        self.assertEqual([l["eol"] for l in first["lines"]][:2], ["\r\n", "\r\n"])
        self.assertEqual([r["kind"] for r in first["regions"]], ["heading", "blank", "body", "blank", "body"])
        self.assertEqual([l["text"] for l in second["lines"]], ["Second page", "last line without ending"])
        emoji = next(r for r in first["regions"] if "🧶" in r["text"])
        self.assertEqual(fx.TEXT[emoji["start"]:emoji["end"]], emoji["text"])   # offsets in code points
        self.assertEqual(emoji["length"], len(emoji["text"]))

    def test_offset_vectors_shared_with_the_app(self):
        for case in VECTORS:
            self.assertEqual(len(case["text"]), case["code_points"], case["name"])
            self.assertEqual(case["text"][case["start"]:case["end"]], case["slice"], case["name"])

    def test_byte_order_mark_bad_bytes_and_empty_files(self):
        document = run(b"\xef\xbb\xbfone\ntwo", "text", "text/plain")
        self.assertEqual(document["diagnostics"], [{"code": "bom_removed", "reason": "utf8_bom"}])
        self.assertEqual(layout.rebuild(document["pages"]), "one\ntwo")
        for data, code in ((b"caf\xe9", "not_utf8"), (b" \n\n", "empty_source")):
            with self.assertRaises(Stopped) as raised:
                run(data, "text", "text/plain")
            self.assertEqual(raised.exception.code, code)


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pdf = run(fx.pdf(fx.two_columns))
        cls.text = run(fx.TEXT.encode(), "text", "text/markdown")

    def broken(self, document, change, code="manifest_invalid"):
        document = copy.deepcopy(document)
        change(document)
        with self.assertRaises(manifest.Invalid) as raised:
            manifest.validate(document)
        self.assertEqual(raised.exception.code, code)

    def test_every_rule_is_checked(self):
        page = lambda d: d["pages"][0]
        self.broken(self.pdf, lambda d: page(d)["words"].append(dict(page(d)["words"][0])))   # a repeated id
        self.broken(self.pdf, lambda d: page(d)["lines"][0]["words"].pop())                   # a word in no line
        self.broken(self.pdf, lambda d: page(d)["words"][0].update(bbox=[0, 0, 9999, 1]))     # outside the page
        self.broken(self.pdf, lambda d: page(d)["words"][0].update(bbox=[0, 0, math.nan, 1]))
        self.broken(self.pdf, lambda d: page(d)["regions"][0].update(text="changed"))
        self.broken(self.pdf, lambda d: page(d)["regions"][0].update(sha256="0" * 64))
        self.broken(self.pdf, lambda d: page(d)["proposed_order"].pop())
        self.broken(self.pdf, lambda d: page(d)["original_order"].append(page(d)["original_order"][0]))
        self.broken(self.pdf, lambda d: d.update(status="needs_ocr"))
        self.broken(self.pdf, lambda d: d["source"].pop("sha256"))
        self.broken(self.pdf, lambda d: d["extractor"].update(settings_sha256="0" * 64))
        self.broken(self.pdf, lambda d: d.update(schema="stitch-native"))
        self.broken(self.text, lambda d: page(d)["lines"][0].update(text="# Sea"))
        self.broken(self.text, lambda d: d.update(decoded_sha256="0" * 64))
        expected = manifest.identity(job(fx.pdf(fx.two_columns)))
        manifest.validate(self.pdf, expected)
        for change in ({"sha256": "1" * 64}, {"size": 1}, {"filename": "other"}, {"revision_number": 2}, {"role": "source"}):
            with self.assertRaises(manifest.Invalid):   # another source than the job's
                manifest.validate(self.pdf, {**expected, "source": {**expected["source"], **change}})
        for change in ({"extraction_id": "another"}, {"created_at": "2026-12-19T00:00:00+00:00"}, {"settings_sha256": "0" * 64}):
            with self.assertRaises(manifest.Invalid):
                manifest.validate(self.pdf, {**expected, **change})
        manifest.validate(self.pdf)
        self.assertIsNone(manifest.encode(self.pdf) and None)

    def test_the_probed_manifests_and_malformed_shapes_are_refused(self):
        page = lambda d: d["pages"][0]
        for document in (self.pdf, self.text):
            for change in (lambda d: d.pop("counts"), lambda d: d["counts"].update(pages=999), lambda d: d["counts"].update(words=-1),
                           lambda d: d["counts"].update(pages=True), lambda d: d["counts"].update(extra=0),
                           lambda d: d.pop("extraction_id"), lambda d: d.update(extraction_id=7),
                           lambda d: [d["source"].pop(key) for key in ("size", "role", "revision_number")],
                           lambda d: d["source"].update(revision_number=True), lambda d: d["source"].update(size=-1),
                           lambda d: d["source"].update(sha256="A" * 64), lambda d: d["source"].update(extra="x"),
                           lambda d: d["extractor"].update(settings={"unrelated": True}),
                           lambda d: d["extractor"]["settings"].update(limits=[1]),
                           lambda d: d.pop("conventions"), lambda d: d["conventions"].update(units="inches"),
                           lambda d: d.pop("diagnostics"), lambda d: d.update(diagnostics=[{"code": "x"}]),
                           lambda d: d.update(unexpected_field="accepted"), lambda d: d.update(version=True),
                           lambda d: d.update(pages={}), lambda d: d.update(pages=[]), lambda d: d["pages"].__setitem__(0, "page"),
                           lambda d: page(d)["lines"].__setitem__(0, None), lambda d: page(d)["regions"].append([]),
                           lambda d: page(d)["regions"][0].update(lines="p1l1"), lambda d: page(d)["diagnostics"].append({"code": 1, "reason": ""}),
                           lambda d: page(d).update(extra=1), lambda d: page(d).update(number=True), lambda d: page(d).update(layout="none"),
                           lambda d: page(d)["regions"][0].update(length=True), lambda d: page(d)["original_order"].__setitem__(0, 5)):
                self.broken(document, change)
        self.broken(self.text, lambda d: page(d)["regions"][0].update(start=-100, end=999999))
        self.broken(self.text, lambda d: page(d)["regions"][0].update(start=page(d)["regions"][0]["start"] + 1))
        self.broken(self.text, lambda d: page(d)["lines"][0].update(number=2))
        self.broken(self.text, lambda d: d.pop("decoded_sha256"))
        self.broken(self.pdf, lambda d: d.update(decoded_sha256="0" * 64))
        self.broken(self.pdf, lambda d: page(d)["words"][0].update(text=True))
        self.broken(self.pdf, lambda d: page(d).update(images=True))
        self.broken(self.pdf, lambda d: page(d).update(text_layer=1))
        self.broken(self.pdf, lambda d: d["extractor"]["tools"].update(other="x"))
        self.broken(self.pdf, lambda d: page(d)["regions"][0].update(reason=3))
        for value in (None, [], "manifest", 3):
            with self.assertRaises(manifest.Invalid):
                manifest.validate(value)

    def test_valid_manifests_round_trip(self):
        for data, kind, media in ((fx.pdf(fx.two_columns, fx.scan, fx.margin_note), "pdf", "application/pdf"), (fx.pdf(fx.scan), "pdf", "application/pdf"),
                                  (fx.TEXT.encode(), "text", "text/markdown"), (fx.TEXT.encode(), "text", "text/plain"),
                                  ("\ufeffé\r\n\r\nx\fy\r".encode(), "text", "text/plain")):
            document = run(data, kind, media)
            again = json.loads(manifest.encode(document))
            manifest.validate(again, manifest.identity(job(data, kind, media)))
            self.assertEqual(again, document)
        self.assertEqual(run(fx.pdf(fx.scan))["status"], "needs_ocr")

    def test_too_large_manifests_fail(self):
        with mock.patch.object(manifest, "MOST_MANIFEST", 100), self.assertRaises(manifest.Invalid) as raised:
            manifest.encode(self.pdf)
        self.assertEqual(raised.exception.code, "output_too_large")

    def test_plain_text_marks_pages_and_diagnostics(self):
        written = manifest.plain_text(run(fx.pdf(fx.single, fx.scan)), "sheet.pdf", 3, "de")
        self.assertIn("===== Seite 1/2 =====", written)
        self.assertIn("! Keine Textebene", written)
        self.assertIn("Version 3 · sheet.pdf", written)
        self.assertTrue(written.startswith(manifest.LABELS["de"]["title"]))
        original = manifest.plain_text(self.pdf, "x", 1, original=True)
        self.assertIn("110. ", original)


class Limits(unittest.TestCase):
    def code(self, call):
        with self.assertRaises(Stopped) as raised:
            call()
        return raised.exception.code

    def test_page_word_and_output_limits_fail_and_never_cut(self):
        with mock.patch.object(manifest, "MOST_PAGES", 3):
            self.assertEqual(self.code(lambda: run(fx.many_pages(4))), "too_many_pages")
            self.assertEqual(len(run(fx.many_pages(3))["pages"]), 3)
        with mock.patch.object(manifest, "MOST_WORDS_PER_PAGE", 20):
            self.assertEqual(self.code(lambda: run(fx.pdf(fx.single))), "too_many_words")
        with mock.patch.object(tools, "MOST_TOOL_OUTPUT", 500):
            self.assertEqual(self.code(lambda: run(fx.pdf(fx.single))), "output_too_large")
        with mock.patch.object(manifest, "MOST_PDF_BYTES", 10):
            self.assertEqual(self.code(lambda: run(fx.pdf(fx.single))), "source_too_large")
        self.assertEqual(self.code(lambda: run(b"%PDF-1.4 not really")), "unreadable_pdf")

    def test_text_work_grows_in_step_with_the_text(self):
        def seconds(paragraphs):
            data = ("row\n\n" * paragraphs).encode()
            started = time.monotonic()
            run(data, "text", "text/plain")
            return time.monotonic() - started
        seconds(500)
        small, large = seconds(4000), seconds(32000)
        self.assertLess(large / small, 20, (small, large))   # 8 times the text; growing with its square, it took 64 times as long

    def test_text_limits_fail_while_counting(self):
        with mock.patch.object(manifest, "MOST_TEXT_LINES", 100):
            self.assertEqual(self.code(lambda: run(b"a\n" * 101, "text", "text/plain")), "too_many_lines")
            self.assertEqual(len(run(b"a\n" * 100, "text", "text/plain")["pages"][0]["lines"]), 100)
        with mock.patch.object(manifest, "MOST_PAGES", 3):
            self.assertEqual(self.code(lambda: run(b"a\f" * 3 + b"a", "text", "text/plain")), "too_many_pages")
            self.assertEqual(self.code(lambda: run(b"\f" * 100_000 + b"a", "text", "text/plain")), "too_many_pages")   # stops at page 4
        with mock.patch.object(manifest, "MOST_TEXT_BYTES", 10):
            self.assertEqual(self.code(lambda: run(b"a" * 11, "text", "text/plain")), "source_too_large")

    def test_cancel_and_timeout_stop_the_program(self):
        started = time.monotonic()
        self.assertEqual(self.code(lambda: tools.run(["sleep", "30"], lambda: time.monotonic() - started > 0.3, time.monotonic() + 60)), "cancelled")
        self.assertLess(time.monotonic() - started, 5)
        started = time.monotonic()
        self.assertEqual(self.code(lambda: tools.run(["sleep", "30"], lambda: False, time.monotonic() + 0.3)), "timeout")
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.code(lambda: run(fx.pdf(fx.single), seconds=0)), "timeout")   # the tools, also inside the process

    def test_programs_get_arguments_not_a_shell(self):
        with mock.patch.object(tools.subprocess, "Popen", wraps=tools.subprocess.Popen) as spawned:
            run(fx.pdf(fx.single))
        for call in spawned.call_args_list:
            self.assertIsInstance(call.args[0], list)
            self.assertNotIn("shell", call.kwargs)
            self.assertNotIn("preexec_fn", call.kwargs)        # they inherit the limits of the extraction process
            self.assertNotIn("start_new_session", call.kwargs)  # and end with its process group


class ExtractionTests(StorageCase):
    def test_extraction_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "extraction_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_row_and_adds_only_empty_tables(self):
        self.run_step(SIXTEEN)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0017_extraction")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions"}:
            # the columns that version 16 had: later upgrades (v0019) may add one with its default
            old = [{key: row[key] for key in (before[1][table][0] if before[1][table] else row)} for row in after[table]]
            self.assertEqual(old, before[1][table], table)
        self.assertEqual(after["schema_migrations"][:16], before[1]["schema_migrations"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][16]["report_json"]), {"patterns_kept": 1, "extractions": 0})
        self.assertEqual({table: after[table] for table in NEW}, {table: [] for table in NEW})
        [snapshot] = (self.data / "backups").glob("before-v0017-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER))


# A database of version 16 made by the app: one member with a PDF pattern and a project on it.
SIXTEEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:16]
upgrade.available = lambda: earlier
""" + PRELUDE + """
from app.core.database import database
from app.projects import service as projects
# Version 16 has no written places (v0019): the code of that time read the reading place without one.
projects._position = lambda conn, project_id: dict(conn.execute("SELECT source, page, page_offset, scroll_y, zoom, section, cue, revision "
                                                                "FROM project_positions WHERE project_id=?", (project_id,)).fetchone())
owner = setup()
assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
ana = sign_in(TestClient(app), 'ana')
files = [('files', ('sheet.pdf', os.environ['PDF'].encode('latin-1'), 'application/pdf'))]
recipe = ana.post('/api/recipes', data={'title': 'Invented sheet'}, files=files).json()['id']
assert ana.post('/api/projects', json={'recipe_id': recipe}).status_code == 200
with database(write=True) as conn:
    conn.execute('DELETE FROM sessions')
    assert [row[0] for row in conn.execute('SELECT version FROM schema_migrations')] == list(range(1, 17))
"""
# After the upgrade the pattern can be extracted, and nothing was extracted by itself.
AFTER = """
import time
ana = sign_in(TestClient(app), 'ana')
[recipe] = [item['id'] for item in ana.get('/api/recipes').json()['recipes']]
sources = ana.get(f'/api/recipes/{recipe}/extraction-sources').json()
revision = sources['revisions'][0]
[pdf] = [item for item in revision['files'] if item['kind'] == 'pdf']
made = ana.post(f'/api/recipes/{recipe}/extractions', json={'operation_id': 'upgrade-op-01', 'revision_id': revision['id'], 'asset_id': pdf['asset_id']})
assert made.status_code == 200, made.text
for _ in range(200):
    seen = ana.get(f"/api/extractions/{made.json()['id']}").json()
    if seen['status'] not in ('queued', 'running'):
        break
    time.sleep(0.05)
assert seen['status'] == 'complete', seen
print('after-ok')
"""


if __name__ == "__main__":
    unittest.main()
