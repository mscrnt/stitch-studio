-- ST-172: a member may let their profile show the Gravatar picture of their verified email address until they upload
-- one of their own. Off for everybody until the member turns it on (app/social/gravatar.py). Only the choice is kept:
-- no address, no identifier and no picture of Gravatar's is ever written to the database.
ALTER TABLE social_profiles ADD COLUMN gravatar INTEGER NOT NULL DEFAULT 0 CHECK (gravatar IN (0, 1));
-- The choice was made for one verified address. When that address is taken away, or another one is confirmed in its
-- place, the choice ends with it; the member can turn it on again for the new address. version moves, so that an app
-- that has the profile open sees the change.
CREATE TRIGGER removed_mailbox_ends_gravatar AFTER DELETE ON mail_identities
BEGIN
  UPDATE social_profiles SET gravatar = 0, version = version + 1 WHERE user_id = OLD.user_id AND gravatar = 1;
END;
CREATE TRIGGER replaced_mailbox_ends_gravatar AFTER UPDATE OF address_key ON mail_identities
WHEN OLD.address_key <> NEW.address_key
BEGIN
  UPDATE social_profiles SET gravatar = 0, version = version + 1 WHERE user_id = OLD.user_id AND gravatar = 1;
END;
