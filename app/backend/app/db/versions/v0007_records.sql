-- What a person writes down about a project beside counts and notes: parts, reminders, working time, photos.
-- Every record has an id that the device chose, and a version. Times are UTC, always written as 2026-12-16T20:15:00.000Z.

CREATE TABLE project_parts (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    name       TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    done       INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    done_at    TEXT,
    position   REAL NOT NULL,
    version    INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);

CREATE TABLE project_reminders (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    note       TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 500),
    due_at     TEXT NOT NULL,
    state      TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'done', 'dismissed')),
    settled_at TEXT,
    version    INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);
CREATE INDEX idx_reminders_due ON project_reminders (due_at) WHERE state = 'open' AND removed_at IS NULL;

-- One stretch of work. The working time of a project is the time that its stretches cover together, so overlap counts once.
CREATE TABLE project_work (
    project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id         TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at   TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 500),
    source     TEXT NOT NULL CHECK (source IN ('timer', 'typed')),
    version    INTEGER NOT NULL CHECK (version > 0),
    removed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (project_id, id),
    CHECK (ended_at > started_at)
);
CREATE INDEX idx_work_started ON project_work (project_id, started_at);

-- The pictures themselves are in the revision store, named after their content. They are not part of any pattern revision.
CREATE TABLE project_photos (
    project_id   TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    id           TEXT NOT NULL,
    caption      TEXT NOT NULL DEFAULT '' CHECK (length(caption) <= 500),
    taken_on     TEXT NOT NULL DEFAULT '',   -- a date without a time zone, as the person gave it
    sha256       TEXT NOT NULL CHECK (length(sha256) = 64),
    size         INTEGER NOT NULL,
    thumb_sha256 TEXT NOT NULL CHECK (length(thumb_sha256) = 64),
    thumb_size   INTEGER NOT NULL,
    width        INTEGER NOT NULL,
    height       INTEGER NOT NULL,
    version      INTEGER NOT NULL CHECK (version > 0),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (project_id, id)
);
CREATE INDEX idx_photos_sha ON project_photos (sha256);
CREATE INDEX idx_photos_thumb_sha ON project_photos (thumb_sha256);

-- Append-only: every request that was carried out, so that repeating it changes nothing, and what the record was afterwards.
-- The revision orders the copies that devices keep.
CREATE TABLE project_record_ops (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
    op_id       TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('part', 'reminder', 'work', 'photo')),
    record_id   TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    version     INTEGER NOT NULL,
    revision    INTEGER NOT NULL,
    values_json TEXT NOT NULL DEFAULT '{}',   -- empty for photos: what a removed one said is gone with it
    created_at  TEXT NOT NULL,
    UNIQUE (project_id, op_id),
    UNIQUE (project_id, revision)
);
CREATE INDEX idx_record_ops_record ON project_record_ops (project_id, kind, record_id, id);
CREATE TRIGGER project_record_ops_are_immutable BEFORE UPDATE ON project_record_ops
BEGIN SELECT RAISE(ABORT, 'record operations are append-only'); END;
