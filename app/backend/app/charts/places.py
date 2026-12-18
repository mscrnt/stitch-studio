"""Places in a pinned, approved chart. Reading progress only; no counter events.

The device mirrors these rules in chartNav.ts. Work stays symbolic: a cell names
the turns of its containing repeats, never an expanded copy of their grids.
"""
import json
import re

MOST_UNKNOWN = 999
MOST_TEXT = 2000
_SHA = re.compile(r"[0-9a-f]{64}")
_CACHE = {}


class Invalid(Exception):
    pass


def _integer(value, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Invalid("anchor_unknown")
    return value


class Document:
    def __init__(self, sha256, document):
        try:
            if (document["schema"], document["version"]) != ("stitch-chart", 1) or not document["summary"]["approvable"]:
                raise Invalid("chart_unsupported")
            self.sha256, self.document = sha256, document
            self.review = document["review"]
            self.cells = document["derived"]["cells"]
            self.rows, self.columns = document["detection"]["grid"]["rows"], document["detection"]["grid"]["columns"]
            self.sizes = self.review["sizes"]["set"]
            self.bindings = {obs: entry["kind"] for entry in self.review["legend"] for obs in entry["observed"]}
            repeats = {entry["id"]: entry for entry in self.review["repeats"]}
            self.repeats = sorted(repeats.values(), key=lambda entry: (entry["within"] is not None, entry["order"]))
        except (KeyError, TypeError, IndexError):
            raise Invalid("chart_unsupported") from None

    def size_ok(self, size):
        _integer(size, 0, max(len(self.sizes) - 1, 0))
        applies = self.review["sizes"]["applies"]
        if applies != "all" and self.sizes[size] not in applies:
            raise Invalid("anchor_unknown")

    def turns(self, repeat, size):
        times = repeat["times"]
        count = times.get("count") if "count" in times else times["per_size"][size] if "per_size" in times else None
        return (MOST_UNKNOWN, False) if count is None else (count, True)

    def containing(self, row, column):
        return [entry for entry in self.repeats if entry["rows"][0] <= row <= entry["rows"][1]
                and entry["columns"][0] <= column <= entry["columns"][1]]

    def working(self, size, row, column):
        if self.bindings.get(self.cells[row - 1][column - 1]) in ("no_stitch", "absent"):
            return False
        return all(self.turns(entry, size)[0] > 0 for entry in self.containing(row, column))


def document_of(conn, revision_id, sha256):
    """Lookup in this pin before consulting the immutable-byte cache."""
    from app.projects import revisions

    row = conn.execute("SELECT chart_sha256, chart_size FROM pattern_revision_chart WHERE revision_id=? AND chart_sha256=?",
                       (revision_id, sha256)).fetchone()
    if not row:
        return None
    if sha256 in _CACHE:
        return _CACHE[sha256]
    try:
        data = revisions.read_asset({"sha256": sha256, "size": row["chart_size"]})
        found = Document(sha256, json.loads(data))
    except (ValueError, UnicodeDecodeError):
        raise Invalid("chart_damaged") from None
    if len(_CACHE) >= 8:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[sha256] = found
    return found


def check(document, value, kind):
    if value is None or value == "":
        return ""
    keys = {"v", "document", "size", "row", "column", "repeats"}
    if not isinstance(value, dict) or not keys <= value.keys() <= keys | ({"view"} if kind == "position" else set()):
        raise Invalid("anchor_unknown")
    _integer(value["v"], 1, 1)
    if not isinstance(value["document"], str) or not _SHA.fullmatch(value["document"]):
        raise Invalid("anchor_unknown")
    if document is None or document.sha256 != value["document"]:
        raise Invalid("anchor_stale")
    size = value["size"]
    document.size_ok(size)
    row, column = _integer(value["row"], 1, document.rows), _integer(value["column"], 1, document.columns)
    if not document.working(size, row, column):
        raise Invalid("anchor_unknown")
    path = value["repeats"]
    actual = document.containing(row, column)
    if not isinstance(path, list) or len(path) != len(actual):
        raise Invalid("anchor_unknown")
    checked = []
    for step, repeat in zip(path, actual):
        if not isinstance(step, dict) or set(step) != {"id", "turn"} or step["id"] != repeat["id"]:
            raise Invalid("anchor_unknown")
        checked.append({"id": repeat["id"], "turn": _integer(step["turn"], 0, document.turns(repeat, size)[0] - 1)})
    place = {"v": 1, "document": document.sha256, "size": size, "row": row, "column": column, "repeats": checked}
    if kind == "position":
        if value.get("view", "chart") not in ("chart", "source"):
            raise Invalid("anchor_unknown")
        place["view"] = value.get("view", "chart")
    text = json.dumps(place, sort_keys=True, separators=(",", ":"))
    if len(text) > MOST_TEXT:
        raise Invalid("anchor_unknown")
    return text


def read(text):
    return json.loads(text) if text else ""
