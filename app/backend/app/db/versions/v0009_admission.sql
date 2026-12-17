-- Who may become a member, and what somebody sees without an account.

-- Whether a person was let in at all. Turning an account off and on again (disabled_at) is something else.
-- Everybody who has an account already is a member.
ALTER TABLE users ADD COLUMN admission TEXT NOT NULL DEFAULT 'active' CHECK (admission IN ('active', 'pending', 'rejected'));

-- What the administrators decided for this server: one row, closed to everybody until they say otherwise.
CREATE TABLE access_policy (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    allow_guest_browsing INTEGER NOT NULL DEFAULT 0 CHECK (allow_guest_browsing IN (0, 1)),
    community_visible_to_guests INTEGER NOT NULL DEFAULT 0 CHECK (community_visible_to_guests IN (0, 1)),   -- means nothing while the one above is 0
    registration_mode TEXT NOT NULL DEFAULT 'invite_only' CHECK (registration_mode IN ('invite_only', 'approval_required', 'open')),
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT ''
);
INSERT INTO access_policy (id) VALUES (1);

CREATE TABLE invitations (
    id TEXT PRIMARY KEY,
    grant_sha256 TEXT UNIQUE,              -- of the code in the link, which nobody can look up again
    username TEXT NOT NULL DEFAULT '',     -- set: only for an account with this name
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    closed_at TEXT,
    closed_as TEXT CHECK (closed_as IN ('used', 'withdrawn', 'restored')),
    used_by TEXT REFERENCES users (id) ON DELETE SET NULL,
    -- What is closed has nothing left that could let somebody in.
    CHECK ((grant_sha256 IS NULL) = (closed_at IS NOT NULL) AND (closed_at IS NULL) = (closed_as IS NULL) AND (used_by IS NULL OR closed_as IS 'used'))
);
CREATE INDEX idx_invitations_created ON invitations (created_at);

-- Whoever asks and through whichever route: the database refuses anything else.
CREATE TRIGGER only_members_sign_in BEFORE INSERT ON sessions WHEN (SELECT admission FROM users WHERE id = NEW.user_id) IS NOT 'active'
BEGIN SELECT RAISE(ABORT, 'only a member signs in'); END;
CREATE TRIGGER new_administrator_is_a_member BEFORE INSERT ON users WHEN NEW.is_admin <> 0 AND NEW.admission <> 'active'
BEGIN SELECT RAISE(ABORT, 'an administrator is a member'); END;
CREATE TRIGGER administrator_is_a_member BEFORE UPDATE OF is_admin, admission ON users WHEN NEW.is_admin <> 0 AND NEW.admission <> 'active'
BEGIN SELECT RAISE(ABORT, 'an administrator is a member'); END;
CREATE TRIGGER member_stays_a_member BEFORE UPDATE OF admission ON users WHEN OLD.admission = 'active' AND NEW.admission <> 'active'
BEGIN SELECT RAISE(ABORT, 'a member is turned off, not refused'); END;
CREATE TRIGGER closed_invitation_stays_closed BEFORE UPDATE OF grant_sha256, closed_at, closed_as, username, expires_at ON invitations WHEN OLD.closed_at IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'a closed invitation stays closed'); END;
