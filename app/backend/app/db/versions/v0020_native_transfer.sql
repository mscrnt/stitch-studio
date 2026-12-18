-- Passing on an approved written pattern (ARCHITECTURE.md, ADR-032, ST-101C2). Five new tables; every earlier table, row,
-- key, value and hash stays as it is. Nothing here is filled in by the upgrade: no share, copy or Community version gains
-- a written pattern until someone chooses one explicitly.

-- A written pattern as it is passed on (stitch-native-transfer/1, app/native/transfer.py): the canonical bytes of one
-- checked projection, by their hash, and the file it was read from. Never the private document it was made from: what
-- that said for its owner only (notes, reasons, the extraction) is not in these bytes. A row goes only when nothing below
-- and no report uses its bytes any more (app/native/transfers.py sweep()).
CREATE TABLE native_projections (
    sha256            TEXT PRIMARY KEY CHECK (length(sha256) = 64),
    size              INTEGER NOT NULL CHECK (size > 0),
    source_file_sha256 TEXT NOT NULL CHECK (length(source_file_sha256) = 64),
    source_file_size  INTEGER NOT NULL CHECK (source_file_size >= 0),
    source_media_type TEXT NOT NULL CHECK (length(source_media_type) BETWEEN 1 AND 100),
    advisory          INTEGER NOT NULL CHECK (advisory >= 0),
    created_at        TEXT NOT NULL
);
CREATE TRIGGER native_projections_are_immutable BEFORE UPDATE ON native_projections
BEGIN SELECT RAISE(ABORT, 'a passed-on written pattern is immutable'); END;

-- The written pattern a share passes on. revision_id is the owner's own revision it was made from: private to the owner,
-- never followed by anything the recipient, Community or an export sees. The share pins that revision; source_revision_id
-- is the version of the files it was read from. It lasts as long as the share row, ended or not.
CREATE TABLE share_native (
    share_id           TEXT PRIMARY KEY REFERENCES shares (id) ON DELETE CASCADE,
    revision_id        TEXT NOT NULL REFERENCES pattern_revisions (id) ON DELETE CASCADE,
    source_revision_id TEXT NOT NULL,
    transfer_sha256    TEXT NOT NULL REFERENCES native_projections (sha256),
    created_at         TEXT NOT NULL
);
CREATE INDEX share_native_transfer ON share_native (transfer_sha256);
CREATE TRIGGER share_native_is_immutable BEFORE UPDATE ON share_native
BEGIN SELECT RAISE(ABORT, 'what a share passes on does not change'); END;

-- A revision of one's own pattern that carries a written pattern passed on to its owner: by a share, a remix or Community.
-- It has the files of source_revision_id, the source-only revision made with it, and a fingerprint of its own that includes
-- the passed-on bytes. Its owner did not review it: somebody reviewed the conversion before it was passed on.
CREATE TABLE pattern_revision_native_received (
    revision_id        TEXT PRIMARY KEY REFERENCES pattern_revisions (id) ON DELETE CASCADE,
    source_revision_id TEXT NOT NULL REFERENCES pattern_revisions (id) ON DELETE CASCADE,
    transfer_sha256    TEXT NOT NULL REFERENCES native_projections (sha256),
    came_from          TEXT NOT NULL CHECK (came_from IN ('share', 'remix', 'community')),
    created_by         TEXT NOT NULL,
    created_at         TEXT NOT NULL
);
CREATE INDEX pattern_revision_native_received_transfer ON pattern_revision_native_received (transfer_sha256);
CREATE TRIGGER pattern_revision_native_received_is_immutable BEFORE UPDATE ON pattern_revision_native_received
BEGIN SELECT RAISE(ABORT, 'a received written pattern is immutable'); END;

-- The written pattern sent for review in one round. It goes with the round's snapshot when the round is purged.
CREATE TABLE submission_round_native (
    submission_id   TEXT NOT NULL,
    number          INTEGER NOT NULL,
    transfer_sha256 TEXT NOT NULL REFERENCES native_projections (sha256),
    PRIMARY KEY (submission_id, number),
    FOREIGN KEY (submission_id, number) REFERENCES submission_rounds (submission_id, number) ON DELETE CASCADE
);
CREATE INDEX submission_round_native_transfer ON submission_round_native (transfer_sha256);
CREATE TRIGGER submission_round_native_is_immutable BEFORE UPDATE ON submission_round_native
BEGIN SELECT RAISE(ABORT, 'what was sent for review does not change'); END;

-- The written pattern of a published Community version, part of what the version's digest covers.
CREATE TABLE community_version_native (
    entry_id        TEXT NOT NULL,
    number          INTEGER NOT NULL,
    transfer_sha256 TEXT NOT NULL REFERENCES native_projections (sha256),
    PRIMARY KEY (entry_id, number),
    FOREIGN KEY (entry_id, number) REFERENCES community_versions (entry_id, number) ON DELETE CASCADE
);
CREATE INDEX community_version_native_transfer ON community_version_native (transfer_sha256);
CREATE TRIGGER community_version_native_is_immutable BEFORE UPDATE ON community_version_native
BEGIN SELECT RAISE(ABORT, 'a published version does not change'); END;
