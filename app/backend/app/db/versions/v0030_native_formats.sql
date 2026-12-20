-- Old approved documents and transfers remain version 1, byte for byte.
-- Only newly validated version-2 files get a format sidecar.
CREATE TABLE native_formats (
    sha256 TEXT PRIMARY KEY CHECK(length(sha256)=64),
    version INTEGER NOT NULL CHECK(version=2)
);
CREATE TRIGGER native_formats_fixed BEFORE UPDATE ON native_formats
BEGIN SELECT RAISE(ABORT,'native_formats_fixed'); END;
