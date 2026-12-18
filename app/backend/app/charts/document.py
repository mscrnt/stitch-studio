"""stitch-chart/1 (ADR-033, ST-101D1): one chart of a pattern, read from a selected region of one page of one file, as it
was observed and as its owner reviewed it.

A document has three parts that never mix:

- `detection`: what the extraction observed in the exact source bytes. Grid edges, one observation per kind of cell
  (a colour, a glyph, nothing, or something it cannot represent), the cells that point at them, and the source texts near
  the chart. Observations carry no meaning.
- `review`: what the owner decided. That the grid is right, which legend entry each observation means (with its source
  words, or words they typed for a picture without text), how rows are worked, repeats and sizes, stated counts, and cell
  corrections with a reason. Nothing is assumed: an empty cell is not background until somebody says so.
- `derived`, `diagnostics`, `summary`: computed from the two by derive(), never written by anybody.

validate() is the one check of a stored document: every key, type, bound, id and reference of the detection and the
review first, then derive() again and byte equality. It never extracts anything, so a document stays valid when the
extraction profile changes later (KNOWN_PROFILES only ever grows). Pure: no app imports, no files, no database."""
import hashlib
import json
import math
import re
import unicodedata

from app.charts import colour

SCHEMA, VERSION = "stitch-chart", 1

# ── Exact limits ─────────────────────────────────────────────────────────────
MOST_DOCUMENT = 8 * 1024 * 1024
MOST_REVIEW = 4 * 1024 * 1024
MOST_SIDE = 200                  # columns, rows
MOST_CELLS = MOST_SIDE * MOST_SIDE
MOST_OBSERVED, MOST_LEGEND, MOST_TEXTS, MOST_TYPED = 64, 64, 256, 64
MOST_TEXT, MOST_GLYPH, MOST_WORD, MOST_KEY, MOST_TITLE, MOST_NOTE = 2000, 3, 64, 8, 120, 500
MOST_REPEATS, MOST_DEPTH, MOST_TURNS = 32, 2, 10_000
MOST_SIZES, MOST_SIZE = 12, 40
MOST_CORRECTIONS, MOST_COUNTS, MOST_PAIRS = 4000, 400, 64
MOST_PRINTED, MOST_STITCHES = 100_000, 1_000_000
MOST_FRAME = 14_400.0            # points of a page, or pixels of a picture side (also MOST_PIXELS in detect.py)
MOST_LISTED_CELLS = 50           # cells named by one diagnostic

KINDS = ("pdf_vector", "pdf_glyph", "pdf_raster", "image_raster")
MEDIA = {"pdf_vector": ("application/pdf",), "pdf_glyph": ("application/pdf",), "pdf_raster": ("application/pdf",),
         "image_raster": ("image/png", "image/jpeg", "image/webp")}
OBSERVED_KINDS = ("fill", "glyph", "empty", "mark", "merged")
LEGEND_KINDS = {"colour": {"fill"}, "symbol": {"glyph"}, "no_stitch": {"fill", "glyph", "empty"},
                "background": {"fill", "empty"}, "absent": {"fill", "empty"}}
LABELLED = ("colour", "symbol", "no_stitch", "background")
CRAFTS, TERMINOLOGIES, CONSTRUCTIONS = ("knitting", "crochet", "other"), ("us", "uk", "not_applicable"), ("flat", "round")
SIDES, DIRECTIONS, BASES, AXES = ("rs", "ws"), ("right_to_left", "left_to_right"), ("stated", "confirmed"), ("horizontal", "vertical")
UNKNOWN_TIMES = ("unstated", "unclear")

# Single-cell operations, (stitches consumed, stitches made). Crochet operations are named by height, and shown in the
# chart's own terminology: a UK "dc" is never turned into a US "dc".
OPERATIONS = {
    "knitting": {"k": (1, 1), "p": (1, 1), "yo": (0, 1), "k2tog": (2, 1), "ssk": (2, 1), "p2tog": (2, 1), "sl1": (1, 1),
                 "ktbl": (1, 1), "ptbl": (1, 1)},
    "crochet": {"ch": (0, 1), "sl_st": (1, 1), "short": (1, 1), "half_tall": (1, 1), "tall": (1, 1)},
}
NAMES = {"us": {"sl_st": "sl st", "short": "sc", "half_tall": "hdc", "tall": "dc"},
         "uk": {"sl_st": "ss", "short": "dc", "half_tall": "htr", "tall": "tr"}}

SETTINGS_V1 = {"dpi": 150, "vector_tolerance_pt": 0.5, "raster_tolerance_px": 1.5, "raster_relative": 0.04, "ridge_offset_px": 4,
               "ridge_contrast": 24, "visible_luma": 88, "visible_share": 0.08, "line_cover": 0.5, "line_thickest_px": 6, "smallest_cell_pt": 3.0, "smallest_cell_px": 6,
               "inner": 0.6, "uniform_stddev": 18.0, "colour_metric": "cie76", "same_colour": 10.0, "ambiguous_colour": 20.0,
               "glyph_inside": 0.7, "mostly_corrected": 0.1, "preview_most_pixels": 4_000_000, "page_preview_side_px": 1600}


def settings_sha256(settings: dict) -> str:
    return hashlib.sha256(json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


PROFILE_NAME = "stitch-chart-extract"
KNOWN_PROFILES = {(PROFILE_NAME, 1): SETTINGS_V1}   # only ever added to
CURRENT_PROFILE = {"name": PROFILE_NAME, "version": 1, "settings_sha256": settings_sha256(SETTINGS_V1)}

BLOCKING = ("grid_unconfirmed", "construction_unconfirmed", "terms_unconfirmed", "unmapped_observation", "empty_untreated",
            "unsupported_cell", "colour_ambiguous", "legend_label_missing", "row_unconfirmed", "ws_meaning_missing", "numbering_invalid",
            "count_mismatch", "repeat_invalid")
ADVISORY = ("stitch_count_unknown", "repeat_times_unknown", "typed_labels", "corrected_cells", "mostly_corrected", "outdated_decisions",
            "edges_inferred", "count_not_comparable")
WHY = ("colour_placement", "unmapped", "side_unconfirmed", "unsupported")

_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_SHA = re.compile(r"[0-9a-f]{64}")


class Invalid(Exception):
    """code: what is wrong; path: where."""

    def __init__(self, code: str, path: str = ""):
        super().__init__(f"{code} at {path}" if path else code)
        self.code, self.path = code, path


def _need(ok, code: str, path: str) -> None:
    if not ok:
        raise Invalid(code, path)


def encode(document: dict) -> bytes:
    data = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(data) > MOST_DOCUMENT:
        raise Invalid("too_large")
    return data


def sha256_of(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ── Typed checks ─────────────────────────────────────────────────────────────

def _keys(value, required: set, optional: set, path: str) -> None:
    _need(isinstance(value, dict), "schema_invalid", path)
    _need(required <= set(value) <= required | optional, "schema_invalid", path)


def _integer(value, least: int, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= most


def _number(value, least: float, most: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and least <= value <= most


def _text(value, most: int, path: str, empty: bool = False) -> None:
    _need(isinstance(value, str) and (empty or value.strip()) and len(value) <= most, "schema_invalid", path)
    _need(not any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\n\t" for c in value), "schema_invalid", path)


def _id(value, path: str) -> None:
    _need(isinstance(value, str) and _ID.fullmatch(value) is not None, "schema_invalid", path)


def _list(value, most: int, path: str) -> list:
    _need(isinstance(value, list) and len(value) <= most, "schema_invalid", path)
    return value


def _box(value, frame: dict, path: str) -> None:
    _need(isinstance(value, list) and len(value) == 4 and all(_number(v, 0, MOST_FRAME) for v in value), "schema_invalid", path)
    _need(value[0] < value[2] <= frame["width"] and value[1] < value[3] <= frame["height"], "geometry_invalid", path)


def _rgb(value, path: str) -> None:
    _need(isinstance(value, list) and len(value) == 3 and all(_integer(v, 0, 255) for v in value), "schema_invalid", path)


_SOURCE = {"file_sha256", "file_size", "media_type", "kind", "page", "pages", "frame", "rotate", "orientation", "render", "region",
           "legend_region", "text_layer", "scope"}


def check_source(source) -> None:
    _keys(source, _SOURCE, set(), "detection.source")
    p = "detection.source"
    _need(isinstance(source["file_sha256"], str) and _SHA.fullmatch(source["file_sha256"]), "schema_invalid", f"{p}.file_sha256")
    _need(_integer(source["file_size"], 1, 1 << 40), "schema_invalid", f"{p}.file_size")
    _need(source["kind"] in KINDS, "schema_invalid", f"{p}.kind")
    _need(source["media_type"] in MEDIA[source["kind"]], "schema_invalid", f"{p}.media_type")
    pdf = source["kind"] != "image_raster"
    if pdf:
        _need(_integer(source["pages"], 1, 100_000) and _integer(source["page"], 1, source["pages"]), "schema_invalid", f"{p}.page")
        _need(source["rotate"] in (0, 90, 180, 270) and source["orientation"] is None, "schema_invalid", f"{p}.rotate")
    else:
        _need(source["page"] is None and source["pages"] is None and source["rotate"] == 0, "schema_invalid", f"{p}.page")
        _need(_integer(source["orientation"], 1, 8), "schema_invalid", f"{p}.orientation")
    frame = source["frame"]
    _keys(frame, {"width", "height", "unit"}, set(), f"{p}.frame")
    _need(frame["unit"] == ("pt" if pdf else "px") and _number(frame["width"], 1, MOST_FRAME) and _number(frame["height"], 1, MOST_FRAME),
          "schema_invalid", f"{p}.frame")
    raster = source["kind"] == "pdf_raster"
    _need(source["render"] == ({"dpi": SETTINGS_V1["dpi"]} if raster else None), "schema_invalid", f"{p}.render")
    _box(source["region"], frame, f"{p}.region")
    if source["legend_region"] is not None:
        _need(pdf, "schema_invalid", f"{p}.legend_region")
        _box(source["legend_region"], frame, f"{p}.legend_region")
    _need(isinstance(source["text_layer"], bool) and (pdf or not source["text_layer"]), "schema_invalid", f"{p}.text_layer")
    _need(source["scope"] == "selected_region", "schema_invalid", f"{p}.scope")


def check_detection(detection) -> None:
    """Every field of what was observed, and that it is one complete, consistent grid inside the selected region."""
    _keys(detection, {"source", "grid", "observed", "cells", "texts", "suggestions", "preview"}, set(), "detection")
    check_source(detection["source"])
    source = detection["source"]
    region, frame = source["region"], source["frame"]
    grid = detection["grid"]
    _keys(grid, {"columns", "rows", "x_edges", "y_edges", "inferred"}, set(), "detection.grid")
    _need(_integer(grid["columns"], 1, MOST_SIDE) and _integer(grid["rows"], 1, MOST_SIDE), "schema_invalid", "detection.grid")
    _need(_integer(grid["inferred"], 0, 2 * MOST_SIDE), "schema_invalid", "detection.grid.inferred")
    for axis, count, low, high in (("x_edges", grid["columns"], region[0], region[2]), ("y_edges", grid["rows"], region[1], region[3])):
        edges = _list(grid[axis], MOST_SIDE + 1, f"detection.grid.{axis}")
        _need(len(edges) == count + 1 and all(_number(v, 0, MOST_FRAME) for v in edges), "schema_invalid", f"detection.grid.{axis}")
        _need(all(a < b for a, b in zip(edges, edges[1:])) and low <= edges[0] and edges[-1] <= high, "geometry_invalid", f"detection.grid.{axis}")
    observed = _list(detection["observed"], MOST_OBSERVED, "detection.observed")
    ids = set()
    for index, item in enumerate(observed):
        p = f"detection.observed[{index}]"
        _keys(item, {"id", "kind", "rgb", "text", "cells", "spread"}, set(), p)
        _id(item["id"], f"{p}.id")
        _need(item["id"] not in ids, "duplicate_id", f"{p}.id")
        ids.add(item["id"])
        kind = item["kind"]
        _need(kind in OBSERVED_KINDS, "schema_invalid", f"{p}.kind")
        if kind == "fill":
            _rgb(item["rgb"], f"{p}.rgb")
        else:
            _need(item["rgb"] is None, "schema_invalid", f"{p}.rgb")
        if kind == "glyph":
            _text(item["text"], MOST_GLYPH, f"{p}.text")
            _need(" " not in item["text"], "schema_invalid", f"{p}.text")
        elif kind in ("merged", "mark") and item["text"] is not None:
            _text(item["text"], MOST_WORD, f"{p}.text")
        else:
            _need(item["text"] is None or kind in ("merged", "mark"), "schema_invalid", f"{p}.text")
        _need(kind != "merged" or item["text"] is not None, "schema_invalid", f"{p}.text")
        _need(_integer(item["cells"], 1, MOST_CELLS), "schema_invalid", f"{p}.cells")
        _need(_number(item["spread"], 0, 1000), "schema_invalid", f"{p}.spread")
    signatures = [(item["kind"], tuple(item["rgb"] or ()), item["text"]) for item in observed]
    _need(len(set(signatures)) == len(signatures), "duplicate_observation", "detection.observed")
    cells = _list(detection["cells"], MOST_SIDE, "detection.cells")
    _need(len(cells) == grid["rows"], "coverage_invalid", "detection.cells")
    counted: dict = {}
    for r, row in enumerate(cells):
        _need(isinstance(row, list) and len(row) == grid["columns"], "coverage_invalid", f"detection.cells[{r}]")
        for c, value in enumerate(row):
            _need(value in ids, "reference_invalid", f"detection.cells[{r}][{c}]")
            counted[value] = counted.get(value, 0) + 1
    _need(all(counted.get(item["id"], 0) == item["cells"] for item in observed), "count_invalid", "detection.observed")
    texts = _list(detection["texts"], MOST_TEXTS, "detection.texts")
    _need(not texts or source["text_layer"], "schema_invalid", "detection.texts")
    for index, item in enumerate(texts):
        p = f"detection.texts[{index}]"
        _keys(item, {"id", "box", "text", "length", "sha256"}, set(), p)
        _id(item["id"], f"{p}.id")
        _need(item["id"].startswith("t") and item["id"] not in ids, "duplicate_id", f"{p}.id")
        ids.add(item["id"])
        _box(item["box"], frame, f"{p}.box")
        _text(item["text"], MOST_TEXT, f"{p}.text")
        _need(item["length"] == len(item["text"]) and item["sha256"] == text_sha256(item["text"]), "text_invalid", f"{p}")
    suggestions = detection["suggestions"]
    _keys(suggestions, {"printed"}, set(), "detection.suggestions")
    seen_rows = set()
    for index, item in enumerate(_list(suggestions["printed"], MOST_SIDE, "detection.suggestions.printed")):
        p = f"detection.suggestions.printed[{index}]"
        _keys(item, {"row", "printed", "at", "text"}, set(), p)
        _need(_integer(item["row"], 1, grid["rows"]) and item["row"] not in seen_rows, "schema_invalid", f"{p}.row")
        seen_rows.add(item["row"])
        _need(_integer(item["printed"], 0, MOST_PRINTED) and item["at"] in ("left", "right"), "schema_invalid", p)
        _need(any(t["id"] == item["text"] for t in texts), "reference_invalid", f"{p}.text")
    preview = detection["preview"]
    if preview is not None:
        _keys(preview, {"sha256", "size", "width", "height", "media_type"}, set(), "detection.preview")
        _need(isinstance(preview["sha256"], str) and _SHA.fullmatch(preview["sha256"]) and _integer(preview["size"], 1, 64 * 1024 * 1024)
              and _integer(preview["width"], 1, 20_000) and _integer(preview["height"], 1, 20_000)
              and preview["width"] * preview["height"] <= SETTINGS_V1["preview_most_pixels"] and preview["media_type"] == "image/png",
              "schema_invalid", "detection.preview")


_REVIEW = {"grid", "construction", "craft", "terminology", "title", "title_ref", "sizes", "typed", "legend", "distinct", "merge", "rows",
           "repeats", "counts", "cells", "notes", "outdated"}


def empty_review() -> dict:
    return {"grid": None, "construction": None, "craft": None, "terminology": None, "title": "", "title_ref": None,
            "sizes": {"set": [], "applies": "all"}, "typed": [], "legend": [], "distinct": [], "merge": [], "rows": [], "repeats": [],
            "counts": [], "cells": [], "notes": "", "outdated": 0}


def review_sha256(review: dict) -> str:
    return sha256_of(review)


def check_review(review, detection: dict | None = None) -> None:
    """Every field of the owner's review; with the detection, also every reference into it."""
    _keys(review, _REVIEW, set(), "review")
    _need(len(json.dumps(review, ensure_ascii=False)) <= MOST_REVIEW, "too_large", "review")
    _need(review["grid"] is None or (isinstance(review["grid"], str) and _SHA.fullmatch(review["grid"])), "schema_invalid", "review.grid")
    _need(review["construction"] in (None, *CONSTRUCTIONS), "schema_invalid", "review.construction")
    _need(review["craft"] in (None, *CRAFTS), "schema_invalid", "review.craft")
    _need(review["terminology"] in (None, *TERMINOLOGIES), "schema_invalid", "review.terminology")
    _text(review["title"], MOST_TITLE, "review.title", empty=True)
    _text(review["notes"], MOST_NOTE, "review.notes", empty=True)
    _need(_integer(review["outdated"], 0, 100_000), "schema_invalid", "review.outdated")
    sizes = review["sizes"]
    _keys(sizes, {"set", "applies"}, set(), "review.sizes")
    labels = _list(sizes["set"], MOST_SIZES, "review.sizes.set")
    for index, label in enumerate(labels):
        _text(label, MOST_SIZE, f"review.sizes.set[{index}]")
    _need(len(set(labels)) == len(labels), "duplicate_id", "review.sizes.set")
    applies = sizes["applies"]
    _need(applies == "all" or (isinstance(applies, list) and applies and len(set(applies)) == len(applies)
                               and all(isinstance(v, str) and v in labels for v in applies)), "schema_invalid", "review.sizes.applies")
    typed_ids = set()
    for index, item in enumerate(_list(review["typed"], MOST_TYPED, "review.typed")):
        p = f"review.typed[{index}]"
        _keys(item, {"id", "text", "box"}, set(), p)
        _id(item["id"], f"{p}.id")
        _need(item["id"].startswith("y") and item["id"] not in typed_ids, "duplicate_id", f"{p}.id")
        typed_ids.add(item["id"])
        _text(item["text"], MOST_TEXT, f"{p}.text")
        _need(isinstance(item["box"], list) and len(item["box"]) == 4 and all(_number(v, 0, MOST_FRAME) for v in item["box"]),
              "schema_invalid", f"{p}.box")
    legend_ids, bound = set(), set()
    for index, item in enumerate(_list(review["legend"], MOST_LEGEND, "review.legend")):
        p = f"review.legend[{index}]"
        _keys(item, {"id", "kind", "observed", "label", "key", "rs", "ws"}, set(), p)
        _id(item["id"], f"{p}.id")
        _need(item["id"].startswith("l") and item["id"] not in legend_ids, "duplicate_id", f"{p}.id")
        legend_ids.add(item["id"])
        _need(item["kind"] in LEGEND_KINDS, "schema_invalid", f"{p}.kind")
        observed = _list(item["observed"], MOST_OBSERVED, f"{p}.observed")
        _need(observed, "schema_invalid", f"{p}.observed")
        for value in observed:
            _id(value, f"{p}.observed")
            _need(value not in bound, "duplicate_binding", f"{p}.observed")
            bound.add(value)
        _need(item["label"] is None or (isinstance(item["label"], str) and _ID.fullmatch(item["label"])), "schema_invalid", f"{p}.label")
        _text(item["key"], MOST_KEY, f"{p}.key")
        symbol = item["kind"] == "symbol"
        for side in ("rs", "ws"):
            value = item[side]
            _need(value is None or (symbol and isinstance(value, str) and any(value in ops for ops in OPERATIONS.values())), "schema_invalid", f"{p}.{side}")
        if symbol and review["craft"] in OPERATIONS:
            _need(all(item[s] is None or item[s] in OPERATIONS[review["craft"]] for s in ("rs", "ws")), "operation_invalid", p)
    pairs = set()
    for index, pair in enumerate(_list(review["distinct"], MOST_PAIRS, "review.distinct")):
        _need(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1], "schema_invalid", f"review.distinct[{index}]")
        for value in pair:
            _id(value, f"review.distinct[{index}]")
        key = tuple(sorted(pair))
        _need(key not in pairs and pair == sorted(pair), "duplicate_id", f"review.distinct[{index}]")
        pairs.add(key)
    merged_from = set()
    for index, item in enumerate(_list(review["merge"], MOST_PAIRS, "review.merge")):
        p = f"review.merge[{index}]"
        _keys(item, {"from", "into"}, set(), p)
        _id(item["from"], f"{p}.from")
        _id(item["into"], f"{p}.into")
        _need(item["from"] != item["into"] and item["from"] not in merged_from, "schema_invalid", p)
        merged_from.add(item["from"])
    _need(not merged_from & {item["into"] for item in review["merge"]}, "schema_invalid", "review.merge")   # one step, no chains
    _need(not merged_from & bound, "duplicate_binding", "review.merge")
    rows_seen = set()
    for index, item in enumerate(_list(review["rows"], MOST_SIDE, "review.rows")):
        p = f"review.rows[{index}]"
        _keys(item, {"row", "printed", "side", "direction", "basis", "text"}, set(), p)
        _need(_integer(item["row"], 1, MOST_SIDE) and item["row"] not in rows_seen, "schema_invalid", f"{p}.row")
        rows_seen.add(item["row"])
        _need(item["printed"] is None or _integer(item["printed"], 0, MOST_PRINTED), "schema_invalid", f"{p}.printed")
        _need(item["side"] in SIDES and item["direction"] in DIRECTIONS and item["basis"] in BASES, "schema_invalid", p)
        _need(item["text"] is None or (isinstance(item["text"], str) and _ID.fullmatch(item["text"])), "schema_invalid", f"{p}.text")
        _need(item["basis"] != "stated" or item["text"] is not None, "schema_invalid", f"{p}.text")
    repeat_ids, orders = set(), set()
    for index, item in enumerate(_list(review["repeats"], MOST_REPEATS, "review.repeats")):
        p = f"review.repeats[{index}]"
        _keys(item, {"id", "axis", "columns", "rows", "times", "order", "within", "text"}, set(), p)
        _id(item["id"], f"{p}.id")
        _need(item["id"].startswith("r") and item["id"] not in repeat_ids, "duplicate_id", f"{p}.id")
        repeat_ids.add(item["id"])
        _need(item["axis"] in AXES, "schema_invalid", f"{p}.axis")
        for axis in ("columns", "rows"):
            span = item[axis]
            _need(isinstance(span, list) and len(span) == 2 and all(_integer(v, 1, MOST_SIDE) for v in span) and span[0] <= span[1],
                  "schema_invalid", f"{p}.{axis}")
        _need(_integer(item["order"], 1, MOST_REPEATS) and item["order"] not in orders, "schema_invalid", f"{p}.order")
        orders.add(item["order"])
        _need(item["within"] is None or (isinstance(item["within"], str) and _ID.fullmatch(item["within"])), "schema_invalid", f"{p}.within")
        _need(item["text"] is None or (isinstance(item["text"], str) and _ID.fullmatch(item["text"])), "schema_invalid", f"{p}.text")
        times = item["times"]
        _need(isinstance(times, dict) and len(times) == 1, "schema_invalid", f"{p}.times")
        if "count" in times:
            _need(_integer(times["count"], 0, MOST_TURNS), "schema_invalid", f"{p}.times")
            _need(times["count"] or item["text"] is not None, "zero_unstated", f"{p}.times")
        elif "unknown" in times:
            _need(times["unknown"] in UNKNOWN_TIMES, "schema_invalid", f"{p}.times")
        else:
            _need("per_size" in times, "schema_invalid", f"{p}.times")
            values = _list(times["per_size"], MOST_SIZES, f"{p}.times.per_size")
            _need(labels and len(values) == len(labels) and all(v is None or _integer(v, 0, MOST_TURNS) for v in values), "schema_invalid", f"{p}.times")
            _need(all(v != 0 for v in values) or item["text"] is not None, "zero_unstated", f"{p}.times")
    _need(all(item["within"] is None or item["within"] in repeat_ids for item in review["repeats"]), "reference_invalid", "review.repeats")
    counted = set()
    for index, item in enumerate(_list(review["counts"], MOST_COUNTS, "review.counts")):
        p = f"review.counts[{index}]"
        _keys(item, {"row", "size", "stitches", "text"}, set(), p)
        _need(_integer(item["row"], 1, MOST_SIDE) and _integer(item["stitches"], 0, MOST_STITCHES), "schema_invalid", p)
        _need(item["size"] is None or item["size"] in labels, "schema_invalid", f"{p}.size")
        _need(isinstance(item["text"], str) and _ID.fullmatch(item["text"]), "schema_invalid", f"{p}.text")   # only what the source states
        key = (item["row"], item["size"])
        _need(key not in counted, "duplicate_id", p)
        counted.add(key)
    corrected = set()
    for index, item in enumerate(_list(review["cells"], MOST_CORRECTIONS, "review.cells")):
        p = f"review.cells[{index}]"
        _keys(item, {"row", "column", "observed", "note"}, set(), p)
        _need(_integer(item["row"], 1, MOST_SIDE) and _integer(item["column"], 1, MOST_SIDE), "schema_invalid", p)
        _need((item["row"], item["column"]) not in corrected, "duplicate_id", p)
        corrected.add((item["row"], item["column"]))
        _id(item["observed"], f"{p}.observed")
        _text(item["note"], MOST_NOTE, f"{p}.note")   # a correction always says why
    if detection is not None:
        _references(review, detection)


def _references(review: dict, detection: dict) -> None:
    """The review refers only to what this detection has, and only in ways it allows."""
    grid, source = detection["grid"], detection["source"]
    observed = {item["id"]: item for item in detection["observed"]}
    texts = {item["id"] for item in detection["texts"]} | {item["id"] for item in review["typed"]}
    _need(not review["typed"] or not source["text_layer"], "typed_not_allowed", "review.typed")
    frame = source["frame"]
    for index, item in enumerate(review["typed"]):
        _box(item["box"], frame, f"review.typed[{index}].box")
    _need(review["title_ref"] is None or review["title_ref"] in texts, "reference_invalid", "review.title_ref")
    for index, item in enumerate(review["legend"]):
        p = f"review.legend[{index}]"
        for value in item["observed"]:
            _need(value in observed, "reference_invalid", f"{p}.observed")
            _need(observed[value]["kind"] in LEGEND_KINDS[item["kind"]], "binding_invalid", f"{p}.observed")
        _need(item["label"] is None or item["label"] in texts, "reference_invalid", f"{p}.label")
    for index, pair in enumerate(review["distinct"]):
        _need(all(v in observed and observed[v]["kind"] == "fill" for v in pair), "reference_invalid", f"review.distinct[{index}]")
    for index, item in enumerate(review["merge"]):
        _need(all(item[k] in observed and observed[item[k]]["kind"] == "fill" for k in ("from", "into")), "reference_invalid", f"review.merge[{index}]")
    for index, item in enumerate(review["rows"]):
        _need(item["row"] <= grid["rows"], "reference_invalid", f"review.rows[{index}].row")
        _need(item["text"] is None or item["text"] in texts, "reference_invalid", f"review.rows[{index}].text")
    for index, item in enumerate(review["repeats"]):
        p = f"review.repeats[{index}]"
        _need(item["columns"][1] <= grid["columns"] and item["rows"][1] <= grid["rows"], "reference_invalid", p)
        _need(item["text"] is None or item["text"] in texts, "reference_invalid", f"{p}.text")
    for index, item in enumerate(review["counts"]):
        _need(item["row"] <= grid["rows"] and item["text"] in texts, "reference_invalid", f"review.counts[{index}]")
    for index, item in enumerate(review["cells"]):
        p = f"review.cells[{index}]"
        _need(item["row"] <= grid["rows"] and item["column"] <= grid["columns"], "reference_invalid", p)
        _need(item["observed"] in observed and observed[item["observed"]]["kind"] in ("fill", "glyph", "empty"), "reference_invalid", f"{p}.observed")


# ── Deriving ─────────────────────────────────────────────────────────────────

def _diagnostic(found: list, code: str, cells=(), ref: str | None = None, count: int | None = None) -> None:
    listed = sorted(set(cells))
    found.append({"code": code, "severity": "blocking" if code in BLOCKING else "advisory", "count": len(listed) if count is None else count,
                  "cells": [list(cell) for cell in listed[:MOST_LISTED_CELLS]], "ref": ref})


def _repeat_problems(review: dict, grid: dict) -> list[tuple[str, list]]:
    """Each repeat: a rectangle, cell-disjoint from every other one or strictly inside the one it names (or containing one
    that names it); at most two deep; a vertical repeat spans every column; the turns of one nesting chain stay bounded.
    Returns (repeat id, corner cells) of each repeat that is not."""
    repeats = {item["id"]: item for item in review["repeats"]}

    def inside(inner, outer) -> bool:
        return outer["columns"][0] <= inner["columns"][0] and inner["columns"][1] <= outer["columns"][1] \
            and outer["rows"][0] <= inner["rows"][0] and inner["rows"][1] <= outer["rows"][1] \
            and (inner["columns"], inner["rows"]) != (outer["columns"], outer["rows"])

    def overlap(one, other) -> bool:
        return not (one["columns"][1] < other["columns"][0] or other["columns"][1] < one["columns"][0]
                    or one["rows"][1] < other["rows"][0] or other["rows"][1] < one["rows"][0])

    def most(item) -> int:
        times = item["times"]
        if "count" in times:
            return times["count"]
        if "per_size" in times:
            return max((v for v in times["per_size"] if v is not None), default=1)
        return 1

    problems = []
    for item in review["repeats"]:
        parent = repeats[item["within"]] if item["within"] is not None else None
        bad = item["axis"] == "vertical" and item["columns"] != [1, grid["columns"]]
        if parent is not None:
            bad = bad or parent["within"] is not None or not inside(item, parent) or max(most(item), 1) * max(most(parent), 1) > MOST_TURNS
        for other in review["repeats"]:
            if other is not item and overlap(item, other):
                bad = bad or not ((item["within"] == other["id"] and inside(item, other)) or (other["within"] == item["id"] and inside(other, item)))
        if bad:
            (c0, c1), (r0, r1) = item["columns"], item["rows"]
            problems.append((item["id"], [(r, c) for r in (r0, r1) for c in (c0, c1)]))
    return problems


def _times(item: dict, size_index: int | None):
    times = item["times"]
    if "count" in times:
        return times["count"]
    if "per_size" in times and size_index is not None:
        return times["per_size"][size_index]
    return None


def _row_total(per_cell: list, row: int, repeats: list, size_index: int | None, columns: tuple, applied=frozenset()):
    """Stitches made in columns a..b of a row, with the horizontal repeats there worked as reviewed; None when not known."""
    a, b = columns
    inner = [item for item in repeats if item["axis"] == "horizontal" and item["rows"][0] <= row <= item["rows"][1]
             and a <= item["columns"][0] and item["columns"][1] <= b and item["id"] not in applied]
    top = [item for item in inner if not any(o is not item and o["columns"][0] <= item["columns"][0] and item["columns"][1] <= o["columns"][1]
                                             and o["rows"][0] <= item["rows"][0] and item["rows"][1] <= o["rows"][1]
                                             and (o["columns"], o["rows"]) != (item["columns"], item["rows"]) for o in inner)]
    total, column = 0, a
    for item in sorted(top, key=lambda x: x["columns"][0]):
        for c in range(column, item["columns"][0]):
            if per_cell[c - 1] is None:
                return None
            total += per_cell[c - 1]
        turns = _times(item, size_index)
        # Zero turns do no work, even if an inner repeat has an unknown count.
        part = 0 if turns == 0 else _row_total(per_cell, row, repeats, size_index, tuple(item["columns"]), applied | {item["id"]})
        if part is None or turns is None:
            return None
        total += part * turns
        column = item["columns"][1] + 1
    for c in range(column, b + 1):
        if per_cell[c - 1] is None:
            return None
        total += per_cell[c - 1]
    return total


def derive(detection: dict, review: dict, profile: dict) -> dict:
    """The document of this detection and review. Both are checked in full first; nothing here trusts them."""
    settings = _settings(profile)
    check_detection(detection)
    check_review(review, detection)
    grid = detection["grid"]
    rows, columns = grid["rows"], grid["columns"]
    observed = {item["id"]: item for item in detection["observed"]}
    diagnostics: list = []
    merged = {item["from"]: item["into"] for item in review["merge"]}
    matrix = [[merged.get(value, value) for value in row] for row in detection["cells"]]
    corrections = []
    for item in sorted(review["cells"], key=lambda x: (x["row"], x["column"])):
        before = matrix[item["row"] - 1][item["column"] - 1]
        corrections.append({"row": item["row"], "column": item["column"], "from": before, "to": item["observed"]})
        matrix[item["row"] - 1][item["column"] - 1] = item["observed"]
    present: dict = {}
    for r in range(rows):
        for c in range(columns):
            present.setdefault(matrix[r][c], []).append((r + 1, c + 1))
    if review["grid"] != sha256_of(detection):   # its ref is what confirming this grid sends: nothing to compute again elsewhere
        _diagnostic(diagnostics, "grid_unconfirmed", ref=sha256_of(detection), count=1)
    if review["construction"] is None:
        _diagnostic(diagnostics, "construction_unconfirmed", count=1)
    symbols = [item for item in review["legend"] if item["kind"] == "symbol"]
    if review["craft"] is None or review["terminology"] is None or (symbols and review["terminology"] == "not_applicable") \
            or (symbols and review["craft"] not in OPERATIONS):
        _diagnostic(diagnostics, "terms_unconfirmed", count=1)
    meaning = {}
    for item in review["legend"]:
        for value in item["observed"]:
            meaning[value] = item
        if item["kind"] in LABELLED and item["label"] is None:
            _diagnostic(diagnostics, "legend_label_missing", ref=item["id"], count=1)
    for value, cells in sorted(present.items()):
        kind = observed[value]["kind"]
        if kind in ("mark", "merged"):
            _diagnostic(diagnostics, "unsupported_cell", cells, ref=value)
        elif value not in meaning:
            _diagnostic(diagnostics, "empty_untreated" if kind == "empty" else "unmapped_observation", cells, ref=value)
    fills = sorted(v for v in present if observed[v]["kind"] == "fill")
    confirmed = {tuple(pair) for pair in review["distinct"]}
    for i, first in enumerate(fills):
        for second in fills[i + 1:]:
            if (first, second) not in confirmed and colour.difference(observed[first]["rgb"], observed[second]["rgb"]) < settings["ambiguous_colour"]:
                _diagnostic(diagnostics, "colour_ambiguous", present[first][:25] + present[second][:25], ref=f"{first}~{second}",
                            count=len(present[first]) + len(present[second]))
    decided = {item["row"]: item for item in review["rows"]}
    missing = [r for r in range(1, rows + 1) if r not in decided]
    if missing:
        _diagnostic(diagnostics, "row_unconfirmed", [(r, 1) for r in missing], count=len(missing))
    if review["construction"] == "round" and any(item["side"] != "rs" for item in review["rows"]):
        _diagnostic(diagnostics, "row_unconfirmed", [(item["row"], 1) for item in review["rows"] if item["side"] != "rs"], ref="round")
    printed = [item["printed"] for item in review["rows"]]
    if any(v is None for v in printed) and any(v is not None for v in printed) or len({v for v in printed if v is not None}) != sum(v is not None for v in printed):
        _diagnostic(diagnostics, "numbering_invalid", [(item["row"], 1) for item in review["rows"]], count=len(printed))
    repeat_problems = _repeat_problems(review, grid)
    for repeat_id, cells in repeat_problems:
        _diagnostic(diagnostics, "repeat_invalid", cells, ref=repeat_id, count=1)
    for item in review["repeats"]:
        if "unknown" in item["times"] or ("per_size" in item["times"] and None in item["times"]["per_size"]):
            _diagnostic(diagnostics, "repeat_times_unknown", ref=item["id"], count=1)
    counts, unknown_rows, ws_missing = [], [], []
    craft_ops = OPERATIONS.get(review["craft"], {})
    for r in range(1, rows + 1):
        decision = decided.get(r)
        side = decision["side"] if decision else None
        per_cell, why, cells = [], None, 0
        for c in range(1, columns + 1):
            value = matrix[r - 1][c - 1]
            entry = meaning.get(value)
            kind = observed[value]["kind"]
            if entry is not None and entry["kind"] == "absent":
                per_cell.append(0)
                continue
            cells += 1
            if kind in ("mark", "merged"):
                per_cell.append(None)
                why = why or "unsupported"
            elif entry is None:
                per_cell.append(None)
                why = why or "unmapped"
            elif entry["kind"] == "no_stitch":
                per_cell.append(0)
            elif entry["kind"] in ("colour", "background"):
                per_cell.append(None)
                why = why or "colour_placement"
            elif side is None:
                per_cell.append(None)
                why = why or "side_unconfirmed"
            else:
                op = entry[side]
                if op is None or op not in craft_ops:
                    per_cell.append(None)
                    if op is None and side == "ws":
                        ws_missing.append((r, c))
                    why = why or "unmapped"
                else:
                    per_cell.append(craft_ops[op])
        consumed = None if why else sum(v[0] for v in per_cell if v != 0)
        produced = None if why else sum(v[1] for v in per_cell if v != 0)
        counts.append({"row": r, "cells": cells, "consumed": consumed, "produced": produced, "why": why})
        if why and why != "unsupported":
            unknown_rows.append((r, 1))
    if ws_missing:
        _diagnostic(diagnostics, "ws_meaning_missing", ws_missing)
    if unknown_rows:
        _diagnostic(diagnostics, "stitch_count_unknown", unknown_rows, ref=None)
    labels = review["sizes"]["set"]
    for item in review["counts"]:
        row = counts[item["row"] - 1]
        size_index = labels.index(item["size"]) if item["size"] is not None else None
        per_cell = []
        if row["produced"] is not None:
            for c in range(1, columns + 1):
                entry = meaning.get(matrix[item["row"] - 1][c - 1])
                op = entry[decided[item["row"]]["side"]] if entry is not None and entry["kind"] == "symbol" else None
                per_cell.append(craft_ops[op][1] if op else 0)
        total = _row_total(per_cell, item["row"], review["repeats"], size_index, (1, columns)) if per_cell and not repeat_problems else None
        if total is None:
            _diagnostic(diagnostics, "count_not_comparable", [(item["row"], 1)], ref=item["text"])
        elif total != item["stitches"]:
            _diagnostic(diagnostics, "count_mismatch", [(item["row"], 1)], ref=item["text"])
    typed_used = {item["label"] for item in review["legend"]} & {item["id"] for item in review["typed"]}
    if typed_used:
        _diagnostic(diagnostics, "typed_labels", count=len(typed_used))
    if corrections:
        _diagnostic(diagnostics, "corrected_cells", [(item["row"], item["column"]) for item in corrections])
        if len(corrections) > settings["mostly_corrected"] * rows * columns:
            _diagnostic(diagnostics, "mostly_corrected", count=len(corrections))
    if review["outdated"]:
        _diagnostic(diagnostics, "outdated_decisions", count=review["outdated"])
    if grid["inferred"]:
        _diagnostic(diagnostics, "edges_inferred", count=grid["inferred"])
    diagnostics.sort(key=lambda d: (d["severity"] != "blocking", d["code"], d["ref"] or "", d["cells"]))
    blocking = sum(d["severity"] == "blocking" for d in diagnostics)
    unresolved = sum(len(cells) for value, cells in present.items() if observed[value]["kind"] in ("mark", "merged"))
    unmapped = sum(len(cells) for value, cells in present.items() if value not in meaning and observed[value]["kind"] not in ("mark", "merged"))
    summary = {"cells": rows * columns, "observations": len(present), "unmapped": unmapped, "unresolved": unresolved,
               "corrected": len(corrections), "blocking": blocking, "advisory": len(diagnostics) - blocking, "approvable": blocking == 0}
    return {"schema": SCHEMA, "version": VERSION, "profile": dict(profile), "detection": detection, "review": review,
            "derived": {"cells": matrix, "counts": counts, "corrections": corrections}, "diagnostics": diagnostics, "summary": summary}


def _settings(profile) -> dict:
    _keys(profile, {"name", "version", "settings_sha256"}, set(), "profile")
    settings = KNOWN_PROFILES.get((profile["name"], profile["version"])) if isinstance(profile["name"], str) and _integer(profile["version"], 1, 1000) else None
    _need(settings is not None and settings_sha256(settings) == profile["settings_sha256"], "profile_unknown", "profile")
    return settings


_TOP = {"schema", "version", "profile", "detection", "review", "derived", "diagnostics", "summary"}


def _check_derived(document: dict) -> None:
    """The computed parts have only their own keys and types; their values are then compared with derive()'s."""
    derived = document["derived"]
    _keys(derived, {"cells", "counts", "corrections"}, set(), "derived")
    _list(derived["cells"], MOST_SIDE, "derived.cells")
    _list(derived["counts"], MOST_SIDE, "derived.counts")
    _list(derived["corrections"], MOST_CORRECTIONS, "derived.corrections")
    for index, item in enumerate(_list(document["diagnostics"], 4 * MOST_LEGEND + MOST_REPEATS + 64, "diagnostics")):
        _keys(item, {"code", "severity", "count", "cells", "ref"}, set(), f"diagnostics[{index}]")
        _need(item["code"] in BLOCKING + ADVISORY, "schema_invalid", f"diagnostics[{index}].code")
    _keys(document["summary"], {"cells", "observations", "unmapped", "unresolved", "corrected", "blocking", "advisory", "approvable"}, set(), "summary")


def validate(document) -> dict:
    """A stored chart: exactly the document of its own detection and review. Returns it."""
    _keys(document, _TOP, set(), "document")
    _need(document["schema"] == SCHEMA and document["version"] == VERSION, "grammar_unsupported", "schema")
    _check_derived(document)
    made = derive(document["detection"], document["review"], document["profile"])
    _need(encode(made) == encode(document), "document_mismatch", "document")
    return document


def operation_name(operation: str, terminology: str) -> str:
    return NAMES.get(terminology, {}).get(operation, operation)
