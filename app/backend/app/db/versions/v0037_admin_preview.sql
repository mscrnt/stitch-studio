-- A preview is a short-lived, read-only delegation from an active admin sign-in.
CREATE TABLE admin_previews (
 id TEXT PRIMARY KEY,
 token_sha256 TEXT NOT NULL UNIQUE CHECK(length(token_sha256)=64),
 actor_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 target_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 parent_token TEXT NOT NULL REFERENCES sessions(token) ON DELETE CASCADE,
 created_at TEXT NOT NULL,
 expires_at TEXT NOT NULL
);
CREATE INDEX admin_previews_actor ON admin_previews(actor_id,expires_at);
