-- ST-164: sign-in opens My Library unless somebody chose another start page (owner, 2026-12-23).
-- Until now 'resume' was both the default and a choice, and a saved row cannot tell them apart. The default was what
-- nearly everybody had, so 'resume' becomes 'library': whoever had chosen "where I left off" on purpose chooses it again,
-- and from now on 'resume' is only ever a choice. Those rows move to the next version, so an app holding the old row
-- gets 409 "stale" and reads again instead of writing 'resume' back. Every other value and column is kept as it was.
CREATE TABLE user_preferences_v44 (
    user_id       TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    schema        INTEGER NOT NULL DEFAULT 1 CHECK (schema = 1),
    version       INTEGER NOT NULL CHECK (version > 0),
    hidden_json   TEXT NOT NULL DEFAULT '[]' CHECK (length(hidden_json) <= 1000),
    reading_scale REAL NOT NULL DEFAULT 1 CHECK (reading_scale BETWEEN 0.8 AND 2.5),
    updated_at    TEXT NOT NULL,
    start_page    TEXT NOT NULL DEFAULT 'library'
                  CHECK (start_page IN ('library','resume','home','projects','recipes','community','inventory','shared','timeline','stats','help'))
);
INSERT INTO user_preferences_v44 (user_id, schema, version, hidden_json, reading_scale, updated_at, start_page)
    SELECT user_id, schema,
           CASE WHEN start_page = 'resume' THEN version + 1 ELSE version END,
           hidden_json, reading_scale,
           CASE WHEN start_page = 'resume' THEN strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now') ELSE updated_at END,
           CASE WHEN start_page = 'resume' THEN 'library' ELSE start_page END
    FROM user_preferences;
DROP TABLE user_preferences;
ALTER TABLE user_preferences_v44 RENAME TO user_preferences;
