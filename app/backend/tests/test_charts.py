"""Charts (ADR-033, ST-101D1): the colour metric, the strict stitch-chart/1 contract and its one validator, reading invented
charts drawn in several ways, and (in fresh processes) the scenarios through the API and the upgrade to version 21.
Invented charts and accounts only; they run where the image's Poppler and Pillow are."""
import copy
import hashlib
import json
import sqlite3
import time
import unittest
from contextlib import closing

import chart_fixtures as F
import chart_review as R
from app.charts import colour, detect, document
from test_native_transfer import RELEASED as RELEASED_19
from test_projects import BACKEND, NEWEST, StorageCase

RELEASED = {**RELEASED_19, "v0020_native_transfer": "9fdd53562150814fb1c9aaa0cbd922e3392fbd2833cbe50d0134e669701393fd"}   # as committed in eff34cd
ADDED = ("chart_drafts", "chart_draft_versions", "chart_requests", "pattern_revision_chart")
PDF = "application/pdf"


class Colour(unittest.TestCase):
    def test_cie76_matches_published_values(self):
        for rgb, expected in (((255, 255, 255), (100.0, 0.0, 0.0)), ((0, 0, 0), (0.0, 0.0, 0.0)), ((255, 0, 0), (53.24, 80.09, 67.20)),
                              ((0, 255, 0), (87.73, -86.18, 83.18)), ((0, 0, 255), (32.30, 79.19, -107.86)), ((128, 128, 128), (53.59, 0.0, 0.0))):
            for got, want in zip(colour.lab(rgb), expected):
                self.assertAlmostEqual(got, want, delta=0.05, msg=rgb)
        self.assertAlmostEqual(colour.difference((255, 0, 0), (0, 0, 255)), 176.33, delta=0.1)
        self.assertEqual(colour.difference((10, 20, 30), (10, 20, 30)), 0.0)
        self.assertEqual(document.SETTINGS_V1["colour_metric"], "cie76")


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data, cls.meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200)
        cls.found = R.detected(data, PDF, cls.meta["region"], cls.meta["legend_region"])
        cls.review = R.complete(cls.found, F.PALETTE_A)
        cls.doc = R.derived(cls.found, cls.review)
        data, meta = F.symbols(F.SYMBOL_GRID, F.SYMBOL_LEGEND)
        cls.glyphs = R.detected(data, PDF, meta["region"], meta["legend_region"])

    def test_a_complete_review_is_approvable_and_valid(self):
        self.assertTrue(self.doc["summary"]["approvable"], self.doc["diagnostics"])
        self.assertEqual(document.validate(json.loads(document.encode(self.doc))), self.doc)
        counts = {item["why"] for item in self.doc["derived"]["counts"]}
        self.assertEqual(counts, {"colour_placement"})   # colour cells place colours; they are not a stitch total
        self.assertEqual(R.codes(self.doc), {"stitch_count_unknown"})
        self.assertTrue(all(item["consumed"] is None and item["produced"] is None for item in self.doc["derived"]["counts"]))

    def test_nothing_is_assumed(self):
        doc = R.derived(self.found, document.empty_review())
        self.assertFalse(doc["summary"]["approvable"])
        self.assertTrue({"grid_unconfirmed", "construction_unconfirmed", "terms_unconfirmed", "unmapped_observation", "row_unconfirmed"}
                        <= R.codes(doc, "blocking"))
        self.assertEqual(doc["summary"]["unmapped"], 48)
        [grid] = [d for d in doc["diagnostics"] if d["code"] == "grid_unconfirmed"]
        self.assertEqual(grid["ref"], document.sha256_of(self.found))   # what confirming this grid sends back

    def refuse(self, change, code, part="review"):
        doc = copy.deepcopy(self.doc)
        change(doc)
        with self.assertRaises(document.Invalid) as caught:
            document.validate(doc)
        self.assertEqual(caught.exception.code, code, caught.exception.path)
        return caught.exception

    def test_every_field_is_checked_before_anything_is_derived(self):
        cases = [
            (lambda d: d.update(extra=1), "schema_invalid"),
            (lambda d: d.update(schema="stitch-native"), "grammar_unsupported"),
            (lambda d: d.update(version=2), "grammar_unsupported"),
            (lambda d: d["profile"].update(version=True), "profile_unknown"),
            (lambda d: d["profile"].update(settings_sha256="0" * 64), "profile_unknown"),
            (lambda d: d["detection"]["source"].update(file_size=True), "schema_invalid"),
            (lambda d: d["detection"]["source"].update(file_sha256="A" * 64), "schema_invalid"),
            (lambda d: d["detection"]["source"].update(kind="pdf_radial"), "schema_invalid"),
            (lambda d: d["detection"]["source"].update(media_type="image/png"), "schema_invalid"),
            (lambda d: d["detection"]["source"].update(rotate=45), "schema_invalid"),
            (lambda d: d["detection"]["source"].update(page=0), "schema_invalid"),
            (lambda d: d["detection"]["source"].update(render={"dpi": 150}), "schema_invalid"),
            (lambda d: d["detection"]["source"]["region"].__setitem__(2, float("inf")), "schema_invalid"),
            (lambda d: d["detection"]["source"]["region"].__setitem__(2, 10_000.0), "geometry_invalid"),
            (lambda d: d["detection"]["source"].update(scope="whole_file"), "schema_invalid"),
            (lambda d: d["detection"]["grid"]["x_edges"].reverse(), "geometry_invalid"),
            (lambda d: d["detection"]["grid"]["x_edges"].__setitem__(0, 1.0), "geometry_invalid"),
            (lambda d: d["detection"]["grid"].update(columns=9), "schema_invalid"),
            (lambda d: d["detection"]["grid"].update(rows=True), "schema_invalid"),
            (lambda d: d["detection"]["cells"].pop(), "coverage_invalid"),
            (lambda d: d["detection"]["cells"][0].append("o1"), "coverage_invalid"),
            (lambda d: d["detection"]["cells"][0].__setitem__(0, "o9"), "reference_invalid"),
            (lambda d: d["detection"]["cells"][0].__setitem__(0, "o3"), "count_invalid"),
            (lambda d: d["detection"]["observed"][0].update(rgb=[1, 2, 256]), "schema_invalid"),
            (lambda d: d["detection"]["observed"][0].update(rgb=[True, 2, 3]), "schema_invalid"),
            (lambda d: d["detection"]["observed"][1].update(id="o1"), "duplicate_id"),
            (lambda d: d["detection"]["observed"][1].update(rgb=list(d["detection"]["observed"][0]["rgb"])), "duplicate_observation"),
            (lambda d: d["detection"]["observed"][0].update(kind="guess"), "schema_invalid"),
            (lambda d: d["detection"]["observed"][0].update(spread=float("nan")), "schema_invalid"),
            (lambda d: d["detection"]["texts"][0].update(text="7"), "text_invalid"),
            (lambda d: d["detection"]["texts"][0].update(box=[5, 5, 4, 6]), "geometry_invalid"),
            (lambda d: d["detection"]["texts"][1].update(id=d["detection"]["texts"][0]["id"]), "duplicate_id"),
            (lambda d: d["detection"]["suggestions"]["printed"][0].update(text="t999"), "reference_invalid"),
            (lambda d: d["detection"]["preview"].update(width=5000, height=5000), "schema_invalid"),
            (lambda d: d["review"].update(guess=True), "schema_invalid"),
            (lambda d: d["review"].update(construction="spiral"), "schema_invalid"),
            (lambda d: d["review"]["legend"][0].update(observed=["o9"]), "reference_invalid"),
            (lambda d: d["review"]["legend"][1].update(observed=["o1"]), "duplicate_binding"),
            (lambda d: d["review"]["legend"][0].update(label="t999"), "reference_invalid"),
            (lambda d: d["review"]["legend"][0].update(kind="symbol"), "binding_invalid"),
            (lambda d: d["review"]["legend"][0].update(rs="k"), "schema_invalid"),
            (lambda d: d["review"]["legend"][0].update(key=""), "schema_invalid"),
            (lambda d: d["review"]["rows"][0].update(row=99), "reference_invalid"),
            (lambda d: d["review"]["rows"][1].update(row=1), "schema_invalid"),
            (lambda d: d["review"]["rows"][0].update(side="front"), "schema_invalid"),
            (lambda d: d["review"]["rows"][0].update(basis="stated"), "schema_invalid"),
            (lambda d: d["review"]["rows"][0].update(printed=-1), "schema_invalid"),
            (lambda d: d["review"]["cells"].append({"row": 1, "column": 1, "observed": "o2", "note": ""}), "schema_invalid"),
            (lambda d: d["review"]["cells"].append({"row": 1, "column": 99, "observed": "o2", "note": "why"}), "reference_invalid"),
            (lambda d: d["review"]["typed"].append({"id": "y1", "text": "Cream", "box": [1, 1, 2, 2]}), "typed_not_allowed"),
            (lambda d: d["review"]["repeats"].append({"id": "r1", "axis": "diagonal", "columns": [1, 2], "rows": [1, 2], "times": {"count": 2},
                                                      "order": 1, "within": None, "text": None}), "schema_invalid"),
            (lambda d: d["review"]["repeats"].append({"id": "r1", "axis": "horizontal", "columns": [1, 2], "rows": [1, 2], "times": {"count": 0},
                                                      "order": 1, "within": None, "text": None}), "zero_unstated"),
            (lambda d: d["review"]["repeats"].append({"id": "r1", "axis": "horizontal", "columns": [1, 2], "rows": [1, 2], "times": {"per_size": [2]},
                                                      "order": 1, "within": None, "text": None}), "schema_invalid"),
            (lambda d: d["review"]["repeats"].append({"id": "r1", "axis": "horizontal", "columns": [1, 2], "rows": [1, 2], "times": {"count": 2},
                                                      "order": 1, "within": "r9", "text": None}), "reference_invalid"),
            (lambda d: d["review"]["counts"].append({"row": 1, "size": None, "stitches": 8, "text": None}), "schema_invalid"),
            (lambda d: d["review"]["sizes"].update(set=["S", "S"]), "duplicate_id"),
            (lambda d: d["review"]["sizes"].update(applies=["M"]), "schema_invalid"),
            (lambda d: d["review"].update(notes="x" * 501), "schema_invalid"),
            (lambda d: d["derived"].update(more=1), "schema_invalid"),
            (lambda d: d["diagnostics"].append({"code": "made_up", "severity": "advisory", "count": 1, "cells": [], "ref": None}), "schema_invalid"),
            (lambda d: d["summary"].update(approvable=False), "document_mismatch"),
            (lambda d: d["derived"]["cells"][0].__setitem__(0, "o3"), "document_mismatch"),
            (lambda d: d["diagnostics"].clear(), "document_mismatch"),
        ]
        for index, (change, code) in enumerate(cases):
            with self.subTest(index=index, code=code):
                self.refuse(change, code)

    def test_a_derivation_never_trusts_unchecked_input(self):
        for broken in ({"grid": None}, None, [], "review"):
            with self.subTest(broken=str(broken)[:20]), self.assertRaises(document.Invalid):
                document.derive(copy.deepcopy(self.found), broken, document.CURRENT_PROFILE)
        with self.assertRaises(document.Invalid):
            document.derive({"source": {}}, document.empty_review(), document.CURRENT_PROFILE)

    def test_empty_cells_mean_nothing_until_chosen(self):
        data, meta = F.symbols(["|| -|", "| - |", "|  ||"], {"|": "k on RS, p on WS", "-": "no stitch"}, grey="-")
        found = R.detected(data, PDF, meta["region"], meta["legend_region"])
        kinds = sorted(item["kind"] for item in found["observed"])
        self.assertEqual(kinds, ["empty", "fill", "glyph"])
        review = R.complete(found, symbols={"|": ("k", "p", "k on RS")}, terminology="us")
        grey = next(item["id"] for item in found["observed"] if item["kind"] == "fill")
        no_stitch = words = R.texts_by(found)["- = no stitch"]
        for entry in review["legend"]:
            if entry["observed"] == [grey]:
                entry.update(kind="no_stitch", label=no_stitch, key="▪")
        doc = R.derived(found, review)
        self.assertNotIn("empty_untreated", R.codes(doc))
        self.assertIn("background", {entry["kind"] for entry in doc["review"]["legend"]})
        for kind in ("absent", "no_stitch", "background"):
            changed = copy.deepcopy(review)
            for entry in changed["legend"]:
                if entry["kind"] == "background":
                    entry["kind"] = kind
            self.assertEqual({e["kind"] for e in R.derived(found, changed)["review"]["legend"]} & {kind}, {kind})
        unbound = copy.deepcopy(review)
        unbound["legend"] = [entry for entry in unbound["legend"] if entry["kind"] != "background"]
        doc = R.derived(found, unbound)
        self.assertIn("empty_untreated", R.codes(doc, "blocking"))
        self.assertTrue(words)

    def test_an_unknown_glyph_blocks_and_a_missing_legend_blocks(self):
        symbols = {"|": ("k", "p", "| ="), "-": ("p", "k", "- ="), "O": ("yo", "yo", "O ="), "/": ("k2tog", "p2tog", "/ =")}
        review = R.complete(self.glyphs, symbols=symbols, terminology="us")
        doc = R.derived(self.glyphs, review)
        star = next(item["id"] for item in self.glyphs["observed"] if item["text"] == "*")
        [unknown] = [d for d in doc["diagnostics"] if d["code"] == "unmapped_observation"]
        self.assertEqual((unknown["ref"], unknown["cells"]), (star, [[4, 2]]))   # the cell it is in
        self.assertFalse(doc["summary"]["approvable"])
        for entry in review["legend"]:
            entry["label"] = None
        self.assertIn("legend_label_missing", R.codes(R.derived(self.glyphs, review), "blocking"))

    def test_symbol_meanings_are_side_aware_and_counted(self):
        symbols = {"|": ("k", "p", "| ="), "-": ("p", "k", "- ="), "O": ("yo", "yo", "O ="), "/": ("k2tog", "p2tog", "/ =")}
        review = R.complete(self.glyphs, symbols=symbols, terminology="us")
        star = next(item["id"] for item in self.glyphs["observed"] if item["text"] == "*")
        review["cells"].append({"row": 4, "column": 2, "observed": next(i["id"] for i in self.glyphs["observed"] if i["text"] == "|"),
                                "note": "The legend has no star; the designer's errata say knit"})
        doc = R.derived(self.glyphs, review)
        self.assertTrue(doc["summary"]["approvable"], doc["diagnostics"])
        self.assertIn("corrected_cells", R.codes(doc, "advisory"))
        rows = {item["row"]: item for item in doc["derived"]["counts"]}
        self.assertEqual((rows[1]["consumed"], rows[1]["produced"]), (4, 6))   # ||OO|| on WS: p p yo yo p p
        self.assertEqual((rows[2]["consumed"], rows[2]["produced"]), (5, 6))   # |/O|O| on RS: k k2tog yo k yo k
        self.assertNotIn(star, {value for row in doc["derived"]["cells"] for value in row})
        no_ws = copy.deepcopy(review)
        for entry in no_ws["legend"]:
            if entry["key"] == "O":
                entry["ws"] = None
        self.assertIn("ws_meaning_missing", R.codes(R.derived(self.glyphs, no_ws), "blocking"))
        uk = copy.deepcopy(review)
        uk.update(craft="crochet", terminology="uk")
        with self.assertRaises(document.Invalid):   # knitting operations are not crochet ones
            R.derived(self.glyphs, uk)
        self.assertEqual((document.operation_name("short", "uk"), document.operation_name("short", "us")), ("dc", "sc"))
        stated = copy.deepcopy(review)
        stated["counts"].append({"row": 2, "size": None, "stitches": 5, "text": next(iter(R.texts_by(self.glyphs).values()))})
        self.assertIn("count_mismatch", R.codes(R.derived(self.glyphs, stated), "blocking"))
        stated["counts"][0]["stitches"] = 6
        self.assertNotIn("count_mismatch", R.codes(R.derived(self.glyphs, stated)))
        self.assertIn("terms_unconfirmed", R.codes(R.derived(self.glyphs, {**review, "terminology": "not_applicable"}), "blocking"))

    def test_whole_width_repeats_are_included_in_stated_counts(self):
        data, meta = F.symbols(["||||", "||||"], {"|": "knit"})
        found = R.detected(data, PDF, meta["region"], meta["legend_region"])
        review = R.complete(found, symbols={"|": ("k", "p", "| =")}, terminology="us")
        text = next(iter(R.texts_by(found).values()))
        review["sizes"] = {"set": ["S", "M"], "applies": "all"}
        review["repeats"] = [
            {"id": "r1", "axis": "horizontal", "columns": [1, 4], "rows": [1, 2],
             "times": {"per_size": [0, 2]}, "order": 1, "within": None, "text": text},
            {"id": "r2", "axis": "horizontal", "columns": [2, 3], "rows": [1, 2],
             "times": {"count": 3}, "order": 2, "within": "r1", "text": text},
        ]
        review["counts"] = [{"row": 1, "size": size, "stitches": count, "text": text}
                            for size, count in (("S", 0), ("M", 16))]
        doc = R.derived(found, review)
        self.assertTrue(doc["summary"]["approvable"], doc["diagnostics"])
        review["counts"][1]["stitches"] = 4  # the unrepeated grid is not the reviewed instruction
        self.assertIn("count_mismatch", R.codes(R.derived(found, review), "blocking"))
        review["repeats"][1].update(columns=[1, 4], rows=[1, 1])
        review["counts"][1]["stitches"] = 24
        self.assertNotIn("count_mismatch", R.codes(R.derived(found, review)))
        review["counts"] = review["counts"][:1]
        review["repeats"][1]["times"] = {"unknown": "unstated"}
        doc = R.derived(found, review)
        self.assertNotIn("count_not_comparable", R.codes(doc))  # zero outer turns stay known
        review["repeats"] = [{**review["repeats"][0], "id": f"r{i}", "order": i} for i in range(1, 33)]
        doc = R.derived(found, review)
        self.assertIn("repeat_invalid", R.codes(doc, "blocking"))
        self.assertIn("count_not_comparable", R.codes(doc))  # no arithmetic over ambiguous overlapping repeats

    def test_repeats_declare_axis_nesting_and_size(self):
        base = copy.deepcopy(self.review)
        text = next(iter(R.texts_by(self.found).values()))
        repeat = lambda id_, axis, columns, rows, times, order, within=None: {"id": id_, "axis": axis, "columns": columns, "rows": rows,
                                                                              "times": times, "order": order, "within": within, "text": text}
        good = copy.deepcopy(base)
        good["sizes"] = {"set": ["S", "M", "L"], "applies": "all"}
        good["repeats"] = [repeat("r1", "vertical", [1, 8], [1, 4], {"count": 2}, 1),
                           repeat("r2", "horizontal", [3, 6], [1, 4], {"per_size": [1, 2, 0]}, 2, "r1"),
                           repeat("r3", "horizontal", [1, 4], [5, 6], {"unknown": "unstated"}, 3)]
        doc = R.derived(self.found, good)
        self.assertTrue(doc["summary"]["approvable"], doc["diagnostics"])
        self.assertIn("repeat_times_unknown", R.codes(doc, "advisory"))
        crossing = copy.deepcopy(good)
        crossing["repeats"][2] = repeat("r3", "horizontal", [5, 8], [3, 5], {"count": 2}, 3)
        self.assertEqual({d["ref"] for d in R.derived(self.found, crossing)["diagnostics"] if d["code"] == "repeat_invalid"}, {"r1", "r2", "r3"})
        unnamed = copy.deepcopy(good)
        unnamed["repeats"][1]["within"] = None   # inside another one without saying so
        self.assertIn("repeat_invalid", R.codes(R.derived(self.found, unnamed), "blocking"))
        narrow = copy.deepcopy(good)
        narrow["repeats"][0]["columns"] = [1, 7]   # a vertical repeat repeats whole rows
        self.assertIn("repeat_invalid", R.codes(R.derived(self.found, narrow), "blocking"))
        deep = copy.deepcopy(good)
        deep["repeats"].append(repeat("r4", "horizontal", [4, 5], [2, 3], {"count": 2}, 4, "r2"))
        self.assertIn("repeat_invalid", R.codes(R.derived(self.found, deep), "blocking"))

    def test_colours_that_are_close_must_be_told_apart(self):
        palette = {"A": ("Red", (200, 40, 40)), "B": ("Brick", (205, 50, 45)), "C": ("Sky", (120, 170, 220))}
        data, meta = F.colourwork(["AABBC", "BBAAC", "CCCCC"], palette, 20, 100, 150)
        found = R.detected(data, PDF, meta["region"], meta["legend_region"])
        self.assertEqual(len([o for o in found["observed"] if o["kind"] == "fill"]), 3)   # vector colours are exact, never merged by guess
        review = R.complete(found, palette)
        doc = R.derived(found, review)
        [ambiguous] = [d for d in doc["diagnostics"] if d["code"] == "colour_ambiguous"]
        self.assertEqual(ambiguous["severity"], "blocking")
        first, second = ambiguous["ref"].split("~")
        told = copy.deepcopy(review)
        told["distinct"] = [sorted([first, second])]
        self.assertNotIn("colour_ambiguous", R.codes(R.derived(found, told)))
        merged = copy.deepcopy(review)
        merged["merge"] = [{"from": second, "into": first}]
        merged["legend"] = [entry for entry in merged["legend"] if entry["observed"] != [second]]
        doc = R.derived(found, merged)
        self.assertNotIn("colour_ambiguous", R.codes(doc))
        self.assertNotIn(second, {value for row in doc["derived"]["cells"] for value in row})

    def test_a_grid_change_leaves_earlier_decisions_outdated(self):
        from app.charts import run

        carried = run._carried(self.review)
        self.assertEqual(carried["legend"], [])
        self.assertEqual(carried["rows"], [])
        self.assertIsNone(carried["grid"])
        self.assertEqual(carried["outdated"], len(self.review["legend"]) + len(self.review["rows"]) + 1)
        self.assertEqual((carried["construction"], carried["craft"], carried["title"]), ("flat", "knitting", "Chart A"))
        doc = R.derived(self.found, carried)
        self.assertIn("outdated_decisions", R.codes(doc, "advisory"))
        self.assertIn("grid_unconfirmed", R.codes(doc, "blocking"))
        other = copy.deepcopy(self.review)
        other["grid"] = "0" * 64   # a confirmation of another grid confirms nothing here
        self.assertIn("grid_unconfirmed", R.codes(R.derived(self.found, other), "blocking"))

    def test_corrections_need_a_reason_and_mostly_corrected_is_said(self):
        review = copy.deepcopy(self.review)
        teal = self.found["cells"][0][2]
        review["cells"] = [{"row": r, "column": c, "observed": teal, "note": "Matches the printed photo"} for r in (1, 2) for c in range(1, 9)]
        doc = R.derived(self.found, review)
        self.assertTrue(doc["summary"]["approvable"])
        self.assertTrue({"corrected_cells", "mostly_corrected"} <= R.codes(doc, "advisory"))
        self.assertEqual(doc["summary"]["corrected"], 16)
        merged = copy.deepcopy(self.glyphs)
        merged["observed"].append({"id": "o9", "kind": "merged", "rgb": None, "text": "OO|", "cells": 1, "spread": 0.0})
        merged["observed"][0]["cells"] -= 1
        first = merged["observed"][0]["id"]
        spot = next((r, c) for r, row in enumerate(merged["cells"]) for c, v in enumerate(row) if v == first)
        merged["cells"][spot[0]][spot[1]] = "o9"
        review = R.complete(merged, symbols={"|": ("k", "p", "|")}, terminology="us")
        with self.assertRaises(document.Invalid):   # a word across cells cannot be bound to any meaning
            bad = copy.deepcopy(review)
            bad["legend"].append({"id": "l99", "kind": "symbol", "observed": ["o9"], "label": None, "key": "?", "rs": "k", "ws": "p"})
            R.derived(merged, bad)
        doc = R.derived(merged, review)
        self.assertIn("unsupported_cell", R.codes(doc, "blocking"))
        with self.assertRaises(document.Invalid):   # nor can a cell be corrected into it
            bad = copy.deepcopy(review)
            bad["cells"].append({"row": 1, "column": 1, "observed": "o9", "note": "words"})
            R.derived(merged, bad)


def _expected(meta, palette, found):
    return R.letters(found, palette) == meta["grid"]


class Detection(unittest.TestCase):
    """Reading invented charts: what was drawn comes back, in varied sizes, positions, palettes, legend words and ways."""

    def test_three_colourwork_grids_and_their_raster_renderings_agree(self):
        cases = [(F.GRID_A, F.PALETTE_A, 24, 120, 200, {}, "{key}: {name}"),
                 (F.GRID_B, F.PALETTE_B, 14, 60, 120, {"size": F.landscape(F.A4)}, "{name} ({key})"),
                 (F.GRID_C, F.PALETTE_C, 9, 200, 300, {}, "Colour {key} is {name}")]
        for grid, palette, cell, x0, top, more, legend in cases:
            with self.subTest(size=f"{len(grid[0])}x{len(grid)}"):
                data, meta = F.colourwork(grid, palette, cell, x0, top, legend=legend, **more)
                started = time.monotonic()
                vector = R.detected(data, PDF, meta["region"], meta["legend_region"])
                raster = R.detected(data, PDF, meta["region"], kind="raster")
                self.assertLess(time.monotonic() - started, 10)
                self.assertEqual((vector["source"]["kind"], raster["source"]["kind"]), ("pdf_vector", "pdf_raster"))
                self.assertEqual(R.letters(vector, palette), grid)
                self.assertEqual(R.letters(raster, palette), grid)
                self.assertEqual([o["cells"] for o in vector["observed"]], [o["cells"] for o in raster["observed"]])
                for a, b in zip(vector["grid"]["x_edges"] + vector["grid"]["y_edges"], raster["grid"]["x_edges"] + raster["grid"]["y_edges"]):
                    self.assertLess(abs(a - b), 1.0)   # the same lattice in the same page units
                for v, r in zip(vector["observed"], raster["observed"]):
                    self.assertLessEqual(colour.difference(v["rgb"], r["rgb"]), document.SETTINGS_V1["same_colour"])
                names = {name for _key, (name, _rgb) in palette.items()}
                self.assertTrue(all(any(name in t["text"] for t in vector["texts"]) for name in names))   # legend words, as printed
                printed = {s["row"]: (s["printed"], s["at"]) for s in vector["suggestions"]["printed"]}
                self.assertEqual(printed[1], (len(grid), "left" if len(grid) % 2 == 0 else "right"))
                self.assertEqual(raster["source"]["render"], {"dpi": 150})
                doc = R.derived(vector, R.complete(vector, palette))
                self.assertTrue(doc["summary"]["approvable"], doc["diagnostics"])

    def test_an_unruled_picture_is_not_read_as_a_grid(self):
        data, meta = F.colourwork(F.GRID_B, F.PALETTE_B, 14, 60, 120, size=F.landscape(F.A4), stroke=False)
        self.assertEqual(R.detected(data, PDF, meta["region"])["source"]["kind"], "pdf_vector")
        with self.assertRaises(detect.Refused) as caught:
            R.detected(data, PDF, meta["region"], kind="raster")
        self.assertEqual(caught.exception.code, "no_lattice")

    def test_pictures_turned_upright_and_their_marks(self):
        for fmt, media, orientation in (("PNG", "image/png", 1), ("JPEG", "image/jpeg", 6), ("JPEG", "image/jpeg", 3), ("PNG", "image/png", 8)):
            with self.subTest(fmt=fmt, orientation=orientation):
                data, meta = F.raster(F.GRID_B, F.PALETTE_B, fmt=fmt, orientation=orientation, cell=16)
                found = R.detected(data, media, meta["region"])
                self.assertEqual((found["source"]["kind"], found["source"]["orientation"], found["source"]["text_layer"]), ("image_raster", orientation, False))
                self.assertEqual(R.letters(found, F.PALETTE_B), F.GRID_B)
                doc = R.derived(found, R.complete(found, F.PALETTE_B))
                self.assertTrue(doc["summary"]["approvable"], doc["diagnostics"])
                self.assertIn("typed_labels", R.codes(doc, "advisory"))   # words for a picture without text are said to be typed
        data, meta = F.raster(F.GRID_A, F.PALETTE_A, mark=(1, 2))
        found = R.detected(data, "image/png", meta["region"])
        self.assertEqual(R.letters(found, F.PALETTE_A)[1], "ABXAABBA")
        self.assertIn("unsupported_cell", R.codes(R.derived(found, R.complete(found, F.PALETTE_A)), "blocking"))

    def test_glyphs_their_unknowns_and_words_across_cells(self):
        data, meta = F.symbols(F.SYMBOL_GRID, F.SYMBOL_LEGEND)
        found = R.detected(data, PDF, meta["region"], meta["legend_region"])
        self.assertEqual((found["source"]["kind"], R.letters(found, {})), ("pdf_glyph", F.SYMBOL_GRID))
        self.assertEqual([t["text"] for t in found["texts"]], [f"{k} = {v}" for k, v in F.SYMBOL_LEGEND.items()])
        data, meta = F.symbols(F.SYMBOL_GRID, F.SYMBOL_LEGEND, merged_row=0, cell=10)
        found = R.detected(data, PDF, meta["region"], meta["legend_region"])
        merged = [o for o in found["observed"] if o["kind"] == "merged"]
        self.assertTrue(merged and all(len(o["text"]) > 1 for o in merged))
        self.assertTrue(all(o["text"] in "||OO||" for o in merged))   # kept as the source wrote it, never split by width
        data, meta = F.symbols(F.SYMBOL_GRID, {})   # no legend at all
        found = R.detected(data, PDF, meta["region"], None)
        self.assertEqual(found["texts"], [])
        doc = R.derived(found, R.complete(found, symbols={"|": ("k", "p", "|")}, terminology="us"))
        self.assertIn("legend_label_missing", R.codes(doc, "blocking"))

    def test_two_panels_on_one_page_are_two_charts(self):
        palette = {"A": ("Moss", (90, 130, 60)), "B": ("Sand", (230, 210, 170))}

        def second(c):
            for r, line in enumerate(["BBAA", "AABB", "BABA"]):
                for col, key in enumerate(line):
                    F._rgb(c, palette[key][1])
                    c.rect(380 + col * 16, 842 - 200 - (r + 1) * 16, 16, 16, fill=1, stroke=1)
        data, meta = F.colourwork(["AABBAB", "BBAABA"], palette, 16, 100, 200, extra=second)
        left = R.detected(data, PDF, meta["region"])
        right = R.detected(data, PDF, [370, 190, 450, 252])
        self.assertEqual((left["grid"]["columns"], left["grid"]["rows"], right["grid"]["columns"], right["grid"]["rows"]), (6, 2, 4, 3))
        self.assertEqual(R.letters(right, palette), ["BBAA", "AABB", "BABA"])
        with self.assertRaises(detect.Refused) as caught:   # both at once is not one chart
            R.detected(data, PDF, [90, 190, 460, 252])
        self.assertIn(caught.exception.code, ("several_lattices", "irregular_lattice"))

    def test_refusals_keep_the_region_unresolved(self):
        for maker, code in ((F.schematic, "curves"), (F.radial, "curves"), (F.two_lattices, "several_lattices")):
            data, meta = maker()
            with self.subTest(code=code), self.assertRaises(detect.Refused) as caught:
                R.detected(data, PDF, meta["region"])
            self.assertEqual(caught.exception.code, code)
        data, meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200)
        for region, page, code in (([0, 0, 900, 900], 1, "region_outside"), (meta["region"], 2, "page_outside"), ([20, 20, 60, 60], 1, "no_lattice")):
            with self.subTest(code=code), self.assertRaises(detect.Refused) as caught:
                R.detected(data, PDF, region, page=page)
            self.assertEqual(caught.exception.code, code)

    def test_turned_and_cropped_pages_bind_the_same_coordinates(self):
        data, meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200, rotate=90)
        width, height = F.A4
        x0, x1 = 120, 120 + 8 * 24
        y_top = width - 200   # drawn on the turned page box (height x width)
        y_bottom = y_top - 6 * 24
        region = [y_bottom - 2, x0 - 22, y_top + 2, x1 + 22]   # turned a quarter: the page's x is now down, its y across
        vector = R.detected(data, PDF, region)
        raster = R.detected(data, PDF, region, kind="raster")
        self.assertEqual((vector["source"]["rotate"], vector["source"]["frame"]), (90, {"width": round(width, 2), "height": round(height, 2), "unit": "pt"}))
        self.assertEqual((vector["grid"]["columns"], vector["grid"]["rows"]), (6, 8))
        self.assertEqual(R.letters(vector, F.PALETTE_A), R.letters(raster, F.PALETTE_A))
        self.assertEqual(len(vector["suggestions"]["printed"]), 0)   # numbers now sit above and below the turned grid, not beside rows
        crop = (100, 100, 500, 742)
        data, meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200, crop=crop)
        shifted = [meta["region"][0] - 100, meta["region"][1] - (842 - 742), meta["region"][2] - 100, meta["region"][3] - 100]
        vector = R.detected(data, PDF, shifted)
        raster = R.detected(data, PDF, shifted, kind="raster")
        self.assertEqual(vector["source"]["frame"], {"width": 400.0, "height": 642.0, "unit": "pt"})
        self.assertEqual(R.letters(vector, F.PALETTE_A), F.GRID_A)
        self.assertEqual(R.letters(raster, F.PALETTE_A), F.GRID_A)
        self.assertEqual(vector["suggestions"]["printed"][0]["printed"], 6)   # text from the same cropped frame

    def test_source_bytes_are_checked_before_anything_is_read(self):
        data, meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200)
        path = R.tempfile.NamedTemporaryFile(delete=False)
        path.write(data)
        path.close()
        base = {"selection": {"page": 1, "region": meta["region"], "legend_region": None, "kind": "auto"}}
        for source, code in (({"sha256": "0" * 64, "size": len(data)}, "source_changed"), ({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data) + 1}, "source_changed")):
            with self.subTest(code=code), self.assertRaises(detect.Refused) as caught:
                detect.detect({**base, "source": {"path": path.name, "media_type": PDF, **source}}, lambda: False, time.monotonic() + 30)
            self.assertEqual(caught.exception.code, code)


class Scenarios(StorageCase):
    def test_chart_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "chart_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_row_and_adds_only_empty_tables(self):
        self.run_step(TWENTY)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0021_charts")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.dump()
        with closing(sqlite3.connect(self.db)) as conn:
            schema_after = {row[0]: row[1] for row in conn.execute("SELECT name, sql FROM sqlite_master")}
        schema_before = {row[1]: row[3] for row in before[0]}
        kept = {name: sql for name, sql in schema_after.items() if not name.removeprefix("sqlite_autoindex_").startswith(ADDED)
                and not name.startswith(("idx_chart_", "chart_", "pattern_revision_chart", 'share_charts', 'submission_round_charts', 'community_version_charts',
                                         'received_charts', 'submission_charts', 'community_charts'))
                and not name.removeprefix('sqlite_autoindex_').startswith(('chart_', 'share_charts', 'submission_round_charts', 'community_version_charts'))}
        self.assertEqual((set(schema_before) - set(kept), set(kept) - set(schema_before)), (set(), set()))
        for name, sql in schema_before.items():   # v22 deliberately adds chart places to these three tables
            if name not in ("project_positions", "project_cues", "project_bookmarks"):
                self.assertEqual(kept[name], sql, name)
        self.assertEqual({name for name in schema_after if name in ADDED}, set(ADDED))
        for table in set(before[1]) - {"schema_migrations", "sessions", "pattern_search"}:
            old_columns = before[1][table][0].keys() if before[1][table] else ()
            projected = [{key: row[key] for key in old_columns} for row in after[table]]
            self.assertEqual(projected, before[1][table], table)
        for table in ADDED:
            self.assertEqual(after[table], [], table)   # nothing is read or approved by an upgrade
        self.assertTrue(before[1]["pattern_revision_native"] and before[1]["pattern_revision_native_received"] and before[1]["project_sessions"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][20]["report_json"]),
                         {"revisions_kept": len(before[1]["pattern_revisions"]), "approved_native_kept": len(before[1]["pattern_revision_native"]),
                          "received_native_kept": 1, "projects_kept": len(before[1]["project_sessions"])})
        [snapshot] = (self.data / "backups").glob("before-v0021-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER))

    def test_a_library_with_charts_restores_into_an_empty_volume_from_the_command_line(self):
        facts = json.loads(self.run_step(CHARTED).splitlines()[-1])
        volume = self.root / "empty volume"
        volume.mkdir()
        alone = self.python("-c", "import json, os, sys; os.environ['KNITTING_DATA_DIR'] = sys.argv[1]; from app import cli; code = cli.main(['restore-backup', sys.argv[2]]); "
                                  "print(json.dumps(sorted(m for m in sys.modules if m.startswith('app.')))); sys.exit(code)", str(volume), facts["archive"])
        self.assertEqual(alone.returncode, 0, alone.stdout + alone.stderr)
        loaded = json.loads(alone.stdout.strip().splitlines()[-1])
        self.assertFalse({"app.main", "app.core.foundation", "app.charts.service", "app.charts.detect"} & set(loaded), loaded)
        for digest in facts["files"]:
            self.assertTrue((volume / "revisions" / "blobs" / digest[:2] / digest).is_file(), digest)
        with closing(sqlite3.connect(volume / "recipes.db")) as conn:
            self.assertEqual(conn.execute("SELECT chart_sha256 FROM pattern_revision_chart").fetchall(), [(facts["chart"],)])
            self.assertEqual(dict(conn.execute("SELECT id, status FROM chart_drafts").fetchall()), facts["drafts"])


# A database of version 20 made by the app: Ana's approved written pattern, passed on to Ben, who copied it; a project
# of each pinned to the approved and the received version.
TWENTY = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:20]
upgrade.available = lambda: earlier
import native_scenarios
from project_scenarios import new_id
from app.projects import service as projects
from app.native import places
# The schema-20 app read positions before the chart column existed.
def old_position(conn, project_id):
    row = dict(conn.execute('SELECT source,page,page_offset,scroll_y,zoom,section,cue,native,revision FROM project_positions WHERE project_id=?', (project_id,)).fetchone())
    return {**row, 'native': places.read(row['native'])}
projects._position = old_position
native_scenarios.Native.setUpClass()
h = native_scenarios.Native()
h.setUp()
recipe, _source, _extraction, draft = h.drafted(terminology='us')
approved = h.ok(h.approve(h.ok(h.save(draft, h.resolved(draft)))))['revision']['id']
for client, name in ((h.ana, 'ana.knits'), (h.ben, 'ben')):
    h.ok(client.put('/api/sharing/name', json={'name': name}))
body = {'kind': 'pattern', 'id': recipe, 'recipient': 'ben', 'basis': 'own_work', 'rights': {'copy': True},
        'native': {'revision': approved, 'explanations': {'c1': 'The printed XL count is wrong; this is the count the stitches give.'}}}
seen = h.ok(h.ana.post('/api/sharing/preview', json=body))
share = h.ok(h.ana.post('/api/shares', json={**body, 'operation_id': new_id(), 'expect': seen['expect']}))['share']
made = h.ok(h.ben.post(f"/api/shared/{share['id']}/copy", json={'operation_id': new_id()}))
h.ok(h.ana.post('/api/projects', json={'recipe_id': recipe, 'revision_id': approved}))
h.ok(h.ben.post('/api/projects', json={'recipe_id': made['recipe_id'], 'revision_id': made['native_revision_id']}))
"""

# After the upgrade, no version has a chart, and Ana can read, review and approve one.
AFTER = """
import time
import chart_fixtures as F, chart_review as R
from app.core.database import database
from project_scenarios import new_id
ana, ben = sign_in(TestClient(app), 'ana'), sign_in(TestClient(app), 'ben')
with database() as conn:
    mine = conn.execute("SELECT r.recipe_id, r.id FROM pattern_revisions r JOIN pattern_revision_native n ON n.revision_id=r.id").fetchall()
    theirs = conn.execute("SELECT r.recipe_id, r.id FROM pattern_revisions r JOIN pattern_revision_native_received x ON x.revision_id=r.id").fetchall()
for client, rows in ((ana, mine), (ben, theirs)):
    for recipe, revision in rows:
        assert client.get(f'/api/recipes/{recipe}/revisions/{revision}/charts').json() == {'items': []}
        assert all(item['charts'] == 0 for item in client.get(f'/api/recipes/{recipe}/revisions').json()['revisions'])
data, meta = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200)
recipe = ana.post('/api/recipes', data={'title': 'After'}, files=[('files', ('c.pdf', data, 'application/pdf'))]).json()['id']
revision = ana.post(f'/api/recipes/{recipe}/revisions').json()['id']
asset = next(i['id'] for i in ana.get(f'/api/recipes/{recipe}/revisions/{revision}/chart-sources').json()['items'] if i['role'] == 'pdf')
draft = ana.post(f'/api/recipes/{recipe}/chart-drafts', json={'operation_id': new_id(), 'revision_id': revision, 'asset_id': asset,
                 'selection': {'page': 1, 'region': meta['region'], 'legend_region': meta['legend_region'], 'kind': 'auto'}}).json()
for _ in range(800):
    draft = ana.get(f"/api/chart-drafts/{draft['id']}").json()
    if draft['status'] not in ('queued', 'running'):
        break
    time.sleep(0.025)
assert draft['status'] == 'open', draft
review = R.complete(ana.get(f"/api/chart-drafts/{draft['id']}/document").json()['document']['detection'], F.PALETTE_A)
saved = ana.post(f"/api/chart-drafts/{draft['id']}/save", json={'operation_id': new_id(), 'base_version': draft['version'],
                 'base_sha256': draft['document_sha256'], 'review': review}).json()
made = ana.post(f"/api/chart-drafts/{draft['id']}/approve", json={'operation_id': new_id(), 'version': saved['version'], 'document_sha256': saved['document_sha256'],
                'source_revision_id': revision, 'file_sha256': saved['file_sha256'], 'source_reviewed': True})
assert made.status_code == 200, made.text
assert len(ana.get(f"/api/recipes/{recipe}/revisions/{made.json()['revision']['id']}/charts").json()['items']) == 1
print('after-ok')
"""

# A library of this version with an approved chart, an open draft and one being read, and its backup.
CHARTED = """
import json
import chart_scenarios
from app.backups import service as backups
from app.charts import service
chart_scenarios.Charts.setUpClass()
h = chart_scenarios.Charts()
h.setUp()
recipe, revision, asset = h.chart_pattern()
draft, approved = h.approved(recipe, revision)
kept = h.drafted(recipe, revision, asset)
service._paused.set()
waiting = h.ok(h.create(recipe, revision, asset))
run = backups._begin('manual', None)
assert backups._run(run) == 'succeeded'
[chart] = h.rows('SELECT chart_sha256, preview_sha256 FROM pattern_revision_chart WHERE revision_id=?', approved['id'])
print(json.dumps({'archive': str(backups.FOLDER / run['file_name']), 'chart': chart[0], 'files': [*chart, kept['document_sha256']],
                  'drafts': {draft['id']: 'approved', kept['id']: 'open', waiting['id']: 'interrupted'}}))
"""


if __name__ == "__main__":
    unittest.main()
