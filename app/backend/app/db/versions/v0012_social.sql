-- Profiles, posts and the people who follow, like and comment. Nobody has any of it after this upgrade.

-- A person who chose to take part. Nothing in here comes from the account: the person typed all of it.
CREATE TABLE social_profiles (
    user_id       TEXT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    public_id     TEXT NOT NULL UNIQUE CHECK (length(public_id) = 22),   -- random; what others see in addresses
    display_name  TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 60),
    bio           TEXT NOT NULL DEFAULT '' CHECK (length(bio) <= 500),
    avatar_sha256 TEXT CHECK (avatar_sha256 IS NULL OR length(avatar_sha256) = 64),
    avatar_size   INTEGER,
    visibility    TEXT NOT NULL CHECK (visibility IN ('private', 'members', 'public')),   -- of the profile page, not of posts
    state         TEXT NOT NULL DEFAULT 'on' CHECK (state IN ('on', 'off')),
    version       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    CHECK ((avatar_sha256 IS NULL) = (avatar_size IS NULL))
);

-- A picture sent for a post that is not written yet. Only its sender sees it, and it is gone after a day.
CREATE TABLE social_uploads (
    id           TEXT PRIMARY KEY,
    owner_id     TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    op_id        TEXT NOT NULL,
    sha256       TEXT NOT NULL CHECK (length(sha256) = 64),
    size         INTEGER NOT NULL,
    thumb_sha256 TEXT NOT NULL CHECK (length(thumb_sha256) = 64),
    thumb_size   INTEGER NOT NULL,
    width        INTEGER NOT NULL,
    height       INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    UNIQUE (owner_id, op_id)
);
CREATE INDEX idx_social_uploads_expiry ON social_uploads (expires_at);

CREATE TABLE social_posts (
    id             TEXT PRIMARY KEY,
    author_id      TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    op_id          TEXT NOT NULL,
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),   -- everything that was asked for, to tell a retry from a reuse
    body           TEXT NOT NULL DEFAULT '' CHECK (length(body) <= 5000),
    audience       TEXT NOT NULL CHECK (audience IN ('private', 'selected', 'followers', 'public')),
    state          TEXT NOT NULL DEFAULT 'published' CHECK (state IN ('published', 'withdrawn')),
    broadened_from TEXT REFERENCES social_posts (id) ON DELETE SET NULL,   -- for its author: made anew for a wider audience
    version        INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    withdrawn_at   TEXT,
    edited_at      TEXT,   -- when its words were last changed by its author
    UNIQUE (author_id, op_id),
    CHECK ((state = 'withdrawn') = (withdrawn_at IS NOT NULL))
);
CREATE INDEX idx_social_posts_time ON social_posts (created_at DESC, id DESC);
CREATE INDEX idx_social_posts_author ON social_posts (author_id, created_at DESC, id DESC);

-- Who sees a post for chosen people.
CREATE TABLE social_post_people (
    post_id TEXT NOT NULL REFERENCES social_posts (id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    PRIMARY KEY (post_id, user_id)
);
CREATE INDEX idx_social_post_people_user ON social_post_people (user_id);

-- A post's own reference to a picture. What it was taken from can change or go; this stays.
CREATE TABLE social_media (
    id           TEXT PRIMARY KEY,
    post_id      TEXT NOT NULL REFERENCES social_posts (id) ON DELETE CASCADE,
    position     INTEGER NOT NULL CHECK (position BETWEEN 0 AND 7),
    sha256       TEXT NOT NULL CHECK (length(sha256) = 64),
    size         INTEGER NOT NULL,
    thumb_sha256 TEXT NOT NULL CHECK (length(thumb_sha256) = 64),
    thumb_size   INTEGER NOT NULL,
    width        INTEGER NOT NULL,
    height       INTEGER NOT NULL,
    alt          TEXT NOT NULL DEFAULT '' CHECK (length(alt) <= 500),
    UNIQUE (post_id, position)
);
CREATE INDEX idx_social_media_sha ON social_media (sha256);
CREATE INDEX idx_social_media_thumb ON social_media (thumb_sha256);

-- Asked for, and then let in by the person who is followed. A new request has a new id.
CREATE TABLE social_follows (
    follower_id  TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    author_id    TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    state        TEXT NOT NULL CHECK (state IN ('pending', 'approved')),
    request_id   TEXT NOT NULL UNIQUE,
    requested_at TEXT NOT NULL,
    decided_at   TEXT,
    PRIMARY KEY (follower_id, author_id),
    CHECK (follower_id <> author_id),
    CHECK ((state = 'approved') = (decided_at IS NOT NULL))
);
CREATE INDEX idx_social_follows_author ON social_follows (author_id, state);

CREATE TABLE social_likes (
    post_id    TEXT NOT NULL REFERENCES social_posts (id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (post_id, user_id)
);
CREATE INDEX idx_social_likes_user ON social_likes (user_id);

CREATE TABLE social_comments (
    id             TEXT PRIMARY KEY,
    post_id        TEXT NOT NULL REFERENCES social_posts (id) ON DELETE CASCADE,
    author_id      TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    op_id          TEXT NOT NULL,
    request_sha256 TEXT NOT NULL CHECK (length(request_sha256) = 64),
    body           TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    version        INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    UNIQUE (author_id, op_id)
);
CREATE INDEX idx_social_comments_post ON social_comments (post_id, created_at, id);
CREATE INDEX idx_social_comments_author ON social_comments (author_id);
