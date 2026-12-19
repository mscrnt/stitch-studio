CREATE TABLE ai_import_consents (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    extraction_id TEXT NOT NULL REFERENCES extraction_jobs(id) ON DELETE CASCADE,
    manifest_sha256 TEXT NOT NULL CHECK(length(manifest_sha256)=64),
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
    payload_json TEXT NOT NULL CHECK(length(payload_json)<=65536),
    snapshot_json TEXT NOT NULL CHECK(length(snapshot_json)<=10000),
    consent_sha256 TEXT NOT NULL CHECK(length(consent_sha256)=64),
    attempt_id TEXT UNIQUE REFERENCES ai_import_attempts(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE INDEX ai_import_consent_owner ON ai_import_consents(owner_id,expires_at);
CREATE TRIGGER ai_import_consent_fixed BEFORE UPDATE OF id,owner_id,recipe_id,revision_id,extraction_id,
    manifest_sha256,payload_sha256,payload_json,snapshot_json,consent_sha256,created_at,expires_at ON ai_import_consents
BEGIN SELECT RAISE(ABORT,'ai_import_consent_fixed'); END;
CREATE TRIGGER ai_import_consent_removed BEFORE DELETE ON ai_import_consents
BEGIN
    UPDATE ai_import_attempts SET state='cancelled',cost_state='not_sent',exposure_micro=0,estimated_cost_micro=0,
        finished_at=strftime('%Y-%m-%dT%H:%M:%f+00:00','now') WHERE id=OLD.attempt_id AND state='reserved';
    UPDATE ai_import_attempts SET state='cancelled',cost_state=CASE billing WHEN 'local' THEN 'local' ELSE 'unknown' END,
        finished_at=strftime('%Y-%m-%dT%H:%M:%f+00:00','now') WHERE id=OLD.attempt_id AND state='sending';
END;

-- Tombstones outlive expiring source bodies. A retry never recreates consent or spending.
CREATE TABLE ai_import_control_requests (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    operation_id TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('preview','confirm','default','reconcile')),
    request_sha256 TEXT NOT NULL CHECK(length(request_sha256)=64),
    subject_id TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(user_id,operation_id)
);
CREATE TABLE ai_import_defaults (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    connection_id TEXT REFERENCES ai_import_connections(id) ON DELETE SET NULL,
    version INTEGER NOT NULL CHECK(version>0)
);
CREATE TABLE ai_import_reconciliations (
    attempt_id TEXT PRIMARY KEY REFERENCES ai_import_attempts(id) ON DELETE CASCADE,
    amount_micro INTEGER NOT NULL CHECK(amount_micro BETWEEN 0 AND 1000000000000),
    currency TEXT NOT NULL CHECK(length(currency)=3),
    recorded_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    recorded_at TEXT NOT NULL
);
CREATE TRIGGER ai_import_reconciliation_fixed BEFORE UPDATE OF attempt_id,amount_micro,currency,recorded_at ON ai_import_reconciliations
BEGIN SELECT RAISE(ABORT,'ai_import_reconciliation_fixed'); END;
