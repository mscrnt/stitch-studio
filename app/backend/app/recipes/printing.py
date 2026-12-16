"""Pattern text as plain text and as a printable PDF.

The PDF is made here, from the text alone and with fonts of this server. Nothing is
fetched, pictures and links of the text are named but not followed, and a letter that the
font does not have is shown as its number instead of an empty box.
"""
import functools
import io
import unicodedata
from pathlib import Path
from xml.sax.saxutils import escape

from app.projects.revisions import fail

FONTS = Path("/usr/share/fonts/dejavu")
FACES = {"": "DejaVuSans", "b": "DejaVuSans-Bold", "i": "DejaVuSans-Oblique", "bi": "DejaVuSans-BoldOblique", "code": "DejaVuSansMono"}
MOST_BLOCKS = 20_000


# ── The structure of the text ────────────────────────────────────────────────

def _runs(token) -> list[tuple[str, str]]:
    """The words of one paragraph with their style: "", "b", "i", "bi" or "code"."""
    runs, bold, italic = [], 0, 0
    for item in token.children or []:
        if item.type in ("strong_open", "strong_close"):
            bold += 1 if item.nesting == 1 else -1
        elif item.type in ("em_open", "em_close"):
            italic += 1 if item.nesting == 1 else -1
        elif item.type in ("softbreak", "hardbreak"):
            runs.append(("\n", ""))   # the reader on the screen keeps line breaks too
        elif item.type == "code_inline":
            runs.append((item.content, "code"))
        elif item.type == "image":
            runs.append((f"[{item.content}]" if item.content else "", "i"))
        elif item.type in ("text", "html_inline"):
            runs.append((item.content, ("b" if bold else "") + ("i" if italic else "")))
    return [run for run in runs if run[0]]


def blocks(content: str, format_version: str) -> list[dict]:
    """Headings, paragraphs, list items, code and tables, in order."""
    if format_version == "plain":
        return [{"kind": "lines", "runs": [(part, "")]} for part in content.strip("\n").split("\n\n") if part.strip()]
    from markdown_it import MarkdownIt

    found, lists, row, quote = [], [], None, 0
    for token in MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"]).parse(content):
        kind = token.type
        if kind in ("bullet_list_open", "ordered_list_open"):
            lists.append(None if kind.startswith("bullet") else int(token.attrGet("start") or 1))
        elif kind in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif kind == "list_item_open":
            mark = "•" if lists[-1] is None else f"{lists[-1]}."
            lists[-1] = None if lists[-1] is None else lists[-1] + 1
            found.append({"kind": "item", "mark": mark, "depth": len(lists), "runs": []})
        elif kind == "heading_open":
            found.append({"kind": "heading", "level": int(token.tag[1]), "runs": []})
        elif kind in ("blockquote_open", "blockquote_close"):
            quote += token.nesting
        elif kind == "table_open":
            found.append({"kind": "table", "rows": []})
        elif kind == "tr_open":
            row = []
            found[-1]["rows"].append(row)
        elif kind == "tr_close":
            row = None
        elif kind in ("fence", "code_block"):
            found.append({"kind": "code", "runs": [(token.content.rstrip("\n"), "code")]})
        elif kind == "hr":
            found.append({"kind": "rule", "runs": []})
        elif kind == "inline":
            runs = _runs(token)
            if row is not None:
                row.append(runs)
            elif found and found[-1]["kind"] in ("item", "heading") and not found[-1]["runs"]:
                found[-1]["runs"] = runs
            else:
                found.append({"kind": "paragraph", "depth": len(lists) + quote, "runs": runs})
    return found


def plain_text(content: str, format_version: str) -> str:
    """The same words without Markdown's marks. Text that is not Markdown stays exactly as it is."""
    if format_version == "plain":
        return content
    text, before, words = "", "", lambda runs: "".join(part for part, _ in runs)
    for block in blocks(content, format_version):
        if block["kind"] == "table":
            part = "\n".join(" | ".join(words(cell).replace("\n", " ") for cell in row) for row in block["rows"])
        elif block["kind"] == "item":
            indent = "  " * (block["depth"] - 1)
            part = f"{indent}{block['mark']} " + words(block["runs"]).replace("\n", f"\n{indent}  ")
        elif block["kind"] == "rule":
            part = "-" * 20
        else:
            part = words(block["runs"])
        text += ("" if not before else "\n" if before == block["kind"] == "item" else "\n\n") + part
        before = block["kind"]
    return text + "\n"


# ── The PDF ──────────────────────────────────────────────────────────────────

@functools.cache
def _letters() -> frozenset[int]:
    """Registers the fonts once, and answers which characters they have."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    known = None
    for name in FACES.values():
        font = TTFont(name, str(FONTS / f"{name}.ttf"))
        pdfmetrics.registerFont(font)
        if name == FACES[""]:
            known = frozenset(font.face.charToGlyph)
    return known


def _printable(text: str, replaced: set[str]) -> str:
    known, shown = _letters(), []
    for char in unicodedata.normalize("NFC", text):
        if char in "\n\t" or ord(char) in known and char != "�":
            shown.append(char)
        elif unicodedata.category(char) in ("Cf", "Mn", "Cc") or 0xFE00 <= ord(char) <= 0xFE0F:
            if unicodedata.category(char) == "Mn" and not 0xFE00 <= ord(char) <= 0xFE0F:
                replaced.add(char)
                shown.append(f"[U+{ord(char):04X}]")
        else:
            replaced.add(char)
            shown.append(f"[U+{ord(char):04X}]")
    return "".join(shown)


def _check_letters(content: str) -> None:
    """Scripts this font lacks, or that need shaping or run from right to left, would come out wrong. Say so instead."""
    letters = [char for char in content if char.isalpha()]
    wrong = sum(1 for char in letters if ord(char) not in _letters() or unicodedata.bidirectional(char) in ("R", "AL"))
    if letters and wrong * 10 > len(letters):
        fail(422, "pdf_letters", "This text is in a script that the printable PDF cannot show correctly. Use the text or Markdown export.")


def pdf_of_text(title: str, about: list[str], content: str, format_version: str, labels: dict) -> bytes:
    """labels: made ("Made by ... from ..."), page ("Page {n} of {total}") and replaced (what a number in brackets means)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    _check_letters(content)
    replaced: set[str] = set()
    width = A4[0] - 40 * mm

    def markup(runs) -> str:
        parts = []
        for text, style in runs:
            text = escape(_printable(text, replaced)).replace("\t", "    ")
            # Several spaces and those at a line's start are part of how a pattern is written.
            text = "<br/>".join(line.replace("  ", "  ") if not line.startswith(" ") else " " + line[1:].replace("  ", "  ")
                                for line in text.split("\n"))
            parts.append(f'<font face="{FACES[style]}">{text}</font>' if style else text)
        return "".join(parts)

    def style(name: str, size: float, face: str = "", **more) -> ParagraphStyle:
        # splitLongWords: a row of symbols without spaces must not run off the page
        return ParagraphStyle(name, fontName=FACES[face], fontSize=size, leading=size * 1.45, splitLongWords=1, **{"spaceAfter": size * 0.6, **more})

    body, small = style("body", 10.5), style("small", 8.5, spaceAfter=2, textColor=colors.HexColor("#555555"))
    cell = style("cell", 9, spaceAfter=0)
    story = [Paragraph(markup([(title, "")]), style("title", 18, "b", spaceAfter=6))]
    story += [Paragraph(markup([(line, "")]), small) for line in about]
    story += [Spacer(1, 3 * mm), HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#999999")), Spacer(1, 4 * mm)]
    start = len(story)
    found = blocks(content, format_version)
    if len(found) > MOST_BLOCKS:
        fail(422, "pdf_too_long", "This text is too long for a printable PDF. Use the text or Markdown export.")
    for block in found:
        kind = block["kind"]
        if kind == "table":
            columns = max((len(row) for row in block["rows"]), default=0)
            if not columns:
                continue
            rows = [[Paragraph(markup(part), cell) for part in row] + [""] * (columns - len(row)) for row in block["rows"]]
            table = Table(rows, colWidths=[width / columns] * columns, repeatRows=1, splitInRow=1)
            table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                       ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee"))]))
            story += [table, Spacer(1, 3 * mm)]
        elif kind == "rule":
            story.append(HRFlowable(width="60%", thickness=0.4, color=colors.HexColor("#999999"), spaceBefore=6, spaceAfter=8))
        elif kind == "heading":
            size = {1: 15, 2: 13, 3: 11.5}.get(block["level"], 10.5)
            story.append(Paragraph(markup(block["runs"]), style(f"h{block['level']}", size, "b", spaceBefore=size * 0.6, keepWithNext=1)))
        elif kind == "item":
            indent = 6 * mm * min(block["depth"], 8)
            story.append(Paragraph(markup(block["runs"]) or " ", style("item", 10.5, leftIndent=indent, bulletIndent=indent - 5 * mm, spaceAfter=2),
                                   bulletText=_printable(block["mark"], replaced)))
        elif kind == "code":
            story.append(Paragraph(markup(block["runs"]), style("code", 9, "code")))
        else:
            indent = 6 * mm * min(block.get("depth", 0), 8)
            story.append(Paragraph(markup(block["runs"]), style("indented", 10.5, leftIndent=indent) if indent else body))
    if replaced:
        story.insert(start - 3, Paragraph(markup([(labels["replaced"], "i")]), small))

    class Numbered(Canvas):
        """Counts the pages first, so that each can say how many there are."""

        def __init__(self, *args, **more):
            super().__init__(*args, **more)
            self.finished = []

        def showPage(self):
            self.finished.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for state in self.finished:
                self.__dict__.update(state)
                self.setFont(FACES[""], 7.5)
                self.setFillGray(0.35)
                self.drawString(20 * mm, 10 * mm, labels["made"])
                self.drawRightString(A4[0] - 20 * mm, 10 * mm, labels["page"].format(n=self._pageNumber, total=len(self.finished)))
                super().showPage()
            super().save()

    output = io.BytesIO()
    SimpleDocTemplate(output, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
                      title=_printable(title, set()), author="", creator="Stitch Studio", producer="Stitch Studio").build(story, canvasmaker=Numbered)
    return output.getvalue()
