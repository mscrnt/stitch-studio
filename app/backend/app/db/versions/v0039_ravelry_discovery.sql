-- Ravelry discovery with the installation's read-only app credentials. Off until an administrator sets it up.
-- The cache is shared by every member, so it holds projected metadata only: never photos, notes or anything that a
-- member's own Ravelry authorization returned. Credentials and kept results are encrypted (AES-256-GCM) with the
-- installation's key, which is not in the database or a backup; a result is named by a keyed hash of its search.
CREATE TABLE ravelry_settings (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version>0),   -- changes with every setting and with every cache clear
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0,1)),
    username TEXT NOT NULL DEFAULT '' CHECK (length(username)<=256),
    credentials TEXT NOT NULL DEFAULT '' CHECK (length(credentials)<=8192),   -- encrypted with the key of this installation
    ttl_seconds INTEGER NOT NULL DEFAULT 900 CHECK (ttl_seconds=0 OR ttl_seconds BETWEEN 300 AND 86400),   -- 0: keep no results
    retry_until REAL NOT NULL DEFAULT 0   -- after Ravelry asked us to wait (429), for every member
);
INSERT INTO ravelry_settings(singleton) VALUES(1);
CREATE TABLE ravelry_metadata_cache (
    key TEXT PRIMARY KEY CHECK (length(key)=64),   -- HMAC-SHA256 of the search, not the search itself
    generation INTEGER NOT NULL,   -- the settings version that it was fetched with
    payload BLOB NOT NULL CHECK (typeof(payload)='blob' AND length(payload) BETWEEN 29 AND 65564),   -- nonce, sealed page, tag
    etag TEXT CHECK (etag IS NULL OR length(etag)<=512),
    ttl_seconds INTEGER NOT NULL CHECK (ttl_seconds BETWEEN 0 AND 86400),
    checked_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX ravelry_cache_checked ON ravelry_metadata_cache(checked_at);
