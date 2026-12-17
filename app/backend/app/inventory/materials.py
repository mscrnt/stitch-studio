"""What one project holds, has used and still needs. Owner-only, like everything else of a project.

Holding something takes it out of what others can plan with, and changes no
stock. Using it does. Both are measured per lot: two dye lots are never added up.

A project uses its person's own stock. Older ones can have used lots that are somebody
else's by now, or that still wait for an owner. Those are named nowhere, only their amounts.
"""
from fractions import Fraction

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.visibility import in_stash
from app.inventory import stock
from app.inventory.service import as_csv, public
from app.inventory.stock import SCALE, fail, now, show
from app.projects.service import ENDED_STATUSES, _fields, _integer, _own, _text, database

BASES = ("estimated", "measured", "unknown")


# ── Reading ──────────────────────────────────────────────────────────────────

def _held(conn, project_id: str, item_id: str) -> int:
    row = conn.execute("SELECT quantity FROM stock_reservations WHERE project_id=? AND item_id=?", (project_id, item_id)).fetchone()
    return row["quantity"] if row else 0


def _own_lots(conn, user: dict, item_ids) -> dict:
    """The lots among these that the person has, by id."""
    ids = [item_id for item_id in item_ids if item_id]
    return {row["id"]: row for row in conn.execute(
        f"{stock.LOT} WHERE {in_stash('i')} AND i.id IN ({','.join('?' * len(ids))})", (user["id"], *ids))}


def _needs(conn, project_id: str, user: dict) -> list[dict]:
    """Needs in the order they were written. Two needs for one lot share it: the first one is served first."""
    left, result = {}, []
    needs = conn.execute("SELECT * FROM project_material_needs WHERE project_id=? ORDER BY created_at, id", (project_id,)).fetchall()
    lots = _own_lots(conn, user, [need["item_id"] for need in needs])
    for need in needs:
        shortage = suggestion = None
        row = lots.get(need["item_id"])
        problem = "no_lot" if not row else "unknown_quantity" if need["quantity"] is None else None
        if not problem:
            wanted = stock.convert(need["quantity"], need["unit"], row["unit"], row)
            if wanted is None:
                problem = "no_measurements"
            else:
                covered = left.setdefault(row["id"], Fraction(
                    row["free"] + _held(conn, project_id, row["id"]) + stock.used_by(conn, project_id, row["id"])))
                missing = max(Fraction(0), wanted - covered)
                left[row["id"]] = covered - (wanted - missing)
                shortage = show(stock.round_up(stock.convert(missing, row["unit"], need["unit"], row), need["unit"]))
                if missing:   # shops sell whole skeins
                    step = SCALE if row["unit"] in ("skein", "each") else 1
                    suggestion = {"quantity": show(int(-(-missing // step) * step)), "unit": row["unit"]}
        result.append({**{key: need[key] for key in ("id", "name", "unit", "basis", "note", "version")}, "item_id": row["id"] if row else None,
                       "quantity": show(need["quantity"]), "shortage": shortage, "to_buy": suggestion, "problem": problem})
    return result


def _state(conn, project_id: str, user: dict) -> dict:
    project = _own(conn, project_id, user)
    ids = [row[0] for row in conn.execute(
        "SELECT item_id FROM stock_reservations WHERE project_id=? UNION SELECT item_id FROM stock_movements WHERE project_id=?",
        (project_id, project_id))]
    own, lots, earlier = _own_lots(conn, user, ids), [], {}
    for item_id in sorted(set(ids) - set(own)):
        unit = conn.execute("SELECT unit FROM inventory_items WHERE id=?", (item_id,)).fetchone()[0]
        held, used = earlier.get(unit, (0, 0))
        earlier[unit] = held + _held(conn, project_id, item_id), used + stock.used_by(conn, project_id, item_id)
    for row in sorted(own.values(), key=lambda row: (row["type"] != "yarn", row["name"], row["id"])):
        lots.append({"item": public(conn, row), "reserved": show(_held(conn, project_id, row["id"])),
                     "used": show(stock.used_by(conn, project_id, row["id"]))})
    return {"project_id": project_id, "ended": project["status"] in ENDED_STATUSES, "lots": lots, "needs": _needs(conn, project_id, user),
            "earlier": [{"unit": unit, "reserved": show(held), "used": show(used)} for unit, (held, used) in sorted(earlier.items()) if held or used]}


def get_materials(project_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return _state(conn, project_id, current_user)


# ── Holding, using and giving back ───────────────────────────────────────────

def reserve(project_id: str, item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: quantity (what the project holds afterwards, "0" for nothing), expected (what it holds now), operation_id."""
    _fields(body, {"operation_id", "quantity", "expected"})
    request_id = stock.operation_id(body)
    with database(write=True) as conn:
        project, row = _own(conn, project_id, current_user), stock.lot(conn, current_user, item_id)
        wanted = stock.parse(body.get("quantity"), "quantity", unit=row["unit"], zero=True)
        expected = stock.parse(body.get("expected"), "expected", unit=row["unit"], zero=True)
        if not stock.begin(conn, current_user, request_id, project_id, "reserve", item_id, wanted, expected):
            held = _held(conn, project_id, item_id)
            if held != expected:
                fail(409, "stale", "This project's hold was changed somewhere else", reserved=show(held), **_free(row))
            if wanted and project["status"] in ENDED_STATUSES:
                fail(409, "project_ended", "Reopen this project before holding material for it")
            if wanted > held:
                stock.lot(conn, current_user, item_id, usable=True)
            if wanted - held > row["free"]:
                fail(409, "not_enough_stock", "There is not that much available", **stock.levels(row))
            if not wanted:
                conn.execute("DELETE FROM stock_reservations WHERE project_id=? AND item_id=?", (project_id, item_id))
            elif wanted != held:
                conn.execute("INSERT INTO stock_reservations (project_id, item_id, quantity, updated_at) VALUES (?,?,?,?) "
                             "ON CONFLICT (project_id, item_id) DO UPDATE SET quantity=excluded.quantity, updated_at=excluded.updated_at",
                             (project_id, item_id, wanted, now()))
        return _state(conn, project_id, current_user)


def _free(row) -> dict:
    return {"available": show(row["free"]), "unit": row["unit"]}


def use(project_id: str, item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: quantity, beyond_reservation (how much of it was not held), note, operation_id.

    The hold is used first. Whatever goes beyond it must be named exactly, so that a hold
    released in the meantime, for example by finishing the project, is noticed.
    """
    _fields(body, {"operation_id", "quantity", "beyond_reservation", "note"})
    request_id, note = stock.operation_id(body), _text(body.get("note", ""), "note", 2000)
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        row = stock.lot(conn, current_user, item_id)
        amount = stock.parse(body.get("quantity"), "quantity", unit=row["unit"])
        confirmed = stock.parse(body.get("beyond_reservation", "0"), "beyond_reservation", unit=row["unit"], zero=True)
        if not stock.begin(conn, current_user, request_id, project_id, "use", item_id, amount, confirmed, note):
            if stock.is_reusable(row):
                fail(409, "reusable", "Tools are lent to a project and released again, not used up")
            held = _held(conn, project_id, item_id)
            from_hold = min(held, amount)
            beyond = amount - from_hold
            if beyond > row["free"]:
                fail(409, "not_enough_stock", "There is not that much available", reserved_here=show(held), **stock.levels(row))
            if beyond != confirmed:
                fail(409, "confirm_beyond_reservation", "Part of this is not held for the project. Confirm how much.",
                     beyond_reservation=show(beyond), reserved_here=show(held), **_free(row))
            if from_hold == held:
                conn.execute("DELETE FROM stock_reservations WHERE project_id=? AND item_id=?", (project_id, item_id))
            else:
                conn.execute("UPDATE stock_reservations SET quantity=quantity-?, updated_at=? WHERE project_id=? AND item_id=?",
                             (from_hold, now(), project_id, item_id))
            stock.move(conn, current_user, row, "consumption", -amount, request_id, note=note, from_hold=from_hold,
                       project=(project_id, current_user["id"]))
        return _state(conn, project_id, current_user)


def give_back(project_id: str, item_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: quantity, note, operation_id. At most what the project used; it goes back to the free stock."""
    _fields(body, {"operation_id", "quantity", "note"})
    request_id, note = stock.operation_id(body), _text(body.get("note", ""), "note", 2000)
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        row = stock.lot(conn, current_user, item_id)
        amount = stock.parse(body.get("quantity"), "quantity", unit=row["unit"])
        if not stock.begin(conn, current_user, request_id, project_id, "return", item_id, amount, note):
            stock.lot(conn, current_user, item_id, usable=True)
            used = stock.used_by(conn, project_id, item_id)
            if amount > used:
                fail(409, "more_than_used", "That is more than this project used", used=show(used), unit=row["unit"])
            stock.move(conn, current_user, row, "return", amount, request_id, note=note, project=(project_id, current_user["id"]))
        return _state(conn, project_id, current_user)


# ── What the project is expected to need ─────────────────────────────────────

def read_amount(data: dict) -> dict:
    """A quantity with its unit and where it comes from. No quantity means unknown, never zero."""
    unit, basis = stock.parse_unit(data.get("unit")), data.get("basis", "estimated")
    quantity = stock.optional(data.get("quantity"), "quantity", unit)
    if basis not in BASES or (quantity is None) != (basis == "unknown"):
        fail(400, "invalid_request", "basis must be estimated or measured, or unknown when there is no quantity")
    return {"quantity": quantity, "unit": unit, "basis": basis}


def _need(conn, user: dict, body: dict) -> dict:
    if body.get("item_id"):
        stock.lot(conn, user, body["item_id"])
    return {"name": _text(body.get("name"), "name", 200, required=True).strip(), **read_amount(body),
            "item_id": body.get("item_id") or None, "note": _text(body.get("note", ""), "note", 2000)}


def add_need(project_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {"operation_id", "name", "quantity", "unit", "basis", "item_id", "note"})
    request_id = stock.operation_id(body)
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        values = _need(conn, current_user, body)
        if not stock.begin(conn, current_user, request_id, project_id, "need", *values.values()):
            conn.execute("INSERT INTO project_material_needs (id, project_id, name, quantity, unit, basis, item_id, note, created_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (stock.new_id(conn, current_user, request_id), project_id, *values.values(), now()))
        return _state(conn, project_id, current_user)


def update_need(project_id: str, need_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    _fields(body, {"version", "name", "quantity", "unit", "basis", "item_id", "note"})
    version = _integer(body.get("version"), "version", 1, 2**53)
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        row = conn.execute("SELECT * FROM project_material_needs WHERE id=? AND project_id=?", (need_id, project_id)).fetchone()
        if not row:
            fail(404, "need_not_found", "This need is no longer in the list")
        values = _need(conn, current_user, body)
        if not values["item_id"] and row["item_id"] and not _own_lots(conn, current_user, [row["item_id"]]):
            values["item_id"] = row["item_id"]   # nobody was shown that it names a lot, so nobody took it away
        if any(row[key] != value for key, value in values.items()):
            if version != row["version"]:
                fail(409, "stale", "This was changed somewhere else", current=_state(conn, project_id, current_user))
            conn.execute(f"UPDATE project_material_needs SET {','.join(f'{key}=?' for key in values)}, version=version+1 WHERE id=?",
                         (*values.values(), need_id))
        return _state(conn, project_id, current_user)


def delete_need(project_id: str, need_id: str, current_user: dict = Depends(get_current_user)):
    with database(write=True) as conn:
        _own(conn, project_id, current_user)
        conn.execute("DELETE FROM project_material_needs WHERE id=? AND project_id=?", (need_id, project_id))
        return _state(conn, project_id, current_user)


def export_materials(project_id: str, current_user: dict = Depends(get_current_user)):
    """The owner's own list. Lots and needs are separate rows, told apart by the first column."""
    with database() as conn:
        name, state = _own(conn, project_id, current_user)["name"], _state(conn, project_id, current_user)
        lots = {row["item"]["id"]: row["item"] for row in state["lots"]}
        for need in state["needs"]:
            if need["item_id"] and need["item_id"] not in lots:
                lots[need["item_id"]] = public(conn, stock.lot(conn, current_user, need["item_id"]))
    described = lambda item: [item["id"], item["name"], item["brand"], item["colour"] or item["colour_name"], item["dye_lot"]] \
        if item else [""] * 5
    rows = [["lot", name, *described(row["item"]), "", row["item"]["unit"], row["reserved"], row["used"], "", "", "", ""]
            for row in state["lots"]]
    rows += [["need", name, *described(lots.get(need["item_id"])), need["name"], need["unit"], "", "", need["quantity"],
              need["basis"], need["shortage"], need["note"]] for need in state["needs"]]
    rows += [["earlier", name, *[""] * 5, "", item["unit"], item["reserved"], item["used"], "", "", "", ""] for item in state["earlier"]]
    return as_csv("stitch-studio-project-materials.csv", (
        "row", "project", "lot_id", "lot", "brand", "colour", "dye_lot", "need", "unit", "reserved", "used",
        "needed", "basis", "shortage", "note"), rows)
