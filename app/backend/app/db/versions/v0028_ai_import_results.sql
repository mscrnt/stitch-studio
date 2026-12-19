-- Provider outcomes never contain raw errors, prompts, keys or provider reply envelopes.
CREATE TABLE ai_import_outcomes (
    attempt_id TEXT PRIMARY KEY REFERENCES ai_import_attempts(id) ON DELETE CASCADE,
    code TEXT, created_at TEXT NOT NULL
);
CREATE TABLE ai_import_results (
    attempt_id TEXT PRIMARY KEY REFERENCES ai_import_attempts(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    native_draft_id TEXT NOT NULL UNIQUE REFERENCES native_drafts(id) ON DELETE CASCADE,
    units_json TEXT NOT NULL CHECK(length(units_json)<=131072),
    proposal_json TEXT NOT NULL CHECK(length(proposal_json)<=262144),
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE INDEX ai_import_results_owner ON ai_import_results(owner_id,recipe_id,created_at);
CREATE TRIGGER ai_import_result_fixed BEFORE UPDATE ON ai_import_results
BEGIN SELECT RAISE(ABORT,'ai_import_result_fixed'); END;
-- A chosen target lets several bounded page requests improve the same full native draft.
CREATE TABLE ai_import_result_targets (
    attempt_id TEXT PRIMARY KEY REFERENCES ai_import_results(attempt_id) ON DELETE CASCADE,
    native_draft_id TEXT NOT NULL REFERENCES native_drafts(id) ON DELETE CASCADE
);
CREATE TRIGGER ai_import_result_target_fixed BEFORE UPDATE ON ai_import_result_targets
BEGIN SELECT RAISE(ABORT,'ai_import_result_target_fixed'); END;
