-- Where a lot's description comes from: its barcode, its picture and the shop's page.
-- None of this is stock. Quantities still change through stock_movements only.

ALTER TABLE inventory_items ADD COLUMN barcode_type TEXT NOT NULL DEFAULT '' CHECK (barcode_type IN ('', 'ean13', 'ean8', 'upca', 'upce'));
ALTER TABLE inventory_items ADD COLUMN picture TEXT NOT NULL DEFAULT '';   -- a file in /data/stock, named after its content

-- The shop's page of a lot, and what it said when it was read. Its price is not what anybody paid.
CREATE TABLE product_links (
    item_id   TEXT PRIMARY KEY REFERENCES inventory_items(id) ON DELETE CASCADE,
    url       TEXT NOT NULL CHECK (url LIKE 'http://%' OR url LIKE 'https://%'),
    page_json TEXT NOT NULL DEFAULT '{}',
    read_at   TEXT   -- NULL: the link was kept, but its page was never read
);
CREATE INDEX idx_product_links_url ON product_links (url);

-- Pages and pictures that one person is looking at, before anything is saved. Kept for a day.
CREATE TABLE product_drafts (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    url           TEXT NOT NULL DEFAULT '',   -- empty for a picture that was uploaded
    page_json     TEXT NOT NULL DEFAULT '{}',
    pictures_json TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL
);
CREATE INDEX idx_product_drafts_user ON product_drafts (user_id, created_at);
