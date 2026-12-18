"""Building reviews of invented charts the way a person would in the review screen: every observation bound on purpose,
every row confirmed, nothing assumed. Shared by the chart tests and scenarios."""
import copy
import hashlib
import tempfile
import time

from app.charts import colour, detect, document


def detected(data: bytes, media_type: str, region, legend_region=None, page=1, kind="auto") -> dict:
    path = tempfile.NamedTemporaryFile(delete=False)
    path.write(data)
    path.close()
    request = {"source": {"path": path.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "media_type": media_type},
               "selection": {"page": page if media_type == "application/pdf" else None, "region": list(region),
                             "legend_region": list(legend_region) if legend_region else None, "kind": kind}}
    found, _preview = detect.detect(request, lambda: False, time.monotonic() + 60)
    return found


def letters(found: dict, palette: dict) -> list[str]:
    """The cells as the palette letters closest to each observed colour, glyphs as themselves; for comparing with what
    was drawn. Tests only: the product never maps a colour to a palette by itself."""
    names = {}
    for item in found["observed"]:
        if item["kind"] == "fill":
            names[item["id"]] = min(palette, key=lambda key: colour.difference(palette[key][1], item["rgb"])) if palette else "#"
        else:
            names[item["id"]] = {"empty": " ", "mark": "X", "merged": "M"}.get(item["kind"], item["text"])
    return ["".join(names[value] for value in row) for row in found["cells"]]


def texts_by(found: dict) -> dict:
    return {item["text"]: item["id"] for item in found["texts"]}


def complete(found: dict, palette: dict | None = None, construction="flat", craft="knitting", terminology="not_applicable",
             symbols: dict | None = None, empty_as="background", empty_label=None, title="Chart A") -> dict:
    """A review that binds every observation and confirms every row: colours to the legend words beside them (or typed
    words for a picture), glyphs to the meanings given, empties as `empty_as`; odd rows from the bottom RS right to left."""
    review = document.empty_review()
    review.update(grid=document.sha256_of(found), construction=construction, craft=craft, terminology=terminology, title=title)
    words = texts_by(found)
    typed = not found["source"]["text_layer"]
    legend = []
    for item in found["observed"]:
        number = len(legend) + 1
        if item["kind"] == "fill":
            name = min(palette, key=lambda key: colour.difference(palette[key][1], item["rgb"])) if palette else f"C{number}"
            label = next((tid for text, tid in words.items() if palette and palette[name][0] in text), None)
            if label is None and typed:
                review["typed"].append({"id": f"y{number}", "text": palette[name][0] if palette else name, "box": list(found["source"]["region"])})
                label = f"y{number}"
            legend.append({"id": f"l{number}", "kind": "colour", "observed": [item["id"]], "label": label, "key": name[:8], "rs": None, "ws": None})
        elif item["kind"] == "glyph" and symbols and item["text"] in symbols:
            rs, ws, label_text = symbols[item["text"]]
            label = next((tid for text, tid in words.items() if text.startswith(item["text"] + " ") or label_text in text), None)
            legend.append({"id": f"l{number}", "kind": "symbol", "observed": [item["id"]], "label": label, "key": item["text"], "rs": rs, "ws": ws})
        elif item["kind"] == "empty":
            label = words.get(empty_label) if empty_label else next(iter(words.values()), None)
            if label is None and typed:
                review["typed"].append({"id": f"y{number}", "text": "blank", "box": list(found["source"]["region"])})
                label = f"y{number}"
            legend.append({"id": f"l{number}", "kind": empty_as, "observed": [item["id"]], "label": label, "key": "·", "rs": None, "ws": None})
    review["legend"] = legend
    rows = found["grid"]["rows"]
    for row in range(1, rows + 1):
        printed = rows - row + 1
        side = "rs" if printed % 2 or construction == "round" else "ws"
        review["rows"].append({"row": row, "printed": printed, "side": side,
                               "direction": "right_to_left" if side == "rs" else "left_to_right", "basis": "confirmed", "text": None})
    return review


def derived(found: dict, review: dict) -> dict:
    return document.derive(copy.deepcopy(found), copy.deepcopy(review), document.CURRENT_PROFILE)


def codes(doc: dict, severity: str | None = None) -> set:
    return {item["code"] for item in doc["diagnostics"] if severity is None or item["severity"] == severity}
