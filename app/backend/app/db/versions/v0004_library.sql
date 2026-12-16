-- Library originals, pattern text and details, and text in project revisions.

-- Files exactly as they arrived. The bytes are in the same store as the revisions, named by their hash;
-- crops, page pictures, thumbnails and edited text never replace them.
CREATE TABLE pattern_originals (
    id         TEXT PRIMARY KEY,
    recipe_id  TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    position   INTEGER NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('pdf', 'image', 'text', 'markdown', 'page')),
    filename   TEXT NOT NULL,
    media_type TEXT NOT NULL,
    sha256     TEXT NOT NULL CHECK (length(sha256) = 64),
    size       INTEGER NOT NULL,
    stored_as  TEXT NOT NULL DEFAULT '',   -- the working copy in the pattern's folder, if there is one
    -- 'found': in the library before originals were recorded. Whether it was edited earlier is unknown.
    origin     TEXT NOT NULL CHECK (origin IN ('upload', 'paste', 'website', 'found')),
    source_url TEXT NOT NULL DEFAULT '',
    added_by   TEXT NOT NULL DEFAULT '',
    added_at   TEXT NOT NULL,
    UNIQUE (recipe_id, position)
);
CREATE INDEX idx_pattern_originals_sha ON pattern_originals (sha256);
-- recipe_id is left out: confirming an import gives the pattern its final name.
CREATE TRIGGER pattern_originals_are_immutable
BEFORE UPDATE OF id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at ON pattern_originals
BEGIN SELECT RAISE(ABORT, 'pattern originals are immutable'); END;

-- What somebody stated about a pattern. An empty value means unknown.
CREATE TABLE pattern_details (
    recipe_id   TEXT PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    source_name TEXT NOT NULL DEFAULT '',
    source_url  TEXT NOT NULL DEFAULT '',
    designer    TEXT NOT NULL DEFAULT '',
    difficulty  TEXT NOT NULL DEFAULT '' CHECK (difficulty IN ('', 'beginner', 'easy', 'intermediate', 'advanced')),
    materials   TEXT NOT NULL DEFAULT '',
    gauge       TEXT NOT NULL DEFAULT '',
    hook_sizes  TEXT NOT NULL DEFAULT '',
    dimensions  TEXT NOT NULL DEFAULT '',
    terminology TEXT NOT NULL DEFAULT '' CHECK (terminology IN ('', 'us', 'uk'))
);

CREATE TABLE pattern_favorites (
    recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (recipe_id, user_id)
);

-- What a PDF says about itself, by its bytes. It can be read again at any time.
CREATE TABLE pdf_facts (
    sha256     TEXT PRIMARY KEY,
    state      TEXT NOT NULL CHECK (state IN ('text', 'none', 'failed')),
    pages      INTEGER NOT NULL DEFAULT 0,
    content    TEXT NOT NULL DEFAULT '',
    unreadable INTEGER NOT NULL DEFAULT 0,       -- characters whose meaning the PDF does not give
    fonts_json TEXT NOT NULL DEFAULT '[]',       -- fonts it uses but does not contain
    read_at    TEXT NOT NULL
);

-- Built from the tables above and the pattern's text; a missing row is built again at the next start.
CREATE TABLE pattern_search (
    recipe_id  TEXT PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    title      TEXT NOT NULL,
    facts      TEXT NOT NULL,
    body       TEXT NOT NULL,
    pdf_sha256 TEXT NOT NULL DEFAULT '',
    pending    INTEGER NOT NULL DEFAULT 0        -- its PDF has not been read yet
);

ALTER TABLE import_queue ADD COLUMN user_id TEXT NOT NULL DEFAULT '';

-- Details and kind of text at the time of the revision. Earlier revisions know neither.
ALTER TABLE pattern_revisions ADD COLUMN facts_json TEXT NOT NULL DEFAULT '{}';

-- The same table with two more roles: 'text' is the readable text, 'source' a file exactly as it arrived.
CREATE TABLE pattern_revision_assets_v4 (
    id          TEXT PRIMARY KEY,
    revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('pdf', 'image', 'page', 'thumbnail', 'text', 'source')),
    position    INTEGER NOT NULL,
    filename    TEXT NOT NULL,
    media_type  TEXT NOT NULL,
    sha256      TEXT NOT NULL CHECK (length(sha256) = 64),
    size        INTEGER NOT NULL,
    UNIQUE (revision_id, role, position)
);
INSERT INTO pattern_revision_assets_v4 SELECT id, revision_id, role, position, filename, media_type, sha256, size FROM pattern_revision_assets;
DROP TABLE pattern_revision_assets;
ALTER TABLE pattern_revision_assets_v4 RENAME TO pattern_revision_assets;
CREATE INDEX idx_revision_assets_sha ON pattern_revision_assets (sha256);
CREATE TRIGGER pattern_revision_assets_are_immutable BEFORE UPDATE ON pattern_revision_assets
BEGIN SELECT RAISE(ABORT, 'pattern revision assets are immutable'); END;

-- The same table with one more source: the text of the pattern.
CREATE TABLE project_positions_v4 (
    project_id  TEXT PRIMARY KEY REFERENCES project_sessions(id) ON DELETE CASCADE,
    source      TEXT NOT NULL DEFAULT '' CHECK (source IN ('', 'pdf', 'images', 'text')),
    page        INTEGER NOT NULL DEFAULT 0,
    page_offset REAL NOT NULL DEFAULT 0,
    scroll_y    INTEGER NOT NULL DEFAULT 0,
    zoom        REAL NOT NULL DEFAULT 1,
    section     TEXT NOT NULL DEFAULT '',
    revision    INTEGER NOT NULL DEFAULT 0
);
INSERT INTO project_positions_v4 SELECT project_id, source, page, page_offset, scroll_y, zoom, section, revision FROM project_positions;
DROP TABLE project_positions;
ALTER TABLE project_positions_v4 RENAME TO project_positions;
