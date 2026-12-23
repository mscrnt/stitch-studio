-- ST-152: members connect their own Ravelry accounts (OAuth 2.1, authorization code with PKCE). The installation's
-- OAuth client is separate from the read-only search credentials of v0039 and is nobody's authorization. Its secret,
-- a waiting authorization's verifier and a member's tokens are sealed with the installation's Ravelry key
-- (app/ravelry/secrets.py); a copy of the data keeps none of them (app/ravelry/copies.py).
-- generation changes with every change of the client, its secret or this server's address, and with its removal:
-- what was given under an earlier one (waiting authorizations, connections, answers still on their way) is gone.
CREATE TABLE ravelry_oauth_settings (
 singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
 version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
 generation INTEGER NOT NULL DEFAULT 1 CHECK (generation >= 1),
 client_id TEXT NOT NULL DEFAULT '' CHECK (length(client_id) <= 256),
 client_secret TEXT NOT NULL DEFAULT '' CHECK (length(client_secret) <= 8192),
 origin TEXT NOT NULL DEFAULT '' CHECK (length(origin) <= 300),
 updated_at TEXT NOT NULL DEFAULT ''
);
INSERT INTO ravelry_oauth_settings (singleton) VALUES (1);
-- An authorization on its way: one per member, used once, for ten minutes, bound to the sign-in that asked for it.
-- Only the hash of the state and of the session is kept. The callback claims it (claimed_at) before it asks Ravelry,
-- so a second callback with the same state asks nothing, and the connection is written only while the claimed row is
-- still there: disconnecting, connecting again or a change of the client removes it, and a late answer writes nothing.
-- purpose names the connection it becomes (see below); one authorization at a time per member, whichever it is.
CREATE TABLE ravelry_oauth_pending (
 state_sha256 TEXT PRIMARY KEY CHECK (length(state_sha256) = 64),
 user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
 session_sha256 TEXT NOT NULL CHECK (length(session_sha256) = 64),
 purpose TEXT NOT NULL CHECK (purpose IN ('normal', 'library-pdf')),
 generation INTEGER NOT NULL,
 redirect_uri TEXT NOT NULL,
 verifier TEXT NOT NULL,
 created_at TEXT NOT NULL,
 expires_at TEXT NOT NULL,
 claimed_at TEXT
);
-- A member's connection. purpose 'normal' is the ordinary authorization (offline_access). 'library-pdf' is kept for a
-- later PDF-download authorization: Ravelry's tokens with that scope expire sooner and can end at a rate limit, so it
-- gets a row of its own and never replaces the normal one. This version writes only 'normal'; the wider check is here
-- so that the later slice needs no table rebuild. connection_id is new with every connection and
-- version grows with every change, so an answer that was asked for before a change cannot be written after it.
CREATE TABLE ravelry_connections (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 purpose TEXT NOT NULL CHECK (purpose IN ('normal', 'library-pdf')),
 connection_id TEXT NOT NULL UNIQUE CHECK (length(connection_id) BETWEEN 1 AND 64),
 generation INTEGER NOT NULL,
 version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
 status TEXT NOT NULL CHECK (status IN ('connected', 'reconnect')),
 ravelry_user_id INTEGER NOT NULL,
 ravelry_username TEXT NOT NULL CHECK (length(ravelry_username) BETWEEN 1 AND 128),
 access_token TEXT NOT NULL DEFAULT '',
 refresh_token TEXT NOT NULL DEFAULT '',
 expires_at INTEGER NOT NULL DEFAULT 0,
 scope TEXT NOT NULL DEFAULT '' CHECK (length(scope) <= 512),
 connected_at TEXT NOT NULL,
 refreshed_at TEXT NOT NULL DEFAULT '',
 PRIMARY KEY (user_id, purpose),
 CHECK (status = 'connected' OR (access_token = '' AND refresh_token = ''))
);
