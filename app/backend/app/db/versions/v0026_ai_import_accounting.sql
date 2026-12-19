-- Accounting only: no prompt, pattern title, source text, result or credential.
CREATE TABLE ai_import_attempts (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    operation_id TEXT,
    job_id TEXT NOT NULL,
    connection_id TEXT REFERENCES ai_import_connections(id) ON DELETE SET NULL,
    pool_id TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('personal','server')),
    period TEXT NOT NULL CHECK (length(period)=7),
    currency TEXT NOT NULL CHECK (length(currency)=3),
    billing TEXT NOT NULL CHECK (billing IN ('hosted','local')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256)=64),
    consent_sha256 TEXT NOT NULL CHECK (length(consent_sha256)=64),
    snapshot_json TEXT NOT NULL CHECK (length(snapshot_json)<=10000),
    state TEXT NOT NULL CHECK (state IN ('reserved','sending','succeeded','failed','cancelled','unknown')),
    cost_state TEXT NOT NULL CHECK (cost_state IN ('held','estimated','unknown','local','not_sent')),
    reserved_micro INTEGER NOT NULL CHECK (reserved_micro>=0),
    exposure_micro INTEGER NOT NULL CHECK (exposure_micro>=0),
    estimated_cost_micro INTEGER CHECK (estimated_cost_micro>=0),
    usage_json TEXT CHECK (length(usage_json)<=4000),
    settlement_sha256 TEXT CHECK (length(settlement_sha256)=64),
    created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
    UNIQUE(user_id,operation_id)
);
CREATE INDEX ai_import_attempt_person ON ai_import_attempts(user_id,period,scope);
CREATE INDEX ai_import_attempt_pool ON ai_import_attempts(pool_id,period);
CREATE INDEX ai_import_attempt_job ON ai_import_attempts(user_id,job_id);
CREATE TRIGGER ai_import_attempt_snapshot_fixed BEFORE UPDATE OF
    id,job_id,pool_id,scope,period,currency,billing,request_sha256,consent_sha256,snapshot_json,reserved_micro,created_at
    ON ai_import_attempts
BEGIN SELECT RAISE(ABORT,'ai_import_attempt_snapshot_fixed'); END;
CREATE TRIGGER ai_import_attempt_account_gone BEFORE DELETE ON users
BEGIN
    DELETE FROM ai_import_attempts WHERE user_id=OLD.id AND scope='personal';
    UPDATE ai_import_attempts SET user_id=NULL,operation_id=NULL WHERE user_id=OLD.id AND scope='server';
END;
