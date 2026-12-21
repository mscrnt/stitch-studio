-- Private, resumable guide choices. Existing native documents and approvals stay unchanged.
CREATE TABLE native_import_guides (
    draft_id TEXT PRIMARY KEY REFERENCES native_drafts(id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version>0),
    stage INTEGER NOT NULL CHECK (stage BETWEEN 0 AND 3),
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 300),
    details_json TEXT NOT NULL CHECK (length(details_json)<=12000),
    base_metadata_sha256 TEXT NOT NULL CHECK (length(base_metadata_sha256)=64),
    updated_at TEXT NOT NULL
);
