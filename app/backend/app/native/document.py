"""The stitch-native/1 document (ADR-030, ST-101B): a written pattern read from one source file, linked to its source text.

A draft is the source snapshot (a stitch-source/1 manifest) plus a person's review entries; its document is derived from
the two by derive(), deterministically. People never send structure, spans, counts or diagnostics, only review entries.
validate() is the one definition of a valid document: exact keys and types everywhere, the source block and every span
against the snapshot, every character of every region accounted for exactly once, and finally that the document is what
derive() makes of its own review entries. docs/EXPORT_FORMAT.md describes the fields.

The document carries hash-based references to its source, never an id of an owner, account, job, pattern or revision, nor
a file name or path. Region text is part of it, so that an approved document can be read and checked on its own."""
import hashlib
import json
import re
import unicodedata

from app.native import checks, grammar

SCHEMA, VERSION = "stitch-native", 1
CONVENTIONS = {
    "offsets": "unicode_code_points",
    "span": "[start, end) within the text of one source region; never before a combining mark",
    "region_order": "the proposed reading order of the source manifest",
    "quantity": "{n} for every size, or {per_size} with one entry per size label; null where the source gives none",
    "counts": "consumed and produced stitches per size; unknown is null, never zero",
    "turning_chain": "ch 1 next to turn makes no stitch; a longer turning chain counts only where the text says so",
    "more_times": "'repeat N times' works the repeat N times; 'N more times' works it N + 1 times",
    "scope": "only the selected source file; other files of the pattern are not converted",
}
CRAFTS, LANGUAGES, TERMS = ("knitting", "crochet"), ("en", "other"), ("us", "uk", "unknown")
DISPOSITIONS = ("represented", "excluded", "unresolved")
AUTOMATIC = ("whitespace", "punctuation")
HUMAN = ("page_furniture", "decoration", "photo_caption", "duplicate_text", "not_instructions")
PAGE_DECISIONS = ("order_reviewed", "not_instructions", "graphics_decorative", "graphics_photo")
META_FIELDS = ("materials", "yarn", "needles", "hook", "gauge", "notions", "terminology")
PROSE_CLASSES = ("finishing", "assembly", "notes", "abbreviations", "other")
ORIGINS = ("upload", "paste", "website", "found", "community", "shared", "remix", "unknown")

MOST_DOCUMENT = 32 * 1024 * 1024
MOST_REVIEW = 4 * 1024 * 1024
MOST_NODES = 50_000
MOST_CORRECTIONS, MOST_CLASSIFICATIONS, MOST_PAGE_DECISIONS = 2000, 5000, 1000
MOST_CORRECTION, MOST_NOTE = 2000, 500
MOST_SIZES = 12
_ID = re.compile(r"[A-Za-z0-9_.:~/-]{1,120}")
_SHA = re.compile(r"[0-9a-f]{64}")
_PUNCTUATION = re.compile(r"[\s,;.:]+")


class Invalid(Exception):
    """code: what is wrong; path: where, for people who read the error."""

    def __init__(self, code: str, path: str = ""):
        super().__init__(f"{code} at {path}" if path else code)
        self.code, self.path = code, path


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def encode(document: dict) -> bytes:
    data = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(data) > MOST_DOCUMENT:
        raise Invalid("too_large")
    return data


def review_sha256(review: dict) -> str:
    return hashlib.sha256(json.dumps(review, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def empty_review(craft: str, language: str, terminology: str, profile: str | None = None) -> dict:
    return {"settings": {"craft": craft, "language": language, "terminology": terminology}, "corrections": [], "classifications": [], "pages": [],
            **({'profile': profile} if profile is not None else {}), **({'figures':[]} if profile in ('community-en/10','community-en/11','community-en/12','source-cards/1') else {})}


# ── The source block ─────────────────────────────────────────────────────────

def source_block(manifest: dict, info: dict) -> dict:
    """What the document says about its source: hashes, pages and the text of every region, in reading order.
    info: {"file_sha256", "file_size", "media_type", "manifest_sha256", "other_files": [{role, media_type, sha256}], "origin"}."""
    pages, regions = [], []
    for page in manifest["pages"]:
        by_id = {region["id"]: region for region in page["regions"]}
        ordered = [by_id[rid] for rid in page["proposed_order"]]
        pages.append({"number": page["number"], "status": page["status"],
                      "graphics": any(d["code"] == "graphics_not_interpreted" for d in page["diagnostics"]),
                      "regions": [region["id"] for region in ordered]})
        regions += [{"id": region["id"], "page": page["number"], "kind": region["kind"], "text": region["text"], "length": region["length"],
                     "sha256": region["sha256"]} for region in ordered]
    return {"kind": manifest["kind"], "file_sha256": info["file_sha256"], "file_size": info["file_size"], "media_type": info["media_type"],
            "manifest_sha256": info["manifest_sha256"], "extractor_version": manifest["extractor"]["version"],
            "settings_sha256": manifest["extractor"]["settings_sha256"], "pages": pages, "regions": regions,
            "other_files": sorted(info["other_files"], key=lambda f: (f["role"], f["sha256"])), "scope": "selected_file",
            "provenance": {"origin": info["origin"]}}


# ── Deriving a document ──────────────────────────────────────────────────────

def grammar_of(review):
    if 'profile' not in review:
        return grammar
    from app.native import community, crochet_spaces, crochet_joins, crochet_groups, passages, crochet_loops, as_written, references, sections, illustrations, roles, crochet_foundations, cards
    profiles = {module.PROFILE: module for module in (community, crochet_spaces, crochet_joins, crochet_groups, passages, crochet_loops, as_written, references, sections, illustrations, roles, crochet_foundations, cards)}
    _need(isinstance(review['profile'], str) and review['profile'] in profiles, 'grammar_unsupported', 'review.profile')
    return profiles[review['profile']]


def version_of(review):
    """New work types need an explicit reader boundary; earlier approved bytes stay version 1."""
    return 2 if review.get('profile') in ('community-en/7', 'community-en/8', 'community-en/9', 'community-en/10', 'community-en/11','community-en/12','source-cards/1') else VERSION


class _Builder:
    def __init__(self, source: dict, review: dict):
        self.source, self.review = source, review
        self.grammar = grammar_of(review)
        self.settings = review["settings"]
        self.craft = self.settings["craft"]
        self.corrections = {c["target"]: c for c in review["corrections"]}
        self.classified = {c["target"]: c for c in review["classifications"]}
        self.sections: list[dict] = [{"id": "section:0", "title": None, "source": [], "items": []}]
        self.owned: dict[str, list] = {}       # region -> [[start, end], disposition, node id, reason, decision]
        self.size_items: list[tuple[dict, list]] = []
        self.declared_terms: list[str] = []
        self.applied: set[str] = set()         # ids of review entries that still fit what they were made on
        self.nodes = 0
        self.extra: list[dict] = []            # diagnostics found while reading

    def own(self, region: str, span: tuple[int, int], disposition: str, node: str, reason=None, decision=None) -> list:
        entry = [list(span), disposition, node, reason, decision]
        self.owned.setdefault(region, []).append(entry)
        return entry[0]

    def node_id(self, region: str, start: int, kind: str) -> str:
        self.nodes += 1
        if self.nodes > MOST_NODES:
            raise Invalid("too_many_nodes")
        return f"{kind}:{region}:{start}"

    def build(self) -> None:
        field = None
        from app.native import cards
        grouped=cards.bound(self.source,self.review) if self.review.get('profile')==cards.PROFILE else {}
        for region in self.source["regions"]:
            text = region["text"]
            if (decided := self.classified.get(f"region:{region['id']}")) and decided["as"] == "excluded":
                if decided["target_sha256"] == region["sha256"] and text:
                    self.applied.add(decided["id"])
                    self.own(region["id"], (0, len(text)), "excluded", None, decided["reason"], decided["id"])
                    continue
            position=0
            for entry in grouped.get(region['id'],()):
                a,b=entry['span']
                field=self._segment(region,position,a,field)
                field=self._card(region,entry,field)
                position=b
            field=self._segment(region,position,len(text),field)

    def _segment(self,region,start,end,field):
        text=region['text']
        if self.settings['language']!='en':
            if text[start:end].strip():
                a,b=_trimmed(text,start,end);self._prose(region,a,b,text[a:b],None)
            return field
        for a,b in self.grammar.statements(text[start:end],region['kind']):
            field=self._statement(region,start+a,start+b,field)
        return field

    def _card(self,region,entry,field):
        a,b=entry['span'];original=region['text'][a:b]
        correction=self.corrections.get(f"{region['id']}:{a}")
        if correction and correction['target_sha256']!=_sha(original):correction=None
        effective=correction['text'] if correction else original
        if correction:self.applied.add(correction['id'])
        self.applied.add(entry['id'])
        if entry['as']=='heading':
            node=self.node_id(region['id'],a,'section');title=entry.get('label') or effective
            self.sections.append({'id':node,'title':title,'source':[self.own(region['id'],(a,b),'represented',node)],'items':[],
                **({'correction':correction['id']} if correction else {})})
            lower=title.lower().strip();return 'sizes' if lower in ('size','sizes') else grammar.META_FIELDS.get(lower)
        node=self.node_id(region['id'],a,'prose');reviewed=entry['as']=='work'
        item={'type':'work' if reviewed else 'prose','id':node,'text':effective,'status':'reviewed' if reviewed else 'unresolved',
            'class':'other','source':[self.own(region['id'],(a,b),'represented' if reviewed else 'unresolved',node)],'decision':entry['id'],
            **({'label':entry['label']} if entry.get('label') else {}),**({'correction':correction['id']} if correction else {})}
        self.sections[-1]['items'].append(item)
        return field

    def _statement(self, region: dict, a: int, b: int, field):
        text = region["text"]
        statement_id = f"{region['id']}:{a}"
        correction = self.corrections.get(statement_id)
        original = text[a:b]
        if correction:
            if correction["target_sha256"] != _sha(original):
                correction = None   # stale: diagnosed by checks
            else:
                self.applied.add(correction["id"])
        effective = correction["text"] if correction else original
        kind = self.grammar.classify(effective, region["kind"] if not correction else "body", field)
        if self.review.get('profile') in ('community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') and kind['type']=='prose':
            decided=self.classified.get(f"prose:{region['id']}:{a}")
            if decided and decided['as']=='heading' and decided['target_sha256']==_sha(effective) and self.grammar.heading_candidate(effective):
                self.applied.add(decided['id'])
                kind={'type':'heading','title':getattr(self.grammar,'heading_title',lambda value:value)(effective)}
        section = self.sections[-1]
        rid = region["id"]

        def spanned(span):   # a span of the effective text, as a region span, or None for corrected text
            return None if correction else (a + span[0], a + span[1])

        if kind["type"] == "heading":
            title = kind["title"]
            node = self.node_id(rid, a, "section")
            self.sections.append({"id": node, "title": title, "source": [self.own(rid, (a, b), "represented", node)], "items": [],
                                  **({"correction": correction["id"]} if correction else {})})
            lower = title.lower().strip()
            return "sizes" if lower in ("size", "sizes") else grammar.META_FIELDS.get(lower)
        if kind["type"] == "sizes":
            node = self.node_id(rid, a, "sizes")
            item = {"type": "sizes", "id": node, "labels": [label for label, _s, _e in kind["labels"]], "source": [self.own(rid, (a, b), "represented", node)]}
            if correction:
                item["correction"] = correction["id"]
            section["items"].append(item)
            self.size_items.append((item, kind["labels"]))
            return field
        if kind["type"] == "meta":
            node = self.node_id(rid, a, "meta")
            item = {"type": "meta", "id": node, "field": kind["field"], "text": effective, "per_size": kind.get("per_size"),
                    "source": [self.own(rid, (a, b), "represented", node)]}
            if correction:
                item["correction"] = correction["id"]
            if kind["field"] == "terminology":
                self.declared_terms.append(kind["declared"])
            section["items"].append(item)
            return field
        if kind["type"] in ("setup", "row"):
            prefix = "setup" if kind["type"] == "setup" else "row"
            node = self.node_id(rid, a, prefix)
            head = kind["head"] if kind["type"] == "setup" else kind["label"]
            ending = grammar.STATED.search(effective, kind["rest"])
            stated = {"value": grammar.quantity(ending.group(1) or ending.group(2)), "span": (ending.start(), len(effective.rstrip()))} if ending else None
            if stated and not stated["value"]:
                stated, ending = None, None
            body = self.grammar.clauses(effective, kind["rest"], ending.start() if ending else len(effective), self.craft)
            item = {"type": kind["type"], "id": node}
            if kind["type"] == "setup":
                item |= {"method": kind["method"], "count": kind["count"]}
            else:
                item |= {"unit": kind["unit"], "from": kind["from"], "to": kind["to"], "side": kind["side"]}
            own_spans = [] if correction else [self.own(rid, spanned(head), "represented", node)]
            if stated and not correction:
                own_spans.append(self.own(rid, spanned(stated["span"]), "represented", node))
            item["clauses"] = self._clauses(body, rid, a, correction, node)
            item["stated"] = self._author_stated(original, kind) if correction else (stated["value"] if stated else None)
            if correction:
                item["corrected_stated"] = stated["value"] if stated else None
                item["correction"] = correction["id"]
                own_spans = [self.own(rid, (a, b), "unresolved" if _has_unknown(item["clauses"]) else "represented", node)]
            else:
                self._fill_gaps(rid, text, a, b, item)
            item["source"] = own_spans
            item["computed"] = None
            section["items"].append(item)
            return field
        if kind["type"] == "ref":
            node = self.node_id(rid, a, "ref")
            label = kind["label"]
            item = {"type": "ref", "id": node, "unit": label[2] if label else kind["ref_unit"], "from": label[0] if label else None, "to": label[1] if label else None,
                    "rows": {"from": kind["rows"][0], "to": kind["rows"][1], "unit": kind["ref_unit"]}, "times": kind["times"], "mode": kind["mode"], "computed": None,
                    "source": [self.own(rid, (a, b), "represented", node)]}
            if correction:
                item["correction"] = correction["id"]
            section["items"].append(item)
            return field
        self._prose(region, a, b, effective, correction, section_title=section["title"])
        return field

    def _author_stated(self, original: str, kind: dict):
        """The count that the author wrote, kept beside a person's correction."""
        match = grammar.STATED.search(original)
        return grammar.quantity(match.group(1) or match.group(2)) if match else None

    def _prose(self, region: dict, a: int, b: int, effective: str, correction, section_title=None):
        rid = region["id"]
        node = self.node_id(rid, a, "prose")
        decided = self.classified.get(node)
        status, reason, decision = "unresolved", None, None
        if decided and decided['as']=='heading':decided=None
        if decided and decided['as'] == 'reference':
            from app.native.references import eligible
            if self.review.get('profile') in ('community-en/11','community-en/12','source-cards/1'):
                from app.native.roles import reference as eligible
            if not eligible(effective,section_title or self.sections[-1]['title']):
                decided = None
        if decided:
            if decided["target_sha256"] == _sha(effective):
                self.applied.add(decided["id"])
                status = "reviewed" if decided["as"] in ("prose", "work", "reference") else "excluded"
                reason, decision = (decided.get("reason"), decided["id"])
        title = (section_title or "").lower().strip()
        klass = title if title in ("finishing", "assembly", "notes", "abbreviations") else ("other" if title else None)
        disposition = {"unresolved": "unresolved", "reviewed": "represented", "excluded": "excluded"}[status]
        item = {"type": "prose", "id": node, "text": effective, "status": status, "class": klass,
                "source": [self.own(rid, (a, b), disposition, node if status != "excluded" else None, reason if status == "excluded" else None,
                                    decision if status == "excluded" else None)]}
        if decision and decided['as'] in ('work', 'reference'):
            item['type'] = decided['as']
        if item['type']=='prose' and self.review.get('profile') in ('community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') and self.grammar.heading_candidate(effective):
            item['heading_candidate']=True
        if decision:
            item["decision"] = decision
        if correction:
            item["correction"] = correction["id"]
        self.sections[-1]["items"].append(item)

    def _clauses(self, items: list[dict], rid: str, a: int, correction, parent: str, path: str = "") -> list[dict]:
        out = []
        for index, item in enumerate(items):
            start = a + item["span"][0]
            node = self.node_id(rid, start, item["type"]) if not correction else f"{parent}~{path}{index}"
            if correction:
                self.nodes += 1
            spans = []
            if item["type"] == "repeat":
                body = self._clauses(item["body"], rid, a, correction, parent, f"{path}{index}.")
                if not correction:
                    first, last = item["body"][0]["span"][0], item["body"][-1]["span"][1]
                    spans = [self.own(rid, (a + item["span"][0], a + first), "represented", node),
                             self.own(rid, (a + last, a + item["span"][1]), "represented", node)]
                out.append({"type": "repeat", "id": node, "mode": item["mode"], "count": item["count"], "last": item["last"], "body": body, "source": spans})
            elif item["type"] == "op":
                clause = {"type": "op", "id": node, "name": item["name"], "stitch": item["stitch"], "n": item["n"]}
                for key in ("into", "ring", "skip", "turning", 'target', 'loop'):
                    if key in item:
                        clause[key] = item[key]
                if not correction:
                    spans = [self.own(rid, (a + item["span"][0], a + item["span"][1]), "represented", node)]
                    if item.get("turning") in ("counts", "does_not_count") and index + 1 < len(items) and items[index + 1]["type"] == "note":
                        note = items[index + 1]["span"]
                        spans.append(self.own(rid, (a + note[0], a + note[1]), "represented", node))
                clause["source"] = spans
                out.append(clause)
            elif item["type"] == "note" and out and out[-1].get("turning") in ("counts", "does_not_count"):
                continue   # owned by its chain
            else:   # unknown, a stray stated count or note
                effective = (correction["text"] if correction else None)
                text = (effective or "")[item["span"][0]:item["span"][1]] if correction else None
                out.append(self._unknown(rid, a, item["span"], node, correction, text))
        return out

    def _unknown(self, rid: str, a: int, span, node: str, correction, text=None) -> dict:
        region_text = next(r["text"] for r in self.source["regions"] if r["id"] == rid) if not correction else None
        content = text if correction else region_text[a + span[0]:a + span[1]]
        decided = self.classified.get(node)
        status, reason, decision = "unresolved", None, None
        if decided and decided['as'] not in ('reference','heading'):
            if decided["target_sha256"] == _sha(content):
                self.applied.add(decided["id"])
                status = "reviewed" if decided["as"] in ("prose", "work") else "excluded"
                reason, decision = decided.get("reason"), decided["id"]
        item = {"type": "unknown", "id": node, "text": content, "status": status, "source": []}
        if decision and decided['as'] == 'work':
            item['type'] = 'work'
        if decision:
            item["decision"] = decision
        if not correction:
            disposition = {"unresolved": "unresolved", "reviewed": "represented", "excluded": "excluded"}[status]
            item["source"] = [self.own(rid, (a + span[0], a + span[1]), disposition, node if status != "excluded" else None,
                                       reason if status == "excluded" else None, decision if status == "excluded" else None)]
        return item

    def _fill_gaps(self, rid: str, text: str, a: int, b: int, item: dict) -> None:
        """Inside a statement, what no clause owns is separators; anything else becomes an unknown clause, never lost."""
        taken = sorted((entry[0][0], entry[0][1]) for entry in self.owned.get(rid, ()) if a <= entry[0][0] < b)
        position = a
        for start, end in taken + [(b, b)]:
            if start > position:
                gap = text[position:start]
                if not _PUNCTUATION.fullmatch(gap):
                    lead = len(gap) - len(gap.lstrip(" \t\n,;.:"))
                    tail = len(gap) - len(gap.rstrip(" \t\n,;.:"))
                    span = (position + lead - a, start - tail - a)
                    node = self.node_id(rid, position + lead, "unknown")
                    unknown = self._unknown(rid, a, span, node, None)
                    item["clauses"].append(unknown)
                    item["clauses"].sort(key=lambda c: c["source"][0][0] if c["source"] else 0)
            position = max(position, end)

    def accounting(self) -> list[dict]:
        entries = []
        for region in self.source["regions"]:
            text, rid = region["text"], region["id"]
            owned = sorted(self.owned.get(rid, []), key=lambda e: e[0][0])
            _merge_marks(text, owned)
            position = 0
            for span, disposition, node, reason, decision in owned + [[[len(text), len(text)], None, None, None, None]]:
                start, end = span
                if start > position:
                    gap = text[position:start]
                    entries.append({"region": rid, "start": position, "end": start, "disposition": "excluded",
                                    "reason": "whitespace" if not gap.strip() else "punctuation" if _PUNCTUATION.fullmatch(gap) else "unaccounted"})
                if disposition is not None and end > start:
                    entry = {"region": rid, "start": start, "end": end, "disposition": disposition}
                    if node:
                        entry["node"] = node
                    if disposition == "excluded":
                        entry["reason"], entry["decision"] = reason, decision
                    entries.append(entry)
                position = max(position, end)
        return entries


def _merge_marks(text: str, owned: list) -> None:
    """A boundary never falls before a combining mark: the mark goes with the character before it."""
    for index, entry in enumerate(owned):
        span = entry[0]
        while span[0] < span[1] and span[0] > 0 and unicodedata.category(text[span[0]]).startswith("M"):
            span[0] += 1
            if index:
                owned[index - 1][0][1] = max(owned[index - 1][0][1], span[0])
        while span[1] < len(text) and unicodedata.category(text[span[1]]).startswith("M"):
            span[1] += 1


def _trimmed(text: str, a: int, b: int) -> tuple[int, int]:
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    return a, b


def _has_unknown(clauses: list[dict]) -> bool:
    return any(c["type"] == "unknown" and c["status"] == "unresolved" or (c["type"] == "repeat" and _has_unknown(c["body"])) for c in clauses)


def derive(manifest: dict, info: dict, review: dict) -> dict:
    """The document of a draft: the source snapshot read with the review entries. Raises Invalid for review entries that
    are not well formed; everything that is merely wrong or unknown in the pattern becomes a diagnostic."""
    check_review(review)
    source = source_block(manifest, info)
    builder = _Builder(source, review)
    builder.build()
    sizes = _sizes(builder)
    settings = _settings(review["settings"], builder.declared_terms)
    for section in builder.sections:
        for item in section["items"]:
            for clause in _walk(item.get("clauses", [])):
                if clause["type"] == "op":
                    builder.grammar.resolve([clause], settings["craft"], settings["terminology"])
    sections = [s for s in builder.sections if s["items"] or s["source"]]
    accounting = builder.accounting()
    document = {"schema": SCHEMA, "version": version_of(review), "conventions": CONVENTIONS, "source": source, "settings": settings, "sizes": sizes,
                "sections": sections, "accounting": accounting, "review": review}
    if review.get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1'):
        from app.native import figures
        document['figures']=figures.build(source,review,info.get('figures',{}))
        builder.applied.update(f['id'] for f in review['figures'])
    diagnostics = checks.run(document, builder.applied)
    document["diagnostics"] = diagnostics
    document["summary"] = summary(document)
    return document


def _walk(clauses):
    for clause in clauses:
        yield clause
        if clause["type"] == "repeat":
            yield from _walk(clause["body"])


def _sizes(builder: _Builder) -> dict:
    if not builder.size_items:
        return {"declared": False, "labels": [{"id": "s1", "label": None}], "item": None}
    item, labels = builder.size_items[0]
    return {"declared": True, "labels": [{"id": f"s{index + 1}", "label": label} for index, (label, _a, _b) in enumerate(labels)], "item": item["id"]}


def _settings(chosen: dict, declared: list[str]) -> dict:
    terms, origin = chosen["terminology"], "owner" if chosen["terminology"] != "unknown" else "none"
    if declared and terms == "unknown":
        terms, origin = declared[0], "source"
    return {"craft": chosen["craft"], "language": chosen["language"], "terminology": terms, "terminology_from": origin,
            "terminology_declared": sorted(set(declared))}


def summary(document: dict) -> dict:
    counted = {key: 0 for key in DISPOSITIONS}
    for entry in document["accounting"]:
        counted[entry["disposition"]] += entry["end"] - entry["start"]
    blocking = sum(d["severity"] == "blocking" for d in document["diagnostics"])
    return {"characters": {**counted, "total": sum(counted.values())}, "blocking": blocking,
            "advisory": len(document["diagnostics"]) - blocking, "approvable": blocking == 0}


# ── Review entries: the only part a person edits ─────────────────────────────

def _need(condition, code: str, path: str) -> None:
    if not condition:
        raise Invalid(code, path)


def _keys(value, required: set, optional: set, path: str) -> None:
    _need(isinstance(value, dict), "schema_invalid", path)
    keys = set(value)
    _need(required <= keys <= required | optional, "schema_invalid", path)


def _text(value, most: int, path: str, empty: bool = False) -> None:
    _need(isinstance(value, str) and (empty or value.strip()) and len(value) <= most, "schema_invalid", path)
    _need(not any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in value), "schema_invalid", path)


def _integer(value, least: int, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= most


def check_review(review) -> None:
    illustrated=isinstance(review,dict) and review.get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1')
    _keys(review, {"settings", "corrections", "classifications", "pages"}|({'figures'} if illustrated else set()), {'profile'}, "review")
    grammar_of(review)
    settings = review["settings"]
    _keys(settings, {"craft", "language", "terminology"}, set(), "review.settings")
    _need(settings["craft"] in CRAFTS and settings["language"] in LANGUAGES and settings["terminology"] in TERMS, "schema_invalid", "review.settings")
    ids: set[str] = set()

    def fresh(value, path):
        _need(isinstance(value, str) and _ID.fullmatch(value) and value not in ids, "schema_invalid", path)
        ids.add(value)

    _need(isinstance(review["corrections"], list) and len(review["corrections"]) <= MOST_CORRECTIONS, "schema_invalid", "review.corrections")
    targets = set()
    for index, item in enumerate(review["corrections"]):
        path = f"review.corrections[{index}]"
        _keys(item, {"id", "target", "target_sha256", "text", "reason"}, set(), path)
        fresh(item["id"], path + ".id")
        _need(isinstance(item["target"], str) and _ID.fullmatch(item["target"]) and item["target"] not in targets, "schema_invalid", path + ".target")
        targets.add(item["target"])
        _need(isinstance(item["target_sha256"], str) and _SHA.fullmatch(item["target_sha256"]), "schema_invalid", path + ".target_sha256")
        _text(item["text"], 8000 if review.get('profile')=='source-cards/1' else MOST_CORRECTION, path + ".text")
        _text(item["reason"], MOST_NOTE, path + ".reason",empty=review.get('profile')=='source-cards/1')
    _need(isinstance(review["classifications"], list) and len(review["classifications"]) <= MOST_CLASSIFICATIONS, "schema_invalid", "review.classifications")
    targets = set()
    for index, item in enumerate(review["classifications"]):
        path = f"review.classifications[{index}]"
        carded=review.get('profile')=='source-cards/1'
        _keys(item, {"id", "target", "target_sha256", "as", "reason", "note"}, {'span','label'} if carded else set(), path)
        fresh(item["id"], path + ".id")
        _need(isinstance(item["target"], str) and _ID.fullmatch(item["target"]) and item["target"] not in targets, "schema_invalid", path + ".target")
        targets.add(item["target"])
        _need(isinstance(item["target_sha256"], str) and _SHA.fullmatch(item["target_sha256"]), "schema_invalid", path + ".target_sha256")
        choices = (("prose", "excluded", "work", "reference", "heading") if review.get('profile') in ('community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') else
                   ("prose", "excluded", "work", "reference") if review.get('profile') == 'community-en/8' else
                   ("prose", "excluded", "work") if review.get('profile') == 'community-en/7' else ("prose", "excluded"))
        _need(item["as"] in choices+(('card',) if carded else ()), "schema_invalid", path + ".as")
        _need((item["as"] in ("prose", "work", "reference", "heading", "card") and item["reason"] is None) or (item["as"] == "excluded" and item["reason"] in HUMAN), "schema_invalid", path + ".reason")
        if 'span' in item:
            _need(carded and item['as'] in ('card','work','heading') and isinstance(item['span'],list) and len(item['span'])==2
                and all(_integer(n,0,10**9) for n in item['span']),'span_invalid',path+'.span')
        _need('label' not in item or 'span' in item,'schema_invalid',path+'.label')
        if item.get('label') is not None:
            _text(item['label'],120,path+'.label');_need('\n' not in item['label'] and '\t' not in item['label'],'schema_invalid',path+'.label')
        _need(item['as']!='card' or 'span' in item,'schema_invalid',path+'.span')
        _need(item["as"] == "excluded" or not item["target"].startswith("region:"), "schema_invalid", path + ".as")
        _text(item["note"], MOST_NOTE, path + ".note")
    _need(isinstance(review["pages"], list) and len(review["pages"]) <= MOST_PAGE_DECISIONS, "schema_invalid", "review.pages")
    seen = set()
    for index, item in enumerate(review["pages"]):
        path = f"review.pages[{index}]"
        _keys(item, {"id", "page", "decision", "note"}, set(), path)
        fresh(item["id"], path + ".id")
        choices=PAGE_DECISIONS+(('graphics_schematic',) if illustrated else ())
        _need(_integer(item["page"], 1, 500) and item["decision"] in choices and (item["page"], item["decision"]) not in seen, "schema_invalid", path)
        seen.add((item["page"], item["decision"]))
        _text(item["note"], MOST_NOTE, path + ".note")
    if illustrated:
        from app.native import figures
        figures.check_entries(review['figures'],fresh)
    _need(len(json.dumps(review, ensure_ascii=False).encode("utf-8")) <= MOST_REVIEW, "too_large", "review")


# ── Validation ───────────────────────────────────────────────────────────────

def validate(document, manifest: dict, info: dict) -> None:
    """Raises Invalid unless document is exactly the valid document of this source and its own review entries."""
    try:
        _validate(document, manifest, info)
    except Invalid:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, RecursionError):
        raise Invalid("schema_invalid", "document")


_TOP = {"schema", "version", "conventions", "source", "settings", "sizes", "sections", "accounting", "review", "diagnostics", "summary"}
_SOURCE = {"kind", "file_sha256", "file_size", "media_type", "manifest_sha256", "extractor_version", "settings_sha256", "pages", "regions",
           "other_files", "scope", "provenance"}
_SETTINGS = {"craft", "language", "terminology", "terminology_from", "terminology_declared"}
_ITEMS = {
    "sizes": ({"type", "id", "labels", "source"}, {"correction"}),
    "meta": ({"type", "id", "field", "text", "per_size", "source"}, {"correction"}),
    "setup": ({"type", "id", "method", "count", "clauses", "stated", "computed", "source"}, {"correction", "corrected_stated"}),
    "row": ({"type", "id", "unit", "from", "to", "side", "clauses", "stated", "computed", "source"}, {"correction", "corrected_stated"}),
    "ref": ({"type", "id", "unit", "from", "to", "rows", "times", "mode", "computed", "source"}, {"correction"}),
    "prose": ({"type", "id", "text", "status", "class", "source"}, {"correction", "decision", "heading_candidate"}),
    "work": ({"type", "id", "text", "status", "class", "source", "decision"}, {"correction"}),
    "reference": ({"type", "id", "text", "status", "class", "source", "decision"}, {"correction"}),
}
_CLAUSES = {
    "op": ({"type", "id", "name", "stitch", "n", "source"}, {"into", "ring", "skip", "turning"}),
    "repeat": ({"type", "id", "mode", "count", "last", "body", "source"}, set()),
    "unknown": ({"type", "id", "text", "status", "source"}, {"decision"}),
    "work": ({"type", "id", "text", "status", "source", "decision"}, set()),
}
_DIAGNOSTIC = ({"id", "code", "severity"}, {"node", "size", "page", "values"})


def _quantity(value, sizes: int, path: str, nullable: bool = True) -> None:
    if value is None:
        _need(nullable, "schema_invalid", path)
        return
    _need(isinstance(value, dict) and len(value) == 1, "schema_invalid", path)
    if "n" in value:
        _need(_integer(value["n"], 0, grammar.MOST_NUMBER), "schema_invalid", path)
    else:
        values = value.get("per_size")
        _need(isinstance(values, list) and 2 <= len(values) <= MOST_SIZES + 8, "schema_invalid", path)
        _need(all(v is None or _integer(v, 0, grammar.MOST_NUMBER) for v in values), "schema_invalid", path)


def _counts(value, sizes: int, path: str) -> None:
    _need(value is None or (isinstance(value, list) and len(value) == sizes and all(v is None or _integer(v, 0, 10**12) for v in value)),
          "schema_invalid", path)


def _validate(document, manifest: dict, info: dict) -> None:
    illustrated=isinstance(document,dict) and isinstance(document.get('review'),dict) and document['review'].get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1')
    _need(isinstance(document, dict) and set(document) == _TOP|({'figures'} if illustrated else set()), "schema_invalid", "document")
    if illustrated:
        from app.native import figures
        figures.retained(document['figures'])
    expected_version = version_of(document.get('review',{}))
    _need(document["schema"] == SCHEMA and _integer(document["version"], expected_version, expected_version), "schema_invalid", "schema")
    _need(document["conventions"] == CONVENTIONS, "schema_invalid", "conventions")
    source = document["source"]
    _need(isinstance(source, dict) and set(source) == _SOURCE, "schema_invalid", "source")
    _need(source == source_block(manifest, info), "source_mismatch", "source")
    regions = {region["id"]: region for region in source["regions"]}
    check_review(document["review"])
    settings = document["settings"]
    _need(isinstance(settings, dict) and set(settings) == _SETTINGS and settings["craft"] in CRAFTS and settings["language"] in LANGUAGES
          and settings["terminology"] in TERMS and settings["terminology_from"] in ("owner", "source", "none")
          and isinstance(settings["terminology_declared"], list) and all(t in ("us", "uk") for t in settings["terminology_declared"]), "schema_invalid", "settings")

    sizes = document["sizes"]
    _keys(sizes, {"declared", "labels", "item"}, set(), "sizes")
    labels = sizes["labels"]
    _need(isinstance(sizes["declared"], bool) and isinstance(labels, list) and 1 <= len(labels) <= MOST_SIZES, "schema_invalid", "sizes")
    for index, label in enumerate(labels):
        _keys(label, {"id", "label"}, set(), f"sizes.labels[{index}]")
        _need(label["id"] == f"s{index + 1}" and (label["label"] is None if not sizes["declared"] else isinstance(label["label"], str)
                                                   and 0 < len(label["label"]) <= grammar.MOST_LABEL), "schema_invalid", f"sizes.labels[{index}]")
    count = len(labels)

    nodes: dict[str, dict] = {}
    owned: dict[tuple, str] = {}

    def node(item, path):
        _need(isinstance(item.get("id"), str) and _ID.fullmatch(item["id"]) and item["id"] not in nodes, "node_reference", path + ".id")
        nodes[item["id"]] = item
        _need(len(nodes) <= MOST_NODES, "too_large", path)
        _need(isinstance(item["source"], list), "schema_invalid", path + ".source")
        for index, span in enumerate(item["source"]):
            where = f"{path}.source[{index}]"
            _need(isinstance(span, list) and len(span) == 2 and all(_integer(v, 0, 10**9) for v in span), "span_invalid", where)
            region = regions.get(_region_of(item["id"], span, document))
            _need(region is not None, "span_invalid", where)
            start, end = span
            _need(0 <= start < end <= region["length"], "span_invalid", where)
            _need(not _mark(region["text"], start) and not _mark(region["text"], end), "span_invalid", where)
            key = (region["id"], start, end)
            _need(key not in owned, "coverage_overlap", where)
            owned[key] = item["id"]

    def clauses(items, path, depth=0):
        _need(isinstance(items, list) and depth <= grammar.MOST_DEPTH + 1, "schema_invalid", path)
        for index, clause in enumerate(items):
            where = f"{path}[{index}]"
            _need(isinstance(clause, dict) and clause.get("type") in _CLAUSES, "schema_invalid", where)
            required, optional = _CLAUSES[clause["type"]]
            if clause['type'] == 'op' and document['review'].get('profile') in ('community-en/2', 'community-en/3', 'community-en/4', 'community-en/5', 'community-en/6', 'community-en/7', 'community-en/8', 'community-en/9', 'community-en/10', 'community-en/11','community-en/12','source-cards/1'):
                optional = optional | {'target'}
            if clause['type'] == 'op' and document['review'].get('profile') in ('community-en/6', 'community-en/7', 'community-en/8', 'community-en/9', 'community-en/10', 'community-en/11','community-en/12','source-cards/1'):
                optional = optional | {'loop'}
            _keys(clause, required, optional, where)
            node(clause, where)
            if clause["type"] == "op":
                _need(isinstance(clause["name"], str) and 0 < len(clause["name"]) <= 20, "schema_invalid", where + ".name")
                _need(clause["stitch"] is None or clause["stitch"] in grammar.KNIT or clause["stitch"] in grammar.CROCHET or clause["stitch"] == "turn",
                      "schema_invalid", where + ".stitch")
                n = clause["n"]
                if n == "to_end":
                    pass
                elif isinstance(n, dict) and set(n) == {"to_last"}:
                    _quantity(n["to_last"], count, where + ".n", nullable=False)
                else:
                    _quantity(n, count, where + ".n", nullable=False)
                if "into" in clause:
                    _quantity(clause["into"], count, where + ".into", nullable=False)
                if 'loop' in clause:
                    _need(document['settings']['craft'] == 'crochet' and clause['loop'] in ('front', 'back')
                          and clause['name'] not in ('ch', 'sk', 'turn')
                          and (n == 'to_end' or isinstance(n, dict) and 'to_last' not in n)
                          and not {'target', 'into', 'ring', 'skip', 'turning'} & clause.keys(), 'schema_invalid', where + '.loop')
                if 'target' in clause:
                    target = clause['target']
                    _keys(target, {'kind', 'where', 'chains'}, set(), where + '.target')
                    _need(document['settings']['craft'] == 'crochet'
                          and (target['chains'] is None or _integer(target['chains'], 1, grammar.MOST_NUMBER))
                          and not {'ring', 'skip', 'turning'} & clause.keys(), 'schema_invalid', where + '.target')
                    if target['kind'] == 'join':
                        _need(document['review'].get('profile') in ('community-en/3', 'community-en/4', 'community-en/5', 'community-en/6', 'community-en/7', 'community-en/8', 'community-en/9', 'community-en/10', 'community-en/11','community-en/12','source-cards/1') and clause['name'] == clause['stitch'] == 'slst'
                              and n == {'n': 1} and 'into' not in clause
                              and (target['where'] == 'as_written' and target['chains'] is None
                                   or target['where'] == 'beginning_chain' and target['chains'] is not None), 'schema_invalid', where + '.target')
                    else:
                        _need(target['kind'] == 'space' and target['where'] in ('next', 'same', 'each', 'as_written'), 'schema_invalid', where + '.target')
                        _need((n == 'to_end' or isinstance(n, dict) and 'to_last' not in n)
                              and (n == 'to_end') == (target['where'] == 'each')
                              and (target['where'] not in ('same', 'each') or n in ('to_end', {'n': 1})), 'schema_invalid', where + '.n')
                _need(clause.get("ring", True) is True and _integer(clause.get("skip", 1), 1, 3)
                      and clause.get("turning", "counts") in ("counts", "does_not_count", "unstated"), "schema_invalid", where)
            elif clause["type"] == "repeat":
                _need(clause["mode"] in ("times", "more_times", "to_end", "to_last"), "schema_invalid", where + ".mode")
                _quantity(clause["count"], count, where + ".count")
                _quantity(clause["last"], count, where + ".last")
                _need((clause["count"] is not None) == (clause["mode"] in ("times", "more_times"))
                      and (clause["last"] is not None) == (clause["mode"] == "to_last") and clause["body"], "schema_invalid", where)
                clauses(clause["body"], where + ".body", depth + 1)
            else:
                _text(clause["text"], 10**7, where + ".text", empty=False)
                _need(clause["status"] in ("unresolved", "reviewed", "excluded"), "schema_invalid", where + ".status")

    sections = document["sections"]
    _need(isinstance(sections, list), "schema_invalid", "sections")
    for s_index, section in enumerate(sections):
        path = f"sections[{s_index}]"
        _keys(section, {"id", "title", "source", "items"}, {"correction"}, path)
        _need(section["title"] is None or (isinstance(section["title"], str) and len(section["title"]) <= 200), "schema_invalid", path + ".title")
        node(section, path)
        _need(isinstance(section["items"], list), "schema_invalid", path + ".items")
        for i_index, item in enumerate(section["items"]):
            where = f"{path}.items[{i_index}]"
            _need(isinstance(item, dict) and item.get("type") in _ITEMS, "schema_invalid", where)
            required,optional=_ITEMS[item['type']]
            if document['review'].get('profile')=='source-cards/1' and item['type'] in ('prose','work'):
                optional=optional|{'label'}
            _keys(item,required,optional,where)
            if 'label' in item:
                _text(item['label'],120,where+'.label')
            node(item, where)
            kind = item["type"]
            if kind == "sizes":
                _need(isinstance(item["labels"], list) and all(isinstance(l, str) for l in item["labels"]), "schema_invalid", where)
            elif kind == "meta":
                _need(item["field"] in META_FIELDS, "schema_invalid", where + ".field")
                _text(item["text"], 10**7, where + ".text")
                _quantity(item["per_size"], count, where + ".per_size")
            elif kind in ("setup", "row"):
                if kind == "setup":
                    _need(item["method"] in ("cast_on", "chain", "magic_ring"), "schema_invalid", where + ".method")
                    _quantity(item["count"], count, where + ".count")
                else:
                    _need(item["unit"] in ("row", "round") and _integer(item["from"], 1, grammar.MOST_ROW) and _integer(item["to"], item["from"], grammar.MOST_ROW)
                          and item["side"] in (None, "rs", "ws"), "schema_invalid", where)
                _quantity(item["stated"], count, where + ".stated")
                if "corrected_stated" in item:
                    _quantity(item["corrected_stated"], count, where + ".corrected_stated")
                _counts(item["computed"], count, where + ".computed")
                clauses(item["clauses"], where + ".clauses")
            elif kind == "ref":
                _need(item["unit"] in ("row", "round") and isinstance(item["rows"], dict) and set(item["rows"]) == {"from", "to", "unit"} and item["rows"]["unit"] in ("row", "round")
                      and _integer(item["rows"]["from"], 1, grammar.MOST_ROW) and _integer(item["rows"]["to"], item["rows"]["from"], grammar.MOST_ROW)
                      and item["mode"] in (None, "times", "more_times")
                      and ((item["from"] is None and item["to"] is None) or (_integer(item["from"], 1, grammar.MOST_ROW) and _integer(item["to"], item["from"], grammar.MOST_ROW))),
                      "schema_invalid", where)
                _quantity(item["times"], count, where + ".times")
                _counts(item["computed"], count, where + ".computed")
            else:
                _text(item["text"], 10**7, where + ".text")
                if 'heading_candidate' in item:
                    _need(document['review'].get('profile') in ('community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') and item['heading_candidate'] is True,'schema_invalid',where)
                _need(item["status"] in ("unresolved", "reviewed", "excluded") and item["class"] in (None, *PROSE_CLASSES), "schema_invalid", where)
                if kind == 'reference':
                    _need(document['review'].get('profile') in ('community-en/8','community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') and item['status'] == 'reviewed', 'schema_invalid', where)
            if "correction" in item:
                _need(isinstance(item["correction"], str), "schema_invalid", where + ".correction")
    _need(sizes["item"] is None or (sizes["item"] in nodes and nodes[sizes["item"]]["type"] == "sizes"), "node_reference", "sizes.item")

    _accounting(document["accounting"], regions, nodes, owned, document["review"])

    diagnostics = document["diagnostics"]
    _need(isinstance(diagnostics, list) and len(diagnostics) <= checks.MOST_DIAGNOSTICS + 1, "schema_invalid", "diagnostics")
    for index, item in enumerate(diagnostics):
        where = f"diagnostics[{index}]"
        _keys(item, *_DIAGNOSTIC, where)
        _need(item["id"] == f"d{index + 1}" and item["code"] in checks.CODES and item["severity"] == checks.CODES[item["code"]], "schema_invalid", where)
        _need("node" not in item or item["node"] in nodes, "node_reference", where + ".node")
        _need("size" not in item or _integer(item["size"], 0, count - 1), "size_reference", where + ".size")
        _need("page" not in item or _integer(item["page"], 1, len(source["pages"])), "schema_invalid", where + ".page")
        _need("values" not in item or (isinstance(item["values"], dict) and len(item["values"]) <= 4
                                       and all(isinstance(k, str) and (v is None or _integer(v, 0, 10**12) or isinstance(v, str) and len(v) <= 80)
                                               for k, v in item["values"].items())), "schema_invalid", where + ".values")
    _need(document["summary"] == summary(document), "derived_mismatch", "summary")
    derived = derive(manifest, info, document["review"])
    _need(encode(derived) == encode(document), "derived_mismatch", "document")


def _region_of(node_id: str, span, document) -> str | None:
    """Every id of a node with source text names its region: kind:region:start."""
    parts = node_id.split(":")
    return parts[1] if len(parts) == 3 else None


def _mark(text: str, at: int) -> bool:
    return at < len(text) and unicodedata.category(text[at]).startswith("M")


def _accounting(entries, regions: dict, nodes: dict, owned: dict, review: dict) -> None:
    _need(isinstance(entries, list), "schema_invalid", "accounting")
    decisions = {item["id"]: item for item in review["classifications"]}
    position: dict[str, int] = {}
    linked = set()
    order = list(regions)
    place = {rid: index for index, rid in enumerate(order)}
    last_region = -1
    for index, entry in enumerate(entries):
        where = f"accounting[{index}]"
        _keys(entry, {"region", "start", "end", "disposition"}, {"node", "reason", "decision"}, where)
        region = regions.get(entry["region"])
        _need(region is not None, "span_invalid", where)
        at = place[entry["region"]]
        _need(at >= last_region, "coverage_overlap", where)
        if at > last_region:
            for skipped in order[last_region + 1:at]:
                _need(regions[skipped]["length"] == 0, "coverage_gap", where)
            if last_region >= 0:
                _need(position[order[last_region]] == regions[order[last_region]]["length"], "coverage_gap", where)
            last_region = at
        start, end = entry["start"], entry["end"]
        _need(_integer(start, 0, 10**9) and _integer(end, 0, 10**9), "span_invalid", where)
        expected = position.get(entry["region"], 0)
        _need(start >= expected, "coverage_overlap", where)
        _need(start == expected, "coverage_gap", where)
        _need(start < end <= region["length"], "span_invalid", where)
        _need(not _mark(region["text"], start) and not _mark(region["text"], end), "span_invalid", where)
        position[entry["region"]] = end
        text = region["text"][start:end]
        disposition = entry["disposition"]
        _need(disposition in DISPOSITIONS, "schema_invalid", where + ".disposition")
        key = (entry["region"], start, end)
        if disposition == "excluded":
            _need("node" not in entry and "reason" in entry, "schema_invalid", where)
            reason = entry["reason"]
            if reason == "whitespace":
                _need(not text.strip() and "decision" not in entry, "coverage_exclusion", where)
            elif reason == "punctuation":
                _need(_PUNCTUATION.fullmatch(text) is not None and "decision" not in entry, "coverage_exclusion", where)
            else:
                _need(reason in HUMAN and entry.get("decision") in decisions and decisions[entry["decision"]]["reason"] == reason
                      and decisions[entry["decision"]]["as"] == "excluded", "coverage_exclusion", where)
            _need(key not in owned or nodes[owned[key]].get("decision") == entry.get("decision"), "coverage_unlinked", where)
            if key in owned:
                linked.add(key)
        else:
            _need("reason" not in entry and "decision" not in entry and entry.get("node") in nodes, "coverage_unlinked", where)
            _need(owned.get(key) == entry["node"], "coverage_unlinked", where)
            target = nodes[entry["node"]]
            if target.get("type") in ("unknown", "prose", "work") and "correction" not in target:
                _need(target["text"] == text, "text_mismatch", where)
            unresolved = target.get("type") in ("unknown", "prose") and target["status"] == "unresolved"
            if "correction" in target and target.get("type") in ("row", "setup"):
                unresolved = _has_unknown(target["clauses"])
            _need((disposition == "unresolved") == unresolved, "coverage_unlinked", where)
            linked.add(key)
    for skipped in order[last_region + 1:]:
        _need(regions[skipped]["length"] == 0, "coverage_gap", "accounting")
    if last_region >= 0:
        _need(position[order[last_region]] == regions[order[last_region]]["length"], "coverage_gap", "accounting")
    _need(set(owned) == linked, "coverage_unlinked", "accounting")
