"""A person's own shopping list.

Writing something down or ticking it off changes no stock. Recording a receipt
does, once per entry.
"""
from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core.visibility import in_stash
from app.inventory import stock
from app.inventory.materials import read_amount
from app.inventory.service import as_csv, public
from app.inventory.stock import fail, now, show
from app.projects.service import _fields, _integer, _own, _text, database


def _entry(conn, row, viewer: dict) -> dict:
    project = conn.execute("SELECT id, name FROM project_sessions WHERE id=? AND user_id=?", (row["project_id"], viewer["id"])).fetchone()
    receipt = _receipt(conn, row["id"])
    item = conn.execute(f"SELECT i.id, i.name, i.colour, i.dye_lot, i.unit, i.archived_at FROM inventory_items i WHERE i.id=? AND {in_stash('i')}",
                        (row["item_id"], viewer["id"])).fetchone()
    return {
        **{key: row[key] for key in ("id", "name", "unit", "basis", "note", "version", "created_at")},
        "quantity": show(row["quantity"]), "checked": bool(row["checked"]),
        "item": dict(item) if item else None, "project": dict(project) if project else None,
        "received": {"movement_id": receipt["id"], "quantity": show(receipt["delta"]), "unit": receipt["unit"],
                     "at": receipt["created_at"]} if receipt else None,
    }


def _receipt(conn, entry_id: str):
    """The receipt that counts: a reversed one does not."""
    return conn.execute("""SELECT m.* FROM shopping_receipts r JOIN stock_movements m ON m.id=r.movement_id
                           WHERE r.shopping_id=? AND NOT EXISTS (SELECT 1 FROM stock_movements u WHERE u.reverses=m.id)""",
                        (entry_id,)).fetchone()


def _find(conn, user: dict, entry_id: str):
    row = conn.execute(f"SELECT s.* FROM shopping_items s WHERE s.id=? AND {in_stash('s')}", (entry_id, user["id"])).fetchone()
    if not row:
        fail(404, "entry_not_found", "This entry is no longer on the list")
    return row


def _list(conn, viewer: dict) -> dict:
    return {"entries": [_entry(conn, row, viewer) for row in conn.execute(
        f"SELECT s.* FROM shopping_items s WHERE {in_stash('s')} ORDER BY s.checked, s.created_at DESC, s.id", (viewer["id"],)).fetchall()]}


def _values(conn, user: dict, body: dict) -> dict:
    if body.get("item_id"):
        stock.lot(conn, user, body["item_id"])
    return {"name": _text(body.get("name"), "name", 200, required=True).strip(), **read_amount(body),
            "note": _text(body.get("note", ""), "note", 2000), "item_id": body.get("item_id") or None}


def list_shopping(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return _list(conn, current_user)


def add_entry(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: name, quantity, unit, basis, note, item_id, project_id (an own project), operation_id."""
    _fields(body, {"operation_id", "name", "quantity", "unit", "basis", "note", "item_id", "project_id"})
    request_id = stock.operation_id(body)
    project_id = body.get("project_id") or None
    with database(write=True) as conn:
        entry_id = stock.new_id(conn, current_user, request_id)
        if project_id:
            _own(conn, project_id, current_user)
        values = _values(conn, current_user, body)
        if not stock.begin(conn, current_user, request_id, entry_id, "shopping", *values.values(), project_id):
            stamp = now()
            values |= {"id": entry_id, "owner_id": current_user["id"], "project_id": project_id, "added_by": current_user["username"],
                       "created_at": stamp, "updated_at": stamp}
            conn.execute(f"INSERT INTO shopping_items ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                         tuple(values.values()))
        return _list(conn, current_user)


def update_entry(entry_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """The whole entry. The project it was written for cannot be changed."""
    _fields(body, {"version", "name", "quantity", "unit", "basis", "note", "item_id", "checked"})
    version = _integer(body.get("version"), "version", 1, 2**53)
    if not isinstance(body.get("checked"), bool):
        fail(400, "invalid_request", "checked must be true or false")
    with database(write=True) as conn:
        row = _find(conn, current_user, entry_id)
        values = {**_values(conn, current_user, body), "checked": int(body["checked"])}
        if any(row[key] != value for key, value in values.items()):
            if version != row["version"]:
                fail(409, "stale", "This entry was changed somewhere else", current=_entry(conn, row, current_user))
            conn.execute(f"UPDATE shopping_items SET {','.join(f'{key}=?' for key in values)}, version=version+1, updated_at=? WHERE id=?",
                         (*values.values(), now(), entry_id))
        return _list(conn, current_user)


def delete_entry(entry_id: str, current_user: dict = Depends(get_current_user)):
    """Take it off the list. Stock that was received stays."""
    with database(write=True) as conn:
        conn.execute("DELETE FROM shopping_items WHERE id=? AND owner_id=?", (entry_id, current_user["id"]))
        return _list(conn, current_user)


def receive(entry_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: item_id (the lot it goes to), quantity in that lot's unit, price, currency, note, operation_id."""
    _fields(body, {"operation_id", "item_id", "quantity", "price", "currency", "note"})
    request_id, note = stock.operation_id(body), _text(body.get("note", ""), "note", 2000)
    item_id = _text(body.get("item_id"), "item_id", 64, required=True)
    price = stock.parse_price(body.get("price"), body.get("currency"))
    with database(write=True) as conn:
        _find(conn, current_user, entry_id)
        row = stock.lot(conn, current_user, item_id)
        amount = stock.parse(body.get("quantity"), "quantity", unit=row["unit"])
        if not stock.begin(conn, current_user, request_id, entry_id, "receipt", item_id, amount, price, note):
            if _receipt(conn, entry_id):
                fail(409, "already_received", "This entry was already received",
                     current=_entry(conn, _find(conn, current_user, entry_id), current_user))
            stock.lot(conn, current_user, item_id, usable=True)
            movement = stock.move(conn, current_user, row, "purchase", amount, request_id, note=note, price=price)
            conn.execute("INSERT INTO shopping_receipts (movement_id, shopping_id) VALUES (?,?)", (movement, entry_id))
            conn.execute("UPDATE shopping_items SET checked=1, item_id=?, version=version+1, updated_at=? WHERE id=?",
                         (item_id, now(), entry_id))
        return {**_list(conn, current_user), "item": public(conn, stock.lot(conn, current_user, item_id))}


def export_shopping(current_user: dict = Depends(get_current_user)):
    """Without projects: a shopping list is for taking along, also by somebody else."""
    with database() as conn:
        entries = _list(conn, current_user)["entries"]
    return as_csv("stitch-studio-shopping.csv", (
        "id", "name", "quantity", "unit", "basis", "checked", "received", "received_unit", "lot", "note", "created_at"), (
        [entry["id"], entry["name"], entry["quantity"], entry["unit"], entry["basis"], "yes" if entry["checked"] else "no",
         *([entry["received"]["quantity"], entry["received"]["unit"]] if entry["received"] else ["", ""]),
         entry["item"]["name"] if entry["item"] else "", entry["note"], entry["created_at"]]
        for entry in entries))
