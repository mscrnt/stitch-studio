-- Which mailbox somebody has shown to be theirs, and the links that were sent to show it or to get back in.

-- The address that a forgotten password may go to: one for an account, and one account for a mailbox.
-- users.email stays what somebody typed in. It proves nothing, so no address from before gets a row here.
CREATE TABLE mail_identities (
    user_id TEXT PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    address TEXT NOT NULL,                 -- as it was written, which is where mail goes
    address_key TEXT NOT NULL UNIQUE,      -- what is compared, see app/mail/addresses.py
    verified_at TEXT NOT NULL
);

-- Links that still work. A used one, and one that no longer counts, is gone.
CREATE TABLE mail_grants (
    number INTEGER PRIMARY KEY AUTOINCREMENT,   -- the order in which they were sent
    purpose TEXT NOT NULL CHECK (purpose IN ('join', 'address', 'reset')),
    user_id TEXT REFERENCES users (id) ON DELETE CASCADE,
    address TEXT NOT NULL,
    address_key TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    token_sha256 TEXT NOT NULL UNIQUE,     -- with the purpose and the name of this library in it. Nobody can look up the link again
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0 CHECK (delivered IN (0, 1)),   -- whether the mail server took the message. One that did not go out still works, in case it did after all
    CHECK ((purpose = 'join') = (user_id IS NULL))   -- who wants to join has no account yet, in no state whatsoever
);
CREATE INDEX idx_mail_grants_account ON mail_grants (user_id);
CREATE INDEX idx_mail_grants_address ON mail_grants (address_key, purpose);

-- Whatever changes an account, and through whichever route: links from before do not outlast it.
CREATE TRIGGER changed_account_ends_links AFTER UPDATE OF password_hash, disabled_at, admission ON users
BEGIN DELETE FROM mail_grants WHERE user_id = NEW.id; END;
CREATE TRIGGER changed_address_ends_its_links AFTER UPDATE OF email ON users
BEGIN DELETE FROM mail_grants WHERE user_id = NEW.id AND purpose = 'address'; END;
CREATE TRIGGER replaced_mailbox_ends_resets AFTER UPDATE ON mail_identities
BEGIN DELETE FROM mail_grants WHERE user_id = OLD.user_id AND purpose = 'reset'; END;
CREATE TRIGGER removed_mailbox_ends_resets AFTER DELETE ON mail_identities
BEGIN DELETE FROM mail_grants WHERE user_id = OLD.user_id AND purpose = 'reset'; END;
-- Leaving open registration ends every sign-up on its way, also if it is opened again later.
CREATE TRIGGER closed_registration_ends_joining AFTER UPDATE OF registration_mode ON access_policy WHEN NEW.registration_mode <> 'open'
BEGIN DELETE FROM mail_grants WHERE purpose = 'join'; END;
