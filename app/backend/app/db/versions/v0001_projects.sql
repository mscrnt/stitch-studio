-- Project workbench: pinned pattern revisions and per-project progress.
-- project_sessions stays the one and only project record; ids never change.

CREATE TABLE pattern_revisions (
    id          TEXT PRIMARY KEY,
    recipe_id   TEXT NOT NULL REFERENCES recipes(id),
    number      INTEGER NOT NULL CHECK (number > 0),
    fingerprint TEXT NOT NULL,
    title       TEXT NOT NULL,
    description TEXT NOT NULL,
    file_type   TEXT NOT NULL,
    -- 'migration': captured while upgrading; earlier content is unknown.
    origin      TEXT NOT NULL CHECK (origin IN ('captured', 'migration')),
    captured_by TEXT NOT NULL DEFAULT '',
    captured_at TEXT NOT NULL,
    UNIQUE (recipe_id, number),
    UNIQUE (recipe_id, fingerprint)
);
CREATE TRIGGER pattern_revisions_are_immutable BEFORE UPDATE ON pattern_revisions
BEGIN SELECT RAISE(ABORT, 'pattern revisions are immutable'); END;

-- 'pdf' and 'image' are originals. 'page' and 'thumbnail' are renderings of them.
CREATE TABLE pattern_revision_assets (
    id          TEXT PRIMARY KEY,
    revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('pdf', 'image', 'page', 'thumbnail')),
    position    INTEGER NOT NULL,
    filename    TEXT NOT NULL,
    media_type  TEXT NOT NULL,
    sha256      TEXT NOT NULL CHECK (length(sha256) = 64),
    size        INTEGER NOT NULL,
    UNIQUE (revision_id, role, position)
);
CREATE INDEX idx_revision_assets_sha ON pattern_revision_assets (sha256);
CREATE TRIGGER pattern_revision_assets_are_immutable BEFORE UPDATE ON pattern_revision_assets
BEGIN SELECT RAISE(ABORT, 'pattern revision assets are immutable'); END;

ALTER TABLE project_sessions ADD COLUMN name TEXT NOT NULL DEFAULT '';
ALTER TABLE project_sessions ADD COLUMN status TEXT NOT NULL DEFAULT 'active'
    CHECK (status IN ('planned', 'active', 'paused', 'completed', 'abandoned', 'frogged'));
ALTER TABLE project_sessions ADD COLUMN revision_id TEXT REFERENCES pattern_revisions(id);
ALTER TABLE project_sessions ADD COLUMN version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE project_sessions ADD COLUMN counter_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE project_sessions ADD COLUMN created_at TEXT NOT NULL DEFAULT '';
ALTER TABLE project_sessions ADD COLUMN updated_at TEXT NOT NULL DEFAULT '';
ALTER TABLE project_sessions ADD COLUMN creation_key TEXT;
UPDATE project_sessions SET
    status = CASE WHEN finished_at IS NULL THEN 'active' ELSE 'completed' END,
    created_at = started_at,
    updated_at = COALESCE(finished_at, started_at);
CREATE UNIQUE INDEX idx_project_creation_key ON project_sessions (user_id, creation_key) WHERE creation_key IS NOT NULL;
CREATE INDEX idx_project_owner ON project_sessions (user_id, status, updated_at);
CREATE TRIGGER project_revision_is_pinned BEFORE UPDATE OF revision_id ON project_sessions
WHEN OLD.revision_id IS NOT NULL AND NEW.revision_id IS NOT OLD.revision_id
BEGIN SELECT RAISE(ABORT, 'a project keeps its pattern revision'); END;

-- value always equals initial_value plus the sum of this counter's event deltas.
CREATE TABLE project_counters (
    project_id    TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    key           TEXT NOT NULL,
    label         TEXT NOT NULL DEFAULT '',
    position      INTEGER NOT NULL,
    initial_value INTEGER NOT NULL DEFAULT 0 CHECK (initial_value BETWEEN 0 AND 999999),
    value         INTEGER NOT NULL DEFAULT 0 CHECK (value BETWEEN 0 AND 999999),
    hidden        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, key)
);

-- Append-only. An undo or redo is a new row that points at the change it reverses.
CREATE TABLE project_counter_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    user_id         TEXT NOT NULL,
    event_id        TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('delta', 'undo', 'redo')),
    counter_key     TEXT NOT NULL,
    delta           INTEGER NOT NULL,
    target_event_id TEXT,
    fingerprint     TEXT NOT NULL,
    value_after     INTEGER NOT NULL,
    revision        INTEGER NOT NULL,
    created_at      TEXT NOT NULL,
    CHECK ((kind = 'delta') = (target_event_id IS NULL)),
    UNIQUE (project_id, user_id, event_id),
    UNIQUE (project_id, revision)
);
CREATE INDEX idx_counter_events_counter ON project_counter_events (project_id, counter_key, kind, id);
CREATE INDEX idx_counter_events_target ON project_counter_events (project_id, target_event_id, id);
CREATE TRIGGER project_counter_events_are_immutable BEFORE UPDATE ON project_counter_events
BEGIN SELECT RAISE(ABORT, 'counter events are append-only'); END;

CREATE TABLE project_notes (
    project_id TEXT PRIMARY KEY REFERENCES project_sessions(id) ON DELETE CASCADE,
    body       TEXT NOT NULL DEFAULT '',
    revision   INTEGER NOT NULL DEFAULT 0
);

-- page and page_offset work on every screen size; scroll_y only carries over old records.
CREATE TABLE project_positions (
    project_id  TEXT PRIMARY KEY REFERENCES project_sessions(id) ON DELETE CASCADE,
    source      TEXT NOT NULL DEFAULT '' CHECK (source IN ('', 'pdf', 'images')),
    page        INTEGER NOT NULL DEFAULT 0,
    page_offset REAL NOT NULL DEFAULT 0,
    scroll_y    INTEGER NOT NULL DEFAULT 0,
    zoom        REAL NOT NULL DEFAULT 1,
    section     TEXT NOT NULL DEFAULT '',
    revision    INTEGER NOT NULL DEFAULT 0
);

-- Where each old shared counter/notes record went. The record itself stays in
-- recipe_knitting_tools. 'unassigned' means no single project clearly owned it.
CREATE TABLE project_legacy_state (
    recipe_id  TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('attributed', 'unassigned', 'adopted')),
    reason     TEXT NOT NULL DEFAULT '',
    project_id TEXT,
    PRIMARY KEY (recipe_id, user_id)
);
