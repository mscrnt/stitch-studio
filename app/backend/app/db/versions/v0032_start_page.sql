-- Existing users keep the same resume behavior.
ALTER TABLE user_preferences ADD COLUMN start_page TEXT NOT NULL DEFAULT 'resume'
CHECK (start_page IN ('resume','home','projects','recipes','community','inventory','shared','timeline','stats','help'));
