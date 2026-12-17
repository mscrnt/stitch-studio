-- Everything that somebody keeps belongs to one person: patterns, yarns, stock and shopping entries.
-- Nothing belongs to the household any more. A row without an owner is from before this version. Nobody sees
-- it until the person who runs the server says whose it is: python -m app.cli assign-ownership.

-- Patterns keep pattern_owners (version 6). There a missing row means that nobody is known to own it.
ALTER TABLE yarns ADD COLUMN owner_id TEXT REFERENCES users (id);             -- also of its colours
ALTER TABLE inventory_items ADD COLUMN owner_id TEXT REFERENCES users (id);   -- also of its movements, its holds and its shop page
ALTER TABLE shopping_items ADD COLUMN owner_id TEXT REFERENCES users (id);
CREATE INDEX idx_yarns_owner ON yarns (owner_id);
CREATE INDEX idx_inventory_items_owner ON inventory_items (owner_id);
CREATE INDEX idx_shopping_items_owner ON shopping_items (owner_id);

-- Set: its owner deleted the pattern while another person's project, from the time when patterns were shared, was still
-- pinned to it. Only the pinned revisions are left, until that project goes as well.
ALTER TABLE recipes ADD COLUMN deleted_at TEXT;
-- Whose patterns an administrator is turning into PDFs: their own.
ALTER TABLE recipe_pdf_migration_jobs ADD COLUMN user_id TEXT NOT NULL DEFAULT '';

CREATE TRIGGER new_yarn_has_an_owner BEFORE INSERT ON yarns WHEN NEW.owner_id IS NULL
BEGIN SELECT RAISE(ABORT, 'a yarn needs an owner'); END;
CREATE TRIGGER new_lot_has_an_owner BEFORE INSERT ON inventory_items WHEN NEW.owner_id IS NULL
BEGIN SELECT RAISE(ABORT, 'a lot needs an owner'); END;
CREATE TRIGGER new_shopping_entry_has_an_owner BEFORE INSERT ON shopping_items WHEN NEW.owner_id IS NULL
BEGIN SELECT RAISE(ABORT, 'a shopping entry needs an owner'); END;
CREATE TRIGGER new_project_has_an_owner BEFORE INSERT ON project_sessions WHEN NEW.user_id IS NULL
BEGIN SELECT RAISE(ABORT, 'a project needs an owner'); END;

-- An owner can be found for what has none. Nothing ever moves from one person to another.
CREATE TRIGGER yarn_keeps_its_owner BEFORE UPDATE OF owner_id ON yarns WHEN OLD.owner_id IS NOT NULL AND NEW.owner_id IS NOT OLD.owner_id
BEGIN SELECT RAISE(ABORT, 'a yarn does not change its owner'); END;
CREATE TRIGGER lot_keeps_its_owner BEFORE UPDATE OF owner_id ON inventory_items WHEN OLD.owner_id IS NOT NULL AND NEW.owner_id IS NOT OLD.owner_id
BEGIN SELECT RAISE(ABORT, 'a lot does not change its owner'); END;
CREATE TRIGGER shopping_entry_keeps_its_owner BEFORE UPDATE OF owner_id ON shopping_items WHEN OLD.owner_id IS NOT NULL AND NEW.owner_id IS NOT OLD.owner_id
BEGIN SELECT RAISE(ABORT, 'a shopping entry does not change its owner'); END;

CREATE TRIGGER project_keeps_its_pattern BEFORE UPDATE OF recipe_id ON project_sessions WHEN NEW.recipe_id IS NOT OLD.recipe_id
BEGIN SELECT RAISE(ABORT, 'a project does not change its pattern'); END;
CREATE TRIGGER hold_keeps_its_lot BEFORE UPDATE OF item_id, project_id ON stock_reservations WHEN NEW.item_id IS NOT OLD.item_id OR NEW.project_id IS NOT OLD.project_id
BEGIN SELECT RAISE(ABORT, 'a hold does not change its lot'); END;

-- What belongs together has one owner. Whoever asks and through whichever route: the database refuses anything else.
-- Links from the time when everything was shared stay as they are until somebody changes them.
CREATE TRIGGER new_project_is_about_ones_own BEFORE INSERT ON project_sessions
BEGIN
    SELECT RAISE(ABORT, 'a project uses its person''s own pattern')
     WHERE (SELECT user_id FROM pattern_owners WHERE recipe_id = NEW.recipe_id) IS NOT NEW.user_id;
    SELECT RAISE(ABORT, 'a project uses its person''s own yarn')
     WHERE NEW.yarn_id IS NOT NULL AND (SELECT owner_id FROM yarns WHERE id = NEW.yarn_id) IS NOT NEW.user_id;
END;
CREATE TRIGGER project_yarn_is_ones_own BEFORE UPDATE OF yarn_id ON project_sessions
WHEN NEW.yarn_id IS NOT NULL AND NEW.yarn_id IS NOT OLD.yarn_id
BEGIN
    SELECT RAISE(ABORT, 'a project uses its person''s own yarn') WHERE (SELECT owner_id FROM yarns WHERE id = NEW.yarn_id) IS NOT NEW.user_id;
END;
CREATE TRIGGER new_lot_is_of_ones_own_yarn BEFORE INSERT ON inventory_items WHEN NEW.yarn_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'a lot and its yarn have one owner') WHERE (SELECT owner_id FROM yarns WHERE id = NEW.yarn_id) IS NOT NEW.owner_id;
END;
CREATE TRIGGER lot_is_of_ones_own_yarn BEFORE UPDATE OF yarn_id ON inventory_items WHEN NEW.yarn_id IS NOT NULL AND NEW.yarn_id IS NOT OLD.yarn_id
BEGIN
    SELECT RAISE(ABORT, 'a lot and its yarn have one owner') WHERE (SELECT owner_id FROM yarns WHERE id = NEW.yarn_id) IS NOT NEW.owner_id;
END;
CREATE TRIGGER hold_is_of_ones_own_lot BEFORE INSERT ON stock_reservations
BEGIN
    SELECT RAISE(ABORT, 'a project holds its person''s own stock')
     WHERE (SELECT owner_id FROM inventory_items WHERE id = NEW.item_id) IS NOT (SELECT user_id FROM project_sessions WHERE id = NEW.project_id);
END;
CREATE TRIGGER movement_is_of_ones_own_lot BEFORE INSERT ON stock_movements
BEGIN
    SELECT RAISE(ABORT, 'only its owner changes a lot') WHERE (SELECT owner_id FROM inventory_items WHERE id = NEW.item_id) IS NOT NEW.actor_id;
    SELECT RAISE(ABORT, 'a project uses its person''s own stock') WHERE NEW.project_id IS NOT NULL AND NEW.project_owner_id IS NOT NEW.actor_id;
END;
CREATE TRIGGER new_need_is_of_ones_own_lot BEFORE INSERT ON project_material_needs WHEN NEW.item_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'a project needs its person''s own stock')
     WHERE (SELECT owner_id FROM inventory_items WHERE id = NEW.item_id) IS NOT (SELECT user_id FROM project_sessions WHERE id = NEW.project_id);
END;
CREATE TRIGGER need_is_of_ones_own_lot BEFORE UPDATE OF item_id ON project_material_needs WHEN NEW.item_id IS NOT NULL AND NEW.item_id IS NOT OLD.item_id
BEGIN
    SELECT RAISE(ABORT, 'a project needs its person''s own stock')
     WHERE (SELECT owner_id FROM inventory_items WHERE id = NEW.item_id) IS NOT (SELECT user_id FROM project_sessions WHERE id = NEW.project_id);
END;
CREATE TRIGGER new_shopping_entry_is_about_ones_own BEFORE INSERT ON shopping_items
BEGIN
    SELECT RAISE(ABORT, 'a shopping entry and its lot have one owner')
     WHERE NEW.item_id IS NOT NULL AND (SELECT owner_id FROM inventory_items WHERE id = NEW.item_id) IS NOT NEW.owner_id;
    SELECT RAISE(ABORT, 'a shopping entry and its project have one owner')
     WHERE NEW.project_id IS NOT NULL AND (SELECT user_id FROM project_sessions WHERE id = NEW.project_id) IS NOT NEW.owner_id;
END;
CREATE TRIGGER shopping_entry_is_about_ones_own BEFORE UPDATE OF item_id, project_id ON shopping_items
BEGIN
    SELECT RAISE(ABORT, 'a shopping entry and its lot have one owner')
     WHERE NEW.item_id IS NOT NULL AND NEW.item_id IS NOT OLD.item_id AND (SELECT owner_id FROM inventory_items WHERE id = NEW.item_id) IS NOT NEW.owner_id;
    SELECT RAISE(ABORT, 'a shopping entry and its project have one owner')
     WHERE NEW.project_id IS NOT NULL AND NEW.project_id IS NOT OLD.project_id AND (SELECT user_id FROM project_sessions WHERE id = NEW.project_id) IS NOT NEW.owner_id;
END;
CREATE TRIGGER receipt_is_of_ones_own BEFORE INSERT ON shopping_receipts
BEGIN
    SELECT RAISE(ABORT, 'a receipt and its entry have one owner')
     WHERE (SELECT owner_id FROM shopping_items WHERE id = NEW.shopping_id)
           IS NOT (SELECT i.owner_id FROM stock_movements m JOIN inventory_items i ON i.id = m.item_id WHERE m.id = NEW.movement_id);
END;
