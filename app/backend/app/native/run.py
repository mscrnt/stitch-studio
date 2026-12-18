"""What the limited child process (app/extraction/child.py) does for a written draft: read the draft's source snapshot,
derive its document from the review entries and check it, or check a stored document. No database, no folders of its own:
the web process gives it paths, hashes and the review, and keeps whatever it decides only after checking again.

Messages: exactly one last line, {"result": sha256, "size", "blocking", "advisory", "review"} or {"failure": code}."""
import hashlib
import json
from pathlib import Path

from app.extraction import manifest
from app.native import document

FAILURES = ("source_missing", "source_changed", "manifest_invalid", "review_invalid", "document_invalid", "too_large", "memory_limit", "internal")


class Failed(Exception):
    def __init__(self, code: str, path: str = ""):
        super().__init__(code)
        self.code, self.path = code, path


def _read(path: str, sha256: str, size: int, most: int, missing: str, changed: str) -> bytes:
    try:
        found = Path(path).stat().st_size
    except OSError:
        raise Failed(missing)
    if found != size or found > most:
        raise Failed(changed)
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise Failed(changed)
    return data


def source(request: dict) -> dict:
    """The draft's source snapshot: the recorded bytes, a valid stitch-source/1 manifest, of the file and version it names."""
    snapshot = request["source"]
    data = _read(snapshot["manifest"], snapshot["manifest_sha256"], snapshot["manifest_size"], manifest.MOST_MANIFEST, "source_missing", "source_changed")
    try:
        found = json.loads(data)
        manifest.validate(found, snapshot.get("identity"))   # in full against the extraction, when the draft is first read
    except (ValueError, RecursionError, manifest.Invalid):
        raise Failed("manifest_invalid")
    said = found["source"]
    if (said["sha256"], said["size"], said["recipe_id"], said["revision_id"], said["asset_id"]) != \
            (snapshot["file_sha256"], snapshot["file_size"], snapshot["recipe_id"], snapshot["revision_id"], snapshot["asset_id"]):
        raise Failed("source_changed")
    return found


def _say_document(say, doc: dict, data: bytes) -> None:
    summary = doc["summary"]
    say(result=hashlib.sha256(data).hexdigest(), size=len(data), blocking=summary["blocking"], advisory=summary["advisory"],
        review=document.review_sha256(doc["review"]))


def parse(request: dict, say) -> None:
    found = source(request)
    try:
        doc = document.derive(found, request["info"], request["review"])
    except document.Invalid as exc:
        raise Failed("too_large" if exc.code in ("too_large", "too_many_nodes") else "review_invalid", exc.path)
    try:
        document.validate(doc, found, request["info"])   # the grammar must keep the contract, or nothing is stored
        data = document.encode(doc)
    except document.Invalid as exc:
        raise Failed("too_large" if exc.code == "too_large" else "document_invalid", exc.path)
    (Path(request["folder"]) / "result.json").write_bytes(data)
    _say_document(say, doc, data)


def check(request: dict, say) -> None:
    """A stored document: the recorded bytes, and exactly the valid document of its source and review."""
    found = source(request)
    stored = request["document"]
    data = _read(stored["path"], stored["sha256"], stored["size"], document.MOST_DOCUMENT, "source_missing", "source_changed")
    try:
        doc = json.loads(data)
        document.validate(doc, found, request["info"])
    except (ValueError, RecursionError):
        raise Failed("document_invalid")
    except document.Invalid as exc:
        raise Failed("document_invalid", exc.path)
    _say_document(say, doc, data)


def main(request: dict, say) -> int:
    try:
        (parse if request["mode"] == "native_parse" else check)(request, say)
    except Failed as exc:
        say(failure=exc.code, **({"path": exc.path[:200]} if exc.path else {}))
    except MemoryError:
        say(failure="memory_limit")
    except Exception as exc:   # never with what it was about
        say(failure="internal", error=type(exc).__name__)
    return 0
