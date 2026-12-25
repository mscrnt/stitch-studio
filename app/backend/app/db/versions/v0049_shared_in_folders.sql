-- ST-187: a pattern somebody shared with a member, filed by that member in one of their own folders, beside their own
-- patterns. A share is in one folder at most; ending the share, or deleting the folder, takes it out.
CREATE TABLE share_folder_members (
 share_id TEXT PRIMARY KEY REFERENCES shares(id) ON DELETE CASCADE,
 folder_id TEXT NOT NULL REFERENCES pattern_folders(id) ON DELETE CASCADE
);
CREATE INDEX share_folder_members_folder ON share_folder_members(folder_id);
