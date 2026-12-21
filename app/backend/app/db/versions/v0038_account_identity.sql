-- An account is its person's social identity (ST-135). The public name is the account's username; a preferred name is
-- optional, so display_name may now be NULL. Every row and value is kept as it was.
CREATE TABLE social_profiles_v38 (
    user_id       TEXT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    public_id     TEXT NOT NULL UNIQUE CHECK (length(public_id) = 22),
    display_name  TEXT CHECK (display_name IS NULL OR length(display_name) BETWEEN 1 AND 60),   -- a preferred name, or none
    bio           TEXT NOT NULL DEFAULT '' CHECK (length(bio) <= 500),
    avatar_sha256 TEXT CHECK (avatar_sha256 IS NULL OR length(avatar_sha256) = 64),
    avatar_size   INTEGER,
    visibility    TEXT NOT NULL CHECK (visibility IN ('private', 'members', 'public')),
    state         TEXT NOT NULL DEFAULT 'on' CHECK (state IN ('on', 'off')),
    version       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    CHECK ((avatar_sha256 IS NULL) = (avatar_size IS NULL))
);
INSERT INTO social_profiles_v38 (user_id, public_id, display_name, bio, avatar_sha256, avatar_size, visibility, state, version, created_at, updated_at)
    SELECT user_id, public_id, display_name, bio, avatar_sha256, avatar_size, visibility, state, version, created_at, updated_at FROM social_profiles;
DROP TABLE social_profiles;
ALTER TABLE social_profiles_v38 RENAME TO social_profiles;

-- Accounts from before without a profile: the default, members can see it, and nothing is posted. Somebody whose last
-- recorded choice was to delete their social presence gets a closed, empty one instead, so that choice stays made.
INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, created_at, updated_at)
    SELECT u.id, lower(hex(randomblob(11))), NULL, '',
           CASE WHEN left_.action = 'social_profile_deleted' THEN 'private' ELSE 'members' END,
           CASE WHEN left_.action = 'social_profile_deleted' THEN 'off' ELSE 'on' END,
           strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
    FROM users u
    LEFT JOIN (SELECT l.user_id, l.action FROM user_action_log l
               WHERE l.action IN ('social_profile_saved', 'social_profile_deleted')
                 AND NOT EXISTS (SELECT 1 FROM user_action_log l2 WHERE l2.user_id = l.user_id
                                 AND l2.action IN ('social_profile_saved', 'social_profile_deleted')
                                 AND (l2.created_at > l.created_at OR (l2.created_at = l.created_at AND l2.id > l.id)))) left_
        ON left_.user_id = u.id
    WHERE NOT EXISTS (SELECT 1 FROM social_profiles sp WHERE sp.user_id = u.id);

-- Every account made from now on has its profile at once, however it is made. Nothing is posted.
CREATE TRIGGER new_account_has_a_profile AFTER INSERT ON users
BEGIN
    INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, created_at, updated_at)
    VALUES (NEW.id, lower(hex(randomblob(11))), NULL, '', 'members', 'on',
            strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'), strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'));
END;
