-- The shared barcode catalog of this installation, with private, reviewed contributions (ARCHITECTURE.md, ADR-016, ADR-027).
-- Only new tables: every earlier table, row, sequence and trigger stays as it is. Nothing is made from anybody's stash:
-- a library starts with an empty catalog, also after this upgrade.

-- One product, by the 13 digits behind every spelling of its barcode. One entry per product, ever: an archived one keeps
-- its number, so a later suggestion for it is a correction and never a second entry.
CREATE TABLE catalog_entries (
    id          TEXT PRIMARY KEY,
    number      TEXT NOT NULL UNIQUE CHECK (length(number) = 13 AND number NOT GLOB '*[^0-9]*'),
    state       TEXT NOT NULL CHECK (state IN ('active', 'archived')),
    revision    INTEGER NOT NULL CHECK (revision > 0),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    archived_at TEXT
);

-- Each approved description of an entry. Never changed: a correction is the next revision. Where it came from is for
-- administrators only, and names no person.
CREATE TABLE catalog_revisions (
    entry_id      TEXT NOT NULL REFERENCES catalog_entries(id),
    revision      INTEGER NOT NULL CHECK (revision > 0),
    fields_json   TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    approved_at   TEXT NOT NULL,
    origin        TEXT NOT NULL CHECK (origin IN ('submission', 'import')),
    submission_id TEXT,
    import_id     TEXT,
    import_row    INTEGER,
    PRIMARY KEY (entry_id, revision)
);

-- A person's suggestion of a new product or of a correction. Private to them and to reviewing administrators.
-- user_id is emptied when the account is deleted; what it proposed is purged then.
CREATE TABLE catalog_submissions (
    id                 TEXT PRIMARY KEY,
    user_id            TEXT REFERENCES users(id) ON DELETE SET NULL,
    kind               TEXT NOT NULL CHECK (kind IN ('new', 'correction')),
    number             TEXT NOT NULL CHECK (length(number) = 13),
    entry_id           TEXT,
    base_revision      INTEGER,
    state              TEXT NOT NULL CHECK (state IN ('pending', 'approved', 'rejected', 'withdrawn')),
    version            INTEGER NOT NULL CHECK (version > 0),
    round              INTEGER NOT NULL CHECK (round > 0),
    published_revision INTEGER,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    closed_at          TEXT,
    purge_after        TEXT,
    purged_at          TEXT,
    CHECK (kind = 'new' OR entry_id IS NOT NULL)
);
CREATE INDEX catalog_submissions_user ON catalog_submissions(user_id, state);
CREATE INDEX catalog_submissions_number ON catalog_submissions(number, state);

-- What was proposed, round by round. A round never changes; changing a suggestion adds the next one.
CREATE TABLE catalog_rounds (
    submission_id TEXT NOT NULL REFERENCES catalog_submissions(id),
    number        INTEGER NOT NULL CHECK (number > 0),
    fields_json   TEXT,
    sha256        TEXT NOT NULL,
    base_revision INTEGER,
    created_at    TEXT NOT NULL,
    outcome       TEXT CHECK (outcome IN ('approved', 'rejected', 'withdrawn', 'superseded')),
    feedback      TEXT CHECK (length(feedback) <= 2000),
    decided_by    TEXT REFERENCES users(id) ON DELETE SET NULL,
    decided_at    TEXT,
    purge_after   TEXT,
    purged_at     TEXT,
    PRIMARY KEY (submission_id, number)
);

-- Requests by their own id: the same one again repeats what it did, and one that was used for something else is refused.
-- They stay when what they made is purged, so that sending them again cannot bring it back.
CREATE TABLE catalog_requests (
    user_id        TEXT NOT NULL,
    operation_id   TEXT NOT NULL,
    purpose        TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    subject_id     TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

-- A file that an administrator uploaded to add products: its bytes in the protected store, how its columns are read,
-- and what was confirmed. Uploading approves nothing; confirming the exact preview does.
CREATE TABLE catalog_imports (
    id              TEXT PRIMARY KEY,
    admin_id        TEXT REFERENCES users(id) ON DELETE SET NULL,
    library         TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN ('uploaded', 'previewed', 'confirmed', 'expired', 'discarded')),
    upload_sha256   TEXT,
    size            INTEGER NOT NULL,
    rows            INTEGER NOT NULL,
    label           TEXT,
    columns_json    TEXT,
    mapping_json    TEXT,
    preview_sha256  TEXT,
    version         INTEGER NOT NULL CHECK (version > 0),
    counts_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    expires_at      TEXT,
    confirmed_at    TEXT,
    raw_purge_after TEXT,
    purged_at       TEXT
);

-- Each row of an import as the preview read it, and what confirming did with it.
CREATE TABLE catalog_import_rows (
    import_id     TEXT NOT NULL REFERENCES catalog_imports(id),
    row           INTEGER NOT NULL CHECK (row > 0),
    number        TEXT,
    fields_json   TEXT,
    issues_json   TEXT NOT NULL DEFAULT '[]',
    relation      TEXT NOT NULL CHECK (relation IN ('new', 'same', 'differs', 'archived', 'invalid', 'duplicate')),
    entry_id      TEXT,
    base_revision INTEGER,
    outcome       TEXT CHECK (outcome IN ('published', 'unchanged', 'kept', 'skipped')),
    revision      INTEGER,
    PRIMARY KEY (import_id, row)
);
