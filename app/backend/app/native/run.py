"""What the limited child process (app/extraction/child.py) does for a written draft: read the draft's source snapshot,
derive its document from the review entries and check it, or check a stored document. No database, no folders of its own:
the web process gives it paths, hashes and the review, and keeps whatever it decides only after checking again.

Messages: exactly one last line, {"result": sha256, "size", "blocking", "advisory", "review"} or {"failure": code}."""
import hashlib
import json
import time
from pathlib import Path

from app.extraction import manifest
from app.native import document

FAILURES = ("source_missing", "source_changed", "manifest_invalid", "review_invalid", "document_invalid", "explanations_invalid", "too_large",
            "memory_limit", "internal")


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
    # A draft names the file it read; an approved document passed on names its version and file by hash (its draft may be gone).
    if (said["sha256"], said["size"], said["recipe_id"], said["revision_id"], said["asset_id"]) != \
            (snapshot["file_sha256"], snapshot["file_size"], snapshot["recipe_id"], snapshot["revision_id"], snapshot.get("asset_id", said["asset_id"])):
        raise Failed("source_changed")
    return found


def _say_document(say, doc: dict, data: bytes) -> None:
    summary = doc["summary"]
    say(result=hashlib.sha256(data).hexdigest(), size=len(data), blocking=summary["blocking"], advisory=summary["advisory"],
        review=document.review_sha256(doc["review"]))


def parse(request: dict, say) -> None:
    found = source(request)
    try:
        document.check_review(request['review'])
        info=dict(request['info'])
        if request['review'].get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
            from app.native import figures
            from app.charts import detect
            old=[]
            if request.get('previous'):
                saved=request['previous']
                prior=json.loads(_read(saved['path'],saved['sha256'],saved['size'],document.MOST_DOCUMENT,'source_missing','source_changed'))
                if prior['source']['file_sha256']!=info['file_sha256']:raise Failed('source_changed')
                old=prior.get('figures',[])
            try:
                info['figures']=figures.render(request['figure_source'],request['review']['figures'],old,lambda:False,time.monotonic()+request['seconds'])
            except detect.Refused as exc:
                raise Failed({'asset_missing':'source_missing','asset_changed':'source_changed','too_large':'too_large'}.get(exc.code,'review_invalid'),'figures')
        doc = document.derive(found, info, request["review"])
    except document.Invalid as exc:
        raise Failed("too_large" if exc.code in ("too_large", "too_many_nodes") else "review_invalid", exc.path)
    try:
        document.validate(doc, found, info)   # the grammar must keep the contract, or nothing is stored
        data = document.encode(doc)
    except document.Invalid as exc:
        raise Failed("too_large" if exc.code == "too_large" else "document_invalid", exc.path)
    (Path(request["folder"]) / "result.json").write_bytes(data)
    _say_document(say, doc, data)


def checked_document(request: dict) -> tuple[dict,bytes]:
    """Recorded bytes, validated in full against this draft's retained source."""
    found = source(request)
    stored = request["document"]
    data = _read(stored["path"], stored["sha256"], stored["size"], document.MOST_DOCUMENT, "source_missing", "source_changed")
    try:
        doc = json.loads(data)
        info=dict(request['info'])
        if doc.get('review',{}).get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
            from app.native import figures
            info['figures']=figures.retained(doc['figures'])
        document.validate(doc, found, info)
    except (ValueError, RecursionError):
        raise Failed("document_invalid")
    except document.Invalid as exc:
        raise Failed("document_invalid", exc.path)
    return doc,data


def check(request: dict, say) -> None:
    """A stored document: exactly the valid document of its source and review."""
    doc,data=checked_document(request)
    _say_document(say, doc, data)


def guidance(request: dict, say) -> None:
    """Use the actual bounded native rules when suggesting reference placement."""
    from app.native.roles import reference
    doc,data=checked_document(request)
    references=[node['id'] for section in doc['sections'] for node in section['items']
                if node['type']=='prose' and reference(node['text'],section['title'])]
    output=json.dumps(references,separators=(',',':')).encode()
    if len(output)>4*1024*1024:raise Failed('too_large')
    (Path(request['folder'])/'result.json').write_bytes(output)
    say(result=hashlib.sha256(data).hexdigest(),size=len(output),guidance_sha256=hashlib.sha256(output).hexdigest())


def transfer_of(request: dict, say) -> None:
    """A written pattern as it is passed on (app/native/transfer.py), from an approved document checked in full against its
    source, or from a passed-on one checked in full on its own. Writes result.json; says its hash and what it was read from."""
    from app.native import transfer

    try:
        if "approved" in request:
            stored = request["approved"]
            data = _read(stored["path"], stored["sha256"], stored["size"], document.MOST_DOCUMENT, "source_missing", "source_changed")
            approved = json.loads(data)
            said = approved["source"]
            info = {key: said[key] for key in ("file_sha256", "file_size", "media_type", "manifest_sha256", "other_files")}
            if approved.get('review',{}).get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
                from app.native import figures
                info['figures']=figures.retained(approved['figures'])
            info["origin"] = said["provenance"]["origin"]
            snapshot = request["source"]
            if (info["file_sha256"], info["manifest_sha256"]) != (snapshot["file_sha256"], snapshot["manifest_sha256"]):
                raise Failed("source_changed")
            found = source({**request, "source": {**snapshot, "file_size": info["file_size"]}})
            document.validate(approved, found, info)   # in full: exactly the approved document of its source and review
            made = transfer.from_approved(approved, request["explanations"])
        else:
            stored = request["transfer"]
            data = _read(stored["path"], stored["sha256"], stored["size"], document.MOST_DOCUMENT, "source_missing", "source_changed")
            made = transfer.from_transfer(json.loads(data), request["explanations"])
        out = transfer.encode(made)
    except (ValueError, RecursionError, KeyError, TypeError):
        raise Failed("document_invalid")
    except document.Invalid as exc:
        raise Failed("too_large" if exc.code == "too_large" else "explanations_invalid" if exc.path.startswith("explanations")
                     else "document_invalid", exc.path)
    (Path(request["folder"]) / "result.json").write_bytes(out)
    said = made["source"]
    say(result=hashlib.sha256(out).hexdigest(), size=len(out), file_sha256=said["file_sha256"], file_size=said["file_size"],
        media_type=said["media_type"], advisory=made["summary"]["advisory"], blocking=made["summary"]["blocking"], format_version=made['version'])


def main(request: dict, say) -> int:
    try:
        if request['mode']=='native_interpreted_work':
            from app.native.interpreted import build
            build(request,say)
        elif request['mode']=='native_source_readings':
            from app.native.source_readings import build
            build(request,say)
        else:
            {"native_parse": parse, "native_transfer": transfer_of, "native_guidance":guidance}.get(request["mode"], check)(request, say)
    except Failed as exc:
        say(failure=exc.code, **({"path": exc.path[:200]} if exc.path else {}))
    except MemoryError:
        say(failure="memory_limit")
    except Exception as exc:   # never with what it was about
        say(failure="internal", error=type(exc).__name__)
    return 0
