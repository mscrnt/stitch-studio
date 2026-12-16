"""Barcodes that are already recorded stay exactly as they are; nobody has said which type they are."""


def apply(conn, snapshots) -> dict:
    return {"barcodes_kept": conn.execute("SELECT COUNT(*) FROM inventory_items WHERE barcode <> ''").fetchone()[0]}
