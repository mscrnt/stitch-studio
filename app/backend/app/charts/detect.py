"""Reading one selected region of one page of one file into the `detection` of a stitch-chart/1 document. Runs only in the
limited child process (app/charts/run.py), on the exact bytes of a revision's file, with the Poppler programs and Pillow
that the image already has. Nothing here guesses a meaning: it finds a regular grid and says what each cell shows.

Profile stitch-chart-extract/1 (document.SETTINGS_V1):

- pdf_vector / pdf_glyph: `pdftocairo -svg` (page coordinates after /Rotate and the CropBox) gives filled rectangles,
  ruled segments and other shapes; `pdftotext -cropbox -bbox-layout` gives words in the same coordinates. Lattice lines
  are positions with enough ruled or filled support, clustered within 0.5 pt, at a regular pitch; an edge between two
  equal steps is inferred only as an exact multiple, and counted. A cell shows the last-painted lattice rectangle at its
  centre, or nothing; a word with most of its box in one cell is that cell's glyph; a word across cells is never split.
- pdf_raster / image_raster: `pdftoppm -cropbox -r 150` of the selected page of that file, or the picture turned upright
  by its EXIF orientation. Ruled lines are thin dark ridges across most of the grid; each cell's colour is the median of its
  inner 60 %, and a cell whose inner part is not one colour is a mark that this release cannot represent.

Whatever does not fit is refused with a code (Refused) and the region stays the person's to choose again."""
import hashlib
import io
import math
import re
import xml.etree.ElementTree as ET
from bisect import bisect_right
from pathlib import Path

from app.charts import colour
from app.charts.document import MOST_CELLS, MOST_GLYPH, MOST_OBSERVED, MOST_SIDE, MOST_TEXT, MOST_TEXTS, MOST_WORD, SETTINGS_V1, text_sha256
from app.extraction.tools import Stopped, run

MOST_PDF_BYTES = 64 * 1024 * 1024
MOST_IMAGE_BYTES = 64 * 1024 * 1024
MOST_PAGES = 500
MOST_PAGE_PT = 14_400.0
MOST_PIXELS = 40_000_000
MOST_SVG_BYTES = 32 * 1024 * 1024
MOST_SVG_ELEMENTS = 200_000
MOST_SVG_DEPTH = 64
MOST_WORDS = 20_000
REFUSALS = ("no_lattice", "irregular_lattice", "several_lattices", "curves", "raster_content", "too_many_cells", "too_many_kinds",
            "too_many_texts", "region_outside", "page_outside", "too_large", "unreadable")
S = SETTINGS_V1
_SVG = "{http://www.w3.org/2000/svg}"
_XH = "{http://www.w3.org/1999/xhtml}"
_NOT_XML = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class Refused(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _round(value: float) -> float:
    return round(float(value), 2) + 0.0


# ── The file ─────────────────────────────────────────────────────────────────

def checked(path: str, sha256: str, size: int, most: int) -> Path:
    """The file, if it is exactly the recorded one; read once to hash it, never kept in memory."""
    file = Path(path)
    try:
        found = file.stat().st_size
    except OSError:
        raise Refused("source_missing")
    if found != size:
        raise Refused("source_changed")
    if found > most:
        raise Refused("too_large")
    digest = hashlib.sha256()
    with file.open("rb") as reader:
        while chunk := reader.read(1024 * 1024):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        raise Refused("source_changed")
    return file


def pdf_page(path: Path, page: int, stop, deadline: float) -> dict:
    """Pages, and the displayed size (after /Rotate, of the CropBox) and turn of one page, from pdfinfo, before anything is drawn."""
    text = run(["pdfinfo", str(path)], stop, deadline, 1024 * 1024).decode("utf-8", "replace")
    found = re.search(r"^Pages:\s+(\d+)\s*$", text, re.M)
    if not found:
        raise Refused("unreadable")
    pages = int(found.group(1))
    if pages > MOST_PAGES:
        raise Refused("too_large")
    if not 1 <= page <= pages:
        raise Refused("page_outside")
    text = run(["pdfinfo", "-f", str(page), "-l", str(page), str(path)], stop, deadline, 1024 * 1024).decode("utf-8", "replace")
    size = re.search(rf"^Page\s+{page} size:\s+([0-9.]+) x ([0-9.]+) pts", text, re.M)
    turn = re.search(rf"^Page\s+{page} rot:\s+(\d+)", text, re.M)
    if not size or not turn:
        raise Refused("unreadable")
    width, height, rotate = float(size.group(1)), float(size.group(2)), int(turn.group(1)) % 360
    if rotate not in (0, 90, 180, 270) or not (0 < width <= MOST_PAGE_PT and 0 < height <= MOST_PAGE_PT):
        raise Refused("too_large" if rotate in (0, 90, 180, 270) else "unreadable")
    if rotate in (90, 270):
        width, height = height, width
    return {"pages": pages, "width": _round(width), "height": _round(height), "rotate": rotate}


def render(path: Path, page: int, dpi: float, box: list | None, stop, deadline: float):
    """The page (or a box of it, in points) drawn at dpi from these bytes, as an RGB picture."""
    from PIL import Image

    argv = ["pdftoppm", "-cropbox", "-r", f"{dpi:.4f}", "-f", str(page), "-l", str(page), "-png"]
    if box is not None:
        scale = dpi / 72
        x, y = int(math.floor(box[0] * scale)), int(math.floor(box[1] * scale))
        w, h = max(1, int(math.ceil(box[2] * scale)) - x), max(1, int(math.ceil(box[3] * scale)) - y)
        if w * h > MOST_PIXELS:
            raise Refused("too_large")
        argv += ["-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h)]
    data = run(argv + ["-singlefile", str(path)], stop, deadline, 200 * 1024 * 1024)   # one page, to standard output
    picture = Image.open(io.BytesIO(data))
    if picture.width * picture.height > MOST_PIXELS:
        raise Refused("too_large")
    return picture.convert("RGB")


def picture(path: Path):
    """A picture file, turned upright, after checking its size from its header."""
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MOST_PIXELS
    try:
        opened = Image.open(path)
        if opened.width * opened.height > MOST_PIXELS or max(opened.width, opened.height) > MOST_PAGE_PT:
            raise Refused("too_large")
        orientation = int(opened.getexif().get(0x0112, 1) or 1)
        upright = ImageOps.exif_transpose(opened).convert("RGB")
    except Refused:
        raise
    except Exception:   # Pillow says many things about a broken file
        raise Refused("unreadable")
    return upright, orientation if 1 <= orientation <= 8 else 1


def png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=False, compress_level=6)
    return out.getvalue()


def scaled(image, most_pixels: int):
    if image.width * image.height <= most_pixels:
        return image
    factor = math.sqrt(most_pixels / (image.width * image.height))
    return image.resize((max(1, int(image.width * factor)), max(1, int(image.height * factor))))


# ── Vector drawing ───────────────────────────────────────────────────────────

_NUMBER = re.compile(r"[MmLlHhVvZzCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TRANSFORM = re.compile(r"(matrix|translate|scale)\s*\(([^)]*)\)")


def _matrix(text: str | None) -> tuple:
    result = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in _TRANSFORM.findall(text or ""):
        values = [float(v) for v in re.split(r"[\s,]+", args.strip()) if v]
        if name == "matrix" and len(values) == 6:
            step = tuple(values)
        elif name == "translate" and values:
            step = (1.0, 0.0, 0.0, 1.0, values[0], values[1] if len(values) > 1 else 0.0)
        elif name == "scale" and values:
            step = (values[0], 0.0, 0.0, values[1] if len(values) > 1 else values[0], 0.0, 0.0)
        else:
            raise Refused("unreadable")
        result = _compose(result, step)
    return result


def _compose(m: tuple, n: tuple) -> tuple:
    a, b, c, d, e, f = m
    p, q, r, s, t, u = n
    return (a * p + c * q, b * p + d * q, a * r + c * s, b * r + d * s, a * t + c * u + e, b * t + d * u + f)


def _apply(m: tuple, x: float, y: float) -> tuple:
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _colour(text: str | None):
    if not text or text in ("none", "transparent"):
        return None
    found = re.fullmatch(r"\s*rgb\(\s*([0-9.]+)%\s*,\s*([0-9.]+)%\s*,\s*([0-9.]+)%\s*\)\s*", text)
    if found:
        return [max(0, min(255, round(float(v) * 255 / 100))) for v in found.groups()]
    found = re.fullmatch(r"\s*#([0-9a-fA-F]{6})\s*", text)
    if found:
        return [int(found.group(1)[i:i + 2], 16) for i in (0, 2, 4)]
    return [0, 0, 0]   # a paint this does not read: a colour, but no known one


def _subpaths(d: str, m: tuple) -> tuple[list, bool]:
    """Point lists of each subpath (closed ones end where they began), and whether there were curves."""
    tokens, paths, curved = _NUMBER.findall(d), [], False
    current, x, y, start, command, i = [], 0.0, 0.0, (0.0, 0.0), "M", 0

    def number():
        nonlocal i
        value = float(tokens[i])
        i += 1
        return value

    try:
        while i < len(tokens):
            if tokens[i].isalpha():
                command = tokens[i]
                i += 1
                if command in "Zz":
                    if current:
                        current.append(current[0])
                        paths.append(current)
                    current, (x, y) = [], start
                    continue
            if command in "Mm":
                if current:
                    paths.append(current)
                dx, dy = number(), number()
                x, y = (x + dx, y + dy) if command == "m" else (dx, dy)
                start, current = (x, y), [_apply(m, x, y)]
                command = "l" if command == "m" else "L"
            elif command in "Ll":
                dx, dy = number(), number()
                x, y = (x + dx, y + dy) if command == "l" else (dx, dy)
                current.append(_apply(m, x, y))
            elif command in "Hh":
                v = number()
                x = x + v if command == "h" else v
                current.append(_apply(m, x, y))
            elif command in "Vv":
                v = number()
                y = y + v if command == "v" else v
                current.append(_apply(m, x, y))
            else:   # a curve: only where it goes matters here
                curved = True
                count = {"C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}[command.upper()]
                values = [number() for _ in range(count)]
                points = [(values[k], values[k + 1]) for k in range(0, count - 1, 2)] if command.upper() != "A" else [(values[5], values[6])]
                for px, py in points:
                    current.append(_apply(m, px + x if command.islower() else px, py + y if command.islower() else py))
                x, y = (x + values[-2], y + values[-1]) if command.islower() else (values[-2], values[-1])
    except (IndexError, ValueError):
        raise Refused("unreadable")
    if current:
        paths.append(current)
    return paths, curved


def _axis_rect(points: list):
    """The box of a closed four-cornered axis-aligned subpath, or None."""
    corners = points[:-1] if len(points) == 5 and points[0] == points[-1] or (len(points) == 5 and math.dist(points[0], points[-1]) < 1e-6) else points
    if len(corners) != 4:
        return None
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        if abs(ax - bx) > 1e-3 and abs(ay - by) > 1e-3:
            return None
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    if max(xs) - min(xs) < 1e-3 or max(ys) - min(ys) < 1e-3:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def drawing(path: Path, page: int, stop, deadline: float) -> list[dict]:
    """What the page draws, in paint order: rect (filled and/or ruled), seg (a ruled straight axis-aligned line) and shape
    (anything else). Glyph outlines and clip paths are not drawing; text comes from words()."""
    data = run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), str(path), "-"], stop, deadline, MOST_SVG_BYTES)
    if re.search(rb"<!(DOCTYPE|ENTITY)", data[:4096] + b"", re.I) or b"<!ENTITY" in data:
        raise Refused("unreadable")
    items, count, stack, skip = [], 0, [((1.0, 0.0, 0.0, 1.0, 0.0, 0.0), None, None, 1.0)], 0
    try:
        for event, node in ET.iterparse(io.BytesIO(_NOT_XML.sub(b" ", data)), events=("start", "end")):
            if event == "end":
                if node.tag in (f"{_SVG}defs", f"{_SVG}clipPath", f"{_SVG}symbol", f"{_SVG}mask", f"{_SVG}pattern", f"{_SVG}marker"):
                    skip -= 1
                if node.tag == f"{_SVG}g" or node.tag == f"{_SVG}svg":
                    stack.pop()
                node.clear()
                continue
            count += 1
            if count > MOST_SVG_ELEMENTS or len(stack) > MOST_SVG_DEPTH:
                raise Refused("too_large")
            tag = node.tag
            if tag in (f"{_SVG}defs", f"{_SVG}clipPath", f"{_SVG}symbol", f"{_SVG}mask", f"{_SVG}pattern", f"{_SVG}marker"):
                skip += 1
                continue
            style = dict(part.split(":", 1) for part in (node.get("style") or "").split(";") if ":" in part)
            get = lambda key, inherited=None: (style.get(key) or node.get(key) or inherited)
            parent = stack[-1]
            if tag in (f"{_SVG}g", f"{_SVG}svg"):
                stack.append((_compose(parent[0], _matrix(node.get("transform"))), get("fill", parent[1]), get("stroke", parent[2]),
                              float(get("fill-opacity", parent[3]) or 1)))
                continue
            if skip or tag not in (f"{_SVG}path", f"{_SVG}rect", f"{_SVG}line", f"{_SVG}polyline", f"{_SVG}polygon", f"{_SVG}circle",
                                   f"{_SVG}ellipse", f"{_SVG}image"):
                continue
            m = _compose(parent[0], _matrix(node.get("transform")))
            fill, stroke = _colour(get("fill", parent[1])), _colour(get("stroke", parent[2]))
            opacity = float(get("fill-opacity", parent[3]) or 1)
            if tag == f"{_SVG}path":
                paths, curved = _subpaths(node.get("d") or "", m)
            elif tag == f"{_SVG}rect":
                x, y, w, h = (float(node.get(k) or 0) for k in ("x", "y", "width", "height"))
                paths, curved = [[_apply(m, x, y), _apply(m, x + w, y), _apply(m, x + w, y + h), _apply(m, x, y + h), _apply(m, x, y)]], False
            elif tag == f"{_SVG}line":
                paths, curved = [[_apply(m, float(node.get("x1") or 0), float(node.get("y1") or 0)),
                                  _apply(m, float(node.get("x2") or 0), float(node.get("y2") or 0))]], False
            elif tag == f"{_SVG}image":
                x, y, w, h = (float(node.get(k) or 0) for k in ("x", "y", "width", "height"))
                corners = [_apply(m, x, y), _apply(m, x + w, y + h)]
                items.append({"kind": "image", "box": _box_of(corners)})
                continue
            else:
                paths, curved = [], True
                items.append({"kind": "shape", "box": None})
                continue
            if fill is None and stroke is None:
                continue
            for points in paths:
                if len(points) < 2:
                    continue
                rect = None if curved else _axis_rect(points)
                if rect is not None:
                    items.append({"kind": "rect", "box": rect, "fill": fill, "opacity": opacity, "ruled": stroke is not None})
                    continue
                if not curved and stroke is not None and fill is None:
                    for (ax, ay), (bx, by) in zip(points, points[1:]):
                        if abs(ax - bx) < 1e-3 or abs(ay - by) < 1e-3:
                            if math.dist((ax, ay), (bx, by)) > 1e-3:
                                items.append({"kind": "seg", "box": _box_of([(ax, ay), (bx, by)])})
                        else:
                            items.append({"kind": "shape", "box": _box_of([(ax, ay), (bx, by)]), "curved": False})
                    continue
                items.append({"kind": "shape", "box": _box_of(points), "curved": curved})
    except ET.ParseError:
        raise Refused("unreadable")
    except (ValueError, OverflowError):
        raise Refused("unreadable")
    return items


def _box_of(points) -> tuple:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def words(path: Path, page: int, stop, deadline: float) -> tuple[list[list[dict]], bool]:
    """The page's lines of words in the same coordinates as the drawing (the CropBox, after /Rotate), and whether it has any."""
    data = run(["pdftotext", "-cropbox", "-bbox-layout", "-enc", "UTF-8", "-f", str(page), "-l", str(page), str(path), "-"], stop, deadline)
    try:
        root = ET.fromstring(_NOT_XML.sub("�".encode(), data))
    except ET.ParseError:
        raise Refused("unreadable")
    lines, total = [], 0
    for line in root.iter(f"{_XH}line"):
        found = []
        for word in line.iter(f"{_XH}word"):
            text = (word.text or "").strip()
            if not text:
                continue
            box = tuple(float(word.get(k)) for k in ("xMin", "yMin", "xMax", "yMax"))
            if not all(math.isfinite(v) for v in box):
                raise Refused("unreadable")
            total += 1
            if total > MOST_WORDS:
                raise Refused("too_large")
            found.append({"text": text, "box": box})
        if found:
            lines.append(found)
    return lines, total > 0


# ── Lattice ──────────────────────────────────────────────────────────────────

def _cluster(weighted: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """(position, support) pairs merged when closer than the tolerance: weighted mean position, summed support."""
    out: list[list[float]] = []
    for position, support in sorted(weighted):
        if out and position - out[-1][2] <= tolerance:
            last = out[-1]
            last[0] += position * support
            last[1] += support
            last[2] = position
        else:
            out.append([position * support, support, position])
    return [(total / support if support else last, support) for total, support, last in out]


def lattice(weighted: list[tuple[float, float]], tolerance: float, relative: float, smallest: float):
    """Edges of one regular lattice from supported line positions: (edges, inferred) or a Refused code. Lines with less
    than a quarter of the best support (a swatch, an underline) are not lattice lines."""
    clustered = _cluster(weighted, tolerance)
    if not clustered:
        raise Refused("no_lattice")
    best = max(support for _p, support in clustered)
    positions = [p for p, support in clustered if support >= best / 4]
    merged = []
    for p in positions:
        if merged and p - merged[-1] < smallest:
            merged[-1] = (merged[-1] + p) / 2
        else:
            merged.append(p)
    if len(merged) < 3:
        raise Refused("no_lattice")
    gaps = [b - a for a, b in zip(merged, merged[1:])]
    base = min(gaps)
    steps = [max(1, round(g / base)) for g in gaps]
    base = (merged[-1] - merged[0]) / sum(steps)   # the pitch over the whole lattice
    allowed = max(tolerance, relative * base)
    steps = [max(1, round(g / base)) for g in gaps]
    if any(abs(g - s * base) > allowed for g, s in zip(gaps, steps)):   # measured lines: their error does not add up
        raise Refused("irregular_lattice")
    edges, inferred, runs = [merged[0]], 0, []
    for start, gap, step in zip(merged, gaps, steps):
        first = len(edges) - 1   # the first cell of this gap
        for k in range(1, step):
            edges.append(start + gap * k / step)
        inferred += step - 1
        if step >= 3:
            runs.append((first, first + step))   # cells first..first+step-1, with no ruling between them
        edges.append(start + gap)
    if len(edges) - 1 > MOST_SIDE:
        raise Refused("too_many_cells")
    return edges, inferred, runs


def _inside(box, region, slack: float = 0.0) -> bool:
    return region[0] - slack <= box[0] and box[2] <= region[2] + slack and region[1] - slack <= box[1] and box[3] <= region[3] + slack


def _centre(box) -> tuple:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _cell_of(edges_x, edges_y, x, y):
    c, r = bisect_right(edges_x, x) - 1, bisect_right(edges_y, y) - 1
    if 0 <= c < len(edges_x) - 1 and 0 <= r < len(edges_y) - 1:
        return r, c
    return None


def _vector_lattice(items: list, region: list, tol: float):
    """Lattice lines from ruled segments, ruled rectangles and filled rectangles inside the region."""
    xs, ys = [], []
    for item in items:
        if item["kind"] not in ("rect", "seg") or not _inside(item["box"], region, tol):
            continue
        x0, y0, x1, y1 = item["box"]
        if item["kind"] == "seg":
            if x1 - x0 < tol:
                xs.append((x0, y1 - y0))
            else:
                ys.append((y0, x1 - x0))
        else:
            xs += [(x0, y1 - y0), (x1, y1 - y0)]
            ys += [(y0, x1 - x0), (y1, x1 - x0)]
    smallest = S["smallest_cell_pt"]
    x_edges, x_inferred, x_runs = lattice(xs, tol, 0.0, smallest)
    y_edges, y_inferred, y_runs = lattice(ys, tol, 0.0, smallest)
    return x_edges, y_edges, x_inferred + y_inferred, x_runs, y_runs


def _aligned(box, x_edges, y_edges, tol) -> bool:
    near = lambda v, edges: any(abs(v - e) <= tol for e in edges)
    return near(box[0], x_edges) and near(box[2], x_edges) and near(box[1], y_edges) and near(box[3], y_edges)


def _span(edges, low, high):
    """Cell indexes whose centres lie in [low, high]."""
    return [i for i in range(len(edges) - 1) if low <= (edges[i] + edges[i + 1]) / 2 <= high]


def vector_cells(items: list, lines: list, x_edges: list, y_edges: list, tol: float, near_white) -> tuple[list, dict]:
    """What each cell shows: its fill (last lattice rectangle painted over its centre), its glyph (a word mostly inside it),
    a word across several cells, or a shape. Returns the cells as tuples and per-cell marks."""
    rows, columns = len(y_edges) - 1, len(x_edges) - 1
    fills = [[None] * columns for _ in range(rows)]
    marks: dict = {}
    lattice_box = (x_edges[0], y_edges[0], x_edges[-1], y_edges[-1])
    for item in items:
        box = item["box"]
        if box is None:
            continue
        if item["kind"] == "rect" and item["fill"] is not None:
            if box[0] <= lattice_box[0] + tol and box[1] <= lattice_box[1] + tol and box[2] >= lattice_box[2] - tol and box[3] >= lattice_box[3] - tol \
                    and not _aligned(box, x_edges, y_edges, tol):
                continue   # a background under the whole grid
            if not _inside(box, lattice_box, tol):
                continue
            covered = [(r, c) for r in _span(y_edges, box[1], box[3]) for c in _span(x_edges, box[0], box[2])]
            if _aligned(box, x_edges, y_edges, tol) and item["opacity"] >= 0.999:
                for r, c in covered:
                    fills[r][c] = tuple(item["fill"])
            else:
                spot = covered or [cell for cell in [_cell_of(x_edges, y_edges, *_centre(box))] if cell]
                for cell in spot:
                    marks.setdefault(cell, {"rgb": item["fill"], "text": None})
        elif item["kind"] == "seg":
            if not _inside(box, lattice_box, tol):
                continue
            ruled = (box[2] - box[0] < tol and any(abs(box[0] - e) <= tol for e in x_edges)) or \
                    (box[3] - box[1] < tol and any(abs(box[1] - e) <= tol for e in y_edges))
            if not ruled:
                cell = _cell_of(x_edges, y_edges, *_centre(box))
                if cell:
                    marks.setdefault(cell, {"rgb": None, "text": None})
        elif item["kind"] == "shape":
            if not _inside(box, lattice_box, tol):
                continue
            covered = [(r, c) for r in _span(y_edges, box[1], box[3]) for c in _span(x_edges, box[0], box[2])]
            for cell in covered or [cell for cell in [_cell_of(x_edges, y_edges, *_centre(box))] if cell]:
                marks.setdefault(cell, {"rgb": None, "text": None})
    glyphs: dict = {}
    for line in lines:
        for word in line:
            box = word["box"]
            if not _inside(box, lattice_box, tol) and _cell_of(x_edges, y_edges, *_centre(box)) is None:
                continue
            area = max((box[2] - box[0]) * (box[3] - box[1]), 1e-9)
            parts = []
            for r in range(max(0, bisect_right(y_edges, box[1]) - 1), min(rows, bisect_right(y_edges, box[3]))):
                for c in range(max(0, bisect_right(x_edges, box[0]) - 1), min(columns, bisect_right(x_edges, box[2]))):
                    w = min(box[2], x_edges[c + 1]) - max(box[0], x_edges[c])
                    h = min(box[3], y_edges[r + 1]) - max(box[1], y_edges[r])
                    if w > 0 and h > 0:
                        parts.append(((r, c), w * h / area))
            if not parts:
                continue
            best = max(parts, key=lambda part: part[1])
            if best[1] >= S["glyph_inside"]:
                cell = best[0]
                if cell in glyphs:
                    glyphs[cell] = None   # two words in one cell: not one glyph
                else:
                    glyphs[cell] = word["text"]
            else:   # one word across cells: never split by guessing where each character is
                for cell, share in parts:
                    if share >= 0.05:
                        marks[cell] = {"rgb": None, "text": word["text"][:MOST_WORD], "merged": True}
    cells = []
    for r in range(rows):
        row = []
        for c in range(columns):
            fill, glyph = fills[r][c], glyphs.get((r, c), False)
            if (r, c) in marks:
                mark = marks[(r, c)]
                row.append(("merged" if mark.get("merged") else "mark", None, mark["text"]))
            elif glyph is None or (glyph and (len(glyph) > MOST_GLYPH or " " in glyph)):
                row.append(("mark", None, (glyph or None) and glyph[:MOST_WORD]))
            elif glyph:
                row.append(("glyph", None, glyph) if fill is None or near_white(fill) else ("mark", None, glyph[:MOST_WORD]))
            elif fill is not None:
                row.append(("fill", fill, None))
            else:
                row.append(("empty", None, None))
        cells.append(row)
    return cells, marks


# ── Raster ───────────────────────────────────────────────────────────────────

def _ridges(gray, horizontal: bool) -> list[float]:
    """For each row (horizontal) or column: of the places where a dark line could be seen at all (light enough on both
    sides), the share where there is one: a thin line darker than both sides by ridge_contrast. Between two dark cells a
    line cannot be seen, so those places do not count either way; a row with too few such places has no share."""
    from PIL import ImageChops, ImageOps

    k, contrast = S["ridge_offset_px"], S["ridge_contrast"]
    size = gray.size[1] if horizontal else gray.size[0]
    gray = ImageOps.expand(gray, border=k, fill=255)   # a line on the region's edge is still a line, and nothing wraps around
    w, h = gray.size
    shift = (lambda dy: ImageChops.offset(gray, 0, dy)) if horizontal else (lambda dx: ImageChops.offset(gray, dx, 0))
    before, after = shift(k), shift(-k)
    darker = lambda other: ImageChops.subtract(other, gray).point(lambda v: 255 if v >= contrast else 0)
    light = lambda other: other.point(lambda v: 255 if v >= S["visible_luma"] else 0)
    seen = ImageChops.darker(light(before), light(after))
    both = ImageChops.darker(ImageChops.darker(darker(before), darker(after)), seen)
    flat = lambda image: list(getattr(image, "get_flattened_data", image.getdata)())
    mean = lambda image: flat(image.resize((1, h) if horizontal else (w, 1), resample=4))[k:k + size]   # BOX: the mean of each
    found, visible = mean(both), mean(seen)
    return [f / v if v >= 255 * S["visible_share"] else 0.0 for f, v in zip(found, visible)]


def _lines(shares: list[float]) -> list[tuple[float, float]]:
    """Runs of rows (or columns) that are lines, at most line_thickest_px thick: (centre, share)."""
    found, start = [], None
    floor = S["line_cover"] * 0.5
    for i, share in enumerate(shares + [0.0]):
        if share >= floor and start is None:
            start = i
        elif share < floor and start is not None:
            if i - start <= S["line_thickest_px"]:
                found.append(((start + i - 1) / 2, max(shares[start:i])))
            start = None
    return found


def raster_lattice(image) -> tuple[list, list, int, list, list]:
    """Lattice edges in pixels of this picture."""
    gray = image.convert("L")
    rows = _lines(_ridges(gray, True))
    columns = _lines(_ridges(gray, False))
    tol, rel, smallest = S["raster_tolerance_px"], S["raster_relative"], S["smallest_cell_px"]
    x_edges, xi, x_runs = lattice(columns, tol, rel, smallest)
    y_edges, yi, y_runs = lattice(rows, tol, rel, smallest)
    # Lines must cross most of the grid they bound, not only the region around it.
    width, height = x_edges[-1] - x_edges[0], y_edges[-1] - y_edges[0]
    crop = gray.crop((int(x_edges[0]), int(y_edges[0]), int(math.ceil(x_edges[-1])) + 1, int(math.ceil(y_edges[-1])) + 1))
    if width < 2 or height < 2:
        raise Refused("no_lattice")
    inner_rows = _lines(_ridges(crop, True))
    inner_columns = _lines(_ridges(crop, False))
    if not inner_rows or not inner_columns or max(s for _p, s in inner_rows) < S["line_cover"] or max(s for _p, s in inner_columns) < S["line_cover"]:
        raise Refused("no_lattice")
    return x_edges, y_edges, xi + yi, x_runs, y_runs


def raster_cells(image, x_edges: list, y_edges: list) -> list:
    """Each cell's inner 60 %: its median colour, or a mark when it is not one colour."""
    from PIL import ImageStat

    inner = (1 - S["inner"]) / 2
    rows = []
    for r in range(len(y_edges) - 1):
        row = []
        for c in range(len(x_edges) - 1):
            w, h = x_edges[c + 1] - x_edges[c], y_edges[r + 1] - y_edges[r]
            box = (int(round(x_edges[c] + w * inner)), int(round(y_edges[r] + h * inner)),
                   max(int(round(x_edges[c + 1] - w * inner)), int(round(x_edges[c] + w * inner)) + 1),
                   max(int(round(y_edges[r + 1] - h * inner)), int(round(y_edges[r] + h * inner)) + 1))
            stat = ImageStat.Stat(image.crop(box))
            median = tuple(int(v) for v in stat.median[:3])
            if max(stat.stddev[:3]) > S["uniform_stddev"]:
                row.append(("mark", None, None))
            else:
                row.append(("fill", median, None))
        rows.append(row)
    return rows


def clusters(cells: list, exact: bool = False) -> tuple[list, list]:
    """Colours grouped by the profile's CIE76 rule: a colour joins the first group whose first colour is within same_colour,
    in reading order (a picture's colours vary a little from cell to cell). Exact colours, from a drawing, are grouped only
    when they are equal. Returns observations and the cells as observation ids."""
    observed, index, out = [], {}, []
    seeds: list = []   # (seed rgb, observation)
    for row in cells:
        ids = []
        for kind, rgb, text in row:
            if kind == "fill":
                group = None
                for seed, item in seeds:
                    if seed == rgb or (not exact and colour.difference(seed, rgb) <= S["same_colour"]):
                        group = item
                        break
                if group is None:
                    group = {"id": "", "kind": "fill", "rgb": list(rgb), "text": None, "cells": 0, "spread": 0.0}
                    seeds.append((rgb, group))
                    observed.append(group)
                group["spread"] = max(group["spread"], round(colour.difference(group["rgb"], rgb), 2))
            else:
                key = (kind, tuple(rgb) if rgb else None, text)
                group = index.get(key)
                if group is None:
                    group = {"id": "", "kind": kind, "rgb": None, "text": text, "cells": 0, "spread": 0.0}
                    index[key] = group
                    observed.append(group)
            group["cells"] += 1
            ids.append(group)
        out.append(ids)
    if len(observed) > MOST_OBSERVED:
        raise Refused("too_many_kinds")
    for number, item in enumerate(observed, start=1):
        item["id"] = f"o{number}"
    return observed, [[item["id"] for item in row] for row in out]


# ── One selection ────────────────────────────────────────────────────────────

def _texts(lines: list, lattice_box, areas: list, tol: float) -> list[dict]:
    """Lines of words outside the grid, inside the region or the legend region: what a legend label, a printed row number
    or a stated count can point at."""
    out = []
    for line in lines:
        kept = [w for w in line if _cell_inside(w["box"], lattice_box, tol) is False and any(_inside(w["box"], area, tol) for area in areas)]
        if not kept:
            continue
        text = " ".join(w["text"] for w in kept)[:MOST_TEXT]
        box = [_round(min(w["box"][0] for w in kept)), _round(min(w["box"][1] for w in kept)),
               _round(max(w["box"][2] for w in kept)), _round(max(w["box"][3] for w in kept))]
        out.append({"text": text, "box": box})
    if len(out) > MOST_TEXTS:
        raise Refused("too_many_texts")
    return [{"id": f"t{i}", "box": item["box"], "text": item["text"], "length": len(item["text"]), "sha256": text_sha256(item["text"])}
            for i, item in enumerate(out, start=1)]


def _cell_inside(box, lattice_box, tol) -> bool:
    cx, cy = _centre(box)
    return lattice_box[0] - tol <= cx <= lattice_box[2] + tol and lattice_box[1] - tol <= cy <= lattice_box[3] + tol


def _suggestions(texts: list, x_edges: list, y_edges: list) -> list[dict]:
    out, seen = [], set()
    for item in texts:
        if not re.fullmatch(r"\d{1,5}", item["text"]):
            continue
        cx, cy = _centre(item["box"])
        r = bisect_right(y_edges, cy) - 1
        if not 0 <= r < len(y_edges) - 1 or r + 1 in seen:
            continue
        at = "left" if item["box"][2] <= x_edges[0] else "right" if item["box"][0] >= x_edges[-1] else None
        if at:
            seen.add(r + 1)
            out.append({"row": r + 1, "printed": int(item["text"]), "at": at, "text": item["id"]})
    return sorted(out, key=lambda item: item["row"])


def _clip(box, frame) -> list:
    return [_round(max(0.0, box[0])), _round(max(0.0, box[1])), _round(min(frame["width"], box[2])), _round(min(frame["height"], box[3]))]


def detect(request: dict, stop, deadline: float) -> tuple[dict, bytes]:
    """The detection of one selection, and the PNG of the region it was read from (the source crop shown beside it)."""
    source, selection = request["source"], request["selection"]
    media = source["media_type"]
    is_pdf = media == "application/pdf"
    file = checked(source["path"], source["sha256"], source["size"], MOST_PDF_BYTES if is_pdf else MOST_IMAGE_BYTES)
    choice = selection["kind"]
    near_white = lambda rgb: colour.lab(tuple(rgb))[0] >= 97
    if is_pdf:
        page = selection["page"]
        info = pdf_page(file, page, stop, deadline)
        frame = {"width": info["width"], "height": info["height"], "unit": "pt"}
    else:
        if choice not in ("auto", "raster"):
            raise Refused("raster_content")
        image, orientation = picture(file)
        frame = {"width": float(image.width), "height": float(image.height), "unit": "px"}
    region = [float(v) for v in selection["region"]]
    legend = [float(v) for v in selection["legend_region"]] if selection.get("legend_region") else None
    for box in (region, legend):
        if box is not None and not (0 <= box[0] < box[2] <= frame["width"] + 0.01 and 0 <= box[1] < box[3] <= frame["height"] + 0.01):
            raise Refused("region_outside")
    region = _clip(region, frame)
    legend = _clip(legend, frame) if legend else None
    tol = S["vector_tolerance_pt"]
    kind, lines, text_layer, x_edges = None, [], False, None
    if is_pdf:
        lines, text_layer = words(file, page, stop, deadline)
        if choice in ("auto", "vector", "glyph"):
            try:
                items = drawing(file, page, stop, deadline)
            except Stopped as exc:
                if exc.code != "output_too_large" or choice != "auto":
                    raise
                items = None   # a page made of pictures: read it as one
            if items is not None:
                inside = [item for item in items if item["box"] is not None and _inside(item["box"], region, tol)]
                try:
                    x_edges, y_edges, inferred, x_runs, y_runs = _vector_lattice(items, region, tol)
                except Refused as exc:
                    pictures = any(item["kind"] == "image" and item["box"] and not (item["box"][2] < region[0] or item["box"][0] > region[2]
                                                                                    or item["box"][3] < region[1] or item["box"][1] > region[3]) for item in items)
                    shapes = sum(item["kind"] == "shape" for item in inside)
                    if pictures and choice == "auto":
                        x_edges = None
                    elif exc.code == "no_lattice" and shapes and shapes >= sum(item["kind"] in ("rect", "seg") for item in inside):
                        raise Refused("curves")
                    elif pictures:
                        raise Refused("raster_content")
                    else:
                        raise
                if x_edges is not None:
                    cells, _marks = vector_cells(items, lines, x_edges, y_edges, tol, near_white)
                    kind = "pdf_glyph" if any(kind_ == "glyph" for row in cells for kind_, _r, _t in row) or choice == "glyph" else "pdf_vector"
        if x_edges is None:
            kind = "pdf_raster"
            dpi = S["dpi"]
            image = render(file, page, dpi, region, stop, deadline)
    else:
        kind = "image_raster"
        image = image.crop((int(region[0]), int(region[1]), int(math.ceil(region[2])), int(math.ceil(region[3]))))
    if kind in ("pdf_raster", "image_raster"):
        scale = S["dpi"] / 72 if kind == "pdf_raster" else 1.0
        px_edges, py_edges, inferred, x_runs, y_runs = raster_lattice(image)
        cells = raster_cells(image, px_edges, py_edges)
        offset_x, offset_y = (math.floor(region[0] * scale), math.floor(region[1] * scale)) if kind == "pdf_raster" else (int(region[0]), int(region[1]))
        x_edges = [min(max((offset_x + v) / scale, region[0]), region[2]) for v in px_edges]
        y_edges = [min(max((offset_y + v) / scale, region[1]), region[3]) for v in py_edges]
        preview_image = image
    x_edges = [min(max(v, region[0]), region[2]) for v in x_edges]
    y_edges = [min(max(v, region[1]), region[3]) for v in y_edges]
    rows, columns = len(y_edges) - 1, len(x_edges) - 1
    if rows < 2 or columns < 2:
        raise Refused("no_lattice")
    if rows * columns > MOST_CELLS:
        raise Refused("too_many_cells")
    for runs, along in ((x_runs, "column"), (y_runs, "row")):
        for start, end in runs:
            band = [cells[r][c] for r in range(rows) for c in range(start, end)] if along == "column" else \
                [cells[r][c] for r in range(start, end) for c in range(columns)]
            if all(kind_ == "empty" or (kind_ == "fill" and rgb and colour.lab(tuple(rgb))[0] >= 95) for kind_, rgb, _t in band):
                raise Refused("several_lattices")
    observed, ids = clusters(cells, exact=kind in ("pdf_vector", "pdf_glyph"))
    x_edges = [_round(v) for v in x_edges]
    y_edges = [_round(v) for v in y_edges]
    if any(a >= b for a, b in zip(x_edges, x_edges[1:])) or any(a >= b for a, b in zip(y_edges, y_edges[1:])):
        raise Refused("irregular_lattice")
    lattice_box = (x_edges[0], y_edges[0], x_edges[-1], y_edges[-1])
    texts = _texts(lines, lattice_box, [region] + ([legend] if legend else []), tol) if text_layer else []
    if kind not in ("pdf_raster", "image_raster"):
        dpi = min(S["dpi"], 72 * math.sqrt(S["preview_most_pixels"] / max((region[2] - region[0]) * (region[3] - region[1]), 1.0)))
        preview_image = render(file, page, dpi, region, stop, deadline)
    preview_image = scaled(preview_image, S["preview_most_pixels"])
    preview = png(preview_image)
    detection = {
        "source": {"file_sha256": source["sha256"], "file_size": source["size"], "media_type": media, "kind": kind,
                   "page": page if is_pdf else None, "pages": info["pages"] if is_pdf else None, "frame": frame,
                   "rotate": info["rotate"] if is_pdf else 0, "orientation": None if is_pdf else orientation,
                   "render": {"dpi": S["dpi"]} if kind == "pdf_raster" else None, "region": region, "legend_region": legend,
                   "text_layer": text_layer, "scope": "selected_region"},
        "grid": {"columns": columns, "rows": rows, "x_edges": x_edges, "y_edges": y_edges, "inferred": inferred},
        "observed": observed, "cells": ids, "texts": texts, "suggestions": {"printed": _suggestions(texts, x_edges, y_edges)},
        "preview": {"sha256": hashlib.sha256(preview).hexdigest(), "size": len(preview), "width": preview_image.width,
                    "height": preview_image.height, "media_type": "image/png"},
    }
    return detection, preview


def page_preview(request: dict, stop, deadline: float) -> tuple[dict, bytes]:
    """A picture of one page (or of a picture file) to choose a region on, and the frame its coordinates are in."""
    source = request["source"]
    is_pdf = source["media_type"] == "application/pdf"
    file = checked(source["path"], source["sha256"], source["size"], MOST_PDF_BYTES if is_pdf else MOST_IMAGE_BYTES)
    side = S["page_preview_side_px"]
    if is_pdf:
        info = pdf_page(file, request["page"], stop, deadline)
        dpi = min(S["dpi"], side * 72 / max(info["width"], info["height"]))
        image = render(file, request["page"], dpi, None, stop, deadline)
        about = {"pages": info["pages"], "page": request["page"], "frame": {"width": info["width"], "height": info["height"], "unit": "pt"},
                 "rotate": info["rotate"]}
    else:
        image, orientation = picture(file)
        about = {"pages": None, "page": None, "frame": {"width": float(image.width), "height": float(image.height), "unit": "px"},
                 "orientation": orientation}
        factor = min(1.0, side / max(image.width, image.height))
        if factor < 1:
            image = image.resize((max(1, int(image.width * factor)), max(1, int(image.height * factor))))
    return about, png(image)
