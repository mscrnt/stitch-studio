-- Remixes and reviewed Community publication. Every entry, version, adoption, share, copy and project pin stays as it was.

-- A Community version whose instructions are files: the PDF or the pictures are the pattern, and `content` holds its summary.
-- Earlier versions are text, and keep their content, their hash and how that hash was made.
ALTER TABLE community_versions ADD COLUMN instructions TEXT NOT NULL DEFAULT 'text' CHECK (instructions IN ('text', 'pdf', 'images'));
ALTER TABLE community_versions ADD COLUMN files_sha256 TEXT CHECK (files_sha256 IS NULL OR length(files_sha256) = 64);

-- Who contributed an entry, if a member did; and whether they took it back. An entry they took back is offered again only
-- with a new version they submit, never by an administrator alone.
ALTER TABLE community_entries ADD COLUMN contributor_id TEXT REFERENCES users (id) ON DELETE SET NULL;
ALTER TABLE community_entries ADD COLUMN author_withdrawn_at TEXT;

-- The files of a Community version. They never change, and stay while the version exists.
CREATE TABLE community_version_media (
    entry_id   TEXT NOT NULL,
    number     INTEGER NOT NULL,
    position   INTEGER NOT NULL CHECK (position >= 0),
    role       TEXT NOT NULL CHECK (role IN ('pdf', 'image', 'page')),
    sha256     TEXT NOT NULL CHECK (length(sha256) = 64),
    size       INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    filename   TEXT NOT NULL,
    PRIMARY KEY (entry_id, number, position),
    FOREIGN KEY (entry_id, number) REFERENCES community_versions (entry_id, number)
);
CREATE INDEX idx_community_media_blob ON community_version_media (sha256);
CREATE TRIGGER community_version_media_stays BEFORE UPDATE ON community_version_media
BEGIN SELECT RAISE(ABORT, 'community versions are immutable'); END;
CREATE TRIGGER community_version_media_is_kept BEFORE DELETE ON community_version_media
BEGIN SELECT RAISE(ABORT, 'community versions are kept'); END;

-- What a Community version allows besides reading and adding a copy: remixing it, and publishing a remix on Community.
-- Without a row it allows neither. 'starter': one of the six shipped versions, exactly as shipped, on its bundled terms.
-- 'contributor': what the member who submitted it chose, within what its own sources allowed. The lineage is public.
CREATE TABLE community_version_rights (
    entry_id     TEXT NOT NULL,
    number       INTEGER NOT NULL,
    derive       INTEGER NOT NULL CHECK (derive IN (0, 1)),
    publish      INTEGER NOT NULL CHECK (publish IN (0, 1) AND publish <= derive),
    basis        TEXT NOT NULL CHECK (basis IN ('starter', 'contributor')),
    lineage_json TEXT NOT NULL DEFAULT 'null',   -- what it was remixed from, as published: titles, credit, terms, changes
    recorded_at  TEXT NOT NULL,
    PRIMARY KEY (entry_id, number),
    FOREIGN KEY (entry_id, number) REFERENCES community_versions (entry_id, number)
);
CREATE TRIGGER community_version_rights_stay BEFORE UPDATE ON community_version_rights
BEGIN SELECT RAISE(ABORT, 'community versions are immutable'); END;
CREATE TRIGGER community_version_rights_are_kept BEFORE DELETE ON community_version_rights
BEGIN SELECT RAISE(ABORT, 'community versions are kept'); END;

-- A remix: a private pattern of its own, made from one exact version that allowed it. Where it comes from never changes.
CREATE TABLE pattern_remixes (
    recipe_id      TEXT PRIMARY KEY REFERENCES recipes (id) ON DELETE CASCADE ON UPDATE CASCADE,
    user_id        TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    source_kind    TEXT NOT NULL CHECK (source_kind IN ('community', 'share', 'own')),
    source_ref     TEXT NOT NULL,   -- an entry id, a share id or one's own pattern: never shown to anybody else
    source_version INTEGER NOT NULL,
    source_sha256  TEXT NOT NULL CHECK (length(source_sha256) = 64),   -- the content of that version
    rights_json    TEXT NOT NULL,   -- derive and publish, as the source allowed them: the most this remix can ever allow
    lineage_json   TEXT NOT NULL,   -- every step before, with its credit and terms, and this one
    credit         TEXT NOT NULL CHECK (length(credit) BETWEEN 1 AND 300),
    changes        TEXT NOT NULL DEFAULT '' CHECK (length(changes) <= 2000),
    depth          INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 16),
    created_at     TEXT NOT NULL
);
CREATE INDEX idx_pattern_remixes_user ON pattern_remixes (user_id);
CREATE TRIGGER pattern_remixes_stay BEFORE UPDATE ON pattern_remixes
BEGIN SELECT RAISE(ABORT, 'where a remix comes from does not change'); END;

-- Requests to remix, so that a retry makes nothing twice, and a deleted remix is not made again.
CREATE TABLE remix_requests (
    user_id        TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    operation_id   TEXT NOT NULL,
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    recipe_id      TEXT REFERENCES recipes (id) ON DELETE SET NULL,
    PRIMARY KEY (user_id, operation_id)
);

-- A member's request to publish a pattern on Community, through its review. The content is in its rounds.
CREATE TABLE community_submissions (
    id              TEXT PRIMARY KEY CHECK (length(id) = 22),
    user_id         TEXT REFERENCES users (id) ON DELETE SET NULL,
    recipe_id       TEXT REFERENCES recipes (id) ON DELETE SET NULL,   -- for the contributor and the check of rights only
    target_entry_id TEXT,   -- a new version of the contributor's own entry; NULL: a new entry
    state           TEXT NOT NULL CHECK (state IN ('pending', 'changes_requested', 'rejected', 'withdrawn', 'approved')),
    round           INTEGER NOT NULL DEFAULT 1 CHECK (round BETWEEN 1 AND 20),
    version         INTEGER NOT NULL DEFAULT 1,
    entry_id        TEXT,   -- what was published
    entry_version   INTEGER,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    closed_at       TEXT,
    purge_after     TEXT,   -- 90 days after it closed, for what was not published
    purged_at       TEXT,
    CHECK ((state = 'approved') = (entry_id IS NOT NULL AND entry_version IS NOT NULL)),
    CHECK ((state IN ('rejected', 'withdrawn', 'approved')) = (closed_at IS NOT NULL AND purge_after IS NOT NULL)),
    CHECK (purged_at IS NULL OR state IN ('rejected', 'withdrawn', 'approved'))
);
CREATE INDEX idx_submissions_user ON community_submissions (user_id, updated_at);
CREATE INDEX idx_submissions_queue ON community_submissions (state, updated_at);

-- One round of a submission: exactly what was sent for review, built by the server from one revision. Never changed;
-- resending after feedback is a new round. Purging empties the content and keeps that it was there.
CREATE TABLE submission_rounds (
    submission_id  TEXT NOT NULL REFERENCES community_submissions (id) ON DELETE CASCADE,
    number         INTEGER NOT NULL CHECK (number BETWEEN 1 AND 20),
    revision_id    TEXT,   -- no reference: the snapshot outlives the pattern
    basis          TEXT NOT NULL CHECK (basis IN ('own_work', 'permitted', 'community', 'shared_copy', 'remix')),
    snapshot_json  TEXT CHECK (snapshot_json IS NULL OR length(snapshot_json) <= 2000000),   -- what is published if approved
    content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
    feedback       TEXT CHECK (feedback IS NULL OR length(feedback) BETWEEN 1 AND 2000),   -- for the contributor
    decided_by     TEXT REFERENCES users (id) ON DELETE SET NULL,
    outcome        TEXT CHECK (outcome IS NULL OR outcome IN ('changes_requested', 'rejected', 'approved', 'withdrawn')),
    created_at     TEXT NOT NULL,
    decided_at     TEXT,
    purged_at      TEXT,
    PRIMARY KEY (submission_id, number),
    CHECK (purged_at IS NULL OR (snapshot_json IS NULL AND feedback IS NULL AND decided_by IS NULL)),
    CHECK (purged_at IS NOT NULL OR snapshot_json IS NOT NULL)
);

-- The files of a round: references into the store of files that never change, so that they stay while the round is kept.
CREATE TABLE submission_media (
    submission_id TEXT NOT NULL,
    round         INTEGER NOT NULL,
    position      INTEGER NOT NULL CHECK (position >= 0),
    role          TEXT NOT NULL CHECK (role IN ('pdf', 'image', 'page')),
    sha256        TEXT NOT NULL CHECK (length(sha256) = 64),
    size          INTEGER NOT NULL,
    media_type    TEXT NOT NULL,
    filename      TEXT NOT NULL,
    PRIMARY KEY (submission_id, round, position),
    FOREIGN KEY (submission_id, round) REFERENCES submission_rounds (submission_id, number) ON DELETE CASCADE
);
CREATE INDEX idx_submission_media_blob ON submission_media (sha256);

-- Requests about submissions, so that a retry does nothing twice. Kept after purging, so that an old request cannot bring
-- content back.
CREATE TABLE publish_requests (
    user_id        TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    operation_id   TEXT NOT NULL,
    purpose        TEXT NOT NULL CHECK (purpose IN ('submit', 'resubmit', 'withdraw')),
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    submission_id  TEXT NOT NULL,
    PRIMARY KEY (user_id, operation_id)
);

-- The same table with one more origin: 'remix'.
CREATE TABLE pattern_originals_v14 (
    id         TEXT PRIMARY KEY,
    recipe_id  TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    position   INTEGER NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('pdf', 'image', 'text', 'markdown', 'page')),
    filename   TEXT NOT NULL,
    media_type TEXT NOT NULL,
    sha256     TEXT NOT NULL CHECK (length(sha256) = 64),
    size       INTEGER NOT NULL,
    stored_as  TEXT NOT NULL DEFAULT '',   -- the working copy in the pattern's folder, if there is one
    -- 'found': in the library before originals were recorded. Whether it was edited earlier is unknown.
    origin     TEXT NOT NULL CHECK (origin IN ('upload', 'paste', 'website', 'found', 'community', 'shared', 'remix')),
    source_url TEXT NOT NULL DEFAULT '',
    added_by   TEXT NOT NULL DEFAULT '',
    added_at   TEXT NOT NULL,
    UNIQUE (recipe_id, position)
);
INSERT INTO pattern_originals_v14 SELECT id, recipe_id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at FROM pattern_originals;
DROP TABLE pattern_originals;
ALTER TABLE pattern_originals_v14 RENAME TO pattern_originals;
CREATE INDEX idx_pattern_originals_sha ON pattern_originals (sha256);
CREATE TRIGGER pattern_originals_are_immutable
BEFORE UPDATE OF id, position, kind, filename, media_type, sha256, size, stored_as, origin, source_url, added_by, added_at ON pattern_originals
BEGIN SELECT RAISE(ABORT, 'pattern originals are immutable'); END;
