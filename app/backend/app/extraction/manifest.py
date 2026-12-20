"""The stitch-source/1 manifest: what was read from one file of one saved pattern version, and how it was ordered.

It describes extracted text only. It says nothing about what the text means, and a complete extraction is not a
converted or checked pattern. docs/EXPORT_FORMAT.md documents the fields; validate() is the one definition of a valid
manifest, used before one is stored and again before one is handed out."""
import hashlib
import json
import math
import re

from app.extraction import layout
from app.extraction.community_layout import BAND_GAP, PROFILE as LAYOUT_PROFILE
from app.extraction.column_layout import PROFILE as PREVIOUS_LAYOUT_PROFILE, LEAST_COLUMN_SHARE, MOST_CROSSING_SHARE
from app.extraction.paragraph_layout import PROFILE as CURRENT_LAYOUT_PROFILE,NOTE_START,NOTE_WIDTH,NOTE_HEIGHT,NOTE_LINES,ANCHOR_TOLERANCE,MIN_COLUMN_HEIGHTS,FONT_REFERENCE,CONTINUATION_HEIGHT,ROW_OVERLAP
from app.ocr import models as ocr_models

SCHEMA, VERSION = "stitch-source", 1
EXTRACTOR = "stitch-studio-source"
EXTRACTOR_VERSION = "1.0"

# Declared limits. Reaching one fails the extraction with its code; nothing is cut short in silence.
MOST_PDF_BYTES = 64 * 1024 * 1024
MOST_TEXT_BYTES, MOST_TEXT_LINES = 4_000_000, 200_000
MOST_PAGES = 500
MOST_WORDS, MOST_WORDS_PER_PAGE = 200_000, 20_000
MOST_REGIONS = MOST_WORDS + MOST_PAGES
MOST_TOOL_OUTPUT = 16 * 1024 * 1024    # what one run of a PDF tool may print
MOST_MANIFEST = 48 * 1024 * 1024
PAGES_PER_RUN = 25
SECONDS_PER_RUN, SECONDS_PER_JOB = 60, 300   # one PDF tool; the whole extraction, reading to the encoded manifest
MEMORY_PER_JOB = 1024 * 1024 * 1024          # address space of the process that extracts, and of each tool it runs

SETTINGS = {
    "pdf": {"tool": "pdftotext -bbox-layout", "pages_per_run": PAGES_PER_RUN, "top_band": layout.TOP_BAND, "bottom_band": layout.BOTTOM_BAND,
            "margin_strip": layout.MARGIN_STRIP, "narrow": layout.NARROW, "least_per_column": layout.LEAST_PER_COLUMN,
            "gap_in_line": layout.GAP_IN_LINE, "paragraph_gap": layout.PARAGRAPH_GAP, "heading": layout.HEADING,
            "table": [layout.TABLE_ROWS, layout.TABLE_CELLS], "limits": [MOST_PDF_BYTES, MOST_PAGES, MOST_WORDS, MOST_WORDS_PER_PAGE]},
    "text": {"encoding": "utf-8", "bom": "removed", "page_break": "form_feed", "line_endings": ["\r\n", "\n", "\r"],
             "markdown_headings": "atx", "limits": [MOST_TEXT_BYTES, MOST_TEXT_LINES, MOST_PAGES]},
}
# 1.0 is permanent: stored approvals and transfers bind its settings hash.
# Modern imports opt in to 1.1; accepting it never re-extracts an older result.
KNOWN_VERSIONS = {'1.0': SETTINGS, '1.1': {
    'pdf': {**SETTINGS['pdf'], 'layout_profile': LAYOUT_PROFILE, 'band_gap': BAND_GAP,
            'table_rows': 'within_proposed_column', 'uncertain_paragraphs': 'consecutive_geometry',
            'margin_cells': 'aligned_with_two_body_segments'},
    'text': {**SETTINGS['text'], 'layout_profile': LAYOUT_PROFILE},
}}
# Optional language-specific OCR profiles never alter stored 1.0/1.1 results.
for _language, _pack in ocr_models.PACKS.items():
    KNOWN_VERSIONS['1.2-' + _language] = {'pdf': {**KNOWN_VERSIONS['1.1']['pdf'],
        'ocr': {'engine': 'tesseract-lstm', 'language': _language, 'code': _pack['code'], 'model_sha256': _pack['sha256'],
                'model_size': _pack['size'], 'dpi': 200, 'page_segmentation': 3, 'most_pixels': 20_000_000,
                'most_pages': 50, 'review': 'always_uncertain'}}}
# New source jobs opt in; none of the earlier settings or saved bytes change.
KNOWN_VERSIONS['1.3'] = {
    'pdf': {**KNOWN_VERSIONS['1.1']['pdf'], 'layout_profile': PREVIOUS_LAYOUT_PROFILE,
            'gutters': 'all_line_edges', 'least_column_share': LEAST_COLUMN_SHARE,
            'most_crossing_share': MOST_CROSSING_SHARE, 'uncertain_paragraphs': 'visual_rows'},
    'text': {**SETTINGS['text'], 'layout_profile': PREVIOUS_LAYOUT_PROFILE},
}
for _language in ocr_models.PACKS:
    KNOWN_VERSIONS['1.4-' + _language] = {'pdf': {**KNOWN_VERSIONS['1.3']['pdf'],
        'ocr': KNOWN_VERSIONS['1.2-' + _language]['pdf']['ocr']}}

KNOWN_VERSIONS['1.5'] = {
    'pdf': {**KNOWN_VERSIONS['1.3']['pdf'], 'layout_profile': CURRENT_LAYOUT_PROFILE,
            'continued_values': 'aligned_after_visual_row', 'value_anchor_tolerance': ANCHOR_TOLERANCE,
            'side_notes': [NOTE_START,NOTE_WIDTH,NOTE_HEIGHT,NOTE_LINES], 'minimum_column_heights': MIN_COLUMN_HEIGHTS,
            'font_reference_strip': FONT_REFERENCE,'continuation_height': CONTINUATION_HEIGHT,'continuation_overlap': ROW_OVERLAP,'ambiguity': 'retained'},
    'text': {**SETTINGS['text'], 'layout_profile': CURRENT_LAYOUT_PROFILE},
}
for _language in ocr_models.PACKS:
    KNOWN_VERSIONS['1.6-' + _language] = {'pdf': {**KNOWN_VERSIONS['1.5']['pdf'],
        'ocr': KNOWN_VERSIONS['1.2-' + _language]['pdf']['ocr']}}


def ocr_language(version):
    return version[4:] if version.startswith(('1.2-', '1.4-', '1.6-')) else None


CONVENTIONS = {
    "pages": "numbered from 1 in the order of the file; in a text file a form feed starts the next page",
    "units": "PDF points (1/72 inch)",
    "origin": "top left of the page as it is displayed, after its rotation",
    "bbox": "[x0, y0, x1, y1] with 0 <= x0 <= x1 <= width and 0 <= y0 <= y1 <= height",
    "offsets": "unicode_code_points",
    "pdf_line_text": "the words of a line joined by one space; the PDF's own spacing is not kept",
    "text_lines": "exact text without its line ending; eol is the ending (\\n, \\r\\n, \\r or empty)",
}
STATUSES = ("complete", "partial", "needs_ocr")
REGION_KINDS = {"pdf": {"body", "heading", "header_candidate", "footer_candidate", "page_number_candidate", "margin"},
                "text": {"body", "heading", "blank"}}
PAGE_STATUSES = {"ordered", "uncertain", "needs_ocr"}
LAYOUTS = {"single", "two_column", "raw", "none", "text"}


class Invalid(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def settings_sha256(kind: str, version=EXTRACTOR_VERSION) -> str:
    return hashlib.sha256(json.dumps(KNOWN_VERSIONS[version][kind], sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def status_of(pages: list[dict]) -> str:
    unread = sum(page["status"] == "needs_ocr" for page in pages)
    return "needs_ocr" if unread == len(pages) else "partial" if unread else "complete"


def build(head: dict, kind: str, pages: list[dict], tools: dict, diagnostics: list[dict], decoded_sha256: str | None = None,
          extractor_version=EXTRACTOR_VERSION) -> dict:
    counts = {"pages": len(pages), "words": sum(len(p.get("words", ())) for p in pages), "lines": sum(len(p["lines"]) for p in pages),
              "regions": sum(len(p["regions"]) for p in pages), "characters": sum(r["length"] for p in pages for r in p["regions"]),
              "uncertain_pages": sum(p["status"] == "uncertain" for p in pages), "needs_ocr_pages": sum(p["status"] == "needs_ocr" for p in pages)}
    document = {"schema": SCHEMA, "version": VERSION, **head,
                "extractor": {"name": EXTRACTOR, "version": extractor_version, "tools": tools, "settings": KNOWN_VERSIONS[extractor_version][kind],
                              "settings_sha256": settings_sha256(kind, extractor_version)},
                "conventions": CONVENTIONS, "kind": kind, "status": status_of(pages), "counts": counts, "diagnostics": diagnostics, "pages": pages}
    if decoded_sha256:
        document["decoded_sha256"] = decoded_sha256
    return document


def encode(document: dict) -> bytes:
    data = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(data) > MOST_MANIFEST:
        raise Invalid("output_too_large")
    return data


# ── Validation ───────────────────────────────────────────────────────────────
#
# Every object has exactly the keys below; optional ones are named. Integers are never booleans, numbers are finite, and
# every count, hash and offset is worked out again from the manifest itself. A manifest that is malformed anywhere is
# Invalid("manifest_invalid"), never another exception.

_SHA = re.compile(r"[0-9a-f]{64}")
_TOP = {"schema", "version", "extraction_id", "created_at", "source", "extractor", "conventions", "kind", "status", "counts", "diagnostics", "pages"}
_SOURCE = {"recipe_id", "revision_id", "revision_number", "asset_id", "role", "filename", "media_type", "sha256", "size"}
_EXTRACTOR = {"name", "version", "tools", "settings", "settings_sha256"}
_COUNTS = {"pages", "words", "lines", "regions", "characters", "uncertain_pages", "needs_ocr_pages"}
_PAGE = {"pdf": {"number", "kind", "width", "height", "images", "text_layer", "status", "layout", "words", "lines", "regions",
                 "original_order", "proposed_order", "diagnostics"},
         "text": {"number", "kind", "status", "layout", "lines", "regions", "original_order", "proposed_order", "diagnostics"}}
_WORD = {"id", "text", "bbox"}
_LINE = {"pdf": {"id", "words", "bbox", "text"}, "text": {"id", "number", "start", "end", "text", "eol"}}
_REGION = {"pdf": {"id", "kind", "lines", "bbox", "text", "sha256", "length"}, "text": {"id", "kind", "lines", "text", "start", "end", "sha256", "length"}}
_LAYOUTS = {"pdf": {"ordered": {"single", "two_column"}, "uncertain": {"raw"}, "needs_ocr": {"none"}}, "text": {"ordered": {"text"}}}
MOST_DIAGNOSTICS = 32


def _need(condition, code: str = "manifest_invalid") -> None:
    if not condition:
        raise Invalid(code)


def _string(value) -> bool:
    return isinstance(value, str)


def _integer(value, least: int = 0) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _sha(value) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _keys(value, required: set, optional: frozenset = frozenset()) -> None:
    _need(isinstance(value, dict) and required <= value.keys() <= required | optional)


def _inside(box, width, height) -> bool:
    return (isinstance(box, list) and len(box) == 4 and all(_number(v) for v in box)
            and 0 <= box[0] <= box[2] <= width and 0 <= box[1] <= box[3] <= height)


def _diagnostics(items) -> None:
    _need(isinstance(items, list) and len(items) <= MOST_DIAGNOSTICS)
    for item in items:
        _keys(item, {"code", "reason"})
        _need(_string(item["code"]) and item["code"] and _string(item["reason"]))


def identity(job: dict) -> dict:
    """What a manifest must say about its extraction and source: the job's row with its file and version."""
    return {"extraction_id": job["id"], "created_at": job["created_at"], "kind": job["kind"],
            "source": {"recipe_id": job["recipe_id"], "revision_id": job["revision_id"], "revision_number": job["revision_number"],
                       "asset_id": 'reading-' + job['reading_id'] if job.get('reading_id') else job["asset_id"],
                       "role": job["role"], "filename": job["filename"], "media_type": job["media_type"],
                       "sha256": job["source_sha256"], "size": job["source_size"]},
            "extractor_version": job.get("extractor_version", EXTRACTOR_VERSION),
            "settings_sha256": job.get("settings_sha256") or settings_sha256(job["kind"], job.get("extractor_version", EXTRACTOR_VERSION))}


def validate(document, expected: dict | None = None) -> None:
    """Raises Invalid unless the manifest is complete and consistent. expected: identity() of its job, which must match in full."""
    try:
        _validate(document, expected)
    except Invalid:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
        raise Invalid("manifest_invalid")


def _validate(document, expected: dict | None) -> None:
    _need(isinstance(document, dict))
    kind = document.get("kind")
    _need(kind in REGION_KINDS)
    _keys(document, _TOP, frozenset({"decoded_sha256"}) if kind == "text" else frozenset())
    _need(kind == "pdf" or "decoded_sha256" in document)
    _need(document["schema"] == SCHEMA and _integer(document["version"]) and document["version"] == VERSION)
    _need(_string(document["extraction_id"]) and document["extraction_id"] and _string(document["created_at"]) and document["created_at"])

    source = document["source"]
    _keys(source, _SOURCE)
    _need(all(_string(source[key]) and source[key] for key in ("recipe_id", "revision_id", "asset_id", "role", "media_type")))
    _need(_string(source["filename"]) and _integer(source["revision_number"], 1) and _integer(source["size"]) and _sha(source["sha256"]))

    extractor = document["extractor"]
    _keys(extractor, _EXTRACTOR)
    _need(extractor["name"] == EXTRACTOR and isinstance(extractor['version'], str) and extractor["version"] in KNOWN_VERSIONS)
    _need(extractor["settings"] == KNOWN_VERSIONS[extractor['version']][kind] and _sha(extractor["settings_sha256"])
          and extractor["settings_sha256"] == hashlib.sha256(json.dumps(extractor["settings"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
          and extractor["settings_sha256"] == settings_sha256(kind, extractor['version']))
    tools = extractor["tools"]
    language = ocr_language(extractor['version'])
    if kind == "pdf":
        _keys(tools, {"poppler", "tesseract"} if language else {"poppler"})
        _need(_string(tools["poppler"]) and tools["poppler"])
        if language:
            _need(_string(tools['tesseract']) and tools['tesseract'])
    else:
        _need(tools == {})
    _need(document["conventions"] == CONVENTIONS)
    _diagnostics(document["diagnostics"])

    if expected is not None:
        _need(document["extraction_id"] == expected["extraction_id"] and document["created_at"] == expected["created_at"]
              and kind == expected["kind"] and source == expected["source"]
              and extractor["version"] == expected["extractor_version"] and extractor["settings_sha256"] == expected["settings_sha256"])

    pages = document["pages"]
    _need(isinstance(pages, list) and pages)
    _need(len(pages) <= MOST_PAGES, "too_many_pages")
    seen: set[str] = set()
    totals = dict.fromkeys(_COUNTS, 0)

    def unique(item_id) -> None:
        _need(_string(item_id) and item_id and item_id not in seen)
        seen.add(item_id)

    for number, page in enumerate(pages, start=1):
        _keys(page, _PAGE[kind], frozenset({'ocr'}) if language and kind == 'pdf' else frozenset())
        _need(_integer(page["number"]) and page["number"] == number and page["kind"] == kind)
        status = page["status"]
        _need(status in _LAYOUTS[kind] and page["layout"] in _LAYOUTS[kind][status])
        _diagnostics(page["diagnostics"])
        lines, regions = page["lines"], page["regions"]
        _need(isinstance(lines, list) and isinstance(regions, list))
        line_of: dict[str, dict] = {}
        if kind == "pdf":
            width, height = page["width"], page["height"]
            _need(_number(width) and _number(height) and width > 0 and height > 0 and _integer(page["images"]))
            words = page["words"]
            _need(isinstance(words, list))
            _need(len(words) <= MOST_WORDS_PER_PAGE, "too_many_words")
            ocr = page.get('ocr')
            if 'ocr' in page:
                _keys(ocr, {'engine_version', 'language', 'model_sha256', 'mean_confidence'})
                _need(ocr['language'] == language and ocr['model_sha256'] == ocr_models.PACKS[language]['sha256']
                      and ocr['engine_version'] == tools['tesseract'] and tools['tesseract'] not in ('unknown', 'unavailable')
                      and _number(ocr['mean_confidence']) and 0 <= ocr['mean_confidence'] <= 100
                      and page['text_layer'] is False and status == 'uncertain' and bool(words))
            else:
                _need(isinstance(page["text_layer"], bool) and page["text_layer"] == (status != "needs_ocr") and bool(words) == page["text_layer"])
            word_text = {}
            confidences = []
            for word in words:
                _keys(word, _WORD | ({'confidence'} if ocr else set()))
                unique(word["id"])
                _need(_string(word["text"]) and word["text"] and _inside(word["bbox"], width, height))
                if ocr:
                    _need(_number(word['confidence']) and 0 <= word['confidence'] <= 100)
                    confidences.append(word['confidence'])
                word_text[word["id"]] = word["text"]
            if ocr:
                _need(ocr['mean_confidence'] == round(sum(confidences) / len(confidences), 2))
            placed = 0
            for line in lines:
                _keys(line, _LINE["pdf"])
                unique(line["id"])
                _need(isinstance(line["words"], list) and line["words"] and _inside(line["bbox"], width, height))
                _need(all(_string(w) and w in word_text for w in line["words"]))
                _need(line["text"] == " ".join(word_text[w] for w in line["words"]))
                placed += len(line["words"])
                line_of[line["id"]] = line
            used = {w for line in lines for w in line["words"]}
            _need(placed == len(word_text) == len(used))   # every word in exactly one line
            totals["words"] += len(words)
        else:
            for index, line in enumerate(lines, start=1):
                _keys(line, _LINE["text"])
                unique(line["id"])
                _need(_integer(line["number"]) and line["number"] == index and _string(line["text"]) and line["eol"] in ("\n", "\r\n", "\r", ""))
                _need(not any(c in line["text"] for c in "\r\n\f") and (line["eol"] != "" or index == len(lines)))
                _need(_integer(line["start"]) and _integer(line["end"]) and line["end"] == line["start"] + len(line["text"]))
                line_of[line["id"]] = line
        in_regions = 0
        placed_lines: set[str] = set()
        for region in regions:
            _keys(region, _REGION[kind], frozenset({"reason"}) if kind == "pdf" else frozenset())
            unique(region["id"])
            _need(region["kind"] in REGION_KINDS[kind] and isinstance(region["lines"], list) and region["lines"])
            _need(all(_string(l) and l in line_of for l in region["lines"]))
            parts = [line_of[l] for l in region["lines"]]
            if kind == "pdf":
                _need(region["text"] == "\n".join(p["text"] for p in parts) and _inside(region["bbox"], page["width"], page["height"]))
                _need("reason" not in region or (_string(region["reason"]) and region["reason"]))
            else:
                _need(region["text"] == "".join(p["text"] + p["eol"] for p in parts[:-1]) + parts[-1]["text"])
                _need(all(a["number"] + 1 == b["number"] for a, b in zip(parts, parts[1:])))   # a region is a run of lines
                _need(region["start"] == parts[0]["start"] and region["end"] == parts[-1]["end"])
            _need(_sha(region["sha256"]) and region["sha256"] == layout.sha(region["text"]))
            _need(_integer(region["length"]) and region["length"] == layout.length(region["text"]))
            in_regions += len(region["lines"])
            placed_lines.update(region["lines"])
            totals["characters"] += region["length"]
        _need(in_regions == len(line_of) == len(placed_lines))   # every line in exactly one region
        for order, ids in (("original_order", line_of.keys()), ("proposed_order", {r["id"] for r in regions})):
            given = page[order]
            _need(isinstance(given, list) and all(_string(i) for i in given) and len(given) == len(ids) and set(given) == set(ids))
        totals["pages"] += 1
        totals["lines"] += len(lines)
        totals["regions"] += len(regions)
        totals["uncertain_pages"] += status == "uncertain"
        totals["needs_ocr_pages"] += status == "needs_ocr"
    _need(totals["words"] <= MOST_WORDS, "too_many_words")
    _need(totals["regions"] <= MOST_REGIONS, "too_many_words")
    counts = document["counts"]
    _keys(counts, _COUNTS)
    _need(all(_integer(counts[key]) for key in _COUNTS) and counts == totals)
    _need(document["status"] == status_of(pages))
    if kind == "text":
        _need(_sha(document["decoded_sha256"]) and document["decoded_sha256"] == layout.sha(layout.rebuild(pages)))
        offset = 0
        for number, page in enumerate(pages):
            if number:
                offset += 1   # the form feed
            for line in page["lines"]:
                _need(line["start"] == offset)
                offset = line["end"] + len(line["eol"])


# ── The plain-text download ──────────────────────────────────────────────────

LABELS = {
    "en": {"title": "Extracted source text. This is not a checked or converted pattern.", "source": "Source", "version": "version",
           "status": "Status", "page": "Page", "uncertain": "Reading order uncertain ({reason}): shown in the order of the PDF tool.",
           "needs_ocr": "No text layer: this page needs OCR, which is not available here yet.",
           "graphics": "This page has pictures or drawings. They are not interpreted.", "candidate": "possible header, footer or page number",
           "margin": "in the margin", "layer": "Only the text layer of the PDF was read. Charts, drawings and pictures are not interpreted."},
    "de": {"title": "Ausgelesener Quelltext. Das ist keine geprüfte oder umgewandelte Anleitung.", "source": "Quelle", "version": "Version",
           "status": "Status", "page": "Seite", "uncertain": "Lesereihenfolge unsicher ({reason}): in der Reihenfolge des PDF-Werkzeugs.",
           "needs_ocr": "Keine Textebene: Diese Seite braucht Texterkennung (OCR), die es hier noch nicht gibt.",
           "graphics": "Diese Seite enthält Bilder oder Zeichnungen. Sie werden nicht ausgewertet.", "candidate": "vielleicht Kopf-, Fußzeile oder Seitenzahl",
           "margin": "am Rand", "layer": "Nur die Textebene der PDF wurde gelesen. Diagramme, Zeichnungen und Bilder werden nicht ausgewertet."},
    "es": {"title": "Texto extraído de la fuente. No es un patrón revisado ni convertido.", "source": "Fuente", "version": "versión",
           "status": "Estado", "page": "Página", "uncertain": "Orden de lectura incierto ({reason}): se muestra en el orden de la herramienta PDF.",
           "needs_ocr": "Sin capa de texto: esta página necesita OCR, que aún no está disponible aquí.",
           "graphics": "Esta página tiene imágenes o dibujos. No se interpretan.", "candidate": "posible encabezado, pie o número de página",
           "margin": "en el margen", "layer": "Solo se leyó la capa de texto del PDF. Gráficos, dibujos e imágenes no se interpretan."},
    "fr": {"title": "Texte source extrait. Ce n'est pas un patron vérifié ni converti.", "source": "Source", "version": "version",
           "status": "État", "page": "Page", "uncertain": "Ordre de lecture incertain ({reason}) : affiché dans l'ordre de l'outil PDF.",
           "needs_ocr": "Pas de couche texte : cette page demande une reconnaissance de texte (OCR), pas encore disponible ici.",
           "graphics": "Cette page contient des images ou des dessins. Ils ne sont pas interprétés.", "candidate": "en-tête, pied ou numéro de page possible",
           "margin": "dans la marge", "layer": "Seule la couche texte du PDF a été lue. Grilles, dessins et images ne sont pas interprétés."},
    "hu": {"title": "Kinyert forrásszöveg. Ez nem ellenőrzött vagy átalakított minta.", "source": "Forrás", "version": "változat",
           "status": "Állapot", "page": "Oldal", "uncertain": "Bizonytalan olvasási sorrend ({reason}): a PDF-eszköz sorrendjében látható.",
           "needs_ocr": "Nincs szövegréteg: ehhez az oldalhoz szövegfelismerés (OCR) kell, ami itt még nem érhető el.",
           "graphics": "Ezen az oldalon képek vagy rajzok vannak. Ezeket nem értelmezzük.", "candidate": "lehetséges fejléc, lábléc vagy oldalszám",
           "margin": "a margón", "layer": "Csak a PDF szövegrétegét olvastuk be. A diagramokat, rajzokat és képeket nem értelmezzük."},
    "no": {"title": "Uttrekt kildetekst. Dette er ikke en kontrollert eller konvertert oppskrift.", "source": "Kilde", "version": "versjon",
           "status": "Status", "page": "Side", "uncertain": "Usikker leserekkefølge ({reason}): vist i rekkefølgen fra PDF-verktøyet.",
           "needs_ocr": "Uten tekstlag: denne siden trenger tekstgjenkjenning (OCR), som ikke finnes her ennå.",
           "graphics": "Denne siden har bilder eller tegninger. De blir ikke tolket.", "candidate": "mulig topptekst, bunntekst eller sidetall",
           "margin": "i margen", "layer": "Bare tekstlaget i PDF-en ble lest. Diagrammer, tegninger og bilder blir ikke tolket."},
}


OCR_NOTES = {
    "en": "Scanned text was read with local OCR. Check stitch names and every number against the original; confidence is not a guarantee of accuracy.",
    "de": "Gescannter Text wurde mit lokaler OCR gelesen. Prüfen Sie Maschennamen und jede Zahl am Original; Sicherheit garantiert keine Richtigkeit.",
    "fr": "Texte numérisé lu par OCR locale. Vérifiez les points et chaque nombre dans l'original ; la confiance ne garantit pas l'exactitude.",
    "es": "Texto escaneado leído con OCR local. Revisa los puntos y cada número en el original; la confianza no garantiza la exactitud.",
    "hu": "Helyi OCR-rel olvasott szöveg. Ellenőrizd a szemek nevét és minden számot az eredetiben; a biztonság nem garantálja a pontosságot.",
    "no": "Skannet tekst lest med lokal OCR. Sjekk maskenavn og hvert tall mot originalen; sikkerheten garanterer ikke riktigheten.",
}

OCR_UNREAD = {
    'en': 'This page still needs readable text. Check the installed OCR language or add text from the original.',
    'de': 'Diese Seite braucht noch lesbaren Text. Prüfen Sie die installierte OCR-Sprache oder ergänzen Sie Text aus dem Original.',
    'fr': 'Cette page a encore besoin de texte lisible. Vérifiez la langue OCR installée ou ajoutez du texte depuis l’original.',
    'es': 'Esta página aún necesita texto legible. Revisa el idioma OCR instalado o añade texto del original.',
    'hu': 'Ehhez az oldalhoz még olvasható szöveg kell. Ellenőrizd a telepített OCR-nyelvet, vagy adj hozzá szöveget az eredetiből.',
    'no': 'Denne siden trenger fortsatt lesbar tekst. Sjekk installert OCR-språk eller legg til tekst fra originalen.',
}


def plain_text(document: dict, filename: str, number: int, language: str = "en", original: bool = False) -> str:
    """Every page, with clear boundaries. original: the PDF tool's order instead of the proposed one."""
    words = LABELS.get(language, LABELS["en"])
    source = document["source"]
    out = [words["title"], f"{words['source']}: {words['version']} {number} · {filename} · sha256 {source['sha256']}",
           f"{words['status']}: {document['status']}"]
    if document["kind"] == "pdf":
        out.append(OCR_NOTES.get(language, OCR_NOTES["en"]) if ocr_language(document["extractor"]["version"]) else words["layer"])
    total = len(document["pages"])
    for page in document["pages"]:
        out += ["", f"===== {words['page']} {page['number']}/{total} ====="]
        if page["status"] == "needs_ocr":
            out.append('! ' + (OCR_UNREAD.get(language, OCR_UNREAD['en']) if ocr_language(document['extractor']['version']) else words['needs_ocr']))
            continue
        for item in page["diagnostics"]:
            if item["code"] == "reading_order_uncertain":
                out.append(f"! {words['uncertain'].format(reason=item['reason'])}")
            elif item["code"] == "graphics_not_interpreted":
                out.append(f"! {words['graphics']}")
        if document["kind"] == "text":
            out.append("".join(line["text"] + line["eol"] for line in page["lines"]))   # exactly as it was
            continue
        regions = {r["id"]: r for r in page["regions"]}
        if original:
            lines = {l["id"]: l for l in page["lines"]}
            out += [lines[i]["text"] for i in page["original_order"]]
            continue
        for region_id in page["proposed_order"]:
            region = regions[region_id]
            if region["kind"] in ("header_candidate", "footer_candidate", "page_number_candidate"):
                out.append(f"[{words['candidate']}] {region['text']}")
            elif region["kind"] == "margin":
                out.append(f"[{words['margin']}] {region['text']}")
            else:
                out.append(region["text"])
            out.append("")
        if out[-1] == "":
            out.pop()
    return "\n".join(out) + "\n"
