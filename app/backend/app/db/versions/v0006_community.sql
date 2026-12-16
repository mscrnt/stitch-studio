-- Community starter patterns, and copies of them that belong to one person.

-- A catalog entry is not a pattern of the library. Its content is in the versions below, which never change.
CREATE TABLE community_entries (
    id                TEXT PRIMARY KEY,          -- 'stitch-studio/<name>' came with the app, 'local/<uuid>' was made here
    origin            TEXT NOT NULL CHECK (origin IN ('shipped', 'curated')),
    published_version INTEGER,                   -- what everybody sees. NULL: a draft
    archived_at       TEXT,                      -- set: no longer offered. Copies that people have stay theirs
    revision          INTEGER NOT NULL DEFAULT 1,   -- goes up with every change, so that two administrators notice each other
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    FOREIGN KEY (id, published_version) REFERENCES community_versions (entry_id, number) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE community_versions (
    entry_id     TEXT NOT NULL REFERENCES community_entries (id),
    number       INTEGER NOT NULL CHECK (number > 0),
    seed_version INTEGER,                        -- the version that came with the app. NULL: written by an administrator
    title        TEXT NOT NULL CHECK (title <> ''),
    summary      TEXT NOT NULL CHECK (summary <> ''),
    content      TEXT NOT NULL CHECK (content <> ''),
    format       TEXT NOT NULL CHECK (format IN ('plain', 'gfm-v1')),
    craft        TEXT NOT NULL CHECK (craft IN ('crochet', 'knitting', 'other')),
    language     TEXT NOT NULL,                  -- of the content, not of the screens
    details_json TEXT NOT NULL,                  -- the same fields as pattern_details
    tested       INTEGER NOT NULL DEFAULT 0 CHECK (tested IN (0, 1)),   -- 1: somebody states that it was made and checked
    attribution  TEXT NOT NULL CHECK (attribution <> ''),
    permission   TEXT NOT NULL CHECK (permission <> ''),                -- why it may be offered here
    terms_name   TEXT NOT NULL CHECK (terms_name <> ''),
    terms        TEXT NOT NULL CHECK (terms <> ''),
    sha256       TEXT NOT NULL CHECK (length(sha256) = 64),             -- of everything above from title on
    created_by   TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    PRIMARY KEY (entry_id, number),
    UNIQUE (entry_id, seed_version)
);
CREATE TRIGGER community_versions_are_immutable BEFORE UPDATE ON community_versions
BEGIN SELECT RAISE(ABORT, 'community versions are immutable'); END;
CREATE TRIGGER community_versions_are_kept BEFORE DELETE ON community_versions
BEGIN SELECT RAISE(ABORT, 'community versions are kept'); END;
CREATE TRIGGER community_entries_are_kept BEFORE DELETE ON community_entries
BEGIN SELECT RAISE(ABORT, 'community entries are kept'); END;

-- Whose a pattern is. A pattern without a row belongs to the household, as all patterns did before this version.
CREATE TABLE pattern_owners (
    recipe_id TEXT PRIMARY KEY REFERENCES recipes (id) ON DELETE CASCADE ON UPDATE CASCADE,
    user_id   TEXT NOT NULL REFERENCES users (id)   -- an account cannot go while a pattern is its own
);
CREATE INDEX idx_pattern_owners_user ON pattern_owners (user_id);
CREATE TRIGGER pattern_owners_stay BEFORE UPDATE OF user_id ON pattern_owners
BEGIN SELECT RAISE(ABORT, 'a pattern does not change its owner'); END;

-- A label that so far only personal patterns use is known to their owners alone. Without a row it is the household's.
CREATE TABLE label_owners (
    kind    TEXT NOT NULL CHECK (kind IN ('category', 'tag')),
    name    TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users (id),
    PRIMARY KEY (kind, name, user_id)
);

-- Which version a person took, and the copy it became. The row stays when they delete the copy.
CREATE TABLE community_adoptions (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users (id),
    entry_id   TEXT NOT NULL,
    version    INTEGER NOT NULL,
    recipe_id  TEXT REFERENCES recipes (id) ON DELETE SET NULL ON UPDATE CASCADE,
    adopted_at TEXT NOT NULL,
    FOREIGN KEY (entry_id, version) REFERENCES community_versions (entry_id, number)
);
CREATE UNIQUE INDEX idx_community_one_copy ON community_adoptions (user_id, entry_id) WHERE recipe_id IS NOT NULL;
CREATE UNIQUE INDEX idx_community_copy ON community_adoptions (recipe_id) WHERE recipe_id IS NOT NULL;

-- Every request to add that was answered. Sent again, it gets the same answer and makes nothing.
CREATE TABLE community_requests (
    user_id      TEXT NOT NULL REFERENCES users (id),
    operation_id TEXT NOT NULL,
    adoption_id  TEXT NOT NULL REFERENCES community_adoptions (id),
    PRIMARY KEY (user_id, operation_id)
);

-- The same table with one more origin: 'community'.
CREATE TABLE pattern_originals_v6 (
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
    origin     TEXT NOT NULL CHECK (origin IN ('upload', 'paste', 'website', 'found', 'community')),
    source_url TEXT NOT NULL DEFAULT '',
    added_by   TEXT NOT NULL DEFAULT '',
    added_at   TEXT NOT NULL,
    UNIQUE (recipe_id, position)
);
INSERT INTO pattern_originals_v6 SELECT id, recipe_id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at FROM pattern_originals;
DROP TABLE pattern_originals;
ALTER TABLE pattern_originals_v6 RENAME TO pattern_originals;
CREATE INDEX idx_pattern_originals_sha ON pattern_originals (sha256);
CREATE TRIGGER pattern_originals_are_immutable
BEFORE UPDATE OF id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at ON pattern_originals
BEGIN SELECT RAISE(ABORT, 'pattern originals are immutable'); END;
