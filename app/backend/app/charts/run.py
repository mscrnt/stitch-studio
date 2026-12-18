"""What the limited child process (app/extraction/child.py) does for a chart: draw a page to choose a region on, read a
selected region into a draft document, derive a draft's next version from its review, or check a stored document. No
database and no folders of its own: the web process gives it paths and hashes, and keeps what it says only after checking.

Messages: exactly one last line, {"result": sha256, "size", ...} or {"failure": code}."""
import hashlib
import json
import time
from pathlib import Path

from app.charts import detect, document
from app.extraction.tools import Stopped

FAILURES = ("source_missing", "source_changed", "document_invalid", "review_invalid", "too_large", "memory_limit", "internal") + detect.REFUSALS


class Failed(Exception):
    def __init__(self, code: str, path: str = ""):
        super().__init__(code)
        self.code, self.path = code, path


def _read(stored: dict) -> dict:
    try:
        size = Path(stored["path"]).stat().st_size
    except OSError:
        raise Failed("source_missing")
    if size != stored["size"] or size > document.MOST_DOCUMENT:
        raise Failed("source_changed")
    data = Path(stored["path"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != stored["sha256"]:
        raise Failed("source_changed")
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise Failed("document_invalid")


def _keep(request: dict, doc: dict, say, **more) -> None:
    try:
        data = document.encode(doc)
    except document.Invalid:
        raise Failed("too_large")
    (Path(request["folder"]) / "result.json").write_bytes(data)
    summary = doc["summary"]
    say(result=hashlib.sha256(data).hexdigest(), size=len(data), blocking=summary["blocking"], advisory=summary["advisory"],
        review=document.review_sha256(doc["review"]), **more)


def _carried(review: dict | None) -> dict:
    """What a new grid keeps of an earlier review: only what does not depend on where cells are. The rest is counted."""
    fresh = document.empty_review()
    if not review:
        return fresh
    for key in ("construction", "craft", "terminology", "title", "sizes", "notes"):
        fresh[key] = review[key]
    positional = ("typed", "legend", "distinct", "merge", "rows", "repeats", "counts", "cells")
    fresh["outdated"] = min(sum(len(review[key]) for key in positional) + (1 if review["grid"] else 0) + (1 if review["title_ref"] else 0), 100_000)
    return fresh


def extract(request: dict, say) -> None:
    deadline = time.monotonic() + request["seconds"]
    try:
        detection, preview = detect.detect(request, lambda: False, deadline)
    except detect.Refused as exc:
        raise Failed(exc.code)
    review = _carried(request.get("review"))
    try:
        document.check_review(review)
        doc = document.derive(detection, review, document.CURRENT_PROFILE)
    except document.Invalid as exc:   # the extraction must keep the contract, or nothing is stored
        raise Failed("too_large" if exc.code == "too_large" else "document_invalid", exc.path)
    (Path(request["folder"]) / "preview.png").write_bytes(preview)
    _keep(request, doc, say, preview=detection["preview"]["sha256"], preview_size=len(preview), kind=detection["source"]["kind"])


def derive(request: dict, say) -> None:
    """The next version of a draft: its stored detection with a new review."""
    stored = _read(request["document"])
    try:
        document.check_review(request["review"])
        doc = document.derive(stored["detection"], request["review"], stored["profile"])
    except (KeyError, TypeError):
        raise Failed("document_invalid")
    except document.Invalid as exc:
        raise Failed("too_large" if exc.code == "too_large" else "review_invalid", exc.path)
    _keep(request, doc, say)


def check(request: dict, say) -> None:
    """A stored document: the recorded bytes, and exactly the document of its own detection and review."""
    doc = _read(request["document"])
    try:
        document.validate(doc)
    except document.Invalid as exc:
        raise Failed("document_invalid", exc.path)
    except (KeyError, TypeError):
        raise Failed("document_invalid")
    summary = doc["summary"]
    say(result=request["document"]["sha256"], size=request["document"]["size"], blocking=summary["blocking"], advisory=summary["advisory"],
        review=document.review_sha256(doc["review"]), approvable=summary["approvable"])


def page(request: dict, say) -> None:
    deadline = time.monotonic() + request["seconds"]
    try:
        about, data = detect.page_preview(request, lambda: False, deadline)
    except detect.Refused as exc:
        raise Failed(exc.code)
    (Path(request["folder"]) / "result.png").write_bytes(data)
    say(result=hashlib.sha256(data).hexdigest(), size=len(data), about=about)


def passed(request: dict, say) -> None:
    from app.charts import transfer

    source = _read(request['document'])
    try:
        doc = transfer.project(source, request.get('explanations'))
        transfer.validate(doc)
    except document.Invalid as exc:
        raise Failed('explanations_invalid' if exc.code == 'explanations_invalid' else 'document_invalid')
    info, preview = doc['detection']['source'], doc['detection']['preview']
    _keep(request, doc, say, file_sha256=info['file_sha256'], file_size=info['file_size'], media_type=info['media_type'],
          preview_sha256=preview['sha256'], preview_size=preview['size'], source_kind=info['kind'], page=info['page'], title=doc['review']['title'])


def main(request: dict, say) -> int:
    try:
        {"chart_extract": extract, "chart_derive": derive, "chart_check": check, "chart_page": page, "chart_transfer": passed}[request["mode"]](request, say)
    except Failed as exc:
        say(failure=exc.code, **({"path": exc.path[:200]} if exc.path else {}))
    except Stopped as exc:
        say(failure=exc.code if exc.code in ("timeout", "output_too_large") else "unreadable")
    except MemoryError:
        say(failure="memory_limit")
    except Exception as exc:   # never with what it was about
        say(failure="internal", error=type(exc).__name__)
    return 0
