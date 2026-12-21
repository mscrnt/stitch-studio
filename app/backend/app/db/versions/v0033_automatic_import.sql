-- Choices for new imports. Existing imports are not enrolled.
CREATE TABLE import_assistance_preferences (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    ocr_enabled INTEGER NOT NULL DEFAULT 1 CHECK (ocr_enabled IN (0,1)),
    connection_id TEXT REFERENCES ai_import_connections(id) ON DELETE SET NULL,
    version INTEGER NOT NULL CHECK (version>0), updated_at TEXT NOT NULL
);
CREATE TABLE native_import_assistance (
    run_id TEXT PRIMARY KEY REFERENCES native_import_runs(id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL CHECK (enabled IN (0,1)),
    ocr_enabled INTEGER NOT NULL CHECK (ocr_enabled IN (0,1)),
    connection_id TEXT REFERENCES ai_import_connections(id) ON DELETE SET NULL,
    state TEXT NOT NULL CHECK (state IN ('waiting','preparing','sending','review','skipped','failed','cancelled')),
    connection_version INTEGER,
    consent_id TEXT REFERENCES ai_import_consents(id) ON DELETE SET NULL,
    attempt_id TEXT REFERENCES ai_import_attempts(id) ON DELETE SET NULL,
    first_passage INTEGER NOT NULL DEFAULT 1 CHECK (first_passage BETWEEN 1 AND 2001),
    next_passage INTEGER, total INTEGER, batches INTEGER NOT NULL DEFAULT 0,
    quoted_micro INTEGER NOT NULL DEFAULT 0 CHECK (quoted_micro>=0), budget_micro INTEGER,
    base_version INTEGER, base_sha256 TEXT,
    failure_code TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX native_assistance_consent ON native_import_assistance(consent_id);
CREATE INDEX native_assistance_attempt ON native_import_assistance(attempt_id);
