-- Blocking, reports and bounded moderation. Nothing is blocked, reported or hidden after this upgrade.

-- Who somebody has blocked. Only the blocker ever sees their own list. A block works both ways.
CREATE TABLE blocks (
    blocker_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    handle     TEXT NOT NULL UNIQUE CHECK (length(handle) = 22),   -- what the blocker's own list calls it: no account id
    label      TEXT NOT NULL DEFAULT '' CHECK (length(label) <= 60),   -- the name the blocker saw then; never read again from the other person
    created_at TEXT NOT NULL,
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id <> blocked_id)
);
CREATE INDEX idx_blocks_blocked ON blocks (blocked_id);

-- Why a share ended, where shares.ended_by of version 11 has no word for it. The answer of the API says this.
CREATE TABLE share_endings (
    share_id TEXT PRIMARY KEY REFERENCES shares (id) ON DELETE CASCADE,
    cause    TEXT NOT NULL CHECK (cause IN ('blocked', 'moderated')),
    at       TEXT NOT NULL
);

-- What somebody reported, and exactly what they could see of it then. Never public, never in anybody else's export.
CREATE TABLE reports (
    id              TEXT PRIMARY KEY CHECK (length(id) = 22),
    reporter_id     TEXT REFERENCES users (id) ON DELETE SET NULL,   -- gone with the account, and when the report is purged
    op_id           TEXT,
    request_sha256  TEXT CHECK (request_sha256 IS NULL OR length(request_sha256) = 64),
    kind            TEXT NOT NULL CHECK (kind IN ('post', 'comment', 'profile', 'share')),
    subject_id      TEXT NOT NULL,   -- a post, comment, profile (its public id) or share. No reference: the report outlives it
    subject_user_id TEXT REFERENCES users (id) ON DELETE SET NULL,   -- whose it is: for a decision only
    subject_version INTEGER NOT NULL,
    subject_digest  TEXT CHECK (subject_digest IS NULL OR length(subject_digest) = 64),   -- a share: what was shown then (reports.digest)
    reason          TEXT CHECK (reason IS NULL OR length(reason) BETWEEN 1 AND 2000),
    evidence_json   TEXT CHECK (evidence_json IS NULL OR length(evidence_json) <= 65536),
    state           TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'closed')),
    outcome         TEXT CHECK (outcome IN ('dismissed', 'hidden', 'grant_ended')),
    note            TEXT CHECK (note IS NULL OR length(note) BETWEEN 1 AND 1000),   -- the administrator's reason for the decision
    decided_by      TEXT REFERENCES users (id) ON DELETE SET NULL,
    decided_at      TEXT,
    version         INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL,
    purge_after     TEXT,   -- 90 days after the decision, or earlier when an administrator purges it
    purged_at       TEXT,
    UNIQUE (reporter_id, op_id),
    CHECK ((state = 'closed') = (outcome IS NOT NULL AND decided_at IS NOT NULL AND purge_after IS NOT NULL)),
    CHECK (purged_at IS NULL OR (state = 'closed' AND reason IS NULL AND evidence_json IS NULL AND note IS NULL AND reporter_id IS NULL
                                 AND subject_digest IS NULL)),
    CHECK (purged_at IS NOT NULL OR (reason IS NOT NULL AND evidence_json IS NOT NULL))
);
CREATE INDEX idx_reports_queue ON reports (state, created_at);
CREATE INDEX idx_reports_reporter ON reports (reporter_id, state);

-- The pictures and files of a report: its own references to stored files, so that they stay while it is kept.
CREATE TABLE report_media (
    report_id  TEXT NOT NULL REFERENCES reports (id) ON DELETE CASCADE,
    position   INTEGER NOT NULL CHECK (position BETWEEN 0 AND 11),
    role       TEXT NOT NULL CHECK (role IN ('picture', 'avatar', 'item_picture', 'pattern_file')),
    sha256     TEXT NOT NULL CHECK (length(sha256) = 64),
    size       INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    filename   TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (report_id, position)
);
CREATE INDEX idx_report_media_blob ON report_media (sha256);

-- What an administrator hid after a report: a post, a comment, or the social presence of a person (a profile).
-- It stays whatever the author does with the post or profile, until an administrator lifts it. When its report is purged, the
-- hold keeps only what it is about, when it was made and lifted, and whether it is in force: no note and no administrator.
CREATE TABLE social_holds (
    id              TEXT PRIMARY KEY CHECK (length(id) = 22),
    kind            TEXT NOT NULL CHECK (kind IN ('post', 'comment', 'profile')),
    subject_id      TEXT NOT NULL,   -- the post, the comment, or the account of the profile
    subject_user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    report_id       TEXT REFERENCES reports (id) ON DELETE SET NULL,
    created_by      TEXT REFERENCES users (id) ON DELETE SET NULL,
    created_at      TEXT NOT NULL,
    lifted_by       TEXT REFERENCES users (id) ON DELETE SET NULL,
    lifted_at       TEXT,
    lift_reason     TEXT CHECK (lift_reason IS NULL OR length(lift_reason) BETWEEN 1 AND 1000),   -- forgotten with its report
    CHECK (lifted_at IS NOT NULL OR (lift_reason IS NULL AND lifted_by IS NULL))
);
CREATE UNIQUE INDEX one_effective_hold ON social_holds (kind, subject_id) WHERE lifted_at IS NULL;
