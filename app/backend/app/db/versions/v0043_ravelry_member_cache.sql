-- Ravelry discovery and search with a member's own connection (ST-152's next slice, oauth-content-next.md).
-- A member's answers are kept apart from the read-only search's shared cache (ravelry_metadata_cache): each entry
-- belongs to one connection, and goes with it when the member disconnects, connects again, is removed, or the
-- operator's OAuth client changes (ON DELETE CASCADE). Nothing here names the member, and nothing is shared.
-- key is an HMAC of the connection and the search under a key of this installation; payload is the projected page,
-- sealed (AES-256-GCM) and bound to the connection, the key, the OAuth setup's generation and the read-only search
-- settings' version, whose TTL bounds it and whose clearing ends it.
CREATE TABLE ravelry_member_cache (
 connection_id TEXT NOT NULL REFERENCES ravelry_connections(connection_id) ON DELETE CASCADE,
 key TEXT NOT NULL CHECK (length(key) = 64),
 generation INTEGER NOT NULL,
 settings_version INTEGER NOT NULL,
 payload BLOB NOT NULL,
 etag TEXT,
 ttl_seconds INTEGER NOT NULL,
 checked_at REAL NOT NULL,
 expires_at REAL NOT NULL,
 PRIMARY KEY (connection_id, key)
);
-- How long Ravelry asked one connection to wait. Ravelry's limits for a member's authorization are not assumed to be
-- those of the read-only app, so neither waits for the other.
CREATE TABLE ravelry_member_waits (
 connection_id TEXT PRIMARY KEY REFERENCES ravelry_connections(connection_id) ON DELETE CASCADE,
 retry_until REAL NOT NULL
);
