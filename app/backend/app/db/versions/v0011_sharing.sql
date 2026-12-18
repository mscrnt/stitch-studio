-- Sharing chosen things with chosen people. Nothing that exists is shared by this upgrade.

-- The name others type to share something with a person. Nobody has one until they choose it.
CREATE TABLE share_names (
    user_id TEXT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    name    TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(name) BETWEEN 3 AND 30),
    made_at TEXT NOT NULL
);

-- One thing, one person, and exactly what they see of it.
CREATE TABLE shares (
    id           TEXT PRIMARY KEY,
    owner_id     TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    recipient_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('item', 'pattern')),
    item_id      TEXT REFERENCES inventory_items (id) ON DELETE CASCADE,
    recipe_id    TEXT REFERENCES recipes (id) ON DELETE CASCADE,
    revision_id  TEXT REFERENCES pattern_revisions (id) ON DELETE CASCADE,   -- the one version that is shown, whatever the pattern becomes
    fields_json  TEXT NOT NULL DEFAULT '[]',   -- an item: the fields chosen besides type and name
    rights_json  TEXT NOT NULL DEFAULT '{}',   -- a pattern: copy, derive, republish; viewing always
    basis        TEXT NOT NULL DEFAULT 'unknown' CHECK (basis IN ('unknown', 'own_work', 'permitted', 'community', 'shared_copy')),
    statement    TEXT NOT NULL DEFAULT '' CHECK (length(statement) <= 1000),   -- what the owner declared. Nobody checked it
    -- A pattern from Community or shared before: its terms and history as they were when it was shared, without ids
    inherited_json TEXT NOT NULL DEFAULT 'null',
    state        TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'ended')),
    ended_by     TEXT NOT NULL DEFAULT '' CHECK (ended_by IN ('', 'owner', 'recipient', 'source', 'name_off', 'replaced')),
    replaces     TEXT REFERENCES shares (id) ON DELETE SET NULL,
    created_at   TEXT NOT NULL,
    ended_at     TEXT,
    CHECK (owner_id <> recipient_id),
    CHECK ((kind = 'item') = (item_id IS NOT NULL AND recipe_id IS NULL AND revision_id IS NULL)),
    CHECK ((kind = 'pattern') = (item_id IS NULL AND recipe_id IS NOT NULL AND revision_id IS NOT NULL)),
    CHECK ((state = 'active') = (ended_at IS NULL AND ended_by = ''))
);
CREATE UNIQUE INDEX one_item_share ON shares (owner_id, recipient_id, item_id) WHERE state = 'active' AND kind = 'item';
CREATE UNIQUE INDEX one_pattern_share ON shares (owner_id, recipient_id, recipe_id) WHERE state = 'active' AND kind = 'pattern';
CREATE INDEX idx_shares_recipient ON shares (recipient_id, state);
CREATE INDEX idx_shares_item ON shares (item_id);
CREATE INDEX idx_shares_recipe ON shares (recipe_id);

-- What a share shows and allows never changes. Something else is a new share. (Only `replaces` may become NULL, when the earlier one goes.)
CREATE TRIGGER shares_stay BEFORE UPDATE OF id, owner_id, recipient_id, kind, item_id, recipe_id, revision_id, fields_json, rights_json, basis, statement, inherited_json, created_at ON shares
BEGIN SELECT RAISE(ABORT, 'a share does not change'); END;
CREATE TRIGGER ended_shares_stay_ended BEFORE UPDATE OF state ON shares WHEN OLD.state = 'ended'
BEGIN SELECT RAISE(ABORT, 'an ended share stays ended'); END;

-- Requests the client numbered, so that a retry makes nothing a second time.
CREATE TABLE share_requests (
    user_id      TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    operation_id TEXT NOT NULL,
    purpose      TEXT NOT NULL CHECK (purpose IN ('create', 'replace', 'copy')),
    share_id     TEXT NOT NULL,   -- no reference: the answer outlives the share
    recipe_id    TEXT REFERENCES recipes (id) ON DELETE SET NULL,   -- a copy, until its person deletes it
    request_sha256 TEXT CHECK (request_sha256 IS NULL OR length(request_sha256) = 64),   -- create and replace: everything that was asked for
    CHECK ((purpose = 'copy') = (request_sha256 IS NULL)),
    PRIMARY KEY (user_id, operation_id)
);

-- Where a person's own copy of a shared pattern comes from, and on which terms. It outlives the share and the source.
CREATE TABLE pattern_copies (
    recipe_id        TEXT PRIMARY KEY REFERENCES recipes (id) ON DELETE CASCADE ON UPDATE CASCADE,
    user_id          TEXT NOT NULL REFERENCES users (id),
    share_id         TEXT NOT NULL,
    source_recipe_id TEXT NOT NULL,
    source_revision  INTEGER NOT NULL,
    title            TEXT NOT NULL,
    credit_json      TEXT NOT NULL,
    basis            TEXT NOT NULL CHECK (basis IN ('unknown', 'own_work', 'permitted', 'community', 'shared_copy')),
    statement        TEXT NOT NULL DEFAULT '',
    rights_json      TEXT NOT NULL,
    community_json   TEXT NOT NULL DEFAULT 'null',
    earlier_json     TEXT NOT NULL DEFAULT 'null',   -- the step before, if it was shared on: by whom, on which terms, and its own earlier step
    copied_at        TEXT NOT NULL
);
CREATE TRIGGER pattern_copies_stay BEFORE UPDATE OF user_id, share_id, source_recipe_id, source_revision, title, credit_json, basis, statement, rights_json, community_json, earlier_json, copied_at ON pattern_copies
BEGIN SELECT RAISE(ABORT, 'where a copy comes from does not change'); END;

-- The same table with one more origin: 'shared'.
CREATE TABLE pattern_originals_v11 (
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
    origin     TEXT NOT NULL CHECK (origin IN ('upload', 'paste', 'website', 'found', 'community', 'shared')),
    source_url TEXT NOT NULL DEFAULT '',
    added_by   TEXT NOT NULL DEFAULT '',
    added_at   TEXT NOT NULL,
    UNIQUE (recipe_id, position)
);
INSERT INTO pattern_originals_v11 SELECT id, recipe_id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at FROM pattern_originals;
DROP TABLE pattern_originals;
ALTER TABLE pattern_originals_v11 RENAME TO pattern_originals;
CREATE INDEX idx_pattern_originals_sha ON pattern_originals (sha256);
CREATE TRIGGER pattern_originals_are_immutable
BEFORE UPDATE OF id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at ON pattern_originals
BEGIN SELECT RAISE(ABORT, 'pattern originals are immutable'); END;
