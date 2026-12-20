"""Places in an approved written pattern (ARCHITECTURE.md, ADR-031, ST-101C1): where a person is reading, and where their
own working steps and bookmarks point. Pure, apart from reading the approved bytes of a project's pinned revision.

A place is one value: the document (its hash), the size, the step (a top-level node), the row within the step and the turn
of each repeat that the row holds. Nothing is expanded: the length of a step and the turns of a repeat are worked out from
the document for the chosen size, and where the document does not know them they are bounded and stay unknown. A place
is progress in reading, never a count of stitches; it changes no counter, timer or record.

The same rules are in app/frontend/src/projects/nativeNav.ts: the device checks a place before it shows or jumps to it.
"""
import json
import re

MOST_PASSES = 999   # of a 'rep rows … more times' whose number of times this size does not know
MOST_TURNS = 999    # of a repeat whose number of times this size does not know ('to end')
MOST_DEPTH = 6
MOST_TEXT = 2000
MOST_QUOTE = 120
STEPS = ("setup", "row", "ref", "prose", "work")
_SHA = re.compile(r"[0-9a-f]{64}")
_NODE = re.compile(r"[a-z]+:p\d{1,5}r\d{1,6}:\d{1,9}(?:~[0-9.]{1,40})?")


class Invalid(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _spans(node: dict):
    """Every source span of a node and its clauses: together they are the statement as the author wrote it."""
    yield from (span for span in node.get("source") or () if span)
    for clause in node.get("clauses", ()):
        yield from _spans(clause)
    for clause in node.get("body", ()):
        yield from _spans(clause)


class Document:
    """What a place needs from an approved document: its steps in order, their repeats and their source words."""

    def __init__(self, sha256: str, document: dict):
        # An approved document, or one passed on (stitch-native-transfer/1): the same steps, sizes and words.
        kind = (document.get("schema"), document.get("version")) if isinstance(document, dict) else None
        if kind not in (("stitch-native", 1), ("stitch-native-transfer", 1), ("stitch-native", 2), ("stitch-native-transfer", 2)):
            raise Invalid("native_unsupported")
        profile=document.get('review' if kind[0]=='stitch-native' else 'grammar',{}).get('profile')
        if (kind[1] == 2) != (profile in ('community-en/7', 'community-en/8', 'community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1')):
            raise Invalid('native_unsupported')
        try:
            self.sha256 = sha256
            self.sizes = len(document["sizes"]["labels"])
            regions = {region["id"]: region["text"] for region in document["source"]["regions"]}
            entries = document["review" if kind[0] == "stitch-native" else "decisions"]["corrections"]
            corrections = {entry["id"]: entry["text"] for entry in entries}
            self.steps: list[dict] = [item for section in document["sections"] for item in section["items"] if item["type"] in STEPS
                                     and not (profile in ('community-en/9','community-en/10','community-en/11','community-en/12','source-cards/1') and item.get('status')=='excluded')]
            self.at = {item["id"]: index for index, item in enumerate(self.steps)}
            self.words: dict[str, str] = {}
            for item in self.steps:
                region = regions.get(item["id"].split(":")[1].split("~")[0], "")
                spans = list(_spans(item))
                original = region[min(a for a, _b in spans):max(b for _a, b in spans)] if spans else ""
                self.words[item["id"]] = original + " " + corrections.get(item.get("correction"), "")
        except (KeyError, TypeError, IndexError, AttributeError):
            raise Invalid("native_unsupported") from None

    # ── Lengths ──────────────────────────────────────────────────────────────

    @staticmethod
    def value(quantity, size: int):
        """One size's number, or None where the document does not know it."""
        if not isinstance(quantity, dict):
            return None
        if "n" in quantity:
            return quantity["n"]
        values = quantity.get("per_size") or []
        return values[size] if size < len(values) else None

    def length(self, item: dict, size: int) -> tuple[int, bool]:
        """How many rows the step has for this size, and whether that is known. 'Rep row 1 0 more times' has none in that
        size: zero is known, and no place can be there. Only a number that is not given is unknown, and bounded."""
        if item["type"] == "row" or (item["type"] == "ref" and item["from"] is not None):
            return item["to"] - item["from"] + 1, True
        if item["type"] == "ref":
            span = item["rows"]["to"] - item["rows"]["from"] + 1
            passes = self.value(item["times"], size)
            return (span * passes, True) if passes is not None else (span * MOST_PASSES, False)
        return 1, True

    def turns(self, clause: dict, size: int) -> tuple[int, bool]:
        """How many times a repeat is worked for this size ('3 more times' is 4), and whether that is known."""
        if clause["mode"] in ("times", "more_times"):
            count = self.value(clause["count"], size)
            if count is not None:
                return count + (1 if clause["mode"] == "more_times" else 0), True
        return MOST_TURNS, False

    def shown(self, item: dict, index: int) -> dict | None:
        """The row whose clauses one row of a step shows: itself, or for a reference the row that it works again."""
        if item["type"] != "ref":
            return item if item["type"] in ("row", "setup") else None
        rows = item["rows"]
        number = rows["from"] + index % (rows["to"] - rows["from"] + 1)
        return self.resolve(self.at[item["id"]], rows["unit"], number)

    def resolve(self, before: int, unit: str, number: int) -> dict | None:
        """The row numbered so in the rows written before step `before`, through earlier references. None if not found."""
        for _ in range(64):
            for index in range(before - 1, -1, -1):
                item = self.steps[index]
                if item["type"] == "setup":
                    return None
                if item["type"] == "row" and item["unit"] == unit and item["from"] <= number <= item["to"]:
                    return item
                if item["type"] == "ref" and item["from"] is not None and item["unit"] == unit and item["from"] <= number <= item["to"]:
                    rows = item["rows"]
                    unit, number, before = rows["unit"], rows["from"] + (number - item["from"]) % (rows["to"] - rows["from"] + 1), index
                    break
            else:
                return None
        return None


_CACHE: dict[str, Document] = {}   # by hash: an approved document never changes


def _parsed(sha256: str, data: bytes) -> Document:
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise Invalid("native_unsupported") from None
    return Document(sha256, document)


def document_of(conn, revision_id: str) -> Document | None:
    """The approved written pattern of a revision, read from its bytes and checked against its hash and size once. None if it has none."""
    from app.native import service
    from app.projects import revisions

    row = service.native_of(conn, revision_id)
    if not row:
        return None
    if (found := _CACHE.get(row["native_sha256"])) is not None:
        return found
    data = revisions.read_asset({"sha256": row["native_sha256"], "size": row["native_size"]})
    if len(data) != row["native_size"]:
        raise Invalid("native_damaged")
    found = _parsed(row["native_sha256"], data)
    if len(_CACHE) >= 8:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[row["native_sha256"]] = found
    return found


# ── A place ──────────────────────────────────────────────────────────────────

def _integer(value, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Invalid("anchor_unknown")
    return value


def check(document: Document | None, value, kind: str) -> str:
    """The place in canonical form, or Invalid. kind: 'position' (which also says what is shown), 'cue' or 'bookmark'."""
    if value == "" or value is None:
        return ""
    allowed = {"v", "document", "size", "node", "range", "repeats"} | ({"view"} if kind == "position" else {"quote"})
    if not isinstance(value, dict) or not {"v", "document", "size", "node", "range", "repeats"} <= value.keys() <= allowed:
        raise Invalid("anchor_unknown")
    if value["v"] != 1 or not isinstance(value["document"], str) or not _SHA.fullmatch(value["document"]):
        raise Invalid("anchor_unknown")
    if document is None or value["document"] != document.sha256:
        raise Invalid("anchor_stale")   # another document: this project's written pattern is not that one
    size = _integer(value["size"], 0, max(document.sizes - 1, 0))
    node = value["node"]
    if not isinstance(node, str) or not _NODE.fullmatch(node) or node not in document.at:
        raise Invalid("anchor_unknown")
    item = document.steps[document.at[node]]
    length, _known = document.length(item, size)
    index = _integer(value["range"], 0, length - 1)
    repeats = value["repeats"]
    if not isinstance(repeats, list) or len(repeats) > MOST_DEPTH:
        raise Invalid("anchor_unknown")
    shown = document.shown(item, index) if repeats else None
    clauses = shown["clauses"] if shown else []
    path = []
    for step in repeats:
        if not isinstance(step, dict) or set(step) != {"node", "turn"}:
            raise Invalid("anchor_unknown")
        clause = next((c for c in clauses if c["type"] == "repeat" and c["id"] == step["node"]), None)
        if clause is None:
            raise Invalid("anchor_unknown")
        turns, _known = document.turns(clause, size)
        path.append({"node": clause["id"], "turn": _integer(step["turn"], 0, turns - 1)})
        clauses = clause["body"]
    place = {"v": 1, "document": document.sha256, "size": size, "node": node, "range": index, "repeats": path}
    if kind == "position":
        if value.get("view", "native") not in ("native", "source"):
            raise Invalid("anchor_unknown")
        place["view"] = value.get("view", "native")
    elif value.get("quote"):
        quote = value["quote"]
        if not isinstance(quote, str) or len(quote) > MOST_QUOTE or _plain(quote) not in _plain(document.words[node]):
            raise Invalid("anchor_unknown")
        place["quote"] = quote
    text = json.dumps(place, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if len(text) > MOST_TEXT:
        raise Invalid("anchor_unknown")
    return text


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def read(text: str):
    """A stored place as the value an answer carries: '' or the object."""
    return json.loads(text) if text else ""
