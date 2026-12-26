"""ST-195: a changed cover never leaves a browser with the old picture under the current version. Run by test_covers.py in
a fresh process with disposable storage.

ST-193 lets a browser keep a thumbnail asked for under its current version for a day. So the version is saved before
the new file is put in place: if the version cannot be saved, the old file stays; if the file cannot be written, there
is only a version too many; and while a cover changes, its new version is not kept."""
import errno
import sqlite3
import unittest
from unittest import mock

from app.core.database import database
from app.core.paths import DATA_DIR
from app.recipes import files
from project_scenarios import Household, picture

KEPT, ASKED = "private, max-age=86400", "private, no-cache"


class Covers(Household):
    def setUp(self):
        self.recipe = self.pattern(("one.png", picture("teal"), "image/png"), ("two.png", picture("navy"), "image/png"),
                                   title="Covered")
        with database() as conn:
            self.names = [row[0] for row in conn.execute(
                "SELECT stored_as FROM pattern_originals WHERE recipe_id=? ORDER BY position", (self.recipe,))]
        self.before = (self.version(), self.cover())
        self.assertEqual(self.header(self.before[0]), KEPT)

    def version(self):
        with database() as conn:   # not through the API: a change holds the library lock
            return conn.execute("SELECT thumbnail_version FROM recipes WHERE id=?", (self.recipe,)).fetchone()[0]

    def cover(self):
        return (DATA_DIR / self.recipe / "thumbnail.jpg").read_bytes()

    def header(self, version):
        return self.ana.get(f"/api/recipes/{self.recipe}/thumbnail", params={"v": str(version)}).headers["cache-control"]

    def set_cover(self, name):
        return self.ana.post(f"/api/recipes/{self.recipe}/set-thumbnail", json={"source": "image", "filename": name})

    def thumbnail_written(self, act):
        """`act` called where the cover file would be put in place; every other file is put in place as always."""
        real = files.assets.replace

        def replace(path, data):
            if path.name == "thumbnail.jpg":
                act()
            real(path, data)
        return mock.patch.object(files.assets, "replace", replace)

    def test_a_version_that_is_not_saved_leaves_the_old_cover(self):
        real = files.get_db

        class Refusing:
            def __init__(self):
                self.conn = real()

            def __getattr__(self, name):
                return getattr(self.conn, name)

            def commit(self):
                raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(files, "get_db", Refusing), self.assertRaises(sqlite3.OperationalError):
            self.set_cover(self.names[1])
        self.assertEqual((self.version(), self.cover()), self.before, "neither the version nor the file")
        self.assertEqual(self.header(self.before[0]), KEPT, "what a browser keeps under it is still the cover")
        self.ok(self.set_cover(self.names[1]))
        self.assertEqual(self.version(), self.before[0] + 1)
        self.assertNotEqual(self.cover(), self.before[1])

    def test_a_cover_that_is_not_written_costs_only_a_new_version(self):
        def full():
            raise OSError(errno.ENOSPC, "No space left on device")

        with self.thumbnail_written(full):
            self.assertEqual(self.set_cover(self.names[1]).status_code, 500)
            self.assertEqual((self.version(), self.cover()), (self.before[0] + 1, self.before[1]))
            # A change of a picture itself goes through as before; its cover is only not drawn again.
            turned = self.ok(self.ana.post(f"/api/recipes/{self.recipe}/rotate-image", json={"filename": self.names[0], "direction": "cw"}))
            self.assertEqual((turned["thumbnail_version"], self.version(), self.cover()), (self.before[0] + 2, self.before[0] + 2, self.before[1]))
        # The file under the new version is the one there is: kept; the old version is asked for again.
        self.assertEqual((self.header(self.before[0] + 2), self.header(self.before[0])), (KEPT, ASKED))

    def test_a_cover_being_changed_is_not_kept_under_its_new_version(self):
        seen = []
        with self.thumbnail_written(lambda: seen.append((self.version(), self.header(self.version())))):
            changed = self.ok(self.set_cover(self.names[1]))
            for step, body in (("crop", {"points": [[2, 2], [50, 2], [50, 70], [2, 70]]}), ("adjust", {"brightness": 10})):
                self.ok(self.ana.post(f"/api/recipes/{self.recipe}/images/{self.names[0]}/{step}", json=body))
            self.ok(self.ana.post(f"/api/recipes/{self.recipe}/images/{self.names[0]}/restore-original"))
            self.ok(self.ana.delete(f"/api/recipes/{self.recipe}/images/{self.names[1]}"))
            self.ok(self.ana.post(f"/api/recipes/{self.recipe}/add-images", files=[("files", ("three.png", picture("olive"), "image/png"))]))
        first = self.before[0] + 1
        self.assertEqual(changed["thumbnail_version"], first)
        self.assertEqual(seen, [(first + n, ASKED) for n in range(6)], "saved first, and not kept while the file changes")
        self.assertEqual(self.header(first + 5), KEPT, "kept once it is in place")
        self.assertEqual(self.cover(), files._draw_thumbnail(DATA_DIR / self.recipe, "images"), "the last one drawn is in place")

    def test_a_version_is_read_before_it_is_asked_whether_it_is_changing(self):
        """The other way round, a change could begin between the two: its new version seen, its old file kept under it."""
        real = files.get_db
        recipe = self.recipe

        class Begun:   # the SELECT of get_thumbnail sees a change that began just before it
            def __init__(self):
                self.conn = real()

            def __getattr__(self, name):
                return getattr(self.conn, name)

            def execute(self, sql, *args):
                if sql.startswith("SELECT thumbnail_version"):
                    files._COVERS_CHANGING.add(recipe)
                    with database() as other:
                        other.execute("UPDATE recipes SET thumbnail_version=thumbnail_version+1 WHERE id=?", (recipe,))
                return self.conn.execute(sql, *args)

        try:
            with mock.patch.object(files, "get_db", Begun):
                self.assertEqual(self.header(self.before[0] + 1), ASKED)
        finally:
            files._COVERS_CHANGING.discard(recipe)
        self.assertEqual(self.header(self.before[0] + 1), KEPT)

    def test_a_cover_first_drawn_later_is_recorded_once_it_is_there(self):
        with database() as conn:
            conn.execute("UPDATE recipes SET thumbnail_path='' WHERE id=?", (self.recipe,))
        (DATA_DIR / self.recipe / "thumbnail.jpg").unlink()
        path = lambda: self.ok(self.ana.get(f"/api/recipes/{self.recipe}"))["thumbnail_path"]

        def full():
            raise OSError(errno.ENOSPC, "No space left on device")

        with self.thumbnail_written(full):
            self.ok(self.ana.post(f"/api/recipes/{self.recipe}/rotate-image", json={"filename": self.names[0], "direction": "cw"}))
        self.assertEqual((path(), self.version()), ("", self.before[0] + 1), "no cover recorded that is not there")
        self.ok(self.ana.post(f"/api/recipes/{self.recipe}/rotate-image", json={"filename": self.names[0], "direction": "ccw"}))
        self.assertEqual((path(), self.version()), ("thumbnail.jpg", self.before[0] + 2))
        self.assertTrue((DATA_DIR / self.recipe / "thumbnail.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
