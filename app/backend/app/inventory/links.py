"""The shop's page that a lot was described from, and what that page said when it was read."""
import json

from app.core import outbound
from app.inventory import pictures, productpage
from app.inventory.stock import fail
from app.projects.service import _fields, _identifier, _integer, _text


def draft(conn, user: dict, draft_id):
    row = conn.execute("SELECT * FROM product_drafts WHERE id=? AND user_id=? AND created_at >= ?",
                       (_identifier(draft_id, "draft_id"), user["id"], pictures.oldest_draft())).fetchone()
    if not row:
        fail(410, "draft_expired", "This page was read too long ago. Read it again.")
    return row


def wanted(product) -> dict | None:
    """The checked "product" of a request: url, and optionally the draft and the choice that were confirmed."""
    if product is None:
        return None
    _fields(product, {"url", "draft_id", "choice"})
    url = _text(product.get("url"), "url", outbound.LONGEST_URL, required=True).strip()
    try:
        outbound.web_address(url)
    except outbound.OutboundError as exc:
        fail(400, exc.code, str(exc))
    return {"url": url, **({"draft_id": _identifier(product["draft_id"], "draft_id"), "choice": _integer(product.get("choice"), "choice", 0, productpage.MOST_CHOICES)}
                           if product.get("draft_id") else {})}


def save(conn, user: dict, item_id: str, link: dict | None) -> None:
    """What the page said comes from the draft, never from the request, so it stays what the page said."""
    known = conn.execute("SELECT url FROM product_links WHERE item_id=?", (item_id,)).fetchone()
    if link is None:
        conn.execute("DELETE FROM product_links WHERE item_id=?", (item_id,))
        return
    if known and known["url"] == link["url"] and "draft_id" not in link:
        return
    said, read_at = {}, None
    if "draft_id" in link:
        row = draft(conn, user, link["draft_id"])
        page = json.loads(row["page_json"])
        if row["url"] != link["url"] or link["choice"] >= len(page["choices"]):
            fail(400, "invalid_request", "The draft belongs to another page")
        said, read_at = {**page["choices"][link["choice"]], "source": page["source"], "site": page["site"]}, page["read_at"]
    conn.execute("INSERT INTO product_links (item_id, url, page_json, read_at) VALUES (?,?,?,?) ON CONFLICT (item_id) DO UPDATE SET "
                 "url=excluded.url, page_json=excluded.page_json, read_at=excluded.read_at",
                 (item_id, link["url"], json.dumps(said, ensure_ascii=False), read_at))


def saved(conn, item_id: str) -> dict | None:
    row = conn.execute("SELECT url, page_json, read_at FROM product_links WHERE item_id=?", (item_id,)).fetchone()
    return {"url": row["url"], "read_at": row["read_at"], "page": json.loads(row["page_json"])} if row else None
