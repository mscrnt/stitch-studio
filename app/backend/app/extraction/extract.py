"""One extraction: one recorded file in, a validated stitch-source/1 manifest out. It runs only inside the extraction process
(child.py), under that process's memory, CPU and time limits. No database here."""
import hashlib
from pathlib import Path

from app.extraction import layout, manifest, tools
from app.extraction.tools import Stopped


def _never() -> bool:   # the process that supervises this one stops it from outside
    return False


def _checked(path: Path, size: int, sha256: str, limit: int) -> None:
    """The recorded file is there, within the limit, and unchanged. Its size is looked at before it is read."""
    if size > limit:
        raise Stopped("source_too_large")
    try:
        found = path.stat().st_size
    except OSError:
        raise Stopped("asset_missing")
    if found != size:
        raise Stopped("asset_changed")
    digest = hashlib.sha256()
    try:
        with path.open("rb") as reader:
            while chunk := reader.read(1024 * 1024):
                digest.update(chunk)
    except OSError:
        raise Stopped("asset_missing")
    if digest.hexdigest() != sha256:
        raise Stopped("asset_changed")


def _pdf(path: Path, progress, deadline: float, profile=None, ocr=None) -> tuple[list[dict], dict, list[dict]]:
    total = tools.page_count(path, _never, deadline)
    if total < 1:
        raise Stopped("unreadable_pdf")
    if total > manifest.MOST_PAGES:
        raise Stopped("too_many_pages")   # page 501 is never left out in silence
    progress(0, total)
    read, words = [], 0
    for first in range(1, total + 1, manifest.PAGES_PER_RUN):
        last = min(first + manifest.PAGES_PER_RUN - 1, total)
        pictures = tools.images_per_page(path, first, last, _never, deadline)
        for page in tools.words(path, first, last, _never, deadline):
            if ocr is not None and not page['lines']:
                progress(page['number'] - 1, total)
                page['lines'], page['ocr_reason'] = ocr.page(path, page)
                progress(page['number'], total)
                if page['lines']:
                    page['ocr'] = ocr.observation(page['lines'])
            count = sum(len(line) for line in page["lines"])
            if count > manifest.MOST_WORDS_PER_PAGE or words + count > manifest.MOST_WORDS:
                raise Stopped("too_many_words")
            words += count
            page["images"] = pictures.get(page["number"], 0)
            read.append(page)
        progress(last, total)
    pages = []
    known = [set(layout.band_texts(page, [{"text": " ".join(w["text"] for w in line), "bbox": layout._box(line)} for line in page["lines"]]))
             for page in read]
    seen: dict[str, int] = {}
    for texts in known:
        for text in texts:
            seen[text] = seen.get(text, 0) + 1
    repeated = {text for text, times in seen.items() if times >= 2}
    for page in read:
        head = {"number": page["number"], "kind": "pdf", "width": page["width"], "height": page["height"], "images": page["images"]}
        found = [word for line in page["lines"] for word in line]
        if not found:
            pages.append({**head, "text_layer": False, "status": "needs_ocr", "layout": "none", "words": [], "lines": [], "regions": [],
                          "original_order": [], "proposed_order": [],
                          "diagnostics": [{"code": "needs_ocr", "reason": page.get('ocr_reason', 'no_text_layer')}]
                          + ([{"code": "graphics_not_interpreted", "reason": "pictures"}] if page["images"] else [])})
            continue
        lines = layout.lines_of(page["number"], page["lines"])
        ordered = layout.order_page(head, found, lines, repeated, profile)
        diagnostics = ordered["diagnostics"]
        if 'ocr' in page:
            ordered.update(status='uncertain', layout='raw')
            if not any(item['code'] == 'reading_order_uncertain' for item in diagnostics):
                diagnostics.append({'code': 'reading_order_uncertain', 'reason': 'ocr_text'})
        if page["images"]:
            diagnostics.append({"code": "graphics_not_interpreted", "reason": "pictures"})
        if page["clipped"]:
            diagnostics.append({"code": "text_outside_page", "reason": "clipped_to_page"})
        pages.append({**head, "text_layer": 'ocr' not in page, **({'ocr': page['ocr']} if 'ocr' in page else {}),
                      "status": ordered["status"], "layout": ordered["layout"], "words": found, "lines": lines,
                      "regions": ordered["regions"], "original_order": ordered["original_order"], "proposed_order": ordered["proposed_order"],
                      "diagnostics": diagnostics})
    diagnostics = [{"code": "text_layer_only", "reason": "graphics_and_drawings_not_interpreted"},
                   {"code": "spacing_not_preserved", "reason": "words_joined_by_one_space"}]
    used = {"poppler": tools.poppler_version()}
    if ocr is not None:
        used['tesseract'] = ocr.engine
        diagnostics[0] = {'code': 'ocr_review_required', 'reason': 'recognised_text_needs_source_comparison'}
    return pages, used, diagnostics


def _text(data: bytes, markdown: bool, progress) -> tuple[list[dict], dict, list[dict], str]:
    diagnostics = []
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
        diagnostics.append({"code": "bom_removed", "reason": "utf8_bom"})
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Stopped("not_utf8")
    del data
    if not text.strip():
        raise Stopped("empty_source")
    try:
        pages = layout.text_pages(text, markdown, most_lines=manifest.MOST_TEXT_LINES, most_pages=manifest.MOST_PAGES)
    except layout.TooMany as exc:
        raise Stopped("too_many_pages" if exc.what == "pages" else "too_many_lines")
    progress(len(pages), len(pages))
    return pages, {}, diagnostics, layout.sha(text)


def run(identity: dict, path: Path, progress, deadline: float, ocr_folder=None, workspace=None) -> dict:
    """identity: manifest.identity() of the job. path: its recorded file. Raises Stopped or manifest.Invalid with a failure code."""
    source = identity["source"]
    version = identity['extractor_version']
    if version not in manifest.KNOWN_VERSIONS or identity['settings_sha256'] != manifest.settings_sha256(identity['kind'], version):
        raise manifest.Invalid('manifest_invalid')
    head = {"extraction_id": identity["extraction_id"], "created_at": identity["created_at"], "source": source}
    if identity["kind"] == "pdf":
        _checked(path, source["size"], source["sha256"], manifest.MOST_PDF_BYTES)
        reader = None
        try:
            if language := manifest.ocr_language(version):
                from app.ocr.recognize import Reader
                reader = Reader(language, ocr_folder, deadline, workspace)
            profile = manifest.KNOWN_VERSIONS[version]['pdf'].get('layout_profile')
            pages, used, diagnostics = _pdf(path, progress, deadline, profile, reader)
        finally:
            if reader is not None:
                reader.close()
        document = manifest.build(head, "pdf", pages, used, diagnostics, extractor_version=version)
    else:
        _checked(path, source["size"], source["sha256"], manifest.MOST_TEXT_BYTES)
        markdown = source["media_type"] == "text/markdown"
        pages, used, diagnostics, decoded = _text(path.read_bytes(), markdown, progress)
        document = manifest.build(head, "text", pages, used, diagnostics, decoded, extractor_version=version)
    manifest.validate(document, identity)
    return document
