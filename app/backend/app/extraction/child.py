"""The separate process that does one extraction, or checks one stored manifest, under hard limits.

The web process starts it (service.py) with a list of arguments, a minimal environment, its own process group and a JSON
request on stdin; no Python code of the web process runs in it before it starts. Its first act is to limit its own memory,
CPU time, file size and core dumps; the PDF tools it runs inherit those limits and stay in its process group. The web
process watches the clock and the cancel flag and ends the whole group at once when the extraction is cancelled, its
pattern or account goes away, or the time is up: in a PDF tool, in the layout, in validation or in encoding alike.

It writes one JSON message per line on stdout: progress, then exactly one last message with "failure" or the result.
It imports only the extraction modules, for a written draft the native ones (app/native/run.py), and for a chart the
chart ones (app/charts/run.py), which make no folders and open no database."""
import hashlib
import json
import sys
import time
from pathlib import Path

from app.extraction import extract, manifest
from app.extraction.tools import Stopped

try:
    import resource
except ImportError:   # not on Windows, where the app does not run in production
    resource = None

MOST_REQUEST = 6 * 1024 * 1024   # a draft's review entries come along (at most 4 MiB)
MODES = ("extract", "check", "image_pages", "native_parse", "native_check", "native_guidance", "native_transfer", "native_source_readings", "native_interpreted_work", "chart_page", "chart_extract", "chart_derive", "chart_check", "chart_transfer", "ai_provider", "ai_images")


def _limit(seconds: int) -> None:
    if resource is None:
        return
    resource.setrlimit(resource.RLIMIT_AS, (manifest.MEMORY_PER_JOB, manifest.MEMORY_PER_JOB))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds + 5, seconds + 10))
    resource.setrlimit(resource.RLIMIT_FSIZE, (manifest.MOST_MANIFEST + 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _say(**message) -> None:
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _extract(request: dict) -> None:
    deadline = time.monotonic() + request["seconds"]
    document = extract.run(request["identity"], Path(request["source"]), lambda done, total: _say(done=done, total=total), deadline,
                           request.get('ocr_folder'), request['folder'])
    data = manifest.encode(document)
    target = Path(request["folder"]) / "result.json"
    target.write_bytes(data)
    _say(result=hashlib.sha256(data).hexdigest(), size=len(data), status=document["status"], counts=document["counts"])


def _check(request: dict) -> None:
    """A stored manifest: its bytes are the recorded ones, and it is a valid manifest of this extraction."""
    path = Path(request["manifest"])
    try:
        size = path.stat().st_size
    except OSError:
        raise Stopped("asset_missing")
    if size != request["size"] or size > manifest.MOST_MANIFEST:
        raise Stopped("asset_changed")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != request["sha256"]:
        raise Stopped("asset_changed")
    try:
        document = json.loads(data)
    except (ValueError, RecursionError):
        raise manifest.Invalid("manifest_invalid")
    manifest.validate(document, request["identity"])
    _say(result=request["sha256"], size=size, status=document["status"], counts=document["counts"])


def _image_pages(request: dict) -> None:
    from app.ocr.pages import render

    target = Path(request['folder']) / 'reading.pdf'
    described = render(request['inputs'], target, time.monotonic() + request['seconds'],
                       lambda done, total: _say(done=done, total=total))
    data = target.read_bytes()
    _say(result=hashlib.sha256(data).hexdigest(), size=len(data), **described)


def main() -> int:
    raw = sys.stdin.buffer.read(MOST_REQUEST + 1)
    try:
        request = json.loads(raw) if len(raw) <= MOST_REQUEST else None
    except ValueError:
        request = None
    if not isinstance(request, dict) or request.get("mode") not in MODES:
        _say(failure="internal")
        return 2
    _limit(int(request["seconds"]))
    if request['mode']=='ai_provider':
        from app.ai_import import providers
        return providers.main(request,_say) or 0
    if request['mode']=='ai_images':
        from app.ai_import import images
        return images.main(request,_say) or 0
    if request["mode"].startswith("native_"):
        from app.native import run

        return run.main(request, _say)
    if request["mode"].startswith("chart_"):
        from app.charts import run as charts

        return charts.main(request, _say)
    try:
        {'extract': _extract, 'check': _check, 'image_pages': _image_pages}[request['mode']](request)
    except Stopped as exc:
        _say(failure=exc.code)
    except manifest.Invalid as exc:
        _say(failure=exc.code if exc.code in ("too_many_words", "too_many_pages", "output_too_large") else "manifest_invalid")
    except MemoryError:
        _say(failure="memory_limit")
    except Exception as exc:   # never with what it was about
        _say(failure="internal", error=type(exc).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
