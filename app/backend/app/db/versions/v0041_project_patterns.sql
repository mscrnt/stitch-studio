-- ST-160: more patterns in a project. A project keeps its own pattern, pinned version and everything written down for it;
-- other patterns of the same person can be added beside it. Each one is pinned to the version it had then and never
-- moves: to read a newer version, remove it and add it again, which makes a new link with a new reading place.
-- recipe_id and revision_id have no ON DELETE on purpose: like a project, a link keeps its version (and an emptied,
-- deleted pattern row) alive, and a deletion that forgot about links fails instead of leaving a link to nothing.
CREATE TABLE project_patterns (
 id TEXT PRIMARY KEY CHECK (length(id) BETWEEN 1 AND 64),
 project_id TEXT NOT NULL REFERENCES project_sessions(id) ON DELETE CASCADE,
 recipe_id TEXT NOT NULL REFERENCES recipes(id),
 revision_id TEXT NOT NULL REFERENCES pattern_revisions(id),
 added_at TEXT NOT NULL,
 UNIQUE (project_id, recipe_id)
);
CREATE INDEX project_patterns_recipe ON project_patterns(recipe_id);
CREATE INDEX project_patterns_revision ON project_patterns(revision_id);

CREATE TRIGGER project_pattern_is_ones_own BEFORE INSERT ON project_patterns BEGIN
 SELECT RAISE(ABORT, 'a project pattern is a version of that pattern')
  WHERE (SELECT recipe_id FROM pattern_revisions WHERE id = NEW.revision_id) IS NOT NEW.recipe_id;
 SELECT RAISE(ABORT, 'a project uses its person''s own pattern')
  WHERE (SELECT user_id FROM pattern_owners WHERE recipe_id = NEW.recipe_id)
        IS NOT (SELECT user_id FROM project_sessions WHERE id = NEW.project_id);
 SELECT RAISE(ABORT, 'that is the project''s own pattern')
  WHERE (SELECT recipe_id FROM project_sessions WHERE id = NEW.project_id) = NEW.recipe_id;
END;

CREATE TRIGGER project_pattern_is_pinned BEFORE UPDATE ON project_patterns BEGIN
 SELECT RAISE(ABORT, 'a project pattern keeps its version');
END;

-- Where the person is in one added pattern. Its own place, by link, so two versions of a pattern never share one and the
-- project's own place, steps and bookmarks stay as they are. No row until something is saved.
CREATE TABLE project_pattern_positions (
 pattern_id TEXT PRIMARY KEY REFERENCES project_patterns(id) ON DELETE CASCADE,
 source TEXT NOT NULL DEFAULT '' CHECK (source IN ('', 'pdf', 'images', 'text')),
 page INTEGER NOT NULL DEFAULT 0 CHECK (page BETWEEN 0 AND 9999),
 page_offset REAL NOT NULL DEFAULT 0 CHECK (page_offset BETWEEN 0 AND 1),
 scroll_y INTEGER NOT NULL DEFAULT 0 CHECK (scroll_y >= 0),
 zoom REAL NOT NULL DEFAULT 1 CHECK (zoom BETWEEN 0.5 AND 4),
 section TEXT NOT NULL DEFAULT '' CHECK (length(section) <= 120),
 native TEXT NOT NULL DEFAULT '' CHECK (length(native) <= 2000),
 chart TEXT NOT NULL DEFAULT '' CHECK (length(chart) <= 2000),
 revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0)
);
