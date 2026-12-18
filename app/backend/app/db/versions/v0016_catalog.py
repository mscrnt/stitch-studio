"""Room for the shared barcode catalog and its reviewed contributions. Nothing is guessed from what is already there:
no entry is made from anybody's stash, yarns or barcodes, so the catalog is empty after the upgrade."""


def apply(conn, snapshots) -> dict:
    return {"stock_items_kept": conn.execute("SELECT COUNT(*) FROM inventory_items").fetchone()[0],
            "catalog_entries": conn.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0]}
