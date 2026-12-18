-- Chart places are separate from the closed written-native place contract.
ALTER TABLE project_positions ADD COLUMN chart TEXT NOT NULL DEFAULT '' CHECK (length(chart) <= 2000);
ALTER TABLE project_cues ADD COLUMN chart TEXT NOT NULL DEFAULT '' CHECK (length(chart) <= 2000);

-- Preserve every bookmark and its key/cascade, widening only the anchor choice.
CREATE TABLE project_bookmarks_v22 (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    position REAL NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('', 'pdf', 'images', 'text')),
    asset TEXT NOT NULL CHECK (length(asset) <= 64),
    page INTEGER NOT NULL DEFAULT 0 CHECK (page BETWEEN 0 AND 9999),
    page_offset REAL NOT NULL DEFAULT 0 CHECK (page_offset BETWEEN 0 AND 1),
    zoom REAL NOT NULL DEFAULT 1 CHECK (zoom BETWEEN 0.5 AND 4),
    quote TEXT NOT NULL DEFAULT '' CHECK (length(quote) <= 120),
    version INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    native TEXT NOT NULL DEFAULT '' CHECK (length(native) <= 2000),
    chart TEXT NOT NULL DEFAULT '' CHECK (length(chart) <= 2000),
    PRIMARY KEY (project_id, id),
    CHECK ((source = '') = (asset = '')),
    CHECK ((source <> '') + (native <> '') + (chart <> '') = 1)
);
INSERT INTO project_bookmarks_v22
    SELECT project_id, id, name, position, source, asset, page, page_offset, zoom,
           quote, version, removed_at, created_at, updated_at, native, '' FROM project_bookmarks;
DROP TABLE project_bookmarks;
ALTER TABLE project_bookmarks_v22 RENAME TO project_bookmarks;
