"""The one rule for whether a share can be seen, and what of it.

A share counts while all of this holds, read in the same transaction as what it shows: it was not ended, neither person
blocked the other, both people are full members (no temporary password) and have a sharing name, and the thing is still its owner's own, not archived and not
deleted. Anything else is answered like a share that never existed."""
import json

from app.core.errors import fail
from app.inventory.stock import LOT, show
from app.projects import revisions

# A full member: turned on, admitted, and not waiting to replace a temporary password.
ACTIVE = "u.disabled_at IS NULL AND u.admission='active' AND u.temporary_until IS NULL"


def member_now(conn, user: dict) -> None:
    """Read again in the caller's transaction, as for administrators (review.admin_now): a full member. Whatever changed
    while the request waited for a lock (turned off, admission, a temporary password) is seen here, before anything is
    read, made or answered again."""
    if not conn.execute(f"SELECT 1 FROM users u WHERE u.id=? AND {ACTIVE}", (user["id"],)).fetchone():
        fail(403, "account_not_active", "This account cannot do this now")


def unblocked(a: str, b: str) -> str:
    """SQL: neither of the two accounts has blocked the other. The one rule for blocks, used by sharing and by the social policy."""
    return (f"NOT EXISTS (SELECT 1 FROM blocks bl_ WHERE (bl_.blocker_id={a} AND bl_.blocked_id={b}) "
            f"OR (bl_.blocker_id={b} AND bl_.blocked_id={a}))")


# SQL for the share `s`, without parameters.
LIVE = f"""(s.state='active' AND {unblocked('s.owner_id', 's.recipient_id')}
 AND EXISTS (SELECT 1 FROM users u JOIN share_names n ON n.user_id=u.id WHERE u.id=s.owner_id AND {ACTIVE})
 AND EXISTS (SELECT 1 FROM users u JOIN share_names n ON n.user_id=u.id WHERE u.id=s.recipient_id AND {ACTIVE})
 AND ((s.kind='item' AND EXISTS (SELECT 1 FROM inventory_items i WHERE i.id=s.item_id AND i.owner_id=s.owner_id AND i.archived_at IS NULL))
   OR (s.kind='pattern' AND EXISTS (SELECT 1 FROM recipes r JOIN pattern_owners o ON o.recipe_id=r.id AND o.user_id=s.owner_id
                                    JOIN pattern_revisions v ON v.id=s.revision_id AND v.recipe_id=r.id
                                    WHERE r.id=s.recipe_id AND r.deleted_at IS NULL
                                    AND r.id NOT IN (SELECT recipe_id FROM import_queue WHERE status='staged')))))"""

# What of an item can be chosen, besides its type and name. Anything else, also a column added later, is never shown.
ITEM_FIELDS = {"category": ("category",), "brand": ("brand",), "colour": ("colour",), "dye_lot": ("dye_lot",), "fibre": ("fibre",),
               "weight_class": ("weight_class",), "skein": ("skein_weight", "skein_length"), "gauge": ("gauge_stitches", "gauge_rows"),
               "hook": ("hook_size", "hook_type"), "quantity": ("on_hand", "unit"), "picture": ("picture",)}
MEASURED = {"skein_weight", "skein_length", "gauge_stitches", "gauge_rows", "hook_size", "on_hand"}
# What of a pattern version is shown. 'source' (the files as they came, with where from and by whom) is not.
PATTERN_ROLES = ("text", "pdf", "image", "page", "thumbnail")
# 'republish' (Pass it on) is sharing a copy on with somebody else, never more. 'publish' (scope 2, since version 14) lets a remix
# be submitted to Community, under the public credit the owner chose; shares made before it have no such right.
RIGHTS = ("copy", "derive", "republish", "publish")
SCOPE = 2


def received(conn, share_id: str, user: dict):
    """A share that `user` may see now, or 404."""
    row = conn.execute(f"SELECT s.* FROM shares s WHERE s.id=? AND s.recipient_id=? AND {LIVE}", (share_id, user["id"])).fetchone()
    if not row:
        fail(404, "share_not_found", "Nothing is shared with you under this address")
    return row


def all_received(conn, user: dict) -> list:
    return conn.execute(f"SELECT s.* FROM shares s WHERE s.recipient_id=? AND {LIVE} ORDER BY s.created_at DESC, s.id", (user["id"],)).fetchall()


def is_live(conn, share_id: str) -> bool:
    return bool(conn.execute(f"SELECT 1 FROM shares s WHERE s.id=? AND {LIVE}", (share_id,)).fetchone())


def name_of(conn, user_id: str) -> str:
    row = conn.execute("SELECT name FROM share_names WHERE user_id=?", (user_id,)).fetchone()
    return row["name"] if row else ""


def name_seen(conn, viewer_id: str, user_id: str) -> str:
    """The sharing name of `user_id` as `viewer_id` may see it now: nothing while either has blocked the other, also in the
    history of ended shares. Never a name from before: the person may have changed it after the block."""
    row = conn.execute(f"SELECT n.name FROM share_names n WHERE n.user_id=:user AND {unblocked(':viewer', ':user')}",
                       {"user": user_id, "viewer": viewer_id}).fetchone()
    return row["name"] if row else ""


# ── What is shown ────────────────────────────────────────────────────────────

def item_view(item, fields: list[str]) -> dict:
    """Exactly the chosen fields of a stock item, as they are now."""
    shown = {"type": item["type"], "name": item["name"]}
    for field in fields:
        for column in ITEM_FIELDS[field]:
            value = item[column]
            shown[column] = bool(value) if column == "picture" else show(value) if column in MEASURED else value
    return shown


def item_of(conn, share) -> dict:
    row = conn.execute(f"{LOT} WHERE i.id=? AND i.owner_id=?", (share["item_id"], share["owner_id"])).fetchone()
    return item_view(row, json.loads(share["fields_json"]))


def pattern_view(conn, revision_id: str) -> dict:
    """The one version: its words, what was stated about it, and its files that may be shown."""
    revision = conn.execute("SELECT * FROM pattern_revisions WHERE id=?", (revision_id,)).fetchone()
    facts = json.loads(revision["facts_json"] or "{}")
    files = [{key: asset[key] for key in ("id", "role", "position", "filename", "media_type", "size")}
             for asset in revisions.assets_of(conn, revision_id) if asset["role"] in PATTERN_ROLES]
    return {"title": revision["title"], "description": revision["description"], "file_type": revision["file_type"],
            "version": revision["number"], "details": facts.get("details", {}),
            "text_format": facts.get("text", {}).get("format", ""), "files": files}


def shown(conn, share) -> dict:
    """What the person it is shared with sees. The owner's preview is this, too."""
    common = {"id": share["id"], "kind": share["kind"], "from": name_seen(conn, share["recipient_id"], share["owner_id"]), "shared_at": share["created_at"]}
    if share["kind"] == "item":
        return {**common, "item": item_of(conn, share)}
    return {**common, "pattern": pattern_view(conn, share["revision_id"]), "rights": rights_of(share), "basis": share["basis"],
            **({"native": native} if (native := native_shown(conn, share)) else {}),
            **({'charts': chart} if (chart := charts_shown(conn, share)) else {}),
            "statement": share["statement"], "inherited": _readable(json.loads(share["inherited_json"])),
            **({"public_credit": credit, "public_reference": public_reference(share)} if (credit := public_credit(share)) else {})}


def native_of(conn, share):
    """The written pattern a pattern share passes on (since v0020), or None."""
    from app.native import transfers

    if share["kind"] != "pattern" or not share["id"] or not transfers.ready(conn):
        return None
    return conn.execute("SELECT * FROM share_native WHERE share_id=?", (share["id"],)).fetchone()


def native_shown(conn, share) -> dict | None:
    """What the person it goes to may know of it: its hash and size, and that it was read from one of the files shown."""
    from app.native import transfers

    row = native_of(conn, share)
    return transfers.described(conn, row["transfer_sha256"]) if row else None


def charts_of(conn, share):
    from app.charts import passing
    if share['kind'] != 'pattern' or not share['id']:
        return []
    return passing.rows(conn, 'share_charts', 'c.share_id=?', (share['id'],))


def charts_shown(conn, share):
    from app.charts import passing
    return [{**passing.described(row), 'position': row['position']} for row in charts_of(conn, share)]


def _readable(inherited: dict | None) -> dict | None:
    from app.publishing import rights   # it reads shares too
    return rights.inherited_shown(inherited)


def rights_of(share) -> dict:
    return {"view": True, **granted(json.loads(share["rights_json"] or "{}"))}


def granted(stored: dict) -> dict:
    """The rights a stored grant gives. Publication only where it was given explicitly, with a public credit."""
    rights = {right: bool(stored.get(right)) for right in RIGHTS}
    rights["publish"] = rights["publish"] and stored.get("scope") == SCOPE and bool(stored.get("public_credit"))
    return rights


def public_credit(share) -> str:
    stored = json.loads(share["rights_json"] or "{}")
    return stored.get("public_credit", "") if granted(stored)["publish"] else ""


def public_reference(share) -> dict:
    """The title and credit of the shared version that its owner saw and allowed Community to show with a published remix."""
    stored = json.loads(share["rights_json"] or "{}")
    return dict(stored.get("public_reference") or {}) if granted(stored)["publish"] else {}
