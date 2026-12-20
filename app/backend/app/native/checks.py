"""Deterministic checks of a stitch-native/1 document (ADR-030, ST-101B): counts per size, row order, references, terms,
the source pages and the review entries. Pure functions.

Counts are worked out per size from what each instruction consumes and produces. Nothing is expanded: a repeat is
multiplied, a range of rows is worked row by row within a step budget, a 'to end' repeat divides what is left. Unknown
is None and stays None for everything that depends on it; it is never zero. A count that the author stated is compared
with the computed one and never changed: a difference is a diagnostic. 'Repeat N times' works N times, 'N more times'
works N + 1 times; a repeat of rows that says neither is a diagnostic, not a guess."""
import itertools

from app.native import grammar

MOST_DIAGNOSTICS = 5000
BUDGET = 2_000_000

BLOCKING, ADVISORY = "blocking", "advisory"
CODES = {
    # the source and the review
    "unresolved_text": BLOCKING, "page_needs_ocr": BLOCKING, "reading_order_uncertain": BLOCKING, "graphics_not_interpreted": BLOCKING,
    "decision_stale": BLOCKING, "instructions_missing": BLOCKING,
    # sizes and terms
    "size_cardinality": BLOCKING, "sizes_conflict": BLOCKING, "terminology_undeclared": BLOCKING, "terminology_conflict": BLOCKING,
    "stitch_conflicts_terms": BLOCKING,
    # rows and references
    "size_value_missing": BLOCKING,
    "row_gap": BLOCKING, "row_overlap": BLOCKING, "reference_unresolved": BLOCKING, "reference_cycle": BLOCKING, "repeat_count_ambiguous": BLOCKING,
    # counts
    "negative_count": BLOCKING, "repeat_remainder": BLOCKING, "consumption_mismatch": BLOCKING, "count_mismatch": BLOCKING,
    "evaluation_limit": BLOCKING, "too_many_diagnostics": BLOCKING,
    # honest limits that may stay in approved content
    "count_unknown": ADVISORY, "prose_not_interpreted": ADVISORY, "turning_chain_unstated": ADVISORY, "other_files_not_covered": ADVISORY,
    "excluded_by_review": ADVISORY, "work_as_written": ADVISORY, "reference_not_interpreted": ADVISORY, "schematic_kept": ADVISORY,
}


class _Unknown(Exception):
    pass


class _Problem(Exception):
    def __init__(self, code: str, **values):
        super().__init__(code)
        self.code, self.values = code, values


class _Out:
    def __init__(self):
        self.items: list[dict] = []
        self.full = False

    def add(self, code: str, **fields) -> None:
        if len(self.items) >= MOST_DIAGNOSTICS:
            self.full = True
            return
        self.items.append({"code": code, "severity": CODES[code], **{k: v for k, v in fields.items() if v is not None}})

    def done(self) -> list[dict]:
        items = self.items + ([{"code": "too_many_diagnostics", "severity": BLOCKING}] if self.full else [])
        return [{"id": f"d{index + 1}", **item} for index, item in enumerate(items)]


def run(document: dict, applied: set[str]) -> list[dict]:
    out = _Out()
    review, source, settings = document["review"], document["source"], document["settings"]
    sizes = len(document["sizes"]["labels"])
    decided_pages = {}
    for item in review["pages"]:
        decided_pages.setdefault(item["page"], set()).add(item["decision"])
    for page in source["pages"]:
        decisions = decided_pages.get(page["number"], set())
        schematic=(review.get('profile') in ('community-en/10','community-en/11','community-en/12','source-cards/1') and 'graphics_schematic' in decisions
                   and any(f['page']==page['number'] for f in document['figures']))
        if page["status"] == "needs_ocr" and "not_instructions" not in decisions:
            out.add("page_needs_ocr", page=page["number"])
        if page["status"] == "uncertain" and not decisions & {"order_reviewed", "not_instructions"}:
            out.add("reading_order_uncertain", page=page["number"])
        if schematic:out.add('schematic_kept',page=page['number'])
        if page["graphics"] and not schematic and not decisions & {"graphics_decorative", "graphics_photo", "not_instructions"}:
            out.add("graphics_not_interpreted", page=page["number"])
    pages = {page["number"] for page in source["pages"]}
    for item in review["pages"]:
        if item["page"] in pages and (item['decision']!='graphics_schematic' or any(f['page']==item['page'] for f in document.get('figures',[]))):
            applied.add(item["id"])
    for item in review["corrections"] + review["classifications"] + review["pages"]:
        if item["id"] not in applied:
            out.add("decision_stale", values={"decision": item["id"]})
    if source["other_files"]:
        out.add("other_files_not_covered", values={"files": len(source["other_files"])})

    declared = settings["terminology_declared"]
    if len(declared) > 1 or (declared and settings["terminology_from"] == "owner" and declared != [settings["terminology"]]):
        out.add("terminology_conflict", values={"chosen": settings["terminology"], "declared": ",".join(declared)})

    labels = None
    for section in document["sections"]:
        for item in section["items"]:
            if item["type"] == "sizes":
                if labels is not None and item["labels"] != labels:
                    out.add("sizes_conflict", node=item["id"])
                labels = labels if labels is not None else item["labels"]

    if review.get('profile') in ('community-en/8','community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') and not any(
            item['type'] in ('setup', 'row', 'ref', 'work') or (item['type'] == 'prose' and item['status'] == 'reviewed' and item['class'] in ('finishing','assembly'))
            for section in document['sections'] for item in section['items']):
        out.add('instructions_missing')
    _Counts(document, sizes, out).run()
    return out.done()


REQUIRED = ("count", "times")   # without these an instruction cannot be worked; a stated count or a fact may leave a size out


def _quantities(item: dict):
    """Every quantity of an item and its clauses: (node, value, whether working the instruction needs it)."""
    for key in ("count", "stated", "corrected_stated", "per_size", "times"):
        if isinstance(item.get(key), dict):
            yield item["id"], item[key], key in REQUIRED
    stack = list(item.get("clauses", ()))
    while stack:
        clause = stack.pop()
        if clause["type"] == "op":
            n = clause["n"]
            if isinstance(n, dict):
                yield clause["id"], n.get("to_last", n) if "to_last" in n else n, True
            if "into" in clause:
                yield clause["id"], clause["into"], True
        elif clause["type"] == "repeat":
            for key in ("count", "last"):
                if clause[key]:
                    yield clause["id"], clause[key], True
            stack.extend(clause["body"])


class _Counts:
    def __init__(self, document: dict, sizes: int, out: _Out):
        self.document, self.sizes, self.out = document, sizes, out
        self.steps = 0
        self.wrong_size: set[str] = set()
        self.terms_reported = False

    def q(self, value, size: int):
        """One size's value of a quantity, or _Unknown."""
        if value is None:
            raise _Unknown
        if "n" in value:
            return value["n"]
        if len(value["per_size"]) != self.sizes:
            raise _Unknown
        found = value["per_size"][size]
        if found is None:
            raise _Unknown
        return found

    def step(self, amount: int = 1) -> None:
        self.steps += amount
        if self.steps > BUDGET:
            raise _Problem("evaluation_limit")

    def run(self) -> None:
        out, sizes = self.out, self.sizes
        craft = self.document["settings"]["craft"]
        counts: list = [None] * sizes
        defined: dict[str, dict[int, dict]] = {"row": {}, "round": {}}
        last: dict[str, int | None] = {"row": 0, "round": 0}
        for section in self.document["sections"]:
            self.fresh = {"row": True, "round": True}   # a new part may number its rows from 1 again
            for item in section["items"]:
                for node, value, required in _quantities(item):
                    if "per_size" not in value:
                        continue
                    if len(value["per_size"]) != sizes:
                        if node not in self.wrong_size:
                            self.wrong_size.add(node)
                            out.add("size_cardinality", node=node, values={"given": len(value["per_size"]), "sizes": sizes})
                    elif required:   # '4 (-, 8)': a size that the instruction needs a number for and does not have one
                        for size, found in enumerate(value["per_size"]):
                            if found is None:
                                out.add("size_value_missing", node=node, size=size)
                self._unresolved(item)
                kind = item["type"]
                if kind == 'work':
                    counts = [None] * sizes  # a manual instruction may change stitches; no arithmetic is claimed
                    continue
                if kind == "prose":
                    if item["status"] != "excluded" and item["class"] not in ("notes", "abbreviations"):
                        counts = [None] * sizes   # it may say anything about the stitches
                    continue
                if kind == "setup":
                    if craft == "crochet":
                        self._terms(item)
                    computed = []
                    for size in range(sizes):
                        try:
                            computed.append(self.q(item["count"], size))
                        except _Unknown:
                            computed.append(None)
                    if item["clauses"] and any(c["type"] != "unknown" or c["status"] != "excluded" for c in item["clauses"]):
                        computed = [None] * sizes   # more than the cast-on is said
                    item["computed"] = computed
                    counts = self._compare(item, computed)
                    defined.clear()
                    defined.update({"row": {}, "round": {}})
                    last = {"row": 0, "round": 0}
                    continue
                if kind == "row":
                    if craft == "crochet":
                        self._terms(item)
                    counts = self._row(item, counts, defined, last)
                elif kind == "ref":
                    counts = self._ref(item, counts, defined, last)

    def _numbering(self, item: dict, first: int, final: int, defined, last) -> bool:
        unit = item["unit"]
        fresh, self.fresh[unit] = self.fresh[unit], False
        if first == 1 and (fresh or last[unit] == 0):   # numbering starts again only where a part or a cast-on begins
            defined[unit] = {}
            defined.get("segments", {}).pop(unit, None)
        elif last[unit] is not None:
            expected = last[unit] + 1
            if first > expected:
                self.out.add("row_gap", node=item["id"], values={"expected": expected, "found": first})
            elif first < expected:
                self.out.add("row_overlap", node=item["id"], values={"expected": expected, "found": first})
        last[unit] = final
        return True

    def _row(self, item: dict, counts: list, defined, last) -> list:
        self._numbering(item, item["from"], item["to"], defined, last)
        for number in range(item["from"], item["to"] + 1):
            defined[item["unit"]][number] = item
        rows = item["to"] - item["from"] + 1
        computed = [self._work(itertools.repeat(item, rows), counts[size], size, item) for size in range(self.sizes)]
        item["computed"] = computed
        return self._compare(item, computed)

    def _times(self, item: dict) -> list:
        values = []
        for size in range(self.sizes):
            try:
                values.append(self.q(item["times"], size))
            except _Unknown:
                values.append(None)
        return values

    def _ref(self, item: dict, counts: list, defined, last) -> list:
        """'Rows 5-8: rep rows 1-4' or 'Rep rows 1-2 3 more times': rows worked again, never copied out."""
        unit, rows, none = item["unit"], item["rows"], [None] * self.sizes
        source = rows["unit"]   # the rows it works again: 'rep rnd 2' is round 2 even without a label
        span = rows["to"] - rows["from"] + 1
        item["computed"] = none
        if item["from"] is not None:
            first, final = item["from"], item["to"]
            self._numbering(item, first, final, defined, last)
            if source == unit and rows["from"] <= final and rows["to"] >= first:
                self.out.add("reference_cycle", node=item["id"])
                return none
            if source == unit and rows["to"] >= first:
                self.out.add("reference_unresolved", node=item["id"], values={"row": first})
                return none
            lengths = [final - first + 1] * self.sizes
        else:
            if item["mode"] != "more_times":
                self.out.add("repeat_count_ambiguous", node=item["id"])
                last[unit] = None
                return none
            times = self._times(item)
            lengths = [None if t is None else span * t for t in times]
            first = None if last[unit] is None else last[unit] + 1
            final = first - 1 + lengths[0] if first is not None and len(set(lengths)) == 1 and lengths[0] is not None else None
            last[unit] = final
        missing = [n for n in range(rows["from"], rows["to"] + 1) if self._resolve(defined, source, n) is None]
        if missing:
            self.out.add("reference_unresolved", node=item["id"], values={"row": missing[0]})
            return none
        if first is not None and final is not None:   # the rows it works are numbered, without writing each one down
            defined.setdefault("segments", {}).setdefault(unit, []).append((first, final, rows["from"], span, source))
        computed = []
        for size in range(self.sizes):
            length = lengths[size]
            if length is None:
                computed.append(None)
                continue
            sequence = (self._resolve(defined, source, rows["from"] + k % span) for k in range(length))
            computed.append(self._work(sequence, counts[size], size, item))
        item["computed"] = computed
        return self._compare(item, computed)

    @staticmethod
    def _resolve(defined, unit: str, number: int):
        """The row that a row number is, also inside rows that a repeat of rows numbered."""
        for _ in range(64):
            if number in defined[unit]:
                return defined[unit][number]
            segment = next((s for s in defined.get("segments", {}).get(unit, ()) if s[0] <= number <= s[1]), None)
            if segment is None:
                return None
            first, _final, base, span, unit = segment
            number = base + (number - first) % span
        return None

    def _work(self, rows, available, size: int, at: dict):
        """Work these rows one after the other for one size; the count after them, or None."""
        count = available
        try:
            for row in rows:
                self.step(1 + len(row["clauses"]))
                count = self._one(row["clauses"], count, size, row)
        except _Unknown:
            return None
        except _Problem as problem:
            self.out.add(problem.code, node=at["id"], size=size if self.sizes > 1 else None, values=problem.values or None)
            return None
        return count

    def _one(self, clauses: list[dict], available, size: int, row: dict):
        consumed, produced, flex, after = self._sum(clauses, size, top=True)
        if flex is None:
            if available is not None and consumed != available:
                raise _Problem("consumption_mismatch", available=available, consumed=consumed)
            return produced
        if available is None:
            raise _Unknown
        clause, unit, reserve = flex
        remaining = available - consumed
        if remaining < 0:
            raise _Problem("negative_count", available=available, consumed=consumed)
        if reserve is not None and after != reserve:
            raise _Problem("consumption_mismatch", available=available, consumed=consumed)
        unit_c, unit_p, skip = unit
        remaining -= skip
        if remaining < 0:
            raise _Problem("negative_count", available=available, consumed=consumed + skip)
        if unit_c == 0:
            raise _Unknown
        if remaining % unit_c:
            raise _Problem("repeat_remainder", left=remaining, per_repeat=unit_c)
        total = produced + remaining // unit_c * unit_p
        if total < 0:
            raise _Problem("negative_count")
        return total

    def _sum(self, clauses: list[dict], size: int, top: bool):
        """(consumed, produced, flex, consumed after flex) of fixed clauses; flex is the one 'to end' part, if any."""
        consumed = produced = 0
        flex, after = None, 0
        for clause in clauses:
            self.step()
            kind = clause["type"]
            if kind in ("unknown", "work"):
                if kind == "unknown" and clause["status"] == "excluded":
                    continue
                raise _Unknown
            if kind == "op":
                if 'target' in clause:
                    # A destination establishes neither a space lattice nor a join's count effect.
                    raise _Unknown
                unit = grammar.effect(clause)
                if unit is None:
                    raise _Unknown
                c, p = unit
                if "into" in clause:
                    if unit != (1, 1):
                        raise _Unknown
                    p = self.q(clause["into"], size)
                if clause.get("ring"):
                    c = 0
                skip = clause.get("skip", 0)
                n = clause["n"]
                if n == "to_end" or (isinstance(n, dict) and "to_last" in n):
                    if flex is not None or not top:
                        raise _Unknown
                    flex = (clause, (c, p, skip), self.q(n["to_last"], size) if isinstance(n, dict) else None)
                    continue
                times = self.q(n, size)
                part_c, part_p = times * c + skip, times * p
            else:   # repeat
                body_c, body_p, inner, _after = self._sum(clause["body"], size, top=False)
                if inner is not None:
                    raise _Unknown
                if clause["mode"] in ("to_end", "to_last"):
                    if flex is not None or not top:
                        raise _Unknown
                    flex = (clause, (body_c, body_p, 0), self.q(clause["last"], size) if clause["mode"] == "to_last" else None)
                    continue
                times = self.q(clause["count"], size) + (1 if clause["mode"] == "more_times" else 0)
                part_c, part_p = times * body_c, times * body_p
            consumed += part_c
            produced += part_p
            if flex is not None:
                after += part_c
        return consumed, produced, flex, after

    def _compare(self, item: dict, computed: list) -> list:
        """The count after an item: computed where known, else the stated one. A difference is reported, never repaired."""
        stated = item.get("corrected_stated") if "correction" in item else item.get("stated")
        unknown = []
        following = []
        for size in range(self.sizes):
            said = None
            if stated is not None:
                try:
                    said = self.q(stated, size)
                except _Unknown:
                    said = None
            value = computed[size]
            if value is not None and said is not None and value != said:
                self.out.add("count_mismatch", node=item["id"], size=size if self.sizes > 1 else None, values={"stated": said, "computed": value})
            if value is None:
                unknown.append(size)
            following.append(said if said is not None else value)
        if unknown:
            self.out.add("count_unknown", node=item["id"], values={"sizes": len(unknown)})
        return following

    def _unresolved(self, item: dict) -> None:
        if item['type'] == 'reference':
            self.out.add('reference_not_interpreted', node=item['id'])
            return
        if item['type'] == 'work':
            self.out.add('work_as_written', node=item['id'])
            return
        if item["type"] == "prose":
            if item["status"] == "unresolved":
                self.out.add("unresolved_text", node=item["id"])
            elif item["status"] == "reviewed":
                self.out.add("prose_not_interpreted", node=item["id"])
            else:
                self.out.add("excluded_by_review", node=item["id"])
            return
        stack = list(item.get("clauses", ()))
        while stack:
            clause = stack.pop(0)
            if clause['type'] == 'work':
                self.out.add('work_as_written', node=clause['id'])
            elif clause["type"] == "unknown":
                code = {"unresolved": "unresolved_text", "reviewed": "prose_not_interpreted", "excluded": "excluded_by_review"}[clause["status"]]
                self.out.add(code, node=clause["id"])
            elif clause["type"] == "repeat":
                stack = clause["body"] + stack
            elif clause.get("turning") == "unstated":
                self.out.add("turning_chain_unstated", node=clause["id"])

    def _terms(self, item: dict) -> None:
        terms = self.document["settings"]["terminology"]
        stack = list(item["clauses"])
        while stack:
            clause = stack.pop(0)
            if clause["type"] == "repeat":
                stack = clause["body"] + stack
                continue
            if clause["type"] != "op" or clause["stitch"] is not None:
                continue
            if terms == "unknown":
                if not self.terms_reported:
                    self.terms_reported = True
                    self.out.add("terminology_undeclared", node=clause["id"], values={"stitch": clause["name"]})
            else:
                self.out.add("stitch_conflicts_terms", node=clause["id"], values={"stitch": clause["name"], "terms": terms})
