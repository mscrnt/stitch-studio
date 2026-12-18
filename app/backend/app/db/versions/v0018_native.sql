-- Written-pattern drafts, their review and approved native content (ARCHITECTURE.md, ADR-030, ST-101B).
-- Only new tables: every earlier table, row, CHECK and trigger stays as it is. Nothing is converted by the upgrade.

-- One draft of one person's own pattern, read from one finished source extraction. The draft keeps its own copy of what it
-- was read from (manifest_sha256 and the file's hash), so the extraction may expire or be deleted without breaking it, and
-- it does not keep the extraction alive. Its document is in the file store (document_sha256), version by version. A draft
-- is kept for 30 days after its last change or end (expires_at); approved content lives on in pattern_revision_native.
CREATE TABLE native_drafts (
    id                   TEXT PRIMARY KEY,
    owner_id             TEXT NOT NULL,
    recipe_id            TEXT NOT NULL,
    revision_id          TEXT NOT NULL,
    asset_id             TEXT NOT NULL,
    extraction_id        TEXT NOT NULL,
    manifest_sha256      TEXT NOT NULL CHECK (length(manifest_sha256) = 64),
    manifest_size        INTEGER NOT NULL CHECK (manifest_size >= 0),
    file_sha256          TEXT NOT NULL CHECK (length(file_sha256) = 64),
    file_size            INTEGER NOT NULL CHECK (file_size >= 0),
    media_type           TEXT NOT NULL,
    kind                 TEXT NOT NULL CHECK (kind IN ('pdf', 'text')),
    settings_json        TEXT NOT NULL,
    status               TEXT NOT NULL CHECK (status IN ('queued', 'running', 'open', 'failed', 'cancelled', 'interrupted', 'approved')),
    failure_code         TEXT CHECK (failure_code IS NULL OR failure_code IN ('source_missing', 'source_changed', 'manifest_invalid', 'too_large',
                             'timeout', 'memory_limit', 'internal')),
    cancel_requested     INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    version              INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
    document_sha256      TEXT CHECK (document_sha256 IS NULL OR length(document_sha256) = 64),
    document_size        INTEGER,
    blocking             INTEGER,
    advisory             INTEGER,
    approved_revision_id TEXT,
    created_at           TEXT NOT NULL,
    started_at           TEXT,
    finished_at          TEXT,
    updated_at           TEXT NOT NULL,
    expires_at           TEXT,
    CHECK ((document_sha256 IS NULL) = (version = 0)),
    CHECK ((failure_code IS NULL) = (status <> 'failed')),
    CHECK ((approved_revision_id IS NULL) = (status <> 'approved'))
);
CREATE INDEX native_drafts_owner ON native_drafts (owner_id, recipe_id, created_at);
CREATE INDEX native_drafts_open ON native_drafts (status) WHERE status IN ('queued', 'running');

-- Every saved version of a draft's document. A version never changes.
CREATE TABLE native_draft_versions (
    draft_id        TEXT NOT NULL REFERENCES native_drafts (id) ON DELETE CASCADE,
    version         INTEGER NOT NULL CHECK (version >= 1),
    document_sha256 TEXT NOT NULL CHECK (length(document_sha256) = 64),
    document_size   INTEGER NOT NULL CHECK (document_size >= 0),
    review_sha256   TEXT NOT NULL CHECK (length(review_sha256) = 64),
    blocking        INTEGER NOT NULL CHECK (blocking >= 0),
    advisory        INTEGER NOT NULL CHECK (advisory >= 0),
    origin          TEXT NOT NULL CHECK (origin IN ('parsed', 'edited')),
    created_at      TEXT NOT NULL,
    PRIMARY KEY (draft_id, version)
);
CREATE TRIGGER native_draft_versions_are_immutable BEFORE UPDATE ON native_draft_versions
BEGIN SELECT RAISE(ABORT, 'draft versions are immutable'); END;

-- Each request that changes a draft, by the id its sender chose: the same id again answers what it did, the same id with
-- anything else is refused. It outlives the draft until the account is deleted, so an old request never brings back an
-- expired or deleted draft. Only these few fields are kept: the outcome is a version number or a revision id.
CREATE TABLE native_requests (
    user_id        TEXT NOT NULL,
    operation_id   TEXT NOT NULL,
    purpose        TEXT NOT NULL CHECK (purpose IN ('create', 'save', 'cancel', 'delete', 'approve')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    draft_id       TEXT NOT NULL,
    outcome        TEXT,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

-- The approved native document of a revision that approval made: beside its assets, never one of them. The revision holds
-- the files of the version that the draft was read from; this row holds the reviewed document and the source manifest.
CREATE TABLE pattern_revision_native (
    revision_id        TEXT PRIMARY KEY REFERENCES pattern_revisions (id) ON DELETE CASCADE,
    source_revision_id TEXT NOT NULL,
    source_number      INTEGER NOT NULL CHECK (source_number >= 1),
    native_sha256      TEXT NOT NULL CHECK (length(native_sha256) = 64),
    native_size        INTEGER NOT NULL CHECK (native_size >= 0),
    manifest_sha256    TEXT NOT NULL CHECK (length(manifest_sha256) = 64),
    manifest_size      INTEGER NOT NULL CHECK (manifest_size >= 0),
    file_sha256        TEXT NOT NULL CHECK (length(file_sha256) = 64),
    blocking           INTEGER NOT NULL CHECK (blocking = 0),
    advisory           INTEGER NOT NULL CHECK (advisory >= 0),
    approved_by        TEXT NOT NULL,
    approved_at        TEXT NOT NULL
);
CREATE INDEX pattern_revision_native_sha ON pattern_revision_native (native_sha256);
CREATE TRIGGER pattern_revision_native_is_immutable BEFORE UPDATE ON pattern_revision_native
BEGIN SELECT RAISE(ABORT, 'approved native content is immutable'); END;
