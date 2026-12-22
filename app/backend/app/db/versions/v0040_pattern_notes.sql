-- What one person wrote down for themselves about one pattern: errata, a link to a technique, a reminder.
-- Theirs alone. Nobody else sees it, administrators included, and no share, Community submission or pattern
-- export carries it. A pattern needs no project for this, and project notes stay where they are.
CREATE TABLE pattern_notes (
 recipe_id TEXT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 body TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
 updated_at TEXT NOT NULL,
 PRIMARY KEY (recipe_id, user_id)
);
CREATE INDEX pattern_notes_user ON pattern_notes(user_id);
