-- Accounts that can be turned off, temporary passwords, and a record of every backup.

ALTER TABLE users ADD COLUMN disabled_at TEXT;       -- set: this account cannot sign in
ALTER TABLE users ADD COLUMN temporary_until TEXT;   -- set: somebody else made this password. It opens nothing but the page for choosing a new one, and only until then
ALTER TABLE users ADD COLUMN totp_pending TEXT;      -- a second factor that is being set up and does not count yet
ALTER TABLE sessions ADD COLUMN failures INTEGER NOT NULL DEFAULT 0;   -- wrong codes for this sign-in

CREATE TABLE backup_runs (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('manual', 'scheduled')),
    -- incomplete: a usable archive, but the library itself had already lost files that it refers to
    status        TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'incomplete', 'failed')),
    started_by    TEXT NOT NULL DEFAULT '',
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    captured_at   TEXT,
    file_name     TEXT NOT NULL DEFAULT '',
    size          INTEGER NOT NULL DEFAULT 0,
    sha256        TEXT NOT NULL DEFAULT '',
    problem       TEXT NOT NULL DEFAULT '',      -- why it failed, as a code for the screen
    summary_json  TEXT NOT NULL DEFAULT '{}',
    removed_at    TEXT                           -- its file was deleted after the time that backups are kept
);
CREATE UNIQUE INDEX idx_backup_runs_one_at_a_time ON backup_runs (status) WHERE status = 'running';
CREATE INDEX idx_backup_runs_started ON backup_runs (started_at);
