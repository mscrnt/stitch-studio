"""Finding a lot by its barcode, and reading a shop's page or a picture before anything is saved.

Nothing here changes stock. What was read waits in a private draft; a lot takes over
what its owner confirmed when it is saved through service.py.
"""
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone

from anyio import from_thread
from fastapi import Body, Depends, File, UploadFile
from fastapi.responses import FileResponse

from app.auth.service import get_current_user
from app.catalog import service as product_catalog
from app.core import outbound, webdata
from app.core.visibility import in_stash
from app.inventory import barcodes, links, pictures, productpage, stock
from app.inventory.service import public
from app.inventory.stock import fail, now
from app.projects.service import _fields, _integer, _text, database

PAGE_TYPES = ("text/html", "application/xhtml+xml")
PICTURE_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_PAGE = 5 * 1024 * 1024
PER_MINUTE = 10
_slots = threading.BoundedSemaphore(3)   # a page is parsed in memory, and this may be a very small computer


def fetch(address: str, types: tuple[str, ...], limit: int) -> outbound.Answer:
    if not _slots.acquire(timeout=5):
        fail(429, "too_many", "Other pages are being read. Try again in a moment.")
    try:
        return from_thread.run(outbound.fetch, address, types, limit)
    finally:
        _slots.release()


# ── Barcodes ─────────────────────────────────────────────────────────────────

def same_barcode(conn, user: dict, numbers: set[str]) -> list[str]:
    """The person's lots whose barcode is one of these products, however it was written down. Lots in use come first."""
    return [row["id"] for row in conn.execute(
        f"SELECT i.id, i.barcode, i.barcode_type FROM inventory_items i WHERE {in_stash('i')} AND i.barcode <> '' "
        "ORDER BY i.archived_at IS NOT NULL, i.created_date DESC, i.id", (user["id"],))
        if numbers & {reading.number for reading in barcodes.readings(row["barcode"], row["barcode_type"])}]


def find_barcode(barcode: str = "", type: str = "", current_user: dict = Depends(get_current_user)):
    found = barcodes.readings(barcode[:40], type) if type in ("", *barcodes.TYPES) else []
    if not found:
        fail(400, "invalid_barcode", "These digits are not an EAN or UPC number")
    with database() as conn:
        # One's own lots first; then the catalog's approved description, a suggestion that is never another person's lot.
        return {"readings": [{"type": reading.type, "digits": reading.digits} for reading in found],
                "matches": [public(conn, stock.lot(conn, current_user, item_id)) for item_id in same_barcode(conn, current_user, {reading.number for reading in found})],
                **product_catalog.lookup(conn, current_user, found)}


# ── Reading a shop's page ────────────────────────────────────────────────────

def _add_draft(conn, user: dict, url: str = "", page: dict | None = None, names: dict | None = None) -> str:
    draft_id = uuid.uuid4().hex
    conn.execute("INSERT INTO product_drafts (id, user_id, url, page_json, pictures_json, created_at) VALUES (?,?,?,?,?,?)",
                 (draft_id, user["id"], url, json.dumps(page or {}, ensure_ascii=False), json.dumps(names or {}), now()))
    return draft_id


def read_page(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: url. The answer says what the page states, or why it could not be read. The link can be kept either way."""
    _fields(body, {"url"})
    asked = _text(body.get("url"), "url", outbound.LONGEST_URL, required=True).strip()
    with database() as conn:
        minute = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        if conn.execute("SELECT COUNT(*) FROM product_drafts WHERE user_id=? AND url<>'' AND created_at > ?",
                        (current_user["id"], minute)).fetchone()[0] >= PER_MINUTE:
            fail(429, "too_many", "Too many pages in one minute. Wait a moment.")
    try:
        site = outbound.web_address(asked).host.removeprefix("www.")
        page = {"site": site, "read_at": now(), "outcome": "unavailable", "choices": [], "chosen": None}
        answer = fetch(asked, PAGE_TYPES, MAX_PAGE)
        page = (productpage.read(answer.body, answer.url, asked, answer.charset) if answer.status == 200
                else {**page, "outcome": webdata.refused(answer.status)})
    except outbound.OutboundError as exc:
        if exc.code in ("invalid_url", "not_allowed"):
            fail(400, exc.code, str(exc) if exc.code == "invalid_url" else "This address is not allowed")
        page["outcome"] = "unavailable" if exc.code == "unavailable" else "nothing"
    pictures.clean_up()
    with database(write=True) as conn:
        numbers = {reading.number for choice in page["choices"] if choice.get("barcode")
                   for reading in barcodes.readings(choice["barcode"], choice["barcode_type"])}
        linked = [row[0] for row in conn.execute(
            f"SELECT l.item_id FROM product_links l JOIN inventory_items i ON i.id=l.item_id WHERE l.url=? AND {in_stash('i')} ORDER BY l.item_id",
            (asked, current_user["id"]))]
        known = list(dict.fromkeys([*same_barcode(conn, current_user, numbers), *linked]))[:20]
        return {**page, "draft_id": _add_draft(conn, current_user, asked, page), "asked": asked,
                "matches": [public(conn, stock.lot(conn, current_user, item_id)) for item_id in known]}


def read_picture(draft_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: choice. Copies the shop's picture of this choice here, so that no browser ever asks the shop for it."""
    _fields(body, {"choice"})
    with database() as conn:
        row = links.draft(conn, current_user, draft_id)
    page, names = json.loads(row["page_json"]), json.loads(row["pictures_json"])
    choice = _integer(body.get("choice"), "choice", 0, max(0, len(page.get("choices", [])) - 1))
    address = page["choices"][choice].get("image_url") if page.get("choices") else None
    if not address:
        fail(404, "no_picture", "The page names no picture")
    if address not in names:
        try:
            answer = fetch(address, PICTURE_TYPES, pictures.MAX_BYTES)
            if answer.status != 200:
                raise ValueError
            names[address] = pictures.store(answer.body)
        except (outbound.OutboundError, ValueError):
            fail(422, "picture_unavailable", "The shop's picture could not be copied")
        with database(write=True) as conn:
            fresh = json.loads(links.draft(conn, current_user, draft_id)["pictures_json"])
            conn.execute("UPDATE product_drafts SET pictures_json=? WHERE id=?", (json.dumps({**fresh, address: names[address]}), draft_id))
    return {"picture": names[address]}


def keep_picture(user: dict, data: bytes) -> str:
    try:
        name = pictures.store(data)
    except ValueError:
        fail(400, "invalid_picture", "This picture cannot be read. Use a JPEG, PNG or WebP file.")
    pictures.clean_up()
    with database(write=True) as conn:
        _add_draft(conn, user, names={"": name})
    return name


def upload_picture(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    """A photo of somebody's own. It belongs to nothing until a lot is saved with it."""
    data = file.file.read(pictures.MAX_BYTES + 1)
    if len(data) > pictures.MAX_BYTES:
        fail(413, "picture_too_large", "The picture is too large (max 20 MB)")
    return {"picture": keep_picture(current_user, data)}


def get_picture(name: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        known = pictures.NAME.fullmatch(name) and (
            conn.execute(f"SELECT 1 FROM inventory_items i WHERE i.picture=? AND {in_stash('i')}", (name, current_user["id"])).fetchone() or pictures.in_drafts(conn, current_user["id"], name))
    if not known or not (pictures.FOLDER / name).is_file():
        fail(404, "picture_not_found", "Picture not found")
    return FileResponse(pictures.FOLDER / name, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
