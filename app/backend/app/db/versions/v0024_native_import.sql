-- Local conversion orchestration only. Existing patterns are not enrolled.
CREATE TABLE native_import_runs (
    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    asset_id TEXT REFERENCES pattern_revision_assets(id) ON DELETE SET NULL,
    extraction_id TEXT REFERENCES extraction_jobs(id) ON DELETE SET NULL,
    draft_id TEXT REFERENCES native_drafts(id) ON DELETE SET NULL,
    approved_revision_id TEXT REFERENCES pattern_revisions(id) ON DELETE SET NULL,
    state TEXT NOT NULL CHECK (state IN ('queued','extracting','choices','reading','review','approved','needs_source','failed','interrupted','cancelled')),
    settings_json TEXT NOT NULL CHECK (length(settings_json)<=1000),
    failure_code TEXT CHECK (failure_code IS NULL OR (length(failure_code) BETWEEN 1 AND 64)),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version>0),
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, expires_at TEXT
);
CREATE INDEX native_import_owner ON native_import_runs(owner_id,recipe_id,created_at DESC,id DESC);
CREATE INDEX native_import_work ON native_import_runs(state,created_at,id);
CREATE UNIQUE INDEX native_import_active ON native_import_runs(recipe_id) WHERE state IN ('queued','extracting','choices','reading','review');

CREATE TABLE native_import_requests (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    operation_id TEXT NOT NULL, purpose TEXT NOT NULL CHECK (purpose IN ('start','choices','cancel','finish')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256)=64), run_id TEXT NOT NULL,
    created_at TEXT NOT NULL, PRIMARY KEY (user_id,operation_id)
);
