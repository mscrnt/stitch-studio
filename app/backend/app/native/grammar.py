"""The declared written subset (ADR-030, ST-101B): English knitting and crochet instructions, read deterministically.

Pure functions: no files, no programs, no database. A region of the source is cut into statements where a line starts
something this grammar knows (a row or round, a heading, a size list, a cast-on, ...). A statement is parsed clause by
clause; a clause that is not understood in full stays in place as an unknown clause with its exact text, and the clauses
after it are still read. Nothing is guessed and nothing is dropped: whatever is not owned by a parsed item is accounted
for as whitespace or punctuation (checked), or kept unresolved by the caller.

Offsets are Unicode code points of the region text. A parse returns spans as (start, end) pairs of the string it was
given; document.py turns them into region spans, or drops them for text that a person corrected."""
import re

MOST_DEPTH = 4          # nested repeats
MOST_NUMBER = 100_000   # any count or number of times
MOST_ROW = 9999         # row and round numbers
MOST_LABEL = 40

# ── Stitches: (consumed, produced) for one stitch ────────────────────────────

KNIT = {"k": (1, 1), "p": (1, 1), "ktbl": (1, 1), "ptbl": (1, 1), "sl": (1, 1), "yo": (0, 1), "m1": (0, 1), "m1l": (0, 1),
        "m1r": (0, 1), "m1p": (0, 1), "k2tog": (2, 1), "p2tog": (2, 1), "ssk": (2, 1), "ssp": (2, 1), "k2tog-tbl": (2, 1),
        "k3tog": (3, 1), "p3tog": (3, 1), "sk2p": (3, 1), "s2kp": (3, 1), "kfb": (1, 2), "pfb": (1, 2)}
CROCHET = {"sc": (1, 1), "hdc": (1, 1), "dc": (1, 1), "tr": (1, 1), "dtr": (1, 1), "slst": (1, 1), "ch": (0, 1), "sk": (1, 0),
           "inc": (1, 2), "dec": (2, 1), "sc2tog": (2, 1), "hdc2tog": (2, 1), "dc2tog": (2, 1), "tr2tog": (2, 1), "sc3tog": (3, 1),
           "dc3tog": (3, 1), "turning-ch": (0, 0)}
# Names that mean different stitches in US and UK terms, and what each means in US terms.
UK_TO_US = {"dc": "sc", "htr": "hdc", "tr": "dc", "dtr": "tr", "ttr": "dtr", "dc2tog": "sc2tog", "htr2tog": "hdc2tog", "tr2tog": "dc2tog",
            "dc3tog": "sc3tog", "ss": "slst", "slst": "slst", "ch": "ch", "inc": "inc", "dec": "dec", "sk": "sk"}
AMBIGUOUS = {"dc", "tr", "dtr", "dc2tog", "tr2tog", "dc3tog"}   # without declared terms these cannot be read
US_ONLY = {"sc", "hdc", "sc2tog", "hdc2tog", "sc3tog"}
UK_ONLY = {"htr", "ttr", "htr2tog", "ss"}

HEADINGS = {"materials", "yarn", "needles", "needle", "hook", "hooks", "gauge", "tension", "size", "sizes", "notions", "abbreviations",
            "notes", "pattern", "instructions", "body", "back", "front", "left front", "right front", "sleeve", "sleeves", "yoke",
            "finishing", "assembly", "edging", "border", "collar", "hat", "crown", "brim", "cuff", "leg", "foot", "heel", "toe", "head",
            "arms", "legs", "ears", "tail"}
META_FIELDS = {"materials": "materials", "yarn": "yarn", "needles": "needles", "needle": "needles", "hook": "hook", "hooks": "hook",
               "gauge": "gauge", "tension": "gauge", "notions": "notions"}
FINISHING = {"finishing", "assembly"}

# ── Patterns ─────────────────────────────────────────────────────────────────

# A quantity for every size, or one per size: "8 (10, 12)", with "-" where a size has none, also the first ("- (6, 8)").
_Q = r"(?:\d{1,6}|[-–](?=\s*\())(?:\s*\(\s*(?:\d{1,6}|-|–)(?:\s*,\s*(?:\d{1,6}|-|–))*\s*\))?"
Q = re.compile(_Q)
_STS = r"(?:sts?|stitch(?:es)?)"
_DASH = r"(?:-|–|—|to)"
LABEL = re.compile(r"(rows?|rnds?|rounds?|r)\s*(\d{1,4})(?:\s*(?:" + _DASH + r"|and)\s*(\d{1,4}))?\s*(?:\((rs|ws)\)|\b(rs|ws)\b)?\s*:", re.I)
START = re.compile(r"(?:(?:rows?|rnds?|rounds?)\s*\d|r\d|cast\s+on\b|co\s+\d|ch(?:ain)?\s+\d|(?:make\s+a\s+)?magic\s+ring|sizes?\s*:|"
                   r"rep(?:eat)?\s+(?:rows?|rnds?|rounds?)\b|(?:yarn|needles?|hooks?|gauge|tension|notions|materials)\s*:|terminology\s*:|"
                   r"(?:this\s+pattern\s+(?:uses|is\s+written\s+in)\s+|written\s+in\s+|uses\s+)?(?:us|uk)\s+(?:crochet\s+)?(?:terms|terminology))", re.I)
MARKDOWN_HEADING = re.compile(r"#{1,6}\s+(\S.*?)\s*#*\s*$")
HEADING_WORDS = re.compile(r"([A-Za-z][A-Za-z ]{0,30}?)\s*:?\s*$")
SIZES = re.compile(r"sizes?\s*:\s*", re.I)
TERMS = re.compile(r"(?:(?:this\s+pattern\s+(?:uses|is\s+written\s+in)\s+|written\s+in\s+|uses\s+)?(us|uk)\s+(?:crochet\s+)?(?:terms|terminology)"
                   r"|terminology\s*:\s*(us|uk))\s*\.?\s*$", re.I)
META = re.compile(r"(materials|yarn|needles?|hooks?|gauge|tension|notions)\s*:", re.I)
CAST_ON = re.compile(r"(?:cast\s+on|co)\s+(" + _Q + r")\s*" + _STS + r"?\b", re.I)
CHAIN = re.compile(r"ch(?:ain)?\s+(" + _Q + r")\s*\.?\s*$", re.I)
MAGIC = re.compile(r"(?:make\s+a\s+)?magic\s+ring\s*\.?\s*$", re.I)
REF = re.compile(r"rep(?:eat)?\s+(?P<unit>rows?|rnds?|rounds?)\s+(?P<first>\d{1,4})(?:\s*(?:" + _DASH + r"|and)\s*(?P<last>\d{1,4}))?"
                 r"(?:\s+(?P<times>" + _Q + r")\s+(?P<more>more\s+)?times)?\s*\.?\s*$", re.I)
REP_STAR = re.compile(r"rep(?:eat)?\s+from\s+\*", re.I)
TAIL = re.compile(r"\s*(?:(to\s+end|across|around)|to\s+last\s+(" + _Q + r")\s*" + _STS + r"?|(" + _Q + r")\s+more\s+times|(" + _Q + r")\s+times|[x×]\s*(" + _Q + r"))", re.I)
STATED = re.compile(r"(?:[\[(]\s*(" + _Q + r")\s*" + _STS + r"\s*[\])]|[-–—]\s*(" + _Q + r")\s*" + _STS + r")\s*\.?\s*$", re.I)
# A statement that a materials or gauge heading may hold without a label of its own is a fact only in these complete
# forms; every line of it must be one. Anything else under such a heading is read as an instruction if the grammar knows
# it, and is otherwise left unresolved for a person to decide: a number or a material noun somewhere in a sentence is
# never enough.
#
# Gauge: '<n> sts [and <n> rows]' or '<n> rows', an optional '=', 'to', 'over', 'per', 'in' or ':', a measure
# '<n> cm|mm|in|"' with an optional '(<n> in)', and optionally 'square', 'on|using <n> mm needles|hook',
# '[worked] in|over <stitch pattern>' and 'after|before blocking', in that order.
_N = r"\d{1,3}(?:[.,]\d{1,2})?"
_MEASURE = _N + r"\s*(?:cm|mm|in(?:ch(?:es)?)?\b|\")"
_STITCH_PATTERN = (r"(?:stockinette(?:\s+stitch)?|st\s*st|stocking\s+stitch|reverse\s+stockinette(?:\s+stitch)?|garter(?:\s+stitch)?|seed\s+stitch|"
                   r"moss\s+stitch|rib(?:bing)?|(?:the\s+)?(?:main\s+)?pattern|patt|single\s+crochet|half\s+double\s+crochet|double\s+crochet|sc|hdc|dc|tr)")
_GAUGE_LINE = re.compile(
    r"(?:[-•*]\s*)?(?:" + _N + r"\s*(?:sts?|stitches|sc|hdc|dc)(?:\s*(?:,|and|&|x|by)\s*" + _N + r"\s*(?:rows?|rnds?|rounds?))?|" + _N + r"\s*(?:rows?|rnds?|rounds?))"
    r"\s*(?:=|to|over|per|in|:)?\s*" + _MEASURE + r"(?:\s*\(\s*" + _MEASURE + r"\s*\))?(?:\s+square)?"
    r"(?:\s*,?\s*(?:on|using)\s+(?:a\s+)?" + _N + r"\s*mm(?:\s*\(\s*us\s*\d{1,2}\s*\))?\s*(?:needles?|hook))?"
    r"(?:\s*,?\s*(?:worked\s+)?(?:in|over)\s+" + _STITCH_PATTERN + r")?"
    r"(?:\s*,?\s*\(?\s*(?:after|before)\s+blocking\s*\)?)?\s*[.;]?", re.I)
# Materials, yarn, needles, hook and notions: a line made only of quantities and these words, naming at least one thing.
_THINGS = {"yarn", "yarns", "skein", "skeins", "ball", "balls", "hank", "hanks", "cake", "cakes", "wool", "cotton", "acrylic", "alpaca", "mohair",
           "merino", "linen", "silk", "cashmere", "nylon", "polyester", "bamboo", "needle", "needles", "dpns", "dpn", "hook", "hooks",
           "marker", "markers", "holder", "holders", "button", "buttons", "stuffing", "fiberfill", "fibrefill", "polyfill", "eyes",
           "scissors", "counter", "pins", "zipper", "elastic", "ribbon", "beads", "bead"}
_DESCRIBING = {"a", "an", "and", "or", "of", "in", "for", "each", "per", "plus", "x", "optional", "mm", "cm", "inch", "inches", "m",
               "meters", "metres", "yds", "yd", "yards", "g", "grams", "oz", "us", "uk", "size", "sizes", "circular", "double-pointed",
               "double", "pointed", "straight", "interchangeable", "crochet", "stitch", "tapestry", "darning", "cable", "locking",
               "removable", "safety", "row", "waste", "scrap", "contrast", "contrasting", "main", "colour", "color", "mc", "cc",
               "lace", "fingering", "sport", "dk", "worsted", "aran", "bulky", "chunky", "super", "weight", "ply", "fine", "light"}
_TOKEN = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*|\d+(?:[.,]\d+)?|\S")
_MARKS = set(",()/-–+.:;%\"'×=•*")


def _fact(text: str, field: str) -> bool:
    """Whether an unlabelled statement under a metadata heading is a fact of that heading: every line is one of the forms."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]   # a list of materials, one per line
    return 0 < len(lines) <= 40 and all(len(line) <= 240 and _fact_line(line, field) for line in lines)


def _fact_line(text: str, field: str) -> bool:
    if field == "gauge":
        return bool(_GAUGE_LINE.fullmatch(text))
    tokens = _TOKEN.findall(text.lower())
    words = [t for t in tokens if t[0].isalpha()]
    return (all(t[0].isdigit() or t in _MARKS or t in _THINGS or t in _DESCRIBING for t in tokens)
            and any(w in _THINGS or (w == "row" and "counter" in words) for w in words))


TURNING_NOTE = re.compile(r"\(\s*(does\s+not|doesn['’]t)?\s*counts?\s+as\s+(?:a\s+|first\s+|the\s+first\s+)?(?:st|stitch|sc|hdc|dc|tr)\s*\)", re.I)

_KNIT_NAMES = sorted({"k2tog tbl": "k2tog-tbl", "k2togtbl": "k2tog-tbl", "k2tog": "k2tog", "k3tog": "k3tog", "p2tog": "p2tog", "p3tog": "p3tog",
                      "ssk": "ssk", "ssp": "ssp", "sk2p": "sk2p", "s2kp": "s2kp", "m1l": "m1l", "m1r": "m1r", "m1p": "m1p", "m1": "m1",
                      "kfb": "kfb", "pfb": "pfb", "k1tbl": "ktbl", "p1tbl": "ptbl", "ktbl": "ktbl", "ptbl": "ptbl", "yo": "yo",
                      "sl": "sl", "knit": "k", "purl": "p", "k": "k", "p": "p"}.items(), key=lambda item: -len(item[0]))
_SINGLE = {"k", "p", "ktbl", "ptbl", "sl"}   # these take a count of stitches: k2, sl 1
_CROCHET_NAMES = r"(sc2tog|sc3tog|hdc2tog|htr2tog|dc2tog|dc3tog|tr2tog|sc|hdc|htr|dc|dtr|ttr|tr|sl\s*st|slst|ss|inc|dec)"
_C_EACH = re.compile(_CROCHET_NAMES + r"\s+in\s+each\s+(?:st|stitch|ch|sc|dc|hdc)(?:\s+(?:across|around))?$", re.I)
_C_NEXT = re.compile(_CROCHET_NAMES + r"\s+in\s+(?:the\s+)?next\s+(" + _Q + r")\s*(?:sts?|stitches|ch|chs)$", re.I)
_C_ONE = re.compile(_CROCHET_NAMES + r"\s+in\s+(?:the\s+)?next\s+(?:st|stitch|ch)$", re.I)
_C_INTO = re.compile(r"(" + _Q + r")\s+" + _CROCHET_NAMES + r"\s+in\s+(?:the\s+)?(?:next|same)\s+(?:st|stitch|ch)$", re.I)
_C_RING = re.compile(r"(" + _Q + r")\s+" + _CROCHET_NAMES + r"\s+(?:in|into)\s+(?:the\s+)?(?:magic\s+)?ring$", re.I)
_C_HOOK = re.compile(_CROCHET_NAMES + r"\s+in\s+(2nd|3rd|4th|second|third|fourth)\s+ch\s+from\s+hook(\s+and\s+in\s+each\s+ch\s+across)?$", re.I)
_C_COUNT = re.compile(_CROCHET_NAMES + r"\s*(" + _Q + r")?$", re.I)
_C_COUNT_FIRST = re.compile(r"(" + _Q + r")\s+" + _CROCHET_NAMES + r"$", re.I)
_C_CHAIN = re.compile(r"ch(?:ain)?\s*(" + _Q + r")$", re.I)
_C_SKIP = re.compile(r"(?:sk|skip)\s+(?:the\s+)?(?:next\s+)?(" + _Q + r")?\s*(?:sts?|stitches|ch)?$", re.I)
_HOOK_SKIP = {"2nd": 1, "second": 1, "3rd": 2, "third": 2, "4th": 3, "fourth": 3}


def quantity(text: str):
    """{"n": int} or {"per_size": [int|None, ...]}, or None when it is not a quantity within the limits."""
    text = text.strip()
    if not Q.fullmatch(text):
        return None
    head, _, rest = text.partition("(")
    first = None if head.strip() in ("-", "–") else int(head)
    values = [first] + [None if part.strip() in ("-", "–") else int(part) for part in rest.rstrip(") ").split(",")] if rest else [int(head)]
    if any(v is not None and v > MOST_NUMBER for v in values):
        return None
    if len(values) == 1:
        return {"n": values[0]} if values[0] is not None else None
    return {"per_size": values}


def _crochet_name(name: str) -> str:
    return re.sub(r"\s+", "", name.lower())


# ── Statements ───────────────────────────────────────────────────────────────

def statements(text: str, region_kind: str) -> list[tuple[int, int]]:
    """Where statements start and end in a region's text: at the region's start, and at the start of a line that begins
    something this grammar knows or follows a line that ended a sentence (with . ! ? ) or ]). A line that goes on from an
    unfinished one stays with it. Each is trimmed of surrounding whitespace; empty ones are left out."""
    cuts = [0]
    if region_kind != "heading":
        for match in re.finditer(r"\n", text):
            at = match.start() + 1
            before = text[cuts[-1]:match.start()].rstrip()
            if text[at:].strip() and (_starts(text, at) or before.endswith((".", "!", "?", ")", "]"))):
                cuts.append(at)
    out = []
    for index, start in enumerate(cuts):
        end = cuts[index + 1] if index + 1 < len(cuts) else len(text)
        a, b = start, end
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a < b:
            out.append((a, b))
    return out


def _starts(text: str, at: int) -> bool:
    while at < len(text) and text[at] in " \t":
        at += 1
    line_end = text.find("\n", at)
    line = text[at:] if line_end < 0 else text[at:line_end]
    return bool(START.match(line) or MARKDOWN_HEADING.fullmatch(line) or _heading_word(line))


def _heading_word(line: str) -> str | None:
    match = HEADING_WORDS.fullmatch(line.strip())
    if match and match.group(1).strip().lower() in HEADINGS:
        return match.group(1).strip()
    return None


def classify(text: str, region_kind: str, section_field: str | None) -> dict:
    """What one statement is. text: the statement (original or corrected), trimmed. Returns an item description with
    spans relative to text: {"type": ..., ...}."""
    one_line = "\n" not in text
    if region_kind == "heading" or (one_line and (MARKDOWN_HEADING.fullmatch(text) or _heading_word(text))):
        match = MARKDOWN_HEADING.fullmatch(text)
        title = match.group(1) if match else (_heading_word(text) or text)
        return {"type": "heading", "title": title[:200]}
    if (match := SIZES.match(text)) and (labels := _size_labels(text[match.end():])):
        return {"type": "sizes", "labels": labels}
    if section_field == "sizes":
        labels = _size_labels(text)
        return {"type": "sizes", "labels": labels} if labels else {"type": "prose"}
    if match := TERMS.fullmatch(text):
        return {"type": "meta", "field": "terminology", "declared": (match.group(1) or match.group(2)).lower()}
    if match := META.match(text):
        return {"type": "meta", "field": META_FIELDS[match.group(1).lower()], "per_size": _first_per_size(text)}
    if match := CAST_ON.match(text):
        return {"type": "setup", "method": "cast_on", "count": quantity(match.group(1)), "head": (0, match.end()), "rest": match.end()}
    if match := CHAIN.fullmatch(text):
        return {"type": "setup", "method": "chain", "count": quantity(match.group(1)), "head": (0, len(text)), "rest": len(text)}
    if MAGIC.fullmatch(text):
        return {"type": "setup", "method": "magic_ring", "count": {"n": 0}, "head": (0, len(text)), "rest": len(text)}
    if match := REF.fullmatch(text):
        return {"type": "ref", "rows": (int(match["first"]), int(match["last"] or match["first"])), "ref_unit": _unit(match["unit"]),
                "times": quantity(match["times"]) if match["times"] else None,
                "mode": "more_times" if match["more"] else ("times" if match["times"] else None), "label": None}
    if match := LABEL.match(text):
        first, last = int(match.group(2)), int(match.group(3) or match.group(2))
        joined_by_and = match.group(3) and re.search(r"\band\b", match.group(0), re.I)
        unit = _unit(match.group(1))
        side = (match.group(4) or match.group(5) or "").lower() or None
        if not (1 <= first <= last <= MOST_ROW) or (joined_by_and and last != first + 1):
            return {"type": "prose"}
        body = text[match.end():]
        offset = match.end()
        ref = REF.fullmatch(body.strip())
        if ref and not ref["times"]:
            lead = len(body) - len(body.lstrip())
            return {"type": "ref", "rows": (int(ref["first"]), int(ref["last"] or ref["first"])), "ref_unit": _unit(ref["unit"]), "times": None, "mode": None,
                    "label": (first, last, unit, side, (0, match.end())), "body": (offset + lead, len(text))}
        return {"type": "row", "unit": unit, "from": first, "to": last, "side": side, "label": (0, match.end()), "rest": offset}
    if section_field and section_field != "sizes" and _fact(text, section_field):
        return {"type": "meta", "field": section_field, "per_size": _first_per_size(text)}
    return {"type": "prose"}


def _unit(word: str) -> str:
    return "round" if word.lower().startswith(("rnd", "round")) else "row"


def _size_labels(text: str) -> list[tuple[str, int, int]] | None:
    """'XS (S, M, L)' or 'S, M, L' or 'one size', with each label's place in text."""
    body = text.rstrip(" .")
    if not body or len(body) > 600:
        return None
    found = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[^\s,()]+(?:\s+[^\s,()]+)*", body)]
    shape = re.fullmatch(r"\s*[^,()]+?\s*(?:\(\s*[^()]+\))?\s*", body) or re.fullmatch(r"[^()]+", body)
    if not found or not shape or len(found) > 12 or any(len(label) > MOST_LABEL for label, _a, _b in found):
        return None
    return found


def _first_per_size(text: str):
    for match in Q.finditer(text):
        value = quantity(match.group(0))
        if value and "per_size" in value:
            return value
    return None


# ── Clauses ──────────────────────────────────────────────────────────────────

class _Clauses:
    """Reads the body of a row or a setup: s[i:end] into clauses with spans of s."""

    def __init__(self, s: str, craft: str):
        self.s, self.craft = s, craft

    def read(self, i: int, end: int, depth: int = 0) -> list[dict]:
        s, items = self.s, []
        position = self._skip(i, end)
        while position < end:
            if s[position] == "*":
                star = self._star(position, end, depth)
                if star:
                    items.append(star)
                    position = self._skip(star["span"][1], end)
                    continue
            stop = self._next_separator(position, end)
            a, b = position, stop
            while b > a and s[b - 1].isspace():
                b -= 1
            if b > a:
                items.append(self.clause(a, b, depth))
            position = self._skip(stop, end)
        self._mark_turning(items)
        return items

    def _skip(self, i: int, end: int) -> int:
        while i < end and (self.s[i].isspace() or self.s[i] in ",;" or (self.s[i] == "." and not self._decimal(i))):
            i += 1
        return i

    def _decimal(self, i: int) -> bool:
        return 0 < i < len(self.s) - 1 and self.s[i - 1].isdigit() and self.s[i + 1].isdigit()

    def _next_separator(self, i: int, end: int) -> int:
        depth = 0
        while i < end:
            c = self.s[i]
            if c in "([":
                depth += 1
            elif c in ")]":
                depth = max(0, depth - 1)
            elif depth == 0 and (c in ",;" or (c == "." and not self._decimal(i))):
                return i
            i += 1
        return end

    def _close(self, i: int, end: int) -> int | None:
        depth = 0
        for j in range(i, end):
            if self.s[j] in "([":
                depth += 1
            elif self.s[j] in ")]":
                depth -= 1
                if depth == 0:
                    return j
        return None

    def _star(self, i: int, end: int, depth: int) -> dict | None:
        s, level = self.s, 0
        j = i + 1
        while j < end:
            if s[j] in "([":
                level += 1
            elif s[j] in ")]":
                level -= 1
            elif level == 0 and (match := REP_STAR.match(s, j, end)):
                tail = TAIL.match(s, match.end(), end)
                if not tail or depth + 1 > MOST_DEPTH:
                    return None
                body_end = j
                while body_end > i + 1 and (s[body_end - 1].isspace() or s[body_end - 1] in ",;"):
                    body_end -= 1
                body = self.read(i + 1, body_end, depth + 1)
                return self._repeat(body, tail, (i, tail.end()))
            j += 1
        return None

    def _repeat(self, body: list[dict], tail, span) -> dict | None:
        if tail.group(1):
            mode, count, last = "to_end", None, None
        elif tail.group(2):
            mode, count, last = "to_last", None, quantity(tail.group(2))
        elif tail.group(3):
            mode, count, last = "more_times", quantity(tail.group(3)), None
        else:
            mode, count, last = "times", quantity(tail.group(4) or tail.group(5)), None
        if (mode in ("times", "more_times") and not count) or (mode == "to_last" and not last) or not body:
            return None
        return {"type": "repeat", "mode": mode, "count": count, "last": last, "body": body, "span": span}

    def clause(self, a: int, b: int, depth: int) -> dict:
        s = self.s
        text = s[a:b]
        if text[0] in "([" and depth < MOST_DEPTH:
            close = self._close(a, b)
            if close is not None:
                tail = TAIL.fullmatch(s, close + 1, b)
                if tail:
                    repeat = self._repeat(self.read(a + 1, close, depth + 1), tail, (a, b))
                    if repeat:
                        return repeat
        if match := STATED.fullmatch(text):
            value = quantity(match.group(1) or match.group(2))
            if value:
                return {"type": "stated", "value": value, "span": (a, b)}
        if TURNING_NOTE.fullmatch(text):
            return {"type": "note", "counts": not re.match(r"\(\s*(does\s+not|doesn)", text, re.I), "span": (a, b)}
        if re.fullmatch(r"turn", text, re.I):
            return {"type": "op", "name": "turn", "stitch": "turn", "n": {"n": 1}, "span": (a, b)}
        op = self._knit(text) if self.craft == "knitting" else self._crochet(text)
        if op:
            return {**op, "span": (a, b)}
        return {"type": "unknown", "span": (a, b)}

    def _knit(self, text: str) -> dict | None:
        lower = text.lower()
        for written, stitch in _KNIT_NAMES:
            if not lower.startswith(written):
                continue
            rest = text[len(written):]
            if stitch in _SINGLE:
                if written in ("knit", "purl") and rest.strip() == "":
                    return {"type": "op", "name": written, "stitch": stitch, "n": "to_end"}
                if re.fullmatch(r"\s*(?:to\s+end|across|all\s+sts|around)", rest, re.I):
                    return {"type": "op", "name": written, "stitch": stitch, "n": "to_end"}
                if match := re.fullmatch(r"\s*to\s+last\s+(" + _Q + r")\s*" + _STS + r"?", rest, re.I):
                    return {"type": "op", "name": written, "stitch": stitch, "n": {"to_last": quantity(match.group(1))}}
                if (value := quantity(rest)) and (rest[:1].isdigit() or rest[:1] == " ") and written not in ("knit", "purl"):
                    return {"type": "op", "name": written, "stitch": stitch, "n": value}
                if written in ("knit", "purl") and (match := re.fullmatch(r"\s+(" + _Q + r")", rest)) and (value := quantity(match.group(1))):
                    return {"type": "op", "name": written, "stitch": stitch, "n": value}
                continue
            if rest.strip() == "":
                return {"type": "op", "name": written, "stitch": stitch, "n": {"n": 1}}
            if match := re.fullmatch(r"\s+(" + _Q + r")\s+times", rest, re.I):
                if value := quantity(match.group(1)):
                    return {"type": "op", "name": written, "stitch": stitch, "n": value}
            if re.fullmatch(r"\s*(?:to\s+end|across|around)", rest, re.I) and KNIT[stitch][0] > 0:
                return {"type": "op", "name": written, "stitch": stitch, "n": "to_end"}
        return None

    def _crochet(self, text: str) -> dict | None:
        op = lambda name, n, **more: {"type": "op", "name": _crochet_name(name), "stitch": None, "n": n, **more}
        if match := _C_EACH.fullmatch(text):
            return op(match.group(1), "to_end")
        if (match := _C_NEXT.fullmatch(text)) and (value := quantity(match.group(2))):
            return op(match.group(1), value)
        if match := _C_ONE.fullmatch(text):
            return op(match.group(1), {"n": 1})
        if (match := _C_INTO.fullmatch(text)) and (value := quantity(match.group(1))):
            return op(match.group(2), {"n": 1}, into=value)
        if (match := _C_RING.fullmatch(text)) and (value := quantity(match.group(1))):
            return op(match.group(2), value, ring=True)
        if match := _C_HOOK.fullmatch(text):
            return op(match.group(1), "to_end" if match.group(3) else {"n": 1}, skip=_HOOK_SKIP[match.group(2).lower()])
        if match := _C_CHAIN.fullmatch(text):
            if value := quantity(match.group(1)):
                return {"type": "op", "name": "ch", "stitch": "ch", "n": value}
        if match := _C_SKIP.fullmatch(text):
            value = quantity(match.group(1)) if match.group(1) else {"n": 1}
            if value:
                return {"type": "op", "name": "sk", "stitch": "sk", "n": value}
        if match := _C_COUNT.fullmatch(text):
            value = quantity(match.group(2)) if match.group(2) else {"n": 1}
            if value:
                return op(match.group(1), value)
        if (match := _C_COUNT_FIRST.fullmatch(text)) and (value := quantity(match.group(1))):
            return op(match.group(2), value)
        return None

    @staticmethod
    def _mark_turning(items: list[dict]) -> None:
        """'ch N, turn' and 'ch N (counts as a st)' are turning chains, not stitches of the row."""
        for index, item in enumerate(items):
            if item.get("name") != "ch" or item["type"] != "op" or not isinstance(item["n"], dict) or "n" not in item["n"]:
                continue
            after = items[index + 1] if index + 1 < len(items) else None
            before = items[index - 1] if index else None
            if after and after["type"] == "note":
                item["turning"] = "counts" if after["counts"] else "does_not_count"
            elif (after and after.get("stitch") == "turn") or (before and before.get("stitch") == "turn"):
                item["turning"] = "does_not_count" if item["n"]["n"] == 1 else "unstated"
            if "turning" in item:
                item["stitch"] = "turning-ch"


def clauses(s: str, i: int, end: int, craft: str) -> list[dict]:
    return _Clauses(s, craft).read(i, end)


def resolve(items: list[dict], craft: str, terminology: str) -> None:
    """Give every crochet stitch its US meaning when the terms are declared; leave it None when they are not and the name
    means different stitches in US and UK terms."""
    for item in items:
        if item["type"] == "repeat":
            resolve(item["body"], craft, terminology)
        elif item["type"] == "op" and craft == "crochet" and item["stitch"] is None:
            name = item["name"]
            if terminology == "uk":
                item["stitch"] = UK_TO_US.get(name) if name not in US_ONLY else None
            elif terminology == "us":
                item["stitch"] = name if name in CROCHET and name not in UK_ONLY else None
            else:
                item["stitch"] = None if name in AMBIGUOUS or name in UK_ONLY else (name if name in CROCHET else None)


def effect(op: dict) -> tuple[int, int] | None:
    """(consumed, produced) of one unit of an op; None when unknown."""
    stitch = op["stitch"]
    if stitch == "turn":
        return (0, 0)
    if stitch == "turning-ch":
        return {"does_not_count": (0, 0), "counts": (1, 1)}.get(op.get("turning"))
    return KNIT.get(stitch) or CROCHET.get(stitch)
