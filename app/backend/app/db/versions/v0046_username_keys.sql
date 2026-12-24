-- ST-170: a username signs in whatever its case. Admin, admin and ADMIN are one account; it keeps the spelling it was
-- made with. username_key is that spelling folded the Unicode way (app/auth/identity.py: NFD, casefold, NFC). The .py of
-- this upgrade fills it for every account there is and only then makes it unique, or refuses to upgrade at all if two
-- accounts already share one: which of them keeps the sign-in is for an administrator to decide, not for an upgrade.
ALTER TABLE users ADD COLUMN username_key TEXT;
-- No account without a key, so none can slip past the unique index. A key must be folded, and for a name of plain
-- printable ASCII it must be exactly the name in lower case. Other names rely on the one helper that every writer uses.
CREATE TRIGGER users_username_key_insert BEFORE INSERT ON users
WHEN NEW.username_key IS NULL OR NEW.username_key = '' OR NEW.username_key <> lower(NEW.username_key)
  OR (NEW.username NOT GLOB '*[^ -~]*' AND NEW.username_key <> lower(NEW.username))
BEGIN
  SELECT RAISE(ABORT, 'username_key_required');
END;
CREATE TRIGGER users_username_key_update BEFORE UPDATE OF username, username_key ON users
WHEN NEW.username_key IS NULL OR NEW.username_key = '' OR NEW.username_key <> lower(NEW.username_key)
  OR (NEW.username NOT GLOB '*[^ -~]*' AND NEW.username_key <> lower(NEW.username))
BEGIN
  SELECT RAISE(ABORT, 'username_key_required');
END;
