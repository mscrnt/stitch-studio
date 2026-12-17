"""A person's stash: yarn, tools and supplies in lots, their history and their export.

A lot belongs to one person, and nobody else learns of it (app/core/visibility.py). Lots from
the time when stock was shared can have entries of other people: their owner sees the
amounts, not who it was or for which project.
"""
import csv
import io
import uuid

from fastapi import Body, Depends, Response

from app.auth.service import get_current_user
from app.core import visibility
from app.core.visibility import in_stash
from app.inventory import barcodes, links, pictures, stock
from app.inventory.stock import fail, now, show
from app.projects.service import _fields, _integer, _text, database

TYPES = ("yarn", "tool", "supply")   # tools are lent to projects and come back; the others are used up
CATEGORIES = ("", "hook", "needle", "tool", "notion", "stuffing", "eyes", "other")
HOOK_TYPES = ("", "standard", "steel", "tunisian")
WEIGHT_CLASSES = ("", "0", "1", "2", "3", "4", "5", "6", "7")   # Craft Yarn Council numbers
TEXTS = {"name": 200, "brand": 200, "colour": 200, "dye_lot": 100, "fibre": 200, "location": 200, "barcode": 64,
         "purchase_date": 40, "purchase_price": 100, "purchase_note": 2000, "notes": 10_000}
CHOICES = {"category": CATEGORIES, "hook_type": HOOK_TYPES, "weight_class": WEIGHT_CLASSES}
MEASUREMENTS = ("skein_weight", "skein_length", "gauge_stitches", "gauge_rows", "hook_size")
DETAILS = {*TEXTS, *CHOICES, *MEASUREMENTS, "barcode_type", "yarn_id", "yarn_colour_id", "price", "currency", "picture", "product"}


# ── Reading ──────────────────────────────────────────────────────────────────

def public(conn, row) -> dict:
    owner = {"id": row["owner_id"]}
    yarn, colour = visibility.yarn(conn, owner, row["yarn_id"]), visibility.yarn_colour(conn, owner, row["yarn_id"], row["yarn_colour_id"])
    issue = conn.execute("SELECT issue, recorded, log_total FROM stock_legacy_issues WHERE item_id=? AND reviewed_at IS NULL",
                         (row["id"],)).fetchone()
    return {
        **{key: row[key] for key in ("id", "type", "yarn_id", "yarn_colour_id", "archived_at", "created_date", "version",
                                     "barcode_type", "picture", *TEXTS, *CHOICES)},
        **{key: show(row[key]) for key in MEASUREMENTS},
        "price": stock.show_price(row["price_minor"]), "currency": row["price_currency"], "reusable": stock.is_reusable(row),
        **stock.levels(row),
        "quantity": show(row["on_hand"]),   # the old name for on_hand: the same number, never another one
        "yarn_name": yarn["name"] if yarn else "", "yarn_image": bool(yarn and yarn["image_path"]),
        "colour_name": colour["name"] if colour else "", "colour_image_path": colour["image_path"] if colour else "",
        "product": links.saved(conn, row["id"]),
        "review": dict(issue) if issue else None,
    }


def _matching(conn, user: dict, type: str, search: str, state: str, category: str) -> list:
    where, params = [in_stash("i"), "i.archived_at IS " + ("NOT NULL" if state == "archived" else "NULL")], [user["id"]]
    for column, value in (("type", type), ("category", category)):
        if value:
            where.append(f"i.{column}=?")
            params.append(value)
    if state == "available":
        where.append("b.on_hand > b.reserved")
    elif state == "empty":
        where.append("b.on_hand = 0")
    elif state == "review":
        where.append("EXISTS (SELECT 1 FROM stock_legacy_issues s WHERE s.item_id=i.id AND s.reviewed_at IS NULL)")
    elif state not in ("", "archived"):
        fail(400, "invalid_request", "Unknown state")
    columns = ("i.name", "i.brand", "i.colour", "i.dye_lot", "i.fibre", "i.location", "i.barcode", "i.notes", "i.category",
               "(SELECT name FROM yarn_colours WHERE id=i.yarn_colour_id)")
    for word in search.split()[:10]:
        like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(" + " OR ".join(f"{column} LIKE ? ESCAPE '\\'" for column in columns) + ")")
        params += [like] * len(columns)
    return conn.execute(f"{stock.LOT} WHERE {' AND '.join(where)} ORDER BY i.created_date DESC, i.id", params).fetchall()


def list_inventory(type: str = "", search: str = "", state: str = "", category: str = "",
                   current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return [public(conn, row) for row in _matching(conn, current_user, type, search[:200], state, category)]


def get_inventory_item(item_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return public(conn, stock.lot(conn, current_user, item_id))


def _entry(conn, row, viewer: dict) -> dict:
    """One movement. What somebody else entered while stock was shared shows the amount, and nothing that tells who or what for."""
    used, mine = row["project_id"] is not None, row["project_owner_id"] == viewer["id"]
    hidden = used and not mine or row["actor_id"] not in (None, viewer["id"])
    project = conn.execute("SELECT id, name FROM project_sessions WHERE id=? AND user_id=?",
                           (row["project_id"], viewer["id"])).fetchone() if mine else None
    undone = conn.execute("SELECT 1 FROM stock_movements WHERE reverses=?", (row["id"],)).fetchone() is not None
    return {
        **{key: row[key] for key in ("id", "kind", "unit", "created_at", "reverses")},
        "change": show(row["delta"]), "on_hand_after": show(row["on_hand_after"]),
        "reason": "" if hidden else row["reason"], "note": "" if hidden else row["note"],
        "actor": None if hidden else row["actor_name"] or None,
        "price": stock.show_price(row["price_minor"]), "currency": row["price_currency"],
        "project_use": used, "project": dict(project) if project else None, "reversed": undone,
        "earlier": hidden, "can_reverse": (mine or not used) and not undone and row["kind"] != "reversal" and row["reason"] != "migration",
    }


def get_inventory_log(item_id: str, current_user: dict = Depends(get_current_user)):
    """Movements, newest first, and after them what the app before this one had written down."""
    with database() as conn:
        stock.lot(conn, current_user, item_id)
        rows = [_entry(conn, row, current_user) for row in conn.execute(
            "SELECT * FROM stock_movements WHERE item_id=? ORDER BY seq DESC", (item_id,)).fetchall()]
        for row in conn.execute(
                "SELECT l.*, p.user_id AS owner FROM inventory_log l LEFT JOIN project_sessions p ON p.id=l.session_id "
                "WHERE l.item_id=? ORDER BY l.created_at DESC, l.id", (item_id,)).fetchall():
            used = bool(row["session_id"] or row["recipe_id"] or row["reason"] == "project_start")
            hidden = used and row["owner"] != current_user["id"]
            rows.append({"id": row["id"], "kind": "legacy", "change": str(row["change"]), "created_at": row["created_at"],
                         "reason": "" if hidden else row["reason"], "note": "" if hidden else row["note"],
                         "project_use": used, "earlier": hidden, "can_reverse": False})
        return rows


# ── Creating and describing ──────────────────────────────────────────────────

def _details(conn, user: dict, data: dict, type: str) -> dict:
    values = {}
    for key, limit in TEXTS.items():
        if key in data:
            values[key] = _text("" if data[key] is None else data[key], key, limit, required=key == "name").strip()
    if "barcode" in values:
        kind = data.get("barcode_type") or ""
        found = barcodes.readings(values["barcode"], kind) if kind in ("", *barcodes.TYPES) else []
        if kind and not found:
            fail(400, "invalid_barcode", "These digits do not fit this type of barcode", field="barcode")
        # Other notes in this field are fine too, and eight digits can be two different codes: then nobody has said which.
        values["barcode_type"] = found[0].type if len(found) == 1 else ""
    for key, allowed in CHOICES.items():
        if key in data:
            if (data[key] or "") not in allowed:
                fail(400, "invalid_request", f"Unknown {key}")
            values[key] = data[key] or ""
    for key in MEASUREMENTS:
        if key in data:
            values[key] = stock.optional(data[key], key)
    if "price" in data or "currency" in data:
        values["price_minor"], values["price_currency"] = stock.parse_price(data.get("price"), data.get("currency"))
    if "yarn_id" in data or "yarn_colour_id" in data:
        yarn, colour = data.get("yarn_id") or None, data.get("yarn_colour_id") or None
        if yarn and not visibility.yarn(conn, user, yarn):
            fail(400, "yarn_not_found", "Yarn not found")
        if colour and not visibility.yarn_colour(conn, user, yarn, colour):
            fail(400, "colour_not_found", "This yarn does not have that colour")
        values["yarn_id"], values["yarn_colour_id"] = yarn, colour
    if type != "yarn" and (values.get("yarn_id") or values.get("weight_class")):
        fail(400, "invalid_request", "Only yarn has a yarn label")
    return values


def _check_unit(type: str, unit: str) -> None:
    if (type == "tool" and unit != "each") or (type == "yarn" and unit == "each"):
        fail(400, "invalid_request", "Tools are counted in pieces, and yarn in grams, metres or skeins")


def _request_id(body: dict) -> str:
    """Requests of the earlier version carry no ID. They still work, but each one counts."""
    return stock.operation_id(body) if "operation_id" in body else uuid.uuid4().hex


def create_inventory_item(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: type, unit, name, quantity (what is there now), operation_id and any detail."""
    _fields(body, DETAILS | {"type", "unit", "quantity", "operation_id"})
    type = body.get("type", "yarn")
    if type not in TYPES:
        fail(400, "invalid_request", "type must be yarn, tool or supply")
    unit = stock.parse_unit(body.get("unit") or ("skein" if type == "yarn" else "each"))
    _check_unit(type, unit)
    amount = body.get("quantity", "0")
    if isinstance(amount, int) and not isinstance(amount, bool):
        amount = str(amount)   # the earlier version sent whole numbers
    amount = stock.parse(amount, "quantity", unit=unit, zero=True)
    _text(body.get("name"), "name", TEXTS["name"], required=True)
    request_id = _request_id(body)
    link = links.wanted(body["product"]) if "product" in body else None
    with database(write=True) as conn:
        item_id = stock.new_id(conn, current_user, request_id)   # the same request finds the same lot again
        values = _details(conn, current_user, body, type)
        # A request from before these fields existed keeps its fingerprint.
        facts = [item for item in sorted(values.items()) if item[0] != "barcode_type" or body.get("barcode_type")]
        extra = [[key, body[key]] for key in ("picture", "product") if body.get(key)]
        if not stock.begin(conn, current_user, request_id, item_id, "create", type, unit, amount, facts, *extra):
            stamp = now()
            values = {"id": item_id, "owner_id": current_user["id"], "type": type, "unit": unit, "created_date": stamp, "updated_at": stamp, **values,
                      "picture": pictures.choose(conn, current_user, body.get("picture"))}
            conn.execute(f"INSERT INTO inventory_items ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                         tuple(values.values()))
            if amount:
                stock.move(conn, current_user, stock.lot(conn, current_user, item_id), "opening", amount, request_id)
            if link:
                links.save(conn, current_user, item_id, link)
        return public(conn, stock.lot(conn, current_user, item_id))


def update_inventory_item(item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Change the description. A quantity is refused here: it changes through movements only."""
    _fields(body, DETAILS | {"type", "unit", "version"})
    link = links.wanted(body["product"]) if "product" in body else None
    with database(write=True) as conn:
        row = stock.lot(conn, current_user, item_id)
        if body.get("type", row["type"]) != row["type"]:
            fail(400, "invalid_request", "The type of an item cannot be changed")
        if "version" in body and _integer(body["version"], "version", 1, 2**53) != row["version"]:
            fail(409, "stale", "This item was changed somewhere else", current=public(conn, row))
        values = _details(conn, current_user, body, row["type"])
        unit = stock.parse_unit(body.get("unit", row["unit"]))
        if unit != row["unit"]:
            _check_unit(row["type"], unit)
            if conn.execute("SELECT 1 FROM stock_movements WHERE item_id=?", (item_id,)).fetchone():
                fail(409, "unit_in_use", "This lot has a history in its unit. Add a new lot for another unit.")
            values["unit"] = unit
        if "picture" in body:
            values["picture"] = pictures.choose(conn, current_user, body["picture"], row["picture"])
        if "product" in body:
            links.save(conn, current_user, item_id, link)
            values.setdefault("picture", row["picture"])   # the link belongs to the lot, so this is a new version of it
        if values:
            conn.execute(f"UPDATE inventory_items SET {','.join(f'{key}=?' for key in values)}, version=version+1, updated_at=? "
                         "WHERE id=?", (*values.values(), now(), item_id))
        return public(conn, stock.lot(conn, current_user, item_id))


# ── Stock changes that belong to no project ──────────────────────────────────

def add_purchase(item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {"operation_id", "quantity", "price", "currency", "note"})
    request_id, note = stock.operation_id(body), _text(body.get("note", ""), "note", 2000)
    price = stock.parse_price(body.get("price"), body.get("currency"))
    with database(write=True) as conn:
        row = stock.lot(conn, current_user, item_id)
        amount = stock.parse(body.get("quantity"), "quantity", unit=row["unit"])
        if not stock.begin(conn, current_user, request_id, item_id, "purchase", amount, price, note):
            stock.move(conn, current_user, stock.lot(conn, current_user, item_id, usable=True), "purchase", amount, request_id,
                       note=note, price=price)
        return public(conn, stock.lot(conn, current_user, item_id))


def adjust_inventory(item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: change ("-1.5"), reason, note, operation_id. Refuses what is held for a project, and never stops at zero quietly."""
    _fields(body, {"operation_id", "change", "reason", "note", "recipe_id", "session_id"})
    if body.get("recipe_id") or body.get("session_id"):
        fail(400, "use_the_project", "Record what a project uses in that project")
    reason, note = _text(body.get("reason"), "reason", 200, required=True).strip(), _text(body.get("note") or "", "note", 2000)
    if reason == "migration":
        fail(400, "invalid_request", "This reason is reserved")
    change = body.get("change")
    if isinstance(change, int) and not isinstance(change, bool):
        change = str(change)   # the earlier version sent whole numbers
    request_id = _request_id(body)
    with database(write=True) as conn:
        delta = stock.parse(change, "change", unit=stock.lot(conn, current_user, item_id)["unit"], signed=True)
        if not stock.begin(conn, current_user, request_id, item_id, "adjustment", delta, reason, note):
            row = stock.lot(conn, current_user, item_id, usable=True)
            stock.refuse_below_holds(row, delta)
            stock.move(conn, current_user, row, "adjustment", delta, request_id, reason=reason, note=note)
        return public(conn, stock.lot(conn, current_user, item_id))


def reverse_movement(movement_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Undo one movement with a second one. What somebody else's project used while stock was shared stays as it is."""
    _fields(body, {"operation_id", "note"})
    request_id, note = stock.operation_id(body), _text(body.get("note", ""), "note", 2000)
    with database(write=True) as conn:
        entry = conn.execute(f"SELECT m.* FROM stock_movements m JOIN inventory_items i ON i.id=m.item_id WHERE m.id=? AND {in_stash('i')}",
                             (movement_id, current_user["id"])).fetchone()
        if not entry:
            fail(404, "movement_not_found", "Stock movement not found")
        if not stock.begin(conn, current_user, request_id, movement_id, "reversal", note):
            if entry["kind"] == "reversal" or entry["reason"] == "migration" or entry["project_owner_id"] not in (None, current_user["id"]):
                fail(409, "not_reversible", "This entry cannot be undone. Use a correction instead.")
            if conn.execute("SELECT 1 FROM stock_movements WHERE reverses=?", (movement_id,)).fetchone():
                fail(409, "already_reversed", "This entry was already undone")
            row = stock.lot(conn, current_user, entry["item_id"], usable=True)
            if entry["kind"] == "consumption" and stock.used_by(conn, entry["project_id"], entry["item_id"]) < -entry["delta"]:
                fail(409, "already_returned", "Some of this was already returned. Undo that return first.")
            stock.refuse_below_holds(row, -entry["delta"])
            stock.move(conn, current_user, row, "reversal", -entry["delta"], request_id, note=note, reverses=movement_id,
                       project=(entry["project_id"], entry["project_owner_id"]) if entry["project_id"] else None)
        return public(conn, stock.lot(conn, current_user, entry["item_id"]))


# ── Putting away ─────────────────────────────────────────────────────────────

def archive_item(item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: archived (true or false). Only an empty lot can be put away, and an empty lot is held by nobody."""
    _fields(body, {"archived"})
    if not isinstance(body.get("archived"), bool):
        fail(400, "invalid_request", "archived must be true or false")
    with database(write=True) as conn:
        row = stock.lot(conn, current_user, item_id)
        if body["archived"] and row["on_hand"]:
            fail(409, "stock_remaining", "There is still stock in this lot", **stock.levels(row))
        if body["archived"] != bool(row["archived_at"]):
            conn.execute("UPDATE inventory_items SET archived_at=?, version=version+1, updated_at=? WHERE id=?",
                         (now() if body["archived"] else None, now(), item_id))
        return public(conn, stock.lot(conn, current_user, item_id))


def review_item(item_id: str, current_user: dict = Depends(get_current_user)):
    """Somebody looked at a record from the earlier version and settled it."""
    with database(write=True) as conn:
        stock.lot(conn, current_user, item_id)
        conn.execute("UPDATE stock_legacy_issues SET reviewed_at=?, reviewed_by=? WHERE item_id=? AND reviewed_at IS NULL",
                     (now(), current_user["username"], item_id))
        return public(conn, stock.lot(conn, current_user, item_id))


def delete_inventory_item(item_id: str, current_user: dict = Depends(get_current_user)):
    """Only for an entry made by mistake. Anything with a history is archived instead."""
    with database(write=True) as conn:
        stock.lot(conn, current_user, item_id)
        for table in ("stock_movements", "inventory_log", "stock_reservations", "stock_legacy_issues"):
            if conn.execute(f"SELECT 1 FROM {table} WHERE item_id=?", (item_id,)).fetchone():
                fail(409, "item_has_history", "This item has a history. Archive it instead.")
        conn.execute("DELETE FROM inventory_items WHERE id=?", (item_id,))
    return {"message": "Deleted"}


# ── Finding something that could take its place ──────────────────────────────

def _near(a: int, b: int, percent: int) -> bool:
    return abs(a - b) * 100 <= max(a, b) * percent


def _compare(wanted, row) -> dict:
    checks = {}
    for key in ("weight_class", "fibre"):
        mine, other = wanted[key].strip().casefold(), row[key].strip().casefold()
        checks[key] = "missing" if not mine or not other else "same" if mine == other else "different"
    # Metres per 100 g say how thick a yarn is, whatever the size of the skein.
    if all(lot[key] for lot in (wanted, row) for key in ("skein_weight", "skein_length")):
        metres = [lot["skein_length"] * 100_000 // lot["skein_weight"] for lot in (wanted, row)]
        checks["length_per_weight"] = "same" if _near(*metres, 10) else "different"
    else:
        checks["length_per_weight"] = "missing"
    for key in ("gauge_stitches", "gauge_rows"):
        checks[key] = "missing" if not wanted[key] or not row[key] else "same" if _near(wanted[key], row[key], 5) else "different"
    return checks


def get_matches(item_id: str, current_user: dict = Depends(get_current_user)):
    """Yarn in the stash that its labels call similar: what agrees, what differs and what nobody recorded."""
    with database() as conn:
        wanted = stock.lot(conn, current_user, item_id)
        if wanted["type"] != "yarn":
            fail(400, "invalid_request", "Only yarn can be compared")
        found = []
        for row in conn.execute(f"{stock.LOT} WHERE {in_stash('i')} AND i.type='yarn' AND i.archived_at IS NULL AND i.id<>? AND b.on_hand > b.reserved",
                                (current_user["id"], item_id)).fetchall():
            checks = _compare(wanted, row)
            thickness = [checks[key] for key in ("weight_class", "length_per_weight", "gauge_stitches")]
            if "same" in thickness and "different" not in thickness:
                found.append({"item": public(conn, row), "checks": checks})
        count = lambda match, word: sum(value == word for value in match["checks"].values())
        found.sort(key=lambda match: (count(match, "different"), -count(match, "same"), match["item"]["name"], match["item"]["id"]))
        return {"matches": found[:50], "rules": {"length_per_weight_percent": 10, "gauge_percent": 5}}


# ── Totals for the statistics page ───────────────────────────────────────────

def stock_summary(conn, user: dict) -> dict:
    """Amounts per unit and exact values per currency. Nothing is converted, and old price texts are not guessed at."""
    totals, values, low, unpriced = dict.fromkeys(stock.UNITS, 0), {}, 0, 0
    for row in conn.execute(f"{stock.LOT} WHERE {in_stash('i')} AND i.archived_at IS NULL", (user["id"],)).fetchall():
        totals[row["unit"]] += row["on_hand"]
        # Prices are for one skein or piece.
        sold_as = stock.convert(row["on_hand"], row["unit"], "each" if row["unit"] == "each" else "skein", row)
        if row["type"] != "tool" and (not row["on_hand"] or (sold_as is not None and sold_as <= stock.SCALE)):
            low += 1
        if row["price_minor"] is not None and sold_as is not None:
            values[row["price_currency"]] = values.get(row["price_currency"], 0) + row["price_minor"] * sold_as / stock.SCALE
        elif row["on_hand"]:
            unpriced += 1
    return {
        "inventory_totals": {unit: show(total) for unit, total in totals.items() if total},
        "inventory_values": [{"currency": currency, "amount": stock.show_price(round(value))}
                             for currency, value in sorted(values.items())],
        "inventory_without_value": unpriced, "inventory_low_stock": low,
    }


# ── Export ───────────────────────────────────────────────────────────────────

def cell(value) -> str:
    """Text that a spreadsheet would take for a formula is marked as text."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.lstrip()[:1] in ("=", "+", "-", "@") or text[:1] in ("\t", "\r", "\n") else text


def as_csv(name: str, header, rows) -> Response:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows([cell(value) for value in row] for row in rows)
    return Response("﻿" + buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# Column name -> field. The names are part of the export: do not rename them.
STOCK_COLUMNS = {
    "id": "id", "type": "type", "category": "category", "name": "name", "brand": "brand", "colour": "colour",
    "catalogue_colour": "colour_name", "dye_lot": "dye_lot", "fibre": "fibre", "weight_class": "weight_class",
    "unit": "unit", "on_hand": "on_hand", "reserved": "reserved", "available": "available",
    "skein_weight_g": "skein_weight", "skein_length_m": "skein_length", "gauge_stitches_per_10cm": "gauge_stitches",
    "gauge_rows_per_10cm": "gauge_rows", "hook_size_mm": "hook_size", "hook_type": "hook_type", "location": "location",
    "barcode": "barcode", "price_per_skein_or_piece": "price", "currency": "currency", "old_price_text": "purchase_price",
    "purchase_date": "purchase_date", "notes": "notes", "archived_at": "archived_at", "barcode_type": "barcode_type",
}
# What the shop's page said when it was read. Its price is not what was paid.
PAGE_COLUMNS = {"product_url": "url", "product_page_variant": "variant", "product_page_price": "price", "product_page_currency": "currency",
                "product_page_read_at": "read_at"}


def _page_cells(item: dict) -> list:
    product = item["product"] or {}
    return [{**product.get("page", {}), **product}.get(key) for key in PAGE_COLUMNS.values()]


def export_inventory(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        items = [public(conn, row) for row in conn.execute(
            f"{stock.LOT} WHERE {in_stash('i')} ORDER BY i.type, i.name, i.id", (current_user["id"],)).fetchall()]
    return as_csv("stitch-studio-stock.csv", [*STOCK_COLUMNS, *PAGE_COLUMNS],
                  ([item[key] for key in STOCK_COLUMNS.values()] + _page_cells(item) for item in items))
