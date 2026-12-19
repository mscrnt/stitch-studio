-- Import-specific provider configuration. No legacy provider or key is adopted.
CREATE TABLE ai_import_connections (
    id TEXT PRIMARY KEY,
    owner_id TEXT REFERENCES users(id) ON DELETE CASCADE,
    scope TEXT NOT NULL CHECK (scope IN ('personal','server')),
    config_json TEXT NOT NULL CHECK (length(config_json)<=10000),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0,1)),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version>0),
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived_at TEXT,
    CHECK ((scope='personal' AND owner_id IS NOT NULL) OR (scope='server' AND owner_id IS NULL))
);
CREATE INDEX ai_import_connection_owner ON ai_import_connections(owner_id,archived_at,created_at,id);
CREATE TRIGGER ai_import_connection_owner_fixed BEFORE UPDATE OF id,owner_id,scope ON ai_import_connections
WHEN NEW.id<>OLD.id OR NEW.owner_id IS NOT OLD.owner_id OR NEW.scope<>OLD.scope
BEGIN SELECT RAISE(ABORT,'ai_import_connection_identity_fixed'); END;

CREATE TABLE ai_import_keys (
    connection_id TEXT PRIMARY KEY REFERENCES ai_import_connections(id) ON DELETE CASCADE,
    api_key TEXT NOT NULL CHECK (length(api_key) BETWEEN 1 AND 8192)
);
CREATE TABLE ai_import_limits (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    currency TEXT NOT NULL CHECK (length(currency)=3),
    monthly_micro INTEGER NOT NULL CHECK (monthly_micro BETWEEN 0 AND 1000000000000),
    job_micro INTEGER NOT NULL CHECK (job_micro BETWEEN 0 AND monthly_micro),
    version INTEGER NOT NULL CHECK (version>0), updated_at TEXT NOT NULL
);
CREATE TABLE ai_import_policy (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    local_origins_json TEXT NOT NULL CHECK (length(local_origins_json)<=10000),
    version INTEGER NOT NULL CHECK (version>0), updated_at TEXT NOT NULL
);
CREATE TABLE ai_import_requests (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    operation_id TEXT NOT NULL, purpose TEXT NOT NULL CHECK (purpose IN ('create','update','archive','limits','policy')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256)=64),
    subject_id TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (user_id,operation_id)
);
