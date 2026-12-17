"""Stock rules for every route that can change a quantity.

Quantities travel as decimal strings and are stored as whole thousandths of the
lot's own unit. Every change is one transaction with the write lock taken first,
so what it reads cannot go stale, and carries an operation ID, so a request that
is sent again after a lost answer changes nothing. The limits themselves are
CHECKs and triggers in db/versions/v0002_stock.sql; the code here only explains
them before the database has to refuse.
"""
import hashlib
import json
import re
import uuid
from fractions import Fraction

from app.core.visibility import in_stash
from app.projects.revisions import fail, now
from app.projects.service import _identifier

SCALE = 1000
MAX_QUANTITY = 1_000_000 * SCALE
UNITS = ("g", "m", "skein", "each")
CURRENCIES = ("NOK", "USD", "GBP", "HUF", "EUR")   # the ones a person can choose; all have two decimals
_DECIMAL = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,3})?")
_MONEY = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,2})?")


# ── Numbers ──────────────────────────────────────────────────────────────────

def parse(value, name: str, *, unit: str = "", signed: bool = False, zero: bool = False) -> int:
    """A decimal string as whole thousandths. Never rounds: what does not fit is refused."""
    text, negative = value, False
    if signed and isinstance(text, str) and text[:1] in ("-", "+"):
        text, negative = text[1:], text[0] == "-"
    if not isinstance(text, str) or not _DECIMAL.fullmatch(text):
        fail(400, "invalid_quantity", f"{name} must be a number written as text, with at most three decimals", field=name)
    whole, _, rest = text.partition(".")
    amount = int(whole) * SCALE + int(rest.ljust(3, "0"))
    if amount > MAX_QUANTITY or (amount == 0 and not zero):
        fail(400, "invalid_quantity", f"{name} must be {'from' if zero else 'above'} 0 to {MAX_QUANTITY // SCALE}", field=name)
    if unit == "each" and amount % SCALE:
        fail(400, "whole_pieces", f"{name} counts whole pieces", field=name)
    return -amount if negative else amount


def optional(value, name: str, unit: str = "") -> int | None:
    return None if value in (None, "") else parse(value, name, unit=unit)


def show(amount: int | None) -> str | None:
    if amount is None:
        return None
    whole, rest = divmod(abs(amount), SCALE)
    text = f"{whole}.{rest:03d}".rstrip("0").rstrip(".")
    return f"-{text}" if amount < 0 else text


def parse_unit(value) -> str:
    if value not in UNITS:
        fail(400, "invalid_request", "unit must be g, m, skein or each")
    return value


def parse_price(price, currency) -> tuple[int | None, str]:
    """An exact price, or nothing. A price without a currency means nothing, so it is refused."""
    if price in (None, ""):
        return None, ""
    if not isinstance(price, str) or not _MONEY.fullmatch(price):
        fail(400, "invalid_price", "price must be an amount written as text, with at most two decimals", field="price")
    if currency not in CURRENCIES:
        fail(400, "invalid_price", f"currency must be one of {', '.join(CURRENCIES)}", field="currency")
    whole, _, rest = price.partition(".")
    return int(whole) * 100 + int(rest.ljust(2, "0")), currency


def show_price(minor: int | None) -> str | None:
    return None if minor is None else f"{minor // 100}.{minor % 100:02d}"


def convert(amount: int, unit: str, target: str, lot) -> Fraction | None:
    """Exact, and only with the measurements recorded on this lot. None when they are missing."""
    if unit == target:
        return Fraction(amount)
    per_skein = {"skein": SCALE, "g": lot["skein_weight"], "m": lot["skein_length"]}
    if not per_skein.get(unit) or not per_skein.get(target):
        return None
    return Fraction(amount * per_skein[target], per_skein[unit])


def round_up(amount: Fraction, unit: str) -> int:
    """Towards more: a shortage must not become smaller on paper."""
    step = SCALE if unit == "each" else 1
    return int(-(-amount // step) * step)


# ── Requests that count once ─────────────────────────────────────────────────

def operation_id(data: dict) -> str:
    return _identifier(data.get("operation_id"), "operation_id")


def _key(user: dict, request_id: str) -> str:
    """Requests are counted per person. Somebody else's with the same ID is another one, and nobody hears of it."""
    return f"{user['id']}/{request_id}"


def _carried_out(conn, user: dict, request_id: str):
    """Before version 8 the ID alone was the key."""
    return conn.execute("SELECT * FROM stock_operations WHERE operation_id IN (?,?) AND actor_id=?",
                        (_key(user, request_id), request_id, user["id"])).fetchone()


def new_id(conn, user: dict, request_id: str) -> str:
    """The same request makes the same record."""
    known = _carried_out(conn, user, request_id)
    name = request_id if known and known["operation_id"] == request_id else _key(user, request_id)
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"stitch-studio:stock:{name}"))


def begin(conn, user: dict, request_id: str, subject: str, *facts) -> bool:
    """True when this request was already carried out. Another request under the same ID is refused."""
    fingerprint = hashlib.sha256(json.dumps([subject, *facts], ensure_ascii=False).encode()).hexdigest()
    if known := _carried_out(conn, user, request_id):
        if known["fingerprint"] != fingerprint:
            fail(409, "operation_reused", "This operation ID was already used for something else")
        return True
    conn.execute("INSERT INTO stock_operations (operation_id, actor_id, fingerprint, subject_id, created_at) VALUES (?,?,?,?,?)",
                 (_key(user, request_id), user["id"], fingerprint, subject, now()))
    return False


# ── Lots and their balance ───────────────────────────────────────────────────

LOT = ("SELECT i.*, b.on_hand, b.reserved, b.on_hand - b.reserved AS free "
       "FROM inventory_items i JOIN stock_balances b ON b.item_id=i.id")


def lot(conn, user: dict, item_id: str, *, usable: bool = False):
    row = conn.execute(f"{LOT} WHERE i.id=? AND {in_stash('i')}", (item_id, user["id"])).fetchone()
    if not row:
        fail(404, "item_not_found", "Item not found")
    if usable and row["archived_at"]:
        fail(409, "item_archived", "This item is archived. Bring it back first.")
    return row


def is_reusable(row) -> bool:
    """Hooks and other tools are lent to a project and come back."""
    return row["type"] == "tool"


def levels(row) -> dict:
    return {"on_hand": show(row["on_hand"]), "reserved": show(row["reserved"]), "available": show(row["free"]), "unit": row["unit"]}


def move(conn, user: dict, row, kind: str, delta: int, request_id: str, *, reason="", note="", price=(None, ""),
         project=None, from_hold=0, reverses=None) -> str:
    """Append one movement. `row` is the lot, read under the same lock."""
    after = row["on_hand"] + delta
    if after > MAX_QUANTITY:
        fail(409, "too_much_stock", f"A lot holds at most {MAX_QUANTITY // SCALE}", **levels(row))
    movement = str(uuid.uuid4())
    project_id, owner_id = project or (None, None)
    conn.execute(
        "INSERT INTO stock_movements (id, item_id, kind, delta, unit, from_hold, on_hand_after, reason, note, price_minor, "
        "price_currency, project_id, project_owner_id, reverses, actor_id, actor_name, operation_id, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (movement, row["id"], kind, delta, row["unit"], from_hold, after, reason, note, *price,
         project_id, owner_id, reverses, user["id"], user["username"], _key(user, request_id), now()))
    return movement


def refuse_below_holds(row, delta: int) -> None:
    if row["on_hand"] + delta < row["reserved"]:
        fail(409, "not_enough_stock", "That is more than the stock that is not held for projects", **levels(row))


def used_by(conn, project_id: str, item_id: str) -> int:
    """What a project took from a lot and did not give back."""
    return -conn.execute("SELECT COALESCE(SUM(delta), 0) FROM stock_movements WHERE project_id=? AND item_id=?",
                         (project_id, item_id)).fetchone()[0]
