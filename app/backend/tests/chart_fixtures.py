"""Invented chart fixtures for the ST-101D1 tests (CC0, written for these tests; no real pattern is copied).

Made on the fly with reportlab and Pillow, which the image already has. Each maker returns the bytes and what the chart
really is, so the tests compare what was read with what was drawn. Rows are listed top to bottom as drawn."""
import io
import math

from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

FONT = "Helvetica"


def _canvas(size=A4):
    out = io.BytesIO()
    return out, canvas.Canvas(out, pagesize=size, invariant=1)


def _rgb(c, colour):
    c.setFillColorRGB(*(v / 255 for v in colour))


def colourwork(grid: list[str], palette: dict, cell: float, x0: float, top: float, size=A4, stroke=True, numbers=True,
               legend: str = "{key}: {name}", rotate: int = 0, crop=None, extra=None) -> tuple[bytes, dict]:
    """A vector colourwork chart: one filled rectangle per cell, a palette legend of swatches and words under it, and
    row numbers beside it (odd on the right, even on the left). `top` is the distance of the grid's top from the page top."""
    out, c = _canvas(size)
    width, height = (size[1], size[0]) if rotate in (90, 270) else size   # reportlab turns the page box for a turned page
    rows, columns = len(grid), len(grid[0])
    y_top = height - top
    for r, line in enumerate(grid):
        for col, key in enumerate(line):
            _rgb(c, palette[key][1])
            c.setStrokeColorRGB(0.25, 0.25, 0.25)
            c.setLineWidth(0.5)
            c.rect(x0 + col * cell, y_top - (r + 1) * cell, cell, cell, fill=1, stroke=1 if stroke else 0)
        if numbers:
            printed = rows - r
            c.setFillColorRGB(0, 0, 0)
            c.setFont(FONT, 7)
            if printed % 2:
                c.drawString(x0 + columns * cell + 4, y_top - (r + 1) * cell + cell / 3, str(printed))
            else:
                c.drawRightString(x0 - 4, y_top - (r + 1) * cell + cell / 3, str(printed))
    legend_top = y_top - rows * cell - 30
    for i, (key, (name, colour)) in enumerate(palette.items()):
        _rgb(c, colour)
        c.rect(x0, legend_top - i * 16, 10, 10, fill=1, stroke=1)
        c.setFillColorRGB(0, 0, 0)
        c.setFont(FONT, 9)
        c.drawString(x0 + 16, legend_top - i * 16 + 1, legend.format(key=key, name=name))
    if extra:
        extra(c)
    if rotate:
        c.setPageRotation(rotate)
    if crop:
        c.setCropBox(crop)
    c.showPage()
    c.save()
    region = [x0 - 20, top - 2, x0 + columns * cell + 20, top + rows * cell + 2]
    legend_region = [x0 - 2, height - legend_top - 14, x0 + 200, height - legend_top + 16 * (len(palette) - 1) + 6]
    return out.getvalue(), {"grid": grid, "region": region, "legend_region": legend_region, "cell": cell, "columns": columns, "rows": rows}


def symbols(grid: list[str], legend: dict, cell: float = 24, x0: float = 120, top: float = 200, merged_row: int | None = None,
            grey: str = "", size=A4) -> tuple[bytes, dict]:
    """A ruled symbol chart: one glyph per cell (space: nothing; a key in `grey`: a grey cell), legend lines under it. A
    merged row draws its glyphs as one word across the cells."""
    out, c = _canvas(size)
    width, height = size
    y_top = height - top
    for r, line in enumerate(grid):
        for col, glyph in enumerate(line):
            c.setStrokeColorRGB(0.2, 0.2, 0.2)
            c.setLineWidth(0.6)
            if glyph in grey:
                c.setFillColorRGB(0.6, 0.6, 0.6)
                c.rect(x0 + col * cell, y_top - (r + 1) * cell, cell, cell, fill=1, stroke=1)
            else:
                c.rect(x0 + col * cell, y_top - (r + 1) * cell, cell, cell, fill=0, stroke=1)
            if glyph.strip() and glyph not in grey and r != merged_row:
                c.setFillColorRGB(0, 0, 0)
                c.setFont(FONT, cell * 0.5)
                c.drawCentredString(x0 + col * cell + cell / 2, y_top - (r + 1) * cell + cell * 0.32, glyph)
        if r == merged_row:   # one text run with a glyph per cell, close enough together to read as one word
            text = c.beginText()
            text.setFont(FONT, cell * 0.9)
            text.setFillColorRGB(0, 0, 0)
            x = x0 + cell * 0.25
            for glyph in line:
                text.setTextOrigin(x, y_top - (r + 1) * cell + cell * 0.2)
                text.textOut(glyph)
                x += cell
            c.drawText(text)
    c.setFont(FONT, 9)
    legend_top = y_top - len(grid) * cell - 24
    for i, (glyph, meaning) in enumerate(legend.items()):
        c.setFillColorRGB(0, 0, 0)
        c.drawString(x0, legend_top - i * 14, f"{glyph} = {meaning}")
    c.showPage()
    c.save()
    rows, columns = len(grid), len(grid[0])
    region = [x0 - 6, top - 6, x0 + columns * cell + 6, top + rows * cell + 6]
    legend_region = [x0 - 2, height - legend_top - 12, x0 + 260, height - legend_top + 14 * max(len(legend) - 1, 0) + 6]
    return out.getvalue(), {"grid": grid, "region": region, "legend_region": legend_region, "rows": rows, "columns": columns}


def schematic() -> tuple[bytes, dict]:
    out, c = _canvas()
    p = c.beginPath()
    p.moveTo(150, 300)
    p.lineTo(400, 300)
    p.lineTo(370, 600)
    p.lineTo(180, 600)
    p.close()
    c.drawPath(p)
    c.setFont(FONT, 9)
    c.drawString(220, 285, "50 (55, 60) cm")
    c.showPage()
    c.save()
    return out.getvalue(), {"region": [140, 230, 420, 550]}


def radial() -> tuple[bytes, dict]:
    out, c = _canvas()
    for radius in (30, 60, 90, 120):
        c.circle(300, 500, radius)
    for k in range(12):
        a = k * math.pi / 6
        c.line(300 + 30 * math.cos(a), 500 + 30 * math.sin(a), 300 + 120 * math.cos(a), 500 + 120 * math.sin(a))
    c.showPage()
    c.save()
    return out.getvalue(), {"region": [170, 210, 430, 470]}


def two_lattices() -> tuple[bytes, dict]:
    """Two charts with the same cell size side by side, inside one region."""
    out, c = _canvas()
    _width, height = A4
    for x0 in (100, 100 + 6 * 20 + 3 * 20):
        for r in range(4):
            for col in range(6):
                c.setFillColorRGB(0.2 + 0.1 * ((r + col) % 3), 0.4, 0.6)
                c.rect(x0 + col * 20, height - 200 - (r + 1) * 20, 20, 20, fill=1, stroke=1)
    c.showPage()
    c.save()
    return out.getvalue(), {"region": [90, 195, 100 + 15 * 20 + 10, 285]}


def raster(grid: list[str], palette: dict, cell: int = 20, line: int = 2, margin: int = 30, mark: tuple | None = None,
           fmt: str = "PNG", orientation: int = 1, text: bool = True) -> tuple[bytes, dict]:
    """A ruled colourwork picture: dark lines between cells. `mark` (row, column) draws an X in one cell. With an EXIF
    orientation the stored pixels are turned so that the upright picture is the chart."""
    rows, columns = len(grid), len(grid[0])
    width, height = margin * 2 + columns * cell + line, margin * 2 + rows * cell + line + (40 if text else 0)
    image = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for r, keys in enumerate(grid):
        for col, key in enumerate(keys):
            x, y = margin + col * cell, margin + r * cell
            draw.rectangle([x, y, x + cell, y + cell], fill=palette[key][1])
    for k in range(columns + 1):
        draw.rectangle([margin + k * cell, margin, margin + k * cell + line - 1, margin + rows * cell + line - 1], fill=(30, 30, 30))
    for k in range(rows + 1):
        draw.rectangle([margin, margin + k * cell, margin + columns * cell + line - 1, margin + k * cell + line - 1], fill=(30, 30, 30))
    if mark:
        r, col = mark
        x, y = margin + col * cell + 4, margin + r * cell + 4
        draw.line([x, y, x + cell - 6, y + cell - 6], fill=(0, 0, 0), width=2)
        draw.line([x + cell - 6, y, x, y + cell - 6], fill=(0, 0, 0), width=2)
    if text:
        draw.rectangle([margin, height - 30, margin + 12, height - 18], fill=list(palette.values())[0][1], outline=(0, 0, 0))
    region = [margin - 6, margin - 6, margin + columns * cell + line + 6, margin + rows * cell + line + 6]
    turns = {1: None, 3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_90, 8: Image.Transpose.ROTATE_270}
    stored = image.transpose(turns[orientation]) if turns.get(orientation) else image
    out = io.BytesIO()
    if orientation != 1:
        exif = Image.Exif()
        exif[0x0112] = orientation
        stored.save(out, fmt, exif=exif.tobytes(), **({"quality": 92} if fmt == "JPEG" else {}))
    else:
        stored.save(out, fmt, **({"quality": 92} if fmt == "JPEG" else {}))
    return out.getvalue(), {"grid": grid, "region": region, "rows": rows, "columns": columns}


PALETTE_A = {"A": ("Cream", (245, 237, 214)), "B": ("Teal", (26, 115, 120)), "C": ("Rust", (178, 76, 38))}
GRID_A = ["AABBAABB", "ABBAABBA", "BBAABBAA", "BAABBAAB", "CCCCCCCC", "ACACACAC"]
PALETTE_B = {"I": ("Ivory", (250, 248, 238)), "F": ("Fern", (78, 121, 66)), "P": ("Plum", (110, 46, 92)), "S": ("Slate", (90, 100, 112))}
GRID_B = ["IIIIFFFFIIII", "IIIFPPPPFIII", "IIFPSSSSPFII", "IFPSSIISSPFI", "FPSSIIIISSPF", "IFPSSIISSPFI", "IIFPSSSSPFII",
          "IIIFPPPPFIII", "IIIIFFFFIIII", "SSSSSSSSSSSS"]
PALETTE_C = {"W": ("white", (255, 255, 255)), "N": ("navy", (20, 30, 90)), "R": ("red", (200, 30, 40)), "G": ("gold", (230, 180, 40)),
             "K": ("black", (15, 15, 15))}
GRID_C = ["".join("WNRGK"[(r * 3 + c * 7 + (r * c) % 4) % 5] for c in range(20)) for r in range(15)]
SYMBOL_GRID = ["||OO||", "|/O|O|", "------", "|*||/|"]
SYMBOL_LEGEND = {"|": "k on RS, p on WS", "-": "p on RS, k on WS", "O": "yo", "/": "k2tog"}
