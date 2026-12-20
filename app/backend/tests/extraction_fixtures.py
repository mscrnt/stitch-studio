"""Invented PDF pages for the source extraction tests, drawn with reportlab when a test runs. No real pattern, designer or
publication: the words are made up, and nothing in the extractor knows them."""
import io

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

WIDTH, HEIGHT = A4   # 595.28 x 841.89 points
LEFT, RIGHT, TOP = 60, WIDTH - 60, HEIGHT - 70


def words(seed: int, count: int) -> str:
    stock = ("amber", "birch", "cobalt", "dune", "ember", "fjord", "garnet", "heath", "indigo", "juniper", "kelp", "lichen",
             "marram", "nettle", "ochre", "pebble", "quartz", "rowan", "sorrel", "tansy", "umber", "violet", "willow", "yarrow")
    return " ".join(stock[(seed * 7 + index * 5) % len(stock)] for index in range(count))


def _lines(c, x, y, rows, size=10, step=14, seed=0, count=6):
    c.setFont("Helvetica", size)
    for row in range(rows):
        c.drawString(x, y - row * step, f"{seed + row}. {words(seed + row, count)}")
    return y - rows * step


def _header(c, number, total):
    c.setFont("Helvetica", 8)
    c.drawString(LEFT, HEIGHT - 30, "Invented Studio sample sheet")
    c.drawRightString(RIGHT, 30, f"{number} / {total}")


def single(c, number=1, total=1):
    _header(c, number, total)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(LEFT, TOP - 30, "Harbour cowl")
    _lines(c, LEFT, TOP - 70, 12, seed=1, count=11)


def two_columns(c, number=1, total=1, seed=10):
    _header(c, number, total)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(LEFT, TOP - 20, f"Wide heading {words(seed + number, 3)} across both columns")
    middle = WIDTH / 2
    y = _pair(c, LEFT, middle + 15, TOP - 60, 10, seed)
    c.setFont("Helvetica", 10)
    c.drawString(LEFT, y - 20, "A spanning line that runs from the left edge across the gutter to the right " + words(3, 4))
    _pair(c, LEFT, middle + 15, y - 50, 6, seed + 20)


def _pair(c, left, right, y, rows, seed):
    """Two columns written row by row, left and right in turn, as many programs write them."""
    c.setFont("Helvetica", 10)
    for row in range(rows):
        c.drawString(left, y - row * 14, f"{seed + row}. {words(seed + row, 4)}")
        c.drawString(right, y - row * 14, f"{seed + 100 + row}. {words(seed + 100 + row, 4)}")
    return y - rows * 14


def three_columns(c, number=1, total=1):
    _header(c, number, total)
    for column in range(3):
        _lines(c, LEFT + column * 165, TOP, 14, seed=200 + column * 30, count=3, size=9)


def table(c, number=1, total=1):
    _header(c, number, total)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(LEFT, TOP, "Sizes")
    c.setFont("Helvetica", 10)
    for row in range(6):
        for cell in range(5):
            c.drawString(LEFT + cell * 95, TOP - 40 - row * 18, f"{words(row + cell, 1)} {row * 5 + cell}")


def table_beside_prose(c, number=1, total=1):
    _header(c, number, total)
    c.setFont("Helvetica", 10)
    c.drawCentredString(WIDTH / 2, TOP, "Invented size guide")
    c.setFont("Helvetica-Bold", 14)
    c.drawString(LEFT, TOP - 70, "Sizes")
    c.setFont("Helvetica", 10)
    for row, cells in enumerate((("S", "M", "L", "XL"), ("82", "94", "106", "118"), ("200", "250", "300", "350"))):
        for column, value in enumerate(cells):
            c.drawString(36 if column == 0 else LEFT + column * 50, TOP - 100 - row * 18, value)
    # A full-width line within the left column closes its internal table gutters.
    c.drawString(LEFT, TOP - 170, "The printed measurements are in centimetres.")
    for row in range(9):
        c.drawString(WIDTH / 2 + 15, TOP - 70 - row * 14, f"Guide {row + 1}: " + words(row, 4))


def instructions_above_labels(c, number=1, total=1):
    _header(c, number, total)
    c.setFont("Helvetica", 10)
    for row, text in enumerate(("1st row:", "Knit to the last two stitches,", "then knit two together.", "2nd row: Purl every stitch.")):
        c.drawString(LEFT, TOP - row * 14, text)
    # Independent labels below a large blank space must not split the instruction paragraph.
    for column in range(3):
        for row in range(4):
            c.drawString(LEFT + column * 165, TOP - 250 - row * 14, f"Panel {column + 1}.{row + 1}")


def uneven_columns(c, number=1, total=1):
    """A wide label/value column beside narrower, smaller photo captions."""
    _header(c, number, total)
    c.setFont('Helvetica', 10)
    c.drawString(LEFT, TOP, 'Instructions')
    for row in range(6):
        y = TOP - 30 - row * 18
        c.drawString(LEFT, y, f'{row + 1}. rd:')
        c.drawString(110, y, 'sc in each st across. ' + '.' * 58 + ' (= 24 sts)')
        c.setFont('Helvetica', 8)
        c.drawString(445, y + 3, f'Picture {row + 1}: example')
        c.setFont('Helvetica', 10)
    c.drawString(LEFT, TOP - 155, 'This full-width instruction closes both columns: ' + words(5, 7))


def margin_only(c, number=1, total=1):
    c.setFont("Helvetica", 7)
    for row in range(8):
        c.drawString(6, HEIGHT / 2 - row * 10, f"m{row}")


def continued_rows_beside_captions(c, number=1, total=1, offset=0,caption_lines=3):
    """Value-aligned continuation lines must not join the smaller side caption."""
    _header(c, number, total)
    for row in range(3):
        y=TOP-30-row*42
        c.setFont('Helvetica',10)
        c.drawString(LEFT,y,f'Row {row+1+offset}:')
        c.drawString(120,y,f'{4+offset} sc (continue into the stitches')
        c.drawString(120,y-14,f'below) {2+offset} sc '+'.'*32+f' ({6+2*offset} sts).')
        c.setFont('Helvetica',8)
        c.drawString(445,y+1,f'Picture {row+1+offset}:')
        c.drawString(445,y-9,'another view of')
        if caption_lines==3:c.drawString(445,y-19,'this invented work.')
    # A separate paragraph below a blank gap is not a continuation.
    c.setFont('Helvetica',10)
    c.drawString(120,TOP-220,'Separate source paragraph.')


def margin_note(c, number=1, total=1):
    _header(c, number, total)
    _lines(c, LEFT + 20, TOP, 10, seed=300, count=10)
    c.setFont("Helvetica", 7)
    c.drawString(8, TOP - 60, "note")


def picture_and_text(c, number=1, total=1):
    _header(c, number, total)
    _lines(c, LEFT, TOP, 4, seed=400, count=8)
    swatch = Image.new("RGB", (40, 40), (30, 90, 120))
    c.drawImage(ImageReader(swatch), LEFT, TOP - 300, 200, 200)
    c.rect(LEFT + 250, TOP - 300, 150, 150)   # a drawing made of lines: not counted, not read


def scan(c, number=1, total=1):
    sheet = Image.new("L", (120, 170), 255)
    for y in range(20, 150, 12):
        for x in range(10, 110):
            sheet.putpixel((x, y), 0)
    c.drawImage(ImageReader(sheet), 0, 0, WIDTH, HEIGHT)


def repeated_body(c, number=1, total=1):
    _header(c, number, total)
    c.setFont("Helvetica", 10)
    for row in range(5):
        c.drawString(LEFT, TOP - row * 14, "Repeat the last two rows once more")


def blank(c, number=1, total=1):
    pass


def pdf(*pages, rotate: int = 0) -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4, invariant=1)
    for number, draw in enumerate(pages, start=1):
        if rotate:
            c.setPageRotation(rotate)
        draw(c, number, len(pages))
        c.showPage()
    c.save()
    return out.getvalue()


def many_pages(count: int) -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(200, 200), invariant=1)
    for number in range(count):
        c.setFont("Helvetica", 8)
        c.drawString(20, 100, f"p{number + 1}")
        c.showPage()
    c.save()
    return out.getvalue()


def ocr_pattern():
    """Invented image-only crochet instructions, shared by OCR contract/API checks."""
    from PIL import ImageDraw, ImageFont
    picture = Image.new('RGB', (1600, 1800), 'white')
    draw = ImageDraw.Draw(picture)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 54)
    lines = ['Ch 7.', 'Row 1: sc in next 6 sts. (6 sts)', 'Row 2: sc in next 6 sts. (6 sts)']
    for number, line in enumerate(lines):
        draw.text((100, 180 + number * 180), line, font=font, fill='black')
    def scan_page(c, *_):
        c.drawImage(ImageReader(picture), 0, 0, width=WIDTH, height=HEIGHT)
    return pdf(scan_page), lines


def picture_pattern():
    """Two invented ordered screenshots with instructions spanning the pages."""
    from PIL import ImageDraw, ImageFont
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 42)
    pages = [['Ch 7.', 'Row 1: sc in second ch from hook and in each ch to end (6 sts).'],
             ['Row 2: sc in next 6 sts. (6 sts)']]
    pictures = []
    for number, lines in enumerate(pages, 1):
        picture = Image.new('RGB', (2000, 800), 'white')
        draw = ImageDraw.Draw(picture)
        for at, text in enumerate(lines):
            draw.text((100, 100 + at * 180), text, font=font, fill='black')
        data = io.BytesIO()
        picture.save(data, format='PNG')
        pictures.append((f'page-{number}.png', data.getvalue()))
    return pictures, pages


TEXT = ("# Sea shawl\r\n\r\nCast on 5 stitches.\nRow 1: knit.\n\n\n"
        "Emoji 🧶 and 👩🏽‍🦰, combining é and ö, CJK 編み物.\n\fSecond page\rlast line without ending")
