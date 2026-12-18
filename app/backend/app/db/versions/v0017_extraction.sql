-- Private source-text extraction from a saved version of one's own pattern (ARCHITECTURE.md, ADR-029, ST-101A).
-- Only new tables: every earlier table, row and trigger stays as it is. Nothing is extracted by the upgrade.

-- One extraction of one file of one saved pattern version, for the person who owns the pattern. What it reads is fixed
-- when it is asked for: the version, the file and its hash, and the extractor with its settings. Its result is a
-- stitch-source/1 manifest in the file store (result_sha256). A finished extraction is kept for 30 days (expires_at).
CREATE TABLE extraction_jobs (
    id                TEXT PRIMARY KEY,
    owner_id          TEXT NOT NULL,
    recipe_id         TEXT NOT NULL,
    revision_id       TEXT NOT NULL,
    asset_id          TEXT NOT NULL,
    source_sha256     TEXT NOT NULL CHECK (length(source_sha256) = 64),
    source_size       INTEGER NOT NULL CHECK (source_size >= 0),
    media_type        TEXT NOT NULL,
    kind              TEXT NOT NULL CHECK (kind IN ('pdf', 'text')),
    extractor_version TEXT NOT NULL,
    settings_sha256   TEXT NOT NULL CHECK (length(settings_sha256) = 64),
    status            TEXT NOT NULL CHECK (status IN ('queued', 'running', 'complete', 'partial', 'needs_ocr', 'failed', 'cancelled', 'interrupted')),
    failure_code      TEXT CHECK (failure_code IS NULL OR failure_code IN ('asset_missing', 'asset_changed', 'not_utf8', 'empty_source',
                          'source_too_large', 'too_many_pages', 'too_many_words', 'too_many_lines', 'output_too_large', 'unreadable_pdf', 'timeout', 'memory_limit',
                          'manifest_invalid', 'internal')),
    cancel_requested  INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    progress_done     INTEGER NOT NULL DEFAULT 0 CHECK (progress_done >= 0),
    progress_total    INTEGER NOT NULL DEFAULT 0 CHECK (progress_total >= 0),
    page_count        INTEGER,
    word_count        INTEGER,
    uncertain_pages   INTEGER,
    needs_ocr_pages   INTEGER,
    result_sha256     TEXT CHECK (result_sha256 IS NULL OR length(result_sha256) = 64),
    result_size       INTEGER,
    text_sha256       TEXT,
    created_at        TEXT NOT NULL,
    started_at        TEXT,
    finished_at       TEXT,
    expires_at        TEXT,
    CHECK ((result_sha256 IS NULL) = (status NOT IN ('complete', 'partial', 'needs_ocr'))),
    CHECK ((failure_code IS NULL) = (status <> 'failed'))
);
CREATE INDEX extraction_jobs_owner ON extraction_jobs (owner_id, recipe_id, created_at);
CREATE INDEX extraction_jobs_open ON extraction_jobs (status) WHERE status IN ('queued', 'running');

-- Each request that changes an extraction, by the id its sender chose. The same id again answers what it did; the same id
-- with anything else is refused. It outlives what it made, until the account is deleted: sending it again never brings
-- back an expired or deleted result, nor starts new work. Only these few fields are kept.
CREATE TABLE extraction_requests (
    user_id        TEXT NOT NULL,
    operation_id   TEXT NOT NULL,
    purpose        TEXT NOT NULL CHECK (purpose IN ('create', 'cancel', 'delete')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    extraction_id  TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);
