"""Invented written patterns for the written-draft tests (ST-101B). No real pattern, designer or publication: the names,
sizes and numbers are made up for the checks they exercise."""
import hashlib

from app.extraction import layout, manifest

# Six sizes, materials per size, nested repeats, 'more times', a range, a reference, a count that the author got wrong
# for the fifth size only, and finishing prose that the grammar does not read.
KNIT = """# Invented Harbour Pullover

Sizes: XS (S, M, L, XL, 2XL)
US terms.

## Materials
Yarn: 4 (5, 5, 6, 7, 8) skeins of invented worsted.
Needles: 4.5 mm circular needle.
Gauge: 18 sts and 24 rows to 10 cm.

## Back
Cast on 72 (80, 88, 96, 104, 112) sts.
Row 1 (RS): *k2, p2; rep from * to end.
Row 2 (WS): *k2, p2; rep from * to end.
Rows 3-6: Rep rows 1-2.
Row 7: k1, [k2tog, k2] 3 times, k to end (69 (77, 85, 93, 100, 109) sts).
Row 8: purl.
Rep rows 7-8 1 more times.

## Finishing
Sew the side seams and weave in all ends. Block to the measurements.
"""

# UK crochet terms, declared on a line of its own; a turning chain; a foundation chain.
CROCHET_UK = """# Invented Tide Coaster

UK terms.
Ch 11.
Row 1: dc in 2nd ch from hook and in each ch across (10 sts).
Row 2: ch 1, turn, dc in each st across (10 sts).
Rows 3-8: Rep row 2.
Fasten off and weave in ends.
"""

# Crochet with no terms declared: 'dc' cannot be read without them.
CROCHET_UNDECLARED = """# Invented Pebble Mat

Ch 9.
Row 1: dc in 2nd ch from hook and in each ch across (8 sts).
"""

# Rounds worked in a ring, nested brackets and 'x N'.
ROUNDS = """# Invented Pebble

US terms.
Magic ring.
Rnd 1: 6 sc in magic ring (6 sts).
Rnd 2: inc in each st around (12 sts).
Rnd 3: (sc, inc) x 6 (18 sts).
Rnd 4: [sc in next st, [inc in next st] 2 times] 3 times, sc in each st around (24 sts).
"""

# Community syntax: a size header, ordinal labels and references, and paired US/UK stitch names.
COMMUNITY = """# Invented Lantern Swatch

Sizes

XS S M L 2XL

US terms.
Magic ring.
1st round
6 dc(tr) in ring (6 sts).
2nd round: [2 dc(tr) in next st] 6 times (12 sts).
3rd round: dc(tr) in each st around (12 sts).
Repeat 3rd round 1 more time.
Repeat 3rd round 0 more times.
"""

# Problems the checks must report without guessing: a 'to end' remainder, a gap in the rows, a missing reference, a
# repeat of rows that says neither 'times' nor 'more times', and sizes given for three sizes in a two-size pattern.
PROBLEMS = """# Invented Problem Scarf

Sizes: Child (Adult)
Cast on 30 (40) sts.
Row 1: *k4, p2; rep from * to end.
Row 3: k10 (12, 14), k to end.
Rows 4-5: Rep rows 9-10.
Rep rows 1-3 2 times.
"""

# Explicit space destination: a separate input keeps the earlier paired-name example unchanged.
SPACES = COMMUNITY + '\n5th round: 3 dc(tr) in next ch-2 space.\n'
JOINS = SPACES + '\n6th round: ch 2, 3 dc(tr) in same ch-2 space, join with slst in top of beginning 2 ch.\n'
GROUPS = JOINS + '\n7th round: [2 dc(tr), ch 2, 3 dc(tr)] in each 2chsp around.\n'
LOOP_WORK = """# Invented Rib Study
Sizes: S (M)
US terms.
Chain 9 (13).
Row 1: 1 sc(dc) in second ch from hook and in each ch to end (8 (12) sts).
Row 2: sc(dc) blo to end (8 (12) sts).
Row 3: 4 (6) sc(dc) flo, 4 (6) sc(dc) blo (8 (12) sts).
Row 4: [2 (3) sc(dc) blo, 2 (3) sc(dc) flo] 2 times (8 (12) sts).
"""
LOOP_TRANSFER = GROUPS + '\n## Loop study\nChain 9.\nRow 1: 1 sc(dc) in second ch from hook and in each ch to end (8 sts).\nRow 2: sc(dc) blo to end (8 sts).\n'

# Non-BMP and combining characters inside instructions and prose: offsets are code points everywhere.
UNICODE = """# Invented Kelp Hat 🧶

Cast on 8 sts.
Row 1: k8 (8 sts).
Note: café é and 👩🏽‍🦰 stay as written.
"""


def manifest_of(text: str, markdown: bool = True) -> dict:
    """A stitch-source/1 manifest of an invented text, made the way the extractor makes one."""
    pages = layout.text_pages(text, markdown)
    data = text.encode("utf-8")
    head = {"extraction_id": "extraction-1", "created_at": "2026-12-18T00:00:00+00:00",
            "source": {"recipe_id": "recipe-1", "revision_id": "revision-1", "revision_number": 1, "asset_id": "asset-1", "role": "source",
                       "filename": "invented.md", "media_type": "text/markdown", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}}
    document = manifest.build(head, "text", pages, {}, [], layout.sha(layout.rebuild(pages)))
    manifest.validate(document)
    return document


def info_of(source: dict, **more) -> dict:
    return {"file_sha256": source["source"]["sha256"], "file_size": source["source"]["size"], "media_type": source["source"]["media_type"],
            "manifest_sha256": hashlib.sha256(manifest.encode(source)).hexdigest(), "other_files": [], "origin": "upload", **more}


def written_page(lines: list[str], header: bool = True, picture: bool = False):
    """A PDF page that draws these lines, one under the other: with a repeated header and a page number, and a picture."""
    def draw(c, number=1, total=1):
        from extraction_fixtures import HEIGHT, LEFT, RIGHT, TOP, _header
        from PIL import Image
        from reportlab.lib.utils import ImageReader
        import io

        if header:
            _header(c, number, total)
        c.setFont("Helvetica", 10)
        for index, line in enumerate(lines):
            c.drawString(LEFT, TOP - 20 - index * 14, line)
        if picture:
            image = io.BytesIO()
            Image.new("RGB", (60, 40), (90, 140, 200)).save(image, format="PNG")
            c.drawImage(ImageReader(io.BytesIO(image.getvalue())), LEFT, 120, width=180, height=120)
    return draw


KNIT_PDF_LINES = ["Invented Lantern Scarf", "Sizes: One (Two)", "Cast on 24 (32) sts.", "Row 1 (RS): *k2, p2; rep from * to end.",
                  "Row 2 (WS): *k2, p2; rep from * to end.", "Rows 3-10: Rep rows 1-2."]
KNIT_PDF_FINISHING = ["Finishing", "Bind off in pattern and weave in the ends."]
