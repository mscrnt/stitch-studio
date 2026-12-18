-- Reading an approved written pattern in a project, and places in it (ARCHITECTURE.md, ADR-031, ST-101C1).
-- Two new columns and one table rebuilt to widen its CHECK. Every row, key, value and every other table stays as it is.

-- The place in the project's approved written pattern, as one value: which document, size, step, row of the step and turn
-- of each repeat (app/native/places.py). '' is none. A request that does not name it, as one from an earlier app, leaves
-- it as it is, like `cue`.
ALTER TABLE project_positions ADD COLUMN native TEXT NOT NULL DEFAULT '' CHECK (length(native) <= 2000);

-- A working step may have a place in the written pattern instead of one in a file: then source and asset are ''.
ALTER TABLE project_cues ADD COLUMN native TEXT NOT NULL DEFAULT '' CHECK (length(native) <= 2000);

-- A bookmark is a place either in a file of the pinned revision or in its written pattern, never both and never neither.
-- Its CHECK required a file, so the table is rebuilt: the same columns in the same order and one more, every row as it
-- was with no written place, the same key and the same cascade from its project. It has no index, trigger or sequence.
CREATE TABLE project_bookmarks_v19 (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    name       TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    position   REAL NOT NULL,
    source     TEXT NOT NULL CHECK (source IN ('', 'pdf', 'images', 'text')),
    asset      TEXT NOT NULL CHECK (length(asset) <= 64),
    page       INTEGER NOT NULL DEFAULT 0 CHECK (page BETWEEN 0 AND 9999),
    page_offset REAL NOT NULL DEFAULT 0 CHECK (page_offset BETWEEN 0 AND 1),
    zoom       REAL NOT NULL DEFAULT 1 CHECK (zoom BETWEEN 0.5 AND 4),
    quote      TEXT NOT NULL DEFAULT '' CHECK (length(quote) <= 120),
    version    INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    native     TEXT NOT NULL DEFAULT '' CHECK (length(native) <= 2000),
    PRIMARY KEY (project_id, id),
    CHECK ((source = '') = (asset = '')),
    CHECK ((source = '') = (native <> ''))
);
INSERT INTO project_bookmarks_v19 (project_id, id, name, position, source, asset, page, page_offset, zoom, quote, version, removed_at, created_at, updated_at)
    SELECT project_id, id, name, position, source, asset, page, page_offset, zoom, quote, version, removed_at, created_at, updated_at FROM project_bookmarks;
DROP TABLE project_bookmarks;
ALTER TABLE project_bookmarks_v19 RENAME TO project_bookmarks;
