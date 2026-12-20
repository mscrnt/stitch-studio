"""Reading order for the words of a PDF page, and the lines of a text file: pure functions, no files and no programs.

Every word that the PDF tool found is in exactly one line, and every line in exactly one region. Nothing is dropped:
what this cannot place with confidence keeps the order in which the tool gave it, and the page says so
(`reading_order_uncertain`). One and two columns are supported, with lines that cross both columns (headings, wide
paragraphs) cutting the page into bands that are read one after the other. Text in the outer strips of a page, repeated
lines at the top or bottom, and bare page numbers are marked as candidates with a reason; they stay in the text and in
the order. Nothing here knows what a pattern says."""
import hashlib
import re
from statistics import median

# Shares of the page. Chosen for printed pages in general, not for any one file.
TOP_BAND, BOTTOM_BAND = 0.08, 0.92     # repeated text above or below these is a header or footer candidate
MARGIN_STRIP = 0.08                    # a line entirely within the outer 8% of the width is in the margin
NARROW = 0.55                          # a line narrower than this share of the text width can belong to one column
MOST_NARROW_SHARE = 0.5                # a two-column page has mostly narrow lines
LEAST_PER_COLUMN = 3
GAP_IN_LINE = 1.5                      # a horizontal gap of more than this many line heights splits a tool line
LEAST_GAP_POINTS = 10.0
PARAGRAPH_GAP = 0.8                    # a vertical gap of more than this many line heights starts a new region
HEADING = 1.35                         # a line this much taller than the page's usual line is a heading
TABLE_ROWS, TABLE_CELLS = 3, 3
OVERLAP = 0.5

_PAGE_NUMBER = re.compile(r"^(?:\w{1,8}\.?\s+)?\d{1,4}(?:\s*(?:/|\w{1,3}|-|–)\s*\d{1,4})?$", re.UNICODE)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def length(text: str) -> int:
    """Offsets and lengths are counted in Unicode code points, as Python counts a str."""
    return len(text)


def _box(items) -> list[float]:
    return [min(i["bbox"][0] for i in items), min(i["bbox"][1] for i in items), max(i["bbox"][2] for i in items), max(i["bbox"][3] for i in items)]


def _height(item) -> float:
    return item["bbox"][3] - item["bbox"][1]


def _centre_y(item) -> float:
    return (item["bbox"][1] + item["bbox"][3]) / 2


# ── PDF pages ────────────────────────────────────────────────────────────────

def lines_of(number: int, tool_lines: list[list[dict]]) -> list[dict]:
    """Lines in the tool's order. A tool line is split where a gap is far wider than its words are tall, so that two
    columns that the tool read as one line become two. Every word ends up in exactly one line."""
    lines = []
    for words in tool_lines:
        if not words:
            continue
        unit = max(median(_height(w) for w in words) * GAP_IN_LINE, LEAST_GAP_POINTS)
        part = [words[0]]
        for previous, word in zip(words, words[1:]):
            if word["bbox"][0] - previous["bbox"][2] > unit:
                lines.append(part)
                part = []
            part.append(word)
        lines.append(part)
    return [{"id": f"p{number}l{index + 1}", "words": [w["id"] for w in part], "bbox": _round(_box(part)),
             "text": " ".join(w["text"] for w in part)} for index, part in enumerate(lines)]


def _round(box):
    return [round(value, 2) for value in box]


def _rows(lines: list[dict]) -> list[list[dict]]:
    """Lines whose vertical middles are close, left to right; rows top to bottom."""
    rows: list[list[dict]] = []
    for line in sorted(lines, key=lambda l: (_centre_y(l), l["bbox"][0])):
        if rows and abs(_centre_y(line) - _centre_y(rows[-1][0])) <= max(_height(rows[-1][0]), _height(line)) / 2:
            rows[-1].append(line)
        else:
            rows.append([line])
    return [sorted(row, key=lambda l: l["bbox"][0]) for row in rows]


def _table_like(lines: list[dict]) -> bool:
    return sum(len(row) >= TABLE_CELLS for row in _rows(lines)) >= TABLE_ROWS


def _overlapping(words: list[dict]) -> bool:
    """Whether two words cover much of the same place, which happens with text over text. Bucketed, so not quadratic."""
    cells: dict[tuple[int, int], list[list[float]]] = {}
    for word in words:
        x0, y0, x1, y1 = word["bbox"]
        area = max((x1 - x0) * (y1 - y0), 1e-6)
        for cx in range(int(x0 // 40), int(x1 // 40) + 1):
            for cy in range(int(y0 // 40), int(y1 // 40) + 1):
                for other in cells.get((cx, cy), ()):
                    ox = min(x1, other[2]) - max(x0, other[0])
                    oy = min(y1, other[3]) - max(y0, other[1])
                    if ox > 0 and oy > 0 and ox * oy > OVERLAP * min(area, other[4]):
                        return True
                cells.setdefault((cx, cy), []).append([x0, y0, x1, y1, area])
    return False


def _sideways(words: list[dict]) -> bool:
    """Whether most longer words stand upright on the page as it is displayed: text turned by a quarter."""
    longer = [w for w in words if len(w["text"]) >= 3]
    upright = [w for w in longer if (w["bbox"][3] - w["bbox"][1]) > 1.5 * (w["bbox"][2] - w["bbox"][0])]
    return bool(longer) and len(upright) * 2 > len(longer)


def _gutters(lines: list[dict], left: float, right: float) -> list[tuple[float, float]]:
    """Empty vertical bands between narrow lines, inside the text area, at least as wide as a line is tall."""
    width = right - left
    narrow = [l for l in lines if l["bbox"][2] - l["bbox"][0] <= NARROW * width]
    if not narrow:
        return []
    least = max(median(_height(l) for l in lines), 4.0)
    covered = sorted((l["bbox"][0], l["bbox"][2]) for l in narrow)
    gaps, reach = [], covered[0][1]
    for start, end in covered[1:]:
        if start - reach >= least:
            gaps.append((reach, start))
        reach = max(reach, end)
    return gaps


def _decoration(page: dict, lines: list[dict], repeated: set[str]) -> dict[str, tuple[str, str]]:
    """Line id: (kind, reason) for header, footer and page-number candidates."""
    found = {}
    for line in lines:
        y = _centre_y(line) / page["height"]
        band = "top" if y < TOP_BAND else "bottom" if y > BOTTOM_BAND else None
        if band is None:
            continue
        if _PAGE_NUMBER.match(line["text"].strip()):
            found[line["id"]] = ("page_number_candidate", f"page_number_form_{band}")
        elif normal(line["text"]) in repeated:
            found[line["id"]] = ("header_candidate" if band == "top" else "footer_candidate", f"repeated_{band}")
    return found


def normal(text: str) -> str:
    """How repeated header and footer lines are compared: case, numbers and spacing do not count."""
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.casefold())).strip()


def band_texts(page: dict, lines: list[dict]) -> set[str]:
    """Texts in the top and bottom bands of one page, to find what repeats across pages."""
    return {f"{'top' if _centre_y(l) / page['height'] < TOP_BAND else 'bottom'}:{normal(l['text'])}" for l in lines
            if not (TOP_BAND <= _centre_y(l) / page["height"] <= BOTTOM_BAND) and normal(l["text"])}


def order_page(page: dict, words: list[dict], lines: list[dict], repeated_bands: set[str], profile=None) -> dict:
    """Regions, the proposed order and diagnostics of one page that has words. `repeated_bands`: band texts seen on
    more than one page, as band_texts() gives them."""
    width, height = page["width"], page["height"]
    by_id = {l["id"]: l for l in lines}
    tool_order = [l["id"] for l in lines]
    repeated = {text.split(":", 1)[1] for text in repeated_bands
                if text.startswith("top:") or text.startswith("bottom:")}
    decoration = _decoration(page, lines, repeated)
    margin = {l["id"] for l in lines if l["id"] not in decoration
              and (l["bbox"][2] <= MARGIN_STRIP * width or l["bbox"][0] >= (1 - MARGIN_STRIP) * width)}
    if profile is not None:
        from app.extraction import column_layout, community_layout, paragraph_layout

        if profile not in (community_layout.PROFILE, column_layout.PROFILE, paragraph_layout.PROFILE):
            raise ValueError('Unknown layout profile')
        margin = community_layout.margins(lines, margin, decoration)
    body = [l for l in lines if l["id"] not in decoration and l["id"] not in margin]
    diagnostics, uncertain, layout = [], None, "single"

    if profile is None:
        if _sideways(words):
            uncertain = "rotated_text"
        elif _overlapping(words):
            uncertain = "overlapping_text"
        elif body:
            left, right = min(l["bbox"][0] for l in body), max(l["bbox"][2] for l in body)
            gutters = _gutters(body, left, right)
            narrow = [l for l in body if l["bbox"][2] - l["bbox"][0] <= NARROW * (right - left)]
            if len(gutters) >= 2 and len(narrow) >= MOST_NARROW_SHARE * len(body):
                uncertain = "many_columns_or_table"
            elif len(gutters) == 1 and len(narrow) >= MOST_NARROW_SHARE * len(body):
                gutter = gutters[0]
                sides = [[l for l in narrow if l["bbox"][2] <= gutter[0]], [l for l in narrow if l["bbox"][0] >= gutter[1]]]
                if min(len(side) for side in sides) < LEAST_PER_COLUMN:
                    uncertain = "ambiguous_columns"
                elif any(_table_like(side) for side in sides):
                    uncertain = "table_like"
                else:
                    layout = "two_column"
            elif _table_like(body):
                uncertain = "table_like"

        if uncertain:
            layout = "raw"
            diagnostics.append({"code": "reading_order_uncertain", "reason": uncertain})
            groups = _group_raw([l for l in (by_id[i] for i in tool_order) if l["id"] not in decoration and l["id"] not in margin])
        elif layout == "two_column":
            groups = _two_columns(body, gutter)
        else:
            groups = _paragraphs([l for row in _rows(body) for l in row])

    else:
        proposer = paragraph_layout if profile == paragraph_layout.PROFILE else column_layout if profile == column_layout.PROFILE else community_layout
        groups, layout, uncertain = proposer.propose(body, words)
        diagnostics = [{'code': 'reading_order_uncertain', 'reason': uncertain}] if uncertain else []

    usual = median(_height(l) for l in lines)
    regions = []

    def add(group: list[dict], kind: str, reason: str = ""):
        region = {"id": f"p{page['number']}r{len(regions) + 1}", "kind": kind, "lines": [l["id"] for l in group],
                  "bbox": _round(_box(group)), "text": "\n".join(l["text"] for l in group)}
        if kind == "body" and len(group) == 1 and _height(group[0]) >= HEADING * usual:
            region["kind"] = "heading"
        if reason:
            region["reason"] = reason
        region["sha256"], region["length"] = sha(region["text"]), length(region["text"])
        regions.append(region)
        return region

    for group in _decoration_groups(lines, decoration, "header_candidate", "page_number_candidate", top=True):
        add(group, decoration[group[0]["id"]][0], decoration[group[0]["id"]][1])
    on_top = len(regions)
    body_regions = [add(group, "body") for group in groups]
    for group in _decoration_groups(lines, decoration, "footer_candidate", "page_number_candidate", top=False):
        add(group, decoration[group[0]["id"]][0], decoration[group[0]["id"]][1])
    # Margin text goes after the body region that starts at or above it, so that a note stays beside what it is about.
    proposed = [r["id"] for r in regions]
    for group in _paragraphs([l for l in sorted((by_id[i] for i in margin), key=lambda l: (_centre_y(l), l["bbox"][0]))], same_column=True):
        region = add(group, "margin", "outside_text_area")
        top = region["bbox"][1]
        above = [r["id"] for r in body_regions if r["bbox"][1] <= top]
        proposed.insert(proposed.index(above[-1]) + 1 if above else on_top, region["id"])
        if not above:
            on_top += 1   # the next margin region without body above it goes after this one
    if margin:
        diagnostics.append({"code": "margin_content", "reason": "outside_text_area"})
    if decoration:
        diagnostics.append({"code": "decoration_candidates", "reason": "kept_in_text"})
    return {"layout": layout, "status": "uncertain" if uncertain else "ordered", "regions": regions,
            "original_order": tool_order, "proposed_order": proposed, "diagnostics": diagnostics}


def _decoration_groups(lines, decoration, kind, number_kind, top: bool):
    picked = [l for l in lines if l["id"] in decoration and (decoration[l["id"]][0] == kind or (
        decoration[l["id"]][0] == number_kind and (decoration[l["id"]][1].endswith("_top") == top)))]
    return [[l] for l in sorted(picked, key=lambda l: (_centre_y(l), l["bbox"][0]))]


def _paragraphs(ordered: list[dict], same_column: bool = False) -> list[list[dict]]:
    """Consecutive lines become one region while they follow closely, are about as tall, and overlap horizontally."""
    groups: list[list[dict]] = []
    for line in ordered:
        if groups:
            last = groups[-1][-1]
            gap = line["bbox"][1] - last["bbox"][3]
            tall = max(_height(line), _height(last))
            similar = max(_height(line), _height(last)) <= HEADING * max(min(_height(line), _height(last)), 1e-6)
            overlaps = min(line["bbox"][2], last["bbox"][2]) > max(line["bbox"][0], last["bbox"][0])
            if -tall / 2 <= gap <= PARAGRAPH_GAP * tall and similar and overlaps:
                groups[-1].append(line)
                continue
        groups.append([line])
    return groups


def _group_raw(lines: list[dict]) -> list[list[dict]]:
    """For an uncertain page: regions in the tool's order, one per line, so that nothing is joined by a guess."""
    return [[line] for line in lines]


def _two_columns(body: list[dict], gutter: tuple[float, float]) -> list[list[dict]]:
    """Bands between lines that cross the gutter: in each band the left column, then the right one."""
    crossing = lambda l: l["bbox"][0] < gutter[1] and l["bbox"][2] > gutter[0]
    ordered = sorted(body, key=lambda l: (l["bbox"][1], l["bbox"][0]))
    groups: list[list[dict]] = []
    band: list[dict] = []

    def close_band():
        left = sorted((l for l in band if l["bbox"][2] <= gutter[0]), key=lambda l: (l["bbox"][1], l["bbox"][0]))
        right = sorted((l for l in band if l not in left), key=lambda l: (l["bbox"][1], l["bbox"][0]))
        groups.extend(_paragraphs(left))
        groups.extend(_paragraphs(right))
        band.clear()

    spanning: list[dict] = []
    for line in ordered:
        if crossing(line):
            close_band()
            spanning.append(line)
        else:
            if spanning:
                groups.extend(_paragraphs(spanning))
                spanning = []
            band.append(line)
    close_band()
    if spanning:
        groups.extend(_paragraphs(spanning))
    return groups


# ── Text and Markdown ────────────────────────────────────────────────────────

_LINE = re.compile(r"([^\r\n]*)(\r\n|\n|\r|)")


class TooMany(Exception):
    """More pages or lines than the caller allows: counted while they are made, before the next one is."""

    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


def _pieces(text: str):
    """The parts of a text between form feeds, one at a time."""
    start = 0
    while (end := text.find("\f", start)) >= 0:
        yield text[start:end]
        start = end + 1
    yield text[start:]
_MARKDOWN_HEADING = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")


def text_pages(text: str, markdown: bool, most_lines: int | None = None, most_pages: int | None = None) -> list[dict]:
    """Pages of a decoded text: a form feed starts a new page. Lines keep their exact text and line ending, also blank
    lines; regions are paragraphs, runs of blank lines, and Markdown headings. Offsets count code points in the whole
    text, and joining every line with its ending, pages with form feeds, gives the text back exactly."""
    pages, offset, made = [], 0, 0
    for number, content in enumerate(_pieces(text), start=1):
        if most_pages is not None and number > most_pages:
            raise TooMany("pages")
        if number > 1:
            offset += 1   # the form feed
        lines, position = [], 0
        while position < len(content):
            match = _LINE.match(content, position)
            body, ending = match.group(1), match.group(2)
            made += 1
            if most_lines is not None and made > most_lines:
                raise TooMany("lines")
            lines.append({"id": f"p{number}l{len(lines) + 1}", "number": len(lines) + 1, "start": offset + position,
                          "end": offset + position + len(body), "text": body, "eol": ending})
            position = match.end()
        offset += len(content)
        regions, current = [], None
        for line in lines:
            kind = "blank" if not line["text"].strip() else "heading" if markdown and _MARKDOWN_HEADING.match(line["text"]) else "body"
            if current and current["kind"] == kind and kind != "heading":
                current["lines"].append(line["id"])
                current["_text"].append(line)
            else:
                current = {"id": f"p{number}r{len(regions) + 1}", "kind": kind, "lines": [line["id"]], "_text": [line]}
                regions.append(current)
        for region in regions:
            parts = region.pop("_text")
            region["text"] = "".join(p["text"] + p["eol"] for p in parts[:-1]) + parts[-1]["text"]
            region["start"], region["end"] = parts[0]["start"], parts[-1]["end"]
            region["sha256"], region["length"] = sha(region["text"]), length(region["text"])
        pages.append({"number": number, "kind": "text", "status": "ordered", "layout": "text", "lines": lines, "regions": regions,
                      "original_order": [l["id"] for l in lines], "proposed_order": [r["id"] for r in regions], "diagnostics": []})
    return pages


def rebuild(pages: list[dict]) -> str:
    """The decoded text that text_pages() was given."""
    return "\f".join("".join(l["text"] + l["eol"] for l in page["lines"]) for page in pages)
