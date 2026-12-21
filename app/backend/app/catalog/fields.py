"""What the shared catalog can say about a product, and nothing else (ARCHITECTURE.md, ADR-016).

A short list of descriptive facts as printed on the label. Anything a person has, did or paid stays out: amounts and units
of stock, prices and dates, dye lots, notes, private photos, places, product pages, project links and which lot it came from.
An approved public product-photo address may be copied into a member's own lot on request. A fact
that is not known stays empty; nothing is guessed, measured or worked out from something else. Measurements say their unit in
their name and are kept as written, in whole thousandths like stock (stock.parse), never rounded.

check() takes what a person sends and refuses anything else; read() takes one row of an import and reports what is wrong with
it instead, so that a preview can show every problem at once."""
import hashlib
import json
import re
from decimal import Decimal, ROUND_HALF_EVEN

from app.core.errors import fail
from app.inventory import barcodes, stock
from app.inventory.service import CATEGORIES, HOOK_TYPES, TYPES, WEIGHT_CLASSES

TEXTS = {"name": 200, "brand": 200, "line": 200, "colour": 200, "product_code": 100, "fibre": 200, "image_url": 2000}
CHOICES = {"kind": TYPES, "category": CATEGORIES, "weight_class": WEIGHT_CLASSES, "hook_type": HOOK_TYPES}
MEASURES = ("package_weight_g", "package_length_m", "hook_size_mm", "gauge_stitches_10cm", "gauge_rows_10cm")
FIELDS = (*CHOICES, *TEXTS, *MEASURES)
ALLOWED = set(FIELDS)
# What an import's numbers may be written in, and what one of them is in the unit the catalog keeps. Chosen by the
# administrator for each column. "label" explicitly asks to read a stated unit in every cell.
UNITS = {"package_weight_g": {"g": Decimal(1), "kg": Decimal(1000), "oz": Decimal("28.349523125"), "lb": Decimal('453.59237'), "label": Decimal(1)},
         "package_length_m": {"m": Decimal(1), "yd": Decimal("0.9144"), "label": Decimal(1)},
         "hook_size_mm": {"mm": Decimal(1), "label": Decimal(1)}, "gauge_stitches_10cm": {"10cm": Decimal(1)}, "gauge_rows_10cm": {"10cm": Decimal(1)}}
LABEL_UNITS = {'grams': 'g', 'gram': 'g', 'ounces': 'oz', 'ounce': 'oz', 'lbs': 'lb', 'pounds': 'lb', 'pound': 'lb',
               'yards': 'yd', 'yard': 'yd', 'metres': 'm', 'meters': 'm', 'millimetres': 'mm', 'millimeters': 'mm'}
# A lot that is added with these details: which of its fields each fact fills in. Nothing else of a lot is ever filled.
FOR_LOT = {"kind": "type", "category": "category", "name": "name", "brand": "brand", "colour": "colour", "fibre": "fibre",
           "weight_class": "weight_class", "hook_type": "hook_type", "package_weight_g": "skein_weight",
           "package_length_m": "skein_length", "hook_size_mm": "hook_size", "gauge_stitches_10cm": "gauge_stitches",
           "gauge_rows_10cm": "gauge_rows"}
_NUMBER = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,12})?")   # converted from the import's unit to the nearest thousandth
_EXACT = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,3})?")      # as stock takes it
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def reading(barcode, barcode_type) -> tuple[barcodes.Reading | None, str]:
    """The one reading of these digits, or why there is none: invalid_barcode, or ambiguous_barcode for eight digits that
    are valid both as EAN-8 and UPC-E and were not given a type. Never the first of two."""
    if not isinstance(barcode, str) or not isinstance(barcode_type, str) or barcode_type not in ("", *barcodes.TYPES):
        return None, "invalid_barcode"
    found = barcodes.readings(barcode[:40], barcode_type)
    if len(found) == 1:
        return found[0], ""
    return None, "ambiguous_barcode" if found else "invalid_barcode"


def read(raw: dict, units: dict | None = None) -> tuple[dict, list[dict]]:
    """Every allowed fact, from strings; an issue for each that cannot be read. units: for an import, the unit of each
    measurement column; without it a measurement is already in the catalog's unit."""
    fields, issues = {}, []
    for name in FIELDS:
        value = raw.get(name)
        value = "" if value is None else value
        if not isinstance(value, str):
            issues.append({"field": name, "code": "not_text"})
            continue
        value = value.strip()
        if name == 'image_url':
            if not value:
                continue  # Preserve the canonical bytes/digest of older descriptions without an image.
            from app.core import outbound
            try:
                outbound.web_address(value)
            except outbound.OutboundError:
                issues.append({'field': name, 'code': 'invalid_url'})
                continue
        if name in TEXTS:
            if len(value) > TEXTS[name] or _CONTROL.search(value):
                issues.append({"field": name, "code": "too_long" if len(value) > TEXTS[name] else "not_text"})
            fields[name] = value
        elif name in CHOICES:
            if value not in CHOICES[name]:
                issues.append({"field": name, "code": "unknown_choice"})
            fields[name] = value
        else:
            fields[name] = None
            if value == "":
                continue
            factor = UNITS[name].get(units.get(name)) if units is not None else Decimal(1)
            if units is not None and units.get(name) == 'label':
                labelled = re.fullmatch(r'([0-9]{1,9}(?:\.[0-9]{1,12})?)\s*([A-Za-z]+)', value)
                unit = labelled[2].lower() if labelled else ''
                unit = LABEL_UNITS.get(unit, unit)
                factor = UNITS[name].get(unit) if unit != 'label' else None
                if labelled:
                    value = labelled[1]
            if factor is None:
                issues.append({"field": name, "code": "unit_needed"})
            elif not (_NUMBER if units is not None else _EXACT).fullmatch(value):   # a person's number is never rounded
                issues.append({"field": name, "code": "not_a_number"})
            else:
                amount = (Decimal(value) * factor).quantize(Decimal("0.001"), rounding=ROUND_HALF_EVEN)
                if amount <= 0 or amount > stock.MAX_QUANTITY // stock.SCALE:
                    issues.append({"field": name, "code": "out_of_range"})
                else:
                    fields[name] = stock.show(int(amount * stock.SCALE))
    if not fields.get("name"):
        issues.append({"field": "name", "code": "required"})
    if not fields.get("kind"):
        issues.append({"field": "kind", "code": "required"})
    if fields.get("weight_class") and fields.get("kind") not in ("", "yarn"):
        issues.append({"field": "weight_class", "code": "yarn_only"})
    return fields, issues


def check(given, barcode, barcode_type) -> tuple[str, dict]:
    """What a person proposes: the product's 13-digit number and its facts, with the barcode as it was printed. Anything
    that is not allowed, or cannot be read, is refused and named."""
    if not isinstance(given, dict):
        fail(400, "invalid_request", "fields must be an object")
    if unknown := sorted(set(given) - ALLOWED):
        fail(400, "catalog_field_not_allowed", f"Not a catalog field: {', '.join(unknown)[:200]}", fields=unknown[:20])
    found, problem = reading(barcode, barcode_type if barcode_type is not None else "")
    if not found:
        fail(400, problem, "Choose which kind of barcode this is" if problem == "ambiguous_barcode" else "These digits are not an EAN or UPC number")
    fields, issues = read(given)
    if issues:
        first = issues[0]
        fail(400, "catalog_field_invalid", f"{first['field']}: {first['code']}", field=first["field"], issue=first["code"], issues=issues)
    return found.number, {"barcode": found.digits, "barcode_type": found.type, **fields}


def shown(entry, fields_json: str) -> dict:
    """What a member sees of an approved product: the entry, its revision and its facts. Never who proposed or approved it,
    from which file, or when."""
    return {"entry_id": entry["id"], "revision": entry["revision"], **json.loads(fields_json)}


def for_lot(fields: dict) -> dict:
    """The fields of a new lot that these facts fill in, as the lot form takes them."""
    lot = {target: fields.get(source) for source, target in FOR_LOT.items() if fields.get(source) not in (None, "")}
    lot["barcode"], lot["barcode_type"] = fields.get("barcode", ""), fields.get("barcode_type", "")
    return lot
