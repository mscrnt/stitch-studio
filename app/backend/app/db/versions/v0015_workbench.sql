-- Working steps, bookmarks and the person's own menu and reading size (ARCHITECTURE.md, ADR-026).
-- Only new tables and one new column: every earlier table, row, sequence and trigger stays as it is.

-- A step that the person wrote for themselves while working, perhaps with a place in the pinned pattern.
-- It is never part of the pattern: not its text, not its files, not what was tested.
-- The place is in the project's own pattern revision: source '' is none, 'pdf' a page of the PDF, 'images' one of
-- the pictures, 'text' a paragraph, heading or list of the text by its
-- number. quote holds the words that the person chose there, as they read them.
CREATE TABLE project_cues (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '' CHECK (length(label) <= 80),
    body       TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    position   REAL NOT NULL,
    source     TEXT NOT NULL DEFAULT '' CHECK (source IN ('', 'pdf', 'images', 'text')),
    asset      TEXT NOT NULL DEFAULT '' CHECK (length(asset) <= 64),
    page       INTEGER NOT NULL DEFAULT 0 CHECK (page BETWEEN 0 AND 9999),
    page_offset REAL NOT NULL DEFAULT 0 CHECK (page_offset BETWEEN 0 AND 1),
    zoom       REAL NOT NULL DEFAULT 1 CHECK (zoom BETWEEN 0.5 AND 4),
    quote      TEXT NOT NULL DEFAULT '' CHECK (length(quote) <= 120),
    version    INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id),
    CHECK ((source = '') = (asset = ''))
);

-- A named place in the pinned pattern. Unlike a step, it always has one.
CREATE TABLE project_bookmarks (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    name       TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    position   REAL NOT NULL,
    source     TEXT NOT NULL CHECK (source IN ('pdf', 'images', 'text')),
    asset      TEXT NOT NULL CHECK (length(asset) BETWEEN 1 AND 64),
    page       INTEGER NOT NULL DEFAULT 0 CHECK (page BETWEEN 0 AND 9999),
    page_offset REAL NOT NULL DEFAULT 0 CHECK (page_offset BETWEEN 0 AND 1),
    zoom       REAL NOT NULL DEFAULT 1 CHECK (zoom BETWEEN 0.5 AND 4),
    quote      TEXT NOT NULL DEFAULT '' CHECK (length(quote) <= 120),
    version    INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);

-- Append-only like project_record_ops, beside it: together they number the changes of one project's records.
-- An op id is used once in the two of them (app/projects/records.py checks both).
CREATE TABLE project_aid_ops (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    op_id       TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('cue', 'bookmark')),
    record_id   TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    version     INTEGER NOT NULL,
    revision    INTEGER NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL,
    UNIQUE (project_id, op_id),
    UNIQUE (project_id, revision)
);
CREATE INDEX idx_aid_ops_record ON project_aid_ops (project_id, kind, record_id, id);
CREATE TRIGGER project_aid_ops_are_immutable BEFORE UPDATE ON project_aid_ops
BEGIN SELECT RAISE(ABORT, 'record operations are append-only'); END;

-- The step that the person was on, with the rest of the reading place. '' is none.
ALTER TABLE project_positions ADD COLUMN cue TEXT NOT NULL DEFAULT '' CHECK (length(cue) <= 64);

-- What one person chose for themselves. Never a permission: hiding or showing a section grants and enables nothing.
CREATE TABLE user_preferences (
    user_id       TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    schema        INTEGER NOT NULL DEFAULT 1 CHECK (schema = 1),
    version       INTEGER NOT NULL CHECK (version > 0),
    hidden_json   TEXT NOT NULL DEFAULT '[]' CHECK (length(hidden_json) <= 1000),
    reading_scale REAL NOT NULL DEFAULT 1 CHECK (reading_scale BETWEEN 0.8 AND 2.5),
    updated_at    TEXT NOT NULL
);
