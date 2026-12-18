-- Charts read from a pattern's own files (ARCHITECTURE.md, ADR-033, ST-101D1). Four new tables; every earlier table, row,
-- key, value and hash stays as it is. Nothing is filled in by the upgrade: a chart exists only after its owner chose a
-- region of one file of one version, reviewed what was read there and approved it.

-- A chart being read and reviewed: one region of one page of one file of one version of the owner's own pattern. Only the
-- owner sees it. It is kept for 30 days after its last change or end (expires_at); an approved chart lives on in
-- pattern_revision_chart.
CREATE TABLE chart_drafts (
    id                   TEXT PRIMARY KEY,
    owner_id             TEXT NOT NULL,
    recipe_id            TEXT NOT NULL,
    revision_id          TEXT NOT NULL,
    asset_id             TEXT NOT NULL,
    file_sha256          TEXT NOT NULL CHECK (length(file_sha256) = 64),
    file_size            INTEGER NOT NULL CHECK (file_size >= 0),
    media_type           TEXT NOT NULL CHECK (media_type IN ('application/pdf', 'image/png', 'image/jpeg', 'image/webp')),
    selection_json       TEXT NOT NULL CHECK (length(selection_json) BETWEEN 2 AND 4096),
    status               TEXT NOT NULL CHECK (status IN ('queued', 'running', 'open', 'failed', 'cancelled', 'interrupted', 'approved')),
    failure_code         TEXT CHECK (failure_code IS NULL OR failure_code IN ('source_missing', 'source_changed', 'document_invalid',
                             'too_large', 'timeout', 'memory_limit', 'internal', 'no_lattice', 'irregular_lattice', 'several_lattices',
                             'curves', 'raster_content', 'too_many_cells', 'too_many_kinds', 'too_many_texts', 'region_outside',
                             'page_outside', 'unreadable')),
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
    expires_at           TEXT
);
CREATE INDEX chart_drafts_owner ON chart_drafts (owner_id, recipe_id, created_at);
CREATE INDEX chart_drafts_waiting ON chart_drafts (status, created_at);

-- Every version of a draft: the stitch-chart/1 document (app/charts/document.py) and the picture of the region it was read
-- from, both by hash under revisions/blobs. A version never changes.
CREATE TABLE chart_draft_versions (
    draft_id        TEXT NOT NULL REFERENCES chart_drafts (id) ON DELETE CASCADE,
    version         INTEGER NOT NULL CHECK (version >= 1),
    document_sha256 TEXT NOT NULL CHECK (length(document_sha256) = 64),
    document_size   INTEGER NOT NULL CHECK (document_size > 0),
    preview_sha256  TEXT NOT NULL CHECK (length(preview_sha256) = 64),
    preview_size    INTEGER NOT NULL CHECK (preview_size > 0),
    review_sha256   TEXT NOT NULL CHECK (length(review_sha256) = 64),
    blocking        INTEGER NOT NULL CHECK (blocking >= 0),
    advisory        INTEGER NOT NULL CHECK (advisory >= 0),
    origin          TEXT NOT NULL CHECK (origin IN ('extracted', 'edited')),
    created_at      TEXT NOT NULL,
    PRIMARY KEY (draft_id, version)
);
CREATE INDEX chart_draft_versions_document ON chart_draft_versions (document_sha256);
CREATE INDEX chart_draft_versions_preview ON chart_draft_versions (preview_sha256);
CREATE TRIGGER chart_draft_versions_are_immutable BEFORE UPDATE ON chart_draft_versions
BEGIN SELECT RAISE(ABORT, 'a version of a chart draft does not change'); END;

-- One request of a person that changed a chart draft, by the id the client made for it: the same id again answers what it
-- did, the same id for anything else is refused. Kept until the account goes.
CREATE TABLE chart_requests (
    user_id        TEXT NOT NULL,
    operation_id   TEXT NOT NULL,
    purpose        TEXT NOT NULL CHECK (purpose IN ('create', 'reselect', 'save', 'approve', 'cancel', 'delete')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    draft_id       TEXT NOT NULL,
    outcome        TEXT,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

-- The charts of a revision. Every row is the revision's own and complete: a chart approved for it (carried = 0) or one
-- that the version it was made from already had, with that chart's own approver and time (carried = 1). Nothing points at
-- another revision, so a revision that a project keeps keeps its charts, whatever happens to the others.
CREATE TABLE pattern_revision_chart (
    revision_id    TEXT NOT NULL REFERENCES pattern_revisions (id) ON DELETE CASCADE,
    position       INTEGER NOT NULL CHECK (position BETWEEN 0 AND 11),
    chart_sha256   TEXT NOT NULL CHECK (length(chart_sha256) = 64),
    chart_size     INTEGER NOT NULL CHECK (chart_size > 0),
    preview_sha256 TEXT NOT NULL CHECK (length(preview_sha256) = 64),
    preview_size   INTEGER NOT NULL CHECK (preview_size > 0),
    file_sha256    TEXT NOT NULL CHECK (length(file_sha256) = 64),
    file_size      INTEGER NOT NULL CHECK (file_size >= 0),
    media_type     TEXT NOT NULL CHECK (media_type IN ('application/pdf', 'image/png', 'image/jpeg', 'image/webp')),
    source_kind    TEXT NOT NULL CHECK (source_kind IN ('pdf_vector', 'pdf_glyph', 'pdf_raster', 'image_raster')),
    page           INTEGER CHECK (page IS NULL OR page >= 1),
    title          TEXT NOT NULL CHECK (length(title) <= 120),
    source_number  INTEGER NOT NULL CHECK (source_number >= 1),
    advisory       INTEGER NOT NULL CHECK (advisory >= 0),
    blocking       INTEGER NOT NULL CHECK (blocking = 0),
    approved_by    TEXT NOT NULL,
    approved_at    TEXT NOT NULL,
    carried        INTEGER NOT NULL CHECK (carried IN (0, 1)),
    PRIMARY KEY (revision_id, position),
    UNIQUE (revision_id, chart_sha256)
);
CREATE INDEX pattern_revision_chart_sha ON pattern_revision_chart (chart_sha256);
CREATE INDEX pattern_revision_chart_preview ON pattern_revision_chart (preview_sha256);
CREATE TRIGGER pattern_revision_chart_is_immutable BEFORE UPDATE ON pattern_revision_chart
BEGIN SELECT RAISE(ABORT, 'an approved chart is immutable'); END;
