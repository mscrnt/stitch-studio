-- Validated chart material for a chosen audience. No existing grant gains it.
CREATE TABLE chart_projections (
    sha256 TEXT PRIMARY KEY CHECK (length(sha256)=64),
    size INTEGER NOT NULL CHECK (size BETWEEN 1 AND 8388608),
    file_sha256 TEXT NOT NULL CHECK (length(file_sha256)=64),
    file_size INTEGER NOT NULL CHECK (file_size>0),
    media_type TEXT NOT NULL CHECK (media_type IN ('application/pdf','image/png','image/jpeg','image/webp')),
    preview_sha256 TEXT NOT NULL CHECK (length(preview_sha256)=64),
    preview_size INTEGER NOT NULL CHECK (preview_size>0),
    source_kind TEXT NOT NULL CHECK (source_kind IN ('pdf_vector','pdf_glyph','pdf_raster','image_raster')),
    page INTEGER CHECK (page IS NULL OR page>0),
    title TEXT NOT NULL CHECK (length(title)<=120),
    advisory INTEGER NOT NULL CHECK (advisory>=0),
    created_at TEXT NOT NULL
);
CREATE TRIGGER chart_projections_immutable BEFORE UPDATE ON chart_projections
BEGIN SELECT RAISE(ABORT,'a passed-on chart does not change'); END;

CREATE TABLE share_charts (
    share_id TEXT NOT NULL REFERENCES shares(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 11),
    selected_revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    transfer_sha256 TEXT NOT NULL REFERENCES chart_projections(sha256),
    created_at TEXT NOT NULL,
    PRIMARY KEY (share_id,position), UNIQUE (share_id,transfer_sha256)
);
CREATE INDEX share_charts_transfer ON share_charts(transfer_sha256);
CREATE TRIGGER share_charts_immutable BEFORE UPDATE ON share_charts
BEGIN SELECT RAISE(ABORT,'a shared chart does not change'); END;

CREATE TABLE pattern_revision_chart_received (
    revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 11),
    transfer_sha256 TEXT NOT NULL REFERENCES chart_projections(sha256),
    source_number INTEGER NOT NULL CHECK (source_number>0),
    came_from TEXT NOT NULL CHECK (came_from IN ('share','remix','community')),
    created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    carried INTEGER NOT NULL DEFAULT 0 CHECK (carried IN (0,1)),
    PRIMARY KEY (revision_id,position), UNIQUE (revision_id,transfer_sha256)
);
CREATE INDEX received_charts_transfer ON pattern_revision_chart_received(transfer_sha256);
CREATE TRIGGER received_charts_immutable BEFORE UPDATE ON pattern_revision_chart_received
BEGIN SELECT RAISE(ABORT,'a received chart does not change'); END;

CREATE TABLE submission_round_charts (
    submission_id TEXT NOT NULL, number INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 11),
    transfer_sha256 TEXT NOT NULL REFERENCES chart_projections(sha256),
    PRIMARY KEY (submission_id,number,position),
    FOREIGN KEY (submission_id,number) REFERENCES submission_rounds(submission_id,number) ON DELETE CASCADE
);
CREATE INDEX submission_charts_transfer ON submission_round_charts(transfer_sha256);
CREATE TRIGGER submission_charts_immutable BEFORE UPDATE ON submission_round_charts
BEGIN SELECT RAISE(ABORT,'a submitted chart does not change'); END;

CREATE TABLE community_version_charts (
    entry_id TEXT NOT NULL, number INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 11),
    transfer_sha256 TEXT NOT NULL REFERENCES chart_projections(sha256),
    PRIMARY KEY (entry_id,number,position),
    FOREIGN KEY (entry_id,number) REFERENCES community_versions(entry_id,number) ON DELETE CASCADE
);
CREATE INDEX community_charts_transfer ON community_version_charts(transfer_sha256);
CREATE TRIGGER community_charts_immutable BEFORE UPDATE ON community_version_charts
BEGIN SELECT RAISE(ABORT,'a published chart does not change'); END;
