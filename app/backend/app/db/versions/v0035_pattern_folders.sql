-- Personal organisation. Folder deletion never deletes patterns.
CREATE TABLE pattern_folders (
 id TEXT PRIMARY KEY,
 owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
 name_key TEXT NOT NULL,
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 UNIQUE(owner_id,name_key)
);
CREATE TABLE pattern_folder_members (
 recipe_id TEXT PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
 folder_id TEXT NOT NULL REFERENCES pattern_folders(id) ON DELETE CASCADE
);
CREATE INDEX pattern_folders_owner ON pattern_folders(owner_id);
CREATE INDEX pattern_folder_members_folder ON pattern_folder_members(folder_id);

-- Source versions shared by a post; access always follows the current post audience.
CREATE TABLE social_post_patterns (
 id TEXT PRIMARY KEY,
 post_id TEXT NOT NULL REFERENCES social_posts(id) ON DELETE CASCADE,
 position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 7),
 revision_id TEXT NOT NULL REFERENCES pattern_revisions(id) ON DELETE CASCADE,
 basis TEXT NOT NULL,
 statement TEXT NOT NULL,
 credit_json TEXT NOT NULL,
 UNIQUE(post_id,position)
);
CREATE INDEX social_post_patterns_revision ON social_post_patterns(revision_id);
