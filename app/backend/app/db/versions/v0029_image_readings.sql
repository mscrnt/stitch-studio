-- Reading copies belong to a frozen set of pictures. Existing revisions, assets,
-- projects, source fingerprints and extraction/native contracts are unchanged.
CREATE TABLE image_readings (
    id TEXT PRIMARY KEY,
    revision_id TEXT NOT NULL UNIQUE REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    anchor_asset_id TEXT NOT NULL REFERENCES pattern_revision_assets(id) ON DELETE CASCADE,
    inputs_json TEXT NOT NULL CHECK(length(inputs_json)<=65536),
    inputs_sha256 TEXT NOT NULL CHECK(length(inputs_sha256)=64),
    pdf_sha256 TEXT NOT NULL CHECK(length(pdf_sha256)=64),
    pdf_size INTEGER NOT NULL CHECK(pdf_size>0 AND pdf_size<=50331648),
    profile TEXT NOT NULL CHECK(profile='image-pages/1'),
    tools_json TEXT NOT NULL CHECK(length(tools_json)<=1000),
    created_at TEXT NOT NULL
);
CREATE INDEX image_readings_pdf ON image_readings(pdf_sha256);
CREATE TRIGGER image_readings_fixed BEFORE UPDATE ON image_readings
BEGIN SELECT RAISE(ABORT,'image_readings_fixed'); END;
