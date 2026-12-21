-- Requests are private replay receipts. The marker follows the approved version.
CREATE TABLE pattern_authoring_requests (
 id TEXT PRIMARY KEY,
 owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),
 recipe_id TEXT REFERENCES recipes(id) ON DELETE SET NULL,
 run_id TEXT REFERENCES native_import_runs(id) ON DELETE SET NULL,
 source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
 plan_json TEXT NOT NULL CHECK(length(plan_json)<=800000),
 created_at TEXT NOT NULL
);
CREATE INDEX pattern_authoring_owner ON pattern_authoring_requests(owner_id,recipe_id);
CREATE UNIQUE INDEX pattern_authoring_run ON pattern_authoring_requests(run_id) WHERE run_id IS NOT NULL;
CREATE TABLE pattern_authored_versions (
 revision_id TEXT PRIMARY KEY REFERENCES pattern_revisions(id) ON DELETE CASCADE
);
