-- Household stock: lots with a fixed unit, an append-only movement ledger and project holds.
-- Quantities are whole thousandths of the lot's unit. The rules that must never break are
-- here, so that every route, old or new, has to keep them.

-- The old number stays as a record of what was there, under a name that nothing can mistake for stock.
ALTER TABLE inventory_items RENAME COLUMN quantity TO legacy_quantity;
ALTER TABLE inventory_items ADD COLUMN unit TEXT NOT NULL DEFAULT 'each' CHECK (unit IN ('g', 'm', 'skein', 'each'));
ALTER TABLE inventory_items ADD COLUMN brand TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN colour TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN dye_lot TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN fibre TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN weight_class TEXT NOT NULL DEFAULT '';
-- Measurements are thousandths too. NULL means that nobody has said.
ALTER TABLE inventory_items ADD COLUMN skein_weight INTEGER CHECK (skein_weight > 0);    -- g
ALTER TABLE inventory_items ADD COLUMN skein_length INTEGER CHECK (skein_length > 0);    -- m
ALTER TABLE inventory_items ADD COLUMN gauge_stitches INTEGER CHECK (gauge_stitches > 0);  -- per 10 cm
ALTER TABLE inventory_items ADD COLUMN gauge_rows INTEGER CHECK (gauge_rows > 0);          -- per 10 cm
ALTER TABLE inventory_items ADD COLUMN hook_size INTEGER CHECK (hook_size > 0);            -- mm
ALTER TABLE inventory_items ADD COLUMN hook_type TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN location TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN barcode TEXT NOT NULL DEFAULT '';
-- Exact price of one skein or piece, in hundredths. purchase_price keeps the old free text.
ALTER TABLE inventory_items ADD COLUMN price_minor INTEGER CHECK (price_minor >= 0);
ALTER TABLE inventory_items ADD COLUMN price_currency TEXT NOT NULL DEFAULT '';
ALTER TABLE inventory_items ADD COLUMN archived_at TEXT;
ALTER TABLE inventory_items ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE inventory_items ADD COLUMN updated_at TEXT NOT NULL DEFAULT '';
UPDATE inventory_items SET unit = CASE WHEN type = 'yarn' THEN 'skein' ELSE 'each' END, updated_at = created_date;

CREATE TRIGGER legacy_quantity_is_a_record BEFORE UPDATE OF legacy_quantity ON inventory_items
BEGIN SELECT RAISE(ABORT, 'legacy_quantity is a historical record'); END;

-- What is there and how much of it is held for projects. Only the triggers below write to it.
CREATE TABLE stock_balances (
    item_id  TEXT PRIMARY KEY REFERENCES inventory_items(id) ON DELETE CASCADE,
    on_hand  INTEGER NOT NULL DEFAULT 0 CHECK (typeof(on_hand) = 'integer' AND on_hand BETWEEN 0 AND 1000000000000),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (typeof(reserved) = 'integer' AND reserved >= 0),
    CHECK (reserved <= on_hand)
);
INSERT INTO stock_balances (item_id) SELECT id FROM inventory_items;
CREATE TRIGGER new_lot_starts_empty AFTER INSERT ON inventory_items
BEGIN INSERT INTO stock_balances (item_id) VALUES (NEW.id); END;

-- One row per accepted request. The same request again changes nothing.
CREATE TABLE stock_operations (
    operation_id TEXT PRIMARY KEY,
    actor_id     TEXT NOT NULL,
    fingerprint  TEXT NOT NULL,
    subject_id   TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE TRIGGER stock_operations_are_immutable BEFORE UPDATE ON stock_operations
BEGIN SELECT RAISE(ABORT, 'stock operations are append-only'); END;
CREATE TRIGGER stock_operations_are_kept BEFORE DELETE ON stock_operations
BEGIN SELECT RAISE(ABORT, 'stock operations are append-only'); END;

CREATE TABLE stock_movements (
    seq              INTEGER PRIMARY KEY AUTOINCREMENT,
    id               TEXT NOT NULL UNIQUE,
    item_id          TEXT NOT NULL REFERENCES inventory_items(id),
    kind             TEXT NOT NULL CHECK (kind IN ('opening', 'purchase', 'adjustment', 'consumption', 'return', 'reversal')),
    delta            INTEGER NOT NULL CHECK (typeof(delta) = 'integer' AND delta <> 0),
    unit             TEXT NOT NULL,
    from_hold        INTEGER NOT NULL DEFAULT 0 CHECK (from_hold >= 0),
    on_hand_after    INTEGER NOT NULL,
    reason           TEXT NOT NULL DEFAULT '',
    note             TEXT NOT NULL DEFAULT '',
    price_minor      INTEGER CHECK (price_minor >= 0),
    price_currency   TEXT NOT NULL DEFAULT '',
    -- No foreign key: what was used stays on record after the project is deleted.
    project_id       TEXT,
    project_owner_id TEXT,
    reverses         TEXT UNIQUE REFERENCES stock_movements(id),
    actor_id         TEXT,
    actor_name       TEXT NOT NULL DEFAULT '',
    operation_id     TEXT UNIQUE REFERENCES stock_operations(operation_id),
    created_at       TEXT NOT NULL,
    CHECK ((kind = 'reversal') = (reverses IS NOT NULL)),
    CHECK ((project_id IS NULL) = (project_owner_id IS NULL)),
    CHECK (CASE kind WHEN 'consumption' THEN delta < 0 AND project_id IS NOT NULL AND from_hold <= -delta
                     WHEN 'return' THEN delta > 0 AND project_id IS NOT NULL
                     WHEN 'opening' THEN delta > 0 WHEN 'purchase' THEN delta > 0 ELSE 1 END)
);
CREATE INDEX idx_stock_movements_item ON stock_movements (item_id, seq);
CREATE INDEX idx_stock_movements_project ON stock_movements (project_id, item_id) WHERE project_id IS NOT NULL;

CREATE TRIGGER stock_movement_fits_the_lot BEFORE INSERT ON stock_movements
BEGIN
    SELECT RAISE(ABORT, 'a movement uses the unit of its lot')
     WHERE NEW.unit IS NOT (SELECT unit FROM inventory_items WHERE id = NEW.item_id);
    SELECT RAISE(ABORT, 'pieces are whole') WHERE NEW.unit = 'each' AND NEW.delta % 1000 <> 0;
    SELECT RAISE(ABORT, 'a movement records the balance it leads to')
     WHERE NEW.on_hand_after IS NOT (SELECT on_hand + NEW.delta FROM stock_balances WHERE item_id = NEW.item_id);
END;
CREATE TRIGGER stock_movement_changes_the_balance AFTER INSERT ON stock_movements
BEGIN UPDATE stock_balances SET on_hand = on_hand + NEW.delta WHERE item_id = NEW.item_id; END;
CREATE TRIGGER stock_movements_are_immutable BEFORE UPDATE ON stock_movements
BEGIN SELECT RAISE(ABORT, 'stock movements are append-only'); END;
CREATE TRIGGER stock_movements_are_kept BEFORE DELETE ON stock_movements
BEGIN SELECT RAISE(ABORT, 'stock movements are append-only'); END;

CREATE TRIGGER used_lot_keeps_its_unit BEFORE UPDATE OF unit ON inventory_items
WHEN NEW.unit <> OLD.unit AND (EXISTS (SELECT 1 FROM stock_movements WHERE item_id = OLD.id)
                               OR EXISTS (SELECT 1 FROM stock_reservations WHERE item_id = OLD.id))
BEGIN SELECT RAISE(ABORT, 'a used lot keeps its unit'); END;

-- What a project holds. Nothing has been used yet.
CREATE TABLE stock_reservations (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    item_id    TEXT NOT NULL REFERENCES inventory_items(id),
    quantity   INTEGER NOT NULL CHECK (typeof(quantity) = 'integer' AND quantity > 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, item_id)
);
CREATE INDEX idx_stock_reservations_item ON stock_reservations (item_id);
CREATE TRIGGER hold_fits_the_lot BEFORE INSERT ON stock_reservations
BEGIN
    SELECT RAISE(ABORT, 'pieces are whole')
     WHERE NEW.quantity % 1000 <> 0 AND (SELECT unit FROM inventory_items WHERE id = NEW.item_id) = 'each';
    SELECT RAISE(ABORT, 'an ended project holds nothing')
     WHERE (SELECT status FROM project_sessions WHERE id = NEW.project_id) IN ('completed', 'abandoned', 'frogged');
END;
CREATE TRIGGER changed_hold_fits_the_lot BEFORE UPDATE ON stock_reservations
BEGIN
    SELECT RAISE(ABORT, 'a hold stays with its project and lot')
     WHERE NEW.project_id <> OLD.project_id OR NEW.item_id <> OLD.item_id;
    SELECT RAISE(ABORT, 'pieces are whole')
     WHERE NEW.quantity % 1000 <> 0 AND (SELECT unit FROM inventory_items WHERE id = NEW.item_id) = 'each';
END;
CREATE TRIGGER hold_added AFTER INSERT ON stock_reservations
BEGIN UPDATE stock_balances SET reserved = reserved + NEW.quantity WHERE item_id = NEW.item_id; END;
CREATE TRIGGER hold_changed AFTER UPDATE ON stock_reservations
BEGIN UPDATE stock_balances SET reserved = reserved + NEW.quantity - OLD.quantity WHERE item_id = NEW.item_id; END;
CREATE TRIGGER hold_released AFTER DELETE ON stock_reservations
BEGIN UPDATE stock_balances SET reserved = reserved - OLD.quantity WHERE item_id = OLD.item_id; END;

-- Whoever ends or deletes a project, and through whichever route: its unused holds are free again.
CREATE TRIGGER ended_project_releases_holds AFTER UPDATE OF status ON project_sessions
WHEN NEW.status IN ('completed', 'abandoned', 'frogged')
BEGIN DELETE FROM stock_reservations WHERE project_id = NEW.id; END;
CREATE TRIGGER deleted_project_releases_holds BEFORE DELETE ON project_sessions
BEGIN DELETE FROM stock_reservations WHERE project_id = OLD.id; END;
-- Nobody could release these any more.
CREATE TRIGGER deleted_person_releases_holds BEFORE DELETE ON users
BEGIN DELETE FROM stock_reservations WHERE project_id IN (SELECT id FROM project_sessions WHERE user_id = OLD.id); END;

-- What a project is expected to need. An estimate never changes stock.
CREATE TABLE project_material_needs (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    quantity   INTEGER CHECK (quantity > 0),
    unit       TEXT NOT NULL CHECK (unit IN ('g', 'm', 'skein', 'each')),
    basis      TEXT NOT NULL CHECK (basis IN ('estimated', 'measured', 'unknown')),
    item_id    TEXT REFERENCES inventory_items(id) ON DELETE SET NULL,
    note       TEXT NOT NULL DEFAULT '',
    version    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    CHECK ((quantity IS NULL) = (basis = 'unknown'))
);
CREATE INDEX idx_material_needs_project ON project_material_needs (project_id, created_at);

-- The household's shopping list. Only a recorded receipt changes stock.
CREATE TABLE shopping_items (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    quantity        INTEGER CHECK (quantity > 0),
    unit            TEXT NOT NULL CHECK (unit IN ('g', 'm', 'skein', 'each')),
    basis           TEXT NOT NULL CHECK (basis IN ('estimated', 'measured', 'unknown')),
    note            TEXT NOT NULL DEFAULT '',
    checked         INTEGER NOT NULL DEFAULT 0 CHECK (checked IN (0, 1)),
    item_id         TEXT REFERENCES inventory_items(id) ON DELETE SET NULL,
    project_id      TEXT REFERENCES project_sessions(id) ON DELETE SET NULL,
    added_by        TEXT NOT NULL DEFAULT '',
    version         INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    CHECK ((quantity IS NULL) = (basis = 'unknown'))
);
-- Which receipt belongs to which entry. A reversed receipt no longer counts.
CREATE TABLE shopping_receipts (
    movement_id TEXT PRIMARY KEY REFERENCES stock_movements(id),
    shopping_id TEXT NOT NULL REFERENCES shopping_items(id) ON DELETE CASCADE
);
CREATE INDEX idx_shopping_receipts_entry ON shopping_receipts (shopping_id);

-- Old records that could not be carried over as they were, or that contradict each other.
CREATE TABLE stock_legacy_issues (
    item_id         TEXT PRIMARY KEY REFERENCES inventory_items(id) ON DELETE CASCADE,
    issue           TEXT NOT NULL CHECK (issue IN ('negative_quantity', 'invalid_quantity', 'log_differs')),
    recorded        TEXT NOT NULL,
    log_total       TEXT NOT NULL,
    reviewed_at     TEXT,
    reviewed_by     TEXT NOT NULL DEFAULT ''
);
