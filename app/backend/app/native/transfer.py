"""stitch-native-transfer/1 (ADR-032, ST-101C2): an approved written pattern as it is passed on to somebody else.

A projection, built fresh from named fields only. Kept: the instructions, every size, the terminology, the corrections
(their words), the diagnostics, the source wording and its regions (all of them: the file goes along and says the same),
so places stay valid. Left out: what the owner wrote for themself (why a correction was made, notes on classifications
and pages), the extraction manifest and its identities, the other files of the pattern and who approved it when. The
sender may explain a correction to the person it goes to; that text is theirs, written for that audience.

There is one way to check one: validate() derives the document again from nothing but what the projection carries,
the regions of its source and its decisions, with the grammar of this app, and requires exactly the same bytes. So
spans, target hashes, references, accounting, counts, diagnostics and the summary are all as the grammar makes them,
and a document of another grammar is refused, never made again. It runs in the limited child process (app/native/run.py).
"""
import hashlib

from app.extraction import manifest as extracted
from app.native import document
from app.native.document import Invalid, _integer, _keys, _need, _text

SCHEMA, VERSION = "stitch-native-transfer", 1
GRAMMAR = {"schema": document.SCHEMA, "version": document.VERSION}
PROVENANCE = {"conversion": "reviewed_before_transfer"}   # somebody reviewed the conversion; not who, not when, not its new owner
MOST_EXPLANATION = 500
_TOP = {"schema", "version", "grammar", "conventions", "source", "settings", "sizes", "sections", "accounting", "diagnostics", "summary",
        "decisions", "provenance"}
_SOURCE = ("kind", "file_sha256", "file_size", "media_type", "extractor_version", "settings_sha256", "pages", "regions", "scope")
# What a portable source may say: exactly what this app's extraction gives for the one file it was read from.
MEDIA_TYPES = {"pdf": ("application/pdf",), "text": ("text/plain", "text/markdown")}
PAGE_STATUSES = {"pdf": ("ordered", "uncertain", "needs_ocr"), "text": ("ordered",)}
MOST_FILE = {"pdf": extracted.MOST_PDF_BYTES, "text": extracted.MOST_TEXT_BYTES}
_PLACEHOLDER = "-"   # stands for a private note while the document is derived again; never in a projection
_NO_MANIFEST = "0" * 64


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def explanations_of(value) -> dict:
    """{correction id: text}. Each is written by the sender for this audience: plain text, at most 500 characters."""
    _need(isinstance(value, dict) and len(value) <= document.MOST_CORRECTIONS, "schema_invalid", "explanations")
    for key, text in value.items():
        _need(isinstance(key, str) and document._ID.fullmatch(key) is not None, "schema_invalid", "explanations")
        _text(text, MOST_EXPLANATION, f"explanations.{key}")
    return dict(value)


def project(derived: dict, explanations: dict) -> dict:
    """The projection of a derived stitch-native/1 document: named fields only, into a new object."""
    source, review = derived["source"], derived["review"]
    known = {item["id"] for item in review["corrections"]}
    _need(set(explanations) <= known, "explanation_target", "explanations")
    return {
        "schema": SCHEMA, "version": derived['version'], "grammar": {**GRAMMAR, 'version': derived['version'], **({'profile': review['profile']} if 'profile' in review else {})}, "conventions": derived["conventions"],
        "source": {key: source[key] for key in _SOURCE},
        **{key: derived[key] for key in ("settings", "sizes", "sections", "accounting", "diagnostics", "summary")},
        **({'figures':derived['figures']} if review.get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1') else {}),
        "decisions": {
            "settings": dict(review["settings"]),
            "corrections": [{"id": c["id"], "target": c["target"], "target_sha256": c["target_sha256"], "text": c["text"],
                             "explanation": explanations.get(c["id"])} for c in review["corrections"]],
            "classifications": [{"id": c["id"], "target": c["target"], "target_sha256": c["target_sha256"], "as": c["as"], "reason": c["reason"]}
                                | {key:c[key] for key in ('span','label') if key in c} for c in review["classifications"]],
            "pages": [{"id": p["id"], "page": p["page"], "decision": p["decision"]} for p in review["pages"]],
            **({'figures':[{key:f[key] for key in ('id','page','crop','caption','file_sha256')} for f in review['figures']]}
               if review.get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1') else {})},
        "provenance": dict(PROVENANCE),
    }


def _sha256(value) -> bool:
    return isinstance(value, str) and document._SHA.fullmatch(value) is not None


def check_source(source) -> None:
    """Every field of a portable source, before anything is made from it: exact types and values, hashes, limits, and pages and
    regions that agree with each other: numbered from 1, each region on its page once, in that page's order."""
    _keys(source, set(_SOURCE), set(), "source")
    kind = source["kind"]
    _need(kind in MEDIA_TYPES, "schema_invalid", "source.kind")
    _need(_sha256(source["file_sha256"]), "schema_invalid", "source.file_sha256")
    _need(_integer(source["file_size"], 1, MOST_FILE[kind]), "schema_invalid", "source.file_size")
    _need(source["media_type"] in MEDIA_TYPES[kind], "schema_invalid", "source.media_type")
    _need(isinstance(source["extractor_version"], str) and source["extractor_version"] in extracted.KNOWN_VERSIONS,
          "grammar_unsupported", "source.extractor_version")
    _need(_sha256(source["settings_sha256"]) and source["settings_sha256"] == extracted.settings_sha256(kind, source['extractor_version']), "grammar_unsupported",
          "source.settings_sha256")
    _need(source["scope"] == "selected_file", "schema_invalid", "source.scope")
    pages, regions = source["pages"], source["regions"]
    _need(isinstance(pages, list) and 1 <= len(pages) <= extracted.MOST_PAGES, "schema_invalid", "source.pages")
    _need(isinstance(regions, list) and len(regions) <= extracted.MOST_REGIONS, "schema_invalid", "source.regions")
    order = []
    for number, page in enumerate(pages, start=1):
        path = f"source.pages[{number - 1}]"
        _keys(page, {"number", "status", "graphics", "regions"}, set(), path)
        _need(_integer(page["number"], number, number), "schema_invalid", path + ".number")
        _need(page["status"] in PAGE_STATUSES[kind], "schema_invalid", path + ".status")
        _need(isinstance(page["graphics"], bool) and (kind == "pdf" or not page["graphics"]), "schema_invalid", path + ".graphics")
        _need(isinstance(page["regions"], list) and all(isinstance(rid, str) and document._ID.fullmatch(rid) for rid in page["regions"]),
              "schema_invalid", path + ".regions")
        _need(page["status"] != "needs_ocr" or not page["regions"], "schema_invalid", path + ".regions")
        order += [(number, rid) for rid in page["regions"]]
    _need(len(order) == len(regions) and len({rid for _number, rid in order}) == len(order), "schema_invalid", "source.regions")
    kinds = extracted.REGION_KINDS[kind]
    for index, (region, (number, rid)) in enumerate(zip(regions, order)):
        path = f"source.regions[{index}]"
        _keys(region, {"id", "page", "kind", "text", "length", "sha256"}, set(), path)
        _need(region["id"] == rid and _integer(region["page"], number, number), "schema_invalid", path)   # in its page's order
        _need(region["kind"] in kinds and isinstance(region["text"], str), "schema_invalid", path)
        _need(_integer(region["length"], 0, extracted.MOST_TEXT_BYTES) and region["length"] == len(region["text"]), "region_hash", path + ".length")
        _need(_sha256(region["sha256"]) and region["sha256"] == document._sha(region["text"]), "region_hash", path + ".sha256")


def check_decisions(decisions, profile=None) -> None:
    """The decisions, as the review entries they stand for (document.check_review), with each sender's explanation."""
    _keys(decisions, {"settings", "corrections", "classifications", "pages"}|({'figures'} if profile in ('community-en/10','community-en/11','community-en/12','source-cards/1') else set()), set(), "decisions")
    if profile in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
        from app.native import figures
        _need(isinstance(decisions['figures'],list),'schema_invalid','decisions.figures')
        for figure in decisions['figures']:_keys(figure,figures.PORTABLE_ENTRY,set(),'decisions.figures')
    for name, keys in (("corrections", {"id", "target", "target_sha256", "text", "explanation"}),
                       ("classifications", {"id", "target", "target_sha256", "as", "reason"}), ("pages", {"id", "page", "decision"})):
        _need(isinstance(decisions[name], list), "schema_invalid", f"decisions.{name}")
        for index, item in enumerate(decisions[name]):
            _keys(item, keys, {'span','label'} if name=='classifications' and profile=='source-cards/1' else set(), f"decisions.{name}[{index}]")
    for index, item in enumerate(decisions["corrections"]):
        if item["explanation"] is not None:
            _text(item["explanation"], MOST_EXPLANATION, f"decisions.corrections[{index}].explanation")
    document.check_review(_review(decisions, profile))


def _manifest(source: dict) -> dict:
    """Enough of a source manifest for document.source_block() to give back exactly these pages and regions (checked first)."""
    by_page: dict[int, list] = {}
    for region in source["regions"]:
        by_page.setdefault(region["page"], []).append(dict(region))
    pages = []
    for page in source["pages"]:
        pages.append({"number": page["number"], "status": page["status"], "regions": by_page.get(page["number"], []),
                      "proposed_order": list(page["regions"]),
                      "diagnostics": [{"code": "graphics_not_interpreted"}] if page["graphics"] else []})
    return {"kind": source["kind"], "extractor": {"version": source["extractor_version"], "settings_sha256": source["settings_sha256"]}, "pages": pages}


def _info(source: dict) -> dict:
    """The file it was read from, and nothing about the owner's other files or the extraction."""
    return {"file_sha256": source["file_sha256"], "file_size": source["file_size"], "media_type": source["media_type"],
            "manifest_sha256": _NO_MANIFEST, "other_files": [], "origin": "unknown"}


def _review(decisions: dict, profile=None) -> dict:
    """Review entries that derive the same document: every private note stands as a placeholder."""
    return {"settings": dict(decisions["settings"]), **({'profile': profile} if profile is not None else {}),
            "corrections": [{**{k: c[k] for k in ("id", "target", "target_sha256", "text")}, "reason": _PLACEHOLDER} for c in decisions["corrections"]],
            "classifications": [{**{k: c[k] for k in ("id", "target", "target_sha256", "as", "reason")}, "note": _PLACEHOLDER,
                                 **{key:c[key] for key in ('span','label') if key in c}}
                                for c in decisions["classifications"]],
            "pages": [{**{k: p[k] for k in ("id", "page", "decision")}, "note": _PLACEHOLDER} for p in decisions["pages"]],
            **({'figures':[{**f,'note':_PLACEHOLDER} for f in decisions['figures']]} if profile in ('community-en/10','community-en/11','community-en/12','source-cards/1') else {})}


def _derive(source: dict, decisions: dict, profile=None, kept_figures=None) -> dict:
    check_source(source)
    check_decisions(decisions, profile)
    manifest, info, review = _manifest(source), _info(source), _review(decisions, profile)
    if profile in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
        from app.native import figures
        info['figures']=figures.retained(kept_figures)
    derived = document.derive(manifest, info, review)
    document.validate(derived, manifest, info)   # the grammar keeps its contract, or nothing goes out
    return derived


def from_approved(approved: dict, explanations: dict) -> dict:
    """The projection of an approved document that was already checked in full against its source (document.validate).
    Derived again without the owner's notes, its instructions must be exactly the ones that were approved."""
    _need(approved["summary"]["blocking"] == 0, "not_approved", "summary")
    explanations = explanations_of(explanations)
    source = {key: approved["source"][key] for key in _SOURCE}
    decisions = project({**approved, "source": approved["source"]}, {})["decisions"]
    derived = _derive(source, decisions, approved['review'].get('profile'),approved.get('figures'))
    for key in ("conventions", "settings", "sizes", "sections", "accounting")+(('figures',) if approved['review'].get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1') else ()):
        _need(derived[key] == approved[key], "instructions_changed", key)
    made = project(derived, explanations)
    validate(made)
    return made


def from_transfer(received: dict, explanations: dict) -> dict:
    """A passed-on written pattern passed on again, with its new sender's explanations. Earlier explanations do not go along."""
    validate(received)
    explanations = explanations_of(explanations)
    made = {**received, "decisions": {**received["decisions"], "corrections": [
        {**c, "explanation": explanations.get(c["id"])} for c in received["decisions"]["corrections"]]}}
    _need(set(explanations) <= {c["id"] for c in received["decisions"]["corrections"]}, "explanation_target", "explanations")
    validate(made)
    return made


def validate(transfer) -> None:
    """Raises Invalid unless transfer is exactly the projection that its own source regions and decisions derive."""
    try:
        _validate(transfer)
    except Invalid:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
        raise Invalid("schema_invalid", "transfer")


def _validate(transfer) -> None:
    illustrated=isinstance(transfer,dict) and isinstance(transfer.get('grammar'),dict) and transfer['grammar'].get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1')
    _need(isinstance(transfer, dict) and set(transfer) == _TOP|({'figures'} if illustrated else set()), "schema_invalid", "transfer")
    _need(transfer["schema"] == SCHEMA and type(transfer["version"]) is int, "schema_invalid", "schema")
    descriptor = transfer['grammar']
    _keys(descriptor, {'schema', 'version'}, {'profile'}, 'grammar')
    expected_version = document.version_of({'profile': descriptor.get('profile')})
    _need(descriptor['schema'] == document.SCHEMA and type(descriptor['version']) is int
          and descriptor['version'] == transfer['version'] == expected_version, 'grammar_unsupported', 'grammar')
    if 'profile' in descriptor:
        document.grammar_of({'profile': descriptor['profile']})
    _need(transfer["conventions"] == document.CONVENTIONS, "grammar_unsupported", "conventions")
    _need(transfer["provenance"] == PROVENANCE, "schema_invalid", "provenance")
    source, decisions = transfer["source"], transfer["decisions"]
    check_source(source)        # every portable field strictly, before anything is made from them;
    check_decisions(decisions, descriptor.get('profile'))
    explanations = {item["id"]: item["explanation"] for item in decisions["corrections"] if item["explanation"] is not None}
    derived = _derive(source, decisions, descriptor.get('profile'),transfer.get('figures'))   # then what they mean, by deriving it again
    _need(derived["summary"]["approvable"] and derived["summary"]["blocking"] == 0, "not_approved", "summary")   # reviewed: approvable
    expected = project(derived, explanations)
    _need(document.encode(expected) == document.encode(transfer), "derived_mismatch", "transfer")


def encode(transfer: dict) -> bytes:
    return document.encode(transfer)
