-- ST-169: a member imports a PDF of their own Ravelry library into My Library. One row for each import a member
-- asked for, under the id their device chose (op_id): asking again after a lost answer gives the same import, and a
-- file that is already being downloaded or imported for the same Ravelry person is not downloaded again.
-- It holds no token and no download address: the address Ravelry makes for one download is used in memory only.
-- recipe_id follows the waiting import into the library (its id changes when it is confirmed) and is emptied when the
-- pattern goes, which lets the same file be imported again. A copy of the data keeps none of these rows
-- (app/ravelry/copies.py): the imported patterns stay there as ordinary private patterns.
CREATE TABLE ravelry_library_imports (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 op_id TEXT NOT NULL CHECK (length(op_id) BETWEEN 8 AND 64),
 ravelry_user_id INTEGER NOT NULL CHECK (ravelry_user_id > 0),
 volume_id INTEGER NOT NULL CHECK (volume_id > 0),
 attachment_id INTEGER NOT NULL CHECK (attachment_id > 0),
 state TEXT NOT NULL CHECK (state IN ('downloading', 'staged', 'failed', 'cancelled', 'released')),
 recipe_id TEXT REFERENCES recipes(id) ON DELETE SET NULL ON UPDATE CASCADE,
 failure_code TEXT NOT NULL DEFAULT '' CHECK (length(failure_code) <= 64),
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL,
 PRIMARY KEY (user_id, op_id)
);
-- At most one import of the same file for the same member and Ravelry person on its way or in the library.
CREATE UNIQUE INDEX ravelry_library_import_once ON ravelry_library_imports (user_id, ravelry_user_id, attachment_id)
 WHERE state IN ('downloading', 'staged');
CREATE INDEX ravelry_library_import_recipe ON ravelry_library_imports (recipe_id);
-- Where an imported pattern came from, and that it stays private: one row for each pattern imported from a member's own
-- Ravelry library, written in the same transaction that makes it wait in their import queue. Unlike the import rows
-- above it is kept in copies of the data, backups and restores, follows the pattern into the library (its id changes
-- when it is confirmed) and goes only with the pattern. Sharing, remixing and Community publication read it
-- (publishing/rights.py): an import is no permission to pass a pattern on. It names no member, token or Ravelry number.
-- Nothing here is ever changed once written.
CREATE TABLE pattern_provider_origins (
 recipe_id TEXT PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE ON UPDATE CASCADE,
 provider TEXT NOT NULL CHECK (provider = 'ravelry'),
 restriction TEXT NOT NULL CHECK (restriction = 'private'),
 title TEXT NOT NULL CHECK (length(title) <= 300),
 credit TEXT NOT NULL DEFAULT '' CHECK (length(credit) <= 200),
 source_url TEXT NOT NULL DEFAULT '' CHECK (source_url = '' OR (length(source_url) <= 500 AND source_url LIKE 'https://www.ravelry.com/patterns/library/%')),
 added_at TEXT NOT NULL
);
CREATE TRIGGER pattern_provider_origins_are_immutable
BEFORE UPDATE OF provider, restriction, title, credit, source_url, added_at ON pattern_provider_origins
BEGIN SELECT RAISE(ABORT, 'pattern provider origins are immutable'); END;
