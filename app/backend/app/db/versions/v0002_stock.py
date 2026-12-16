"""Turn the old whole-number quantities into opening balances.

Yarn was counted in skeins and tools in pieces, so that is their unit. A number
that cannot be a stock level is not repaired: the lot starts at zero, keeps the
old number in legacy_quantity, and is listed for the household to look at.
"""
import uuid
from datetime import datetime, timezone

SCALE = 1000
LARGEST = 1_000_000_000


def apply(conn, snapshots) -> dict:
    stamp = datetime.now(timezone.utc).isoformat()
    moved, issues = {"skein": 0, "each": 0}, []
    for row in conn.execute("SELECT id, unit, legacy_quantity AS quantity FROM inventory_items ORDER BY id").fetchall():
        quantity = row["quantity"]
        log_total = conn.execute("SELECT COALESCE(SUM(change), 0) FROM inventory_log WHERE item_id=?", (row["id"],)).fetchone()[0]
        issue = None
        if not isinstance(quantity, int) or quantity > LARGEST:
            issue = "invalid_quantity"
        elif quantity < 0:
            issue = "negative_quantity"
        elif log_total != quantity:
            issue = "log_differs"   # the old app logged what was asked for, also when it stopped at zero
        if issue not in ("invalid_quantity", "negative_quantity") and quantity:
            conn.execute(
                "INSERT INTO stock_movements (id, item_id, kind, delta, unit, on_hand_after, reason, created_at) "
                "VALUES (?,?,'opening',?,?,?,'migration',?)",
                (str(uuid.uuid4()), row["id"], quantity * SCALE, row["unit"], quantity * SCALE, stamp))
            moved[row["unit"]] += quantity
        if issue:
            conn.execute("INSERT INTO stock_legacy_issues (item_id, issue, recorded, log_total) VALUES (?,?,?,?)",
                         (row["id"], issue, str(quantity), str(log_total)))
            issues.append({"item_id": row["id"], "issue": issue, "recorded": str(quantity), "log_total": str(log_total)})
    return {
        "lots": conn.execute("SELECT COUNT(*) FROM inventory_items").fetchone()[0],
        "opening_skeins": moved["skein"], "opening_pieces": moved["each"], "needs_review": issues,
        "prices_kept_as_text": conn.execute("SELECT COUNT(*) FROM inventory_items WHERE TRIM(purchase_price) <> ''").fetchone()[0],
    }
