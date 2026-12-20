-- Ephemeral image bytes accompany an existing private request. Earlier tables,
-- snapshots, approvals and files stay unchanged. Request deletion removes them.
CREATE TABLE ai_import_consent_images (
    consent_id TEXT PRIMARY KEY REFERENCES ai_import_consents(id) ON DELETE CASCADE,
    images_json TEXT NOT NULL CHECK(length(images_json)<=3145728 AND json_valid(images_json)
                                   AND json_type(images_json)='array'
                                   AND json_array_length(images_json) BETWEEN 1 AND 4)
);
CREATE TRIGGER ai_import_consent_images_fixed BEFORE UPDATE ON ai_import_consent_images
BEGIN SELECT RAISE(ABORT,'ai_import_consent_images_fixed'); END;
