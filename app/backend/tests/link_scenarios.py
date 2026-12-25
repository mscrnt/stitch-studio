"""ST-187: one file on disk for the same bytes. Run by test_file_links.py in a fresh process with disposable storage.

A pattern's own PDF or picture is a hard link to the stored file with the same SHA-256, also across people; a change to
it is a new file in its place, so the stored one and every other link stay as they were."""
import errno
import hashlib
import os
import shutil
import stat
import time
import unittest
from unittest import mock

from app.core.database import database
from app.core.paths import DATA_DIR
from app.projects import revisions
from app.recipes import repository
from project_scenarios import Household, new_id, picture
from test_stitch_foundation import tiny_pdf


def same(a, b) -> bool:
    return os.stat(a).st_ino == os.stat(b).st_ino


def sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Links(Household):
    maxDiff = None

    def blob_of(self, path):
        return revisions.blob_path(sha(path))

    def test_an_upload_is_one_file_with_its_stored_original(self):
        pdf = tiny_pdf(new_id())
        recipe = self.pattern(("ball.pdf", pdf, "application/pdf"), title="Linked ball")
        working = DATA_DIR / recipe / "recipe.pdf"
        self.assertTrue(same(working, self.blob_of(working)), "the working PDF is the stored original")
        self.assertEqual(working.read_bytes(), pdf)
        self.assertFalse(os.stat(working).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH), "read only, as the stored file")
        # Somebody else with the very same bytes: still one file.
        other = self.pattern(("same.pdf", pdf, "application/pdf"), title="Same ball", client=self.ben)
        theirs = DATA_DIR / other / "recipe.pdf"
        self.assertTrue(same(working, theirs))
        self.assertGreaterEqual(os.stat(working).st_nlink, 3)
        # Deleting one pattern leaves the other whole.
        self.ok(self.ben.delete(f"/api/recipes/{other}"))
        self.assertEqual(working.read_bytes(), pdf)

    def test_a_change_is_a_new_file_and_the_original_stays(self):
        first = picture("teal")
        recipe = self.pattern(("one.png", first, "image/png"), ("two.png", picture("navy"), "image/png"), title="Turned")
        with database() as conn:
            name = conn.execute("SELECT stored_as FROM pattern_originals WHERE recipe_id=? ORDER BY position", (recipe,)).fetchone()[0]
        working = DATA_DIR / recipe / name
        stored = self.blob_of(working)
        self.assertTrue(same(working, stored))
        self.ok(self.ana.post(f"/api/recipes/{recipe}/rotate-image", json={"filename": name, "direction": "cw"}))
        self.assertFalse(same(working, stored), "turned, it is a file of its own")
        self.assertEqual(stored.read_bytes(), first, "the stored original is as it came")
        self.assertEqual(sha(stored), stored.name)
        for step, body in (("crop", {"points": [[2, 2], [50, 2], [50, 70], [2, 70]]}), ("adjust", {"brightness": 10})):
            self.ok(self.ana.post(f"/api/recipes/{recipe}/images/{name}/{step}", json=body))
            self.assertEqual(stored.read_bytes(), first, step)
        self.ok(self.ana.post(f"/api/recipes/{recipe}/images/{name}/restore-original"))
        self.assertEqual(working.read_bytes(), first, "put back as it came")
        self.assertEqual(stored.read_bytes(), first)
        # Recorded again (a project begins), the turned and the restored picture each are one file with their stored copy.
        self.project(recipe)
        self.assertTrue(same(working, self.blob_of(working)))

    def test_a_shared_copy_is_the_same_file(self):
        recipe = self.pattern(title="Passed on")
        self.ok(self.ana.put("/api/sharing/name", json={"name": "ana"}))
        self.ok(self.ben.put("/api/sharing/name", json={"name": "ben"}))
        body = {"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "own_work", "rights": {"copy": True, "derive": True}}
        seen = self.ok(self.ana.post("/api/sharing/preview", json=body))
        share = self.ok(self.ana.post("/api/shares", json={**body, "operation_id": new_id(), "expect": seen["expect"]}))["share"]
        copy = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        self.assertTrue(same(DATA_DIR / recipe / "recipe.pdf", DATA_DIR / copy / "recipe.pdf"))

    def test_what_came_before_is_linked_once_and_counted(self):
        recipe = self.pattern(title="From before")
        working = DATA_DIR / recipe / "recipe.pdf"
        data = working.read_bytes()
        loose = working.with_name("loose.tmp")
        shutil.copyfile(working, loose)
        os.replace(loose, working)   # as a pattern from before this version: a copy beside the stored file
        self.assertFalse(same(working, self.blob_of(working)))
        counts = revisions.link_library()
        self.assertGreaterEqual(counts["linked"], 1)
        self.assertGreaterEqual(counts["bytes_freed"], len(data))
        self.assertTrue(same(working, self.blob_of(working)))
        again = revisions.link_library()
        self.assertEqual(again["linked"], 0, "once")
        self.assertEqual(working.read_bytes(), data)

    def test_without_links_everything_stays_a_copy(self):
        self.addCleanup(setattr, revisions, "_NO_LINKS", False)
        with mock.patch("app.projects.revisions.os.link", side_effect=OSError(errno.EXDEV, "Invalid cross-device link")) as made:
            recipe = self.pattern(title="Elsewhere")
            working = DATA_DIR / recipe / "recipe.pdf"
            self.assertFalse(same(working, self.blob_of(working)))
            self.assertTrue(revisions._NO_LINKS, "a file system without links is found out once")
            tries = made.call_count
            self.assertEqual(revisions.link_library()["linked"], 0)
            self.assertEqual(made.call_count, tries, "and not tried again")
        self.assertEqual(sha(working), self.blob_of(working).name)
        self.assertEqual(list(working.parent.glob(".*.tmp")), [], "nothing left over")

    def test_a_picture_keeps_its_time_so_nothing_looks_changed(self):
        art = picture("plum")
        recipe = self.pattern(("plum.png", art, "image/png"), title="Plum")
        with database() as conn:
            name = conn.execute("SELECT stored_as FROM pattern_originals WHERE recipe_id=?", (recipe,)).fetchone()[0]
        working = DATA_DIR / recipe / name

        def from_before(path, hours):   # a copy beside the stored file, changed some time ago
            loose = path.with_name("loose.tmp")
            shutil.copyfile(path, loose)
            moment = time.time() - hours * 3600
            os.utime(loose, (moment, moment))
            os.replace(loose, path)

        def fingerprint(recipe_id):
            with database() as conn:
                return repository._source_fingerprint(recipe_id, conn)

        from_before(working, 5)
        before = fingerprint(recipe)
        revisions.link_library()
        self.assertTrue(same(working, self.blob_of(working)))
        self.assertEqual(fingerprint(recipe), before, "linked, the picture has not changed for the writing about it")
        # Someone else's same picture, of another time: linked, it would change the first one's time. It stays a copy.
        other = self.pattern(("plum.png", art, "image/png"), title="Plum too", client=self.ben)
        with database() as conn:
            theirs = DATA_DIR / other / conn.execute("SELECT stored_as FROM pattern_originals WHERE recipe_id=?", (other,)).fetchone()[0]
        from_before(theirs, 9)
        counts = revisions.link_library()
        self.assertFalse(same(theirs, working))
        self.assertEqual(fingerprint(recipe), before)
        self.assertEqual(theirs.read_bytes(), art)
        self.assertGreaterEqual(revisions.link_library()["unchanged"], 1, "and is not read again at every start")
        self.assertGreaterEqual(counts["already"], 1)

    def test_a_stored_file_is_kept_and_a_damaged_one_put_right(self):
        data = b"stored once " + new_id().encode()
        digest, _ = revisions.store(data)
        final = revisions.blob_path(digest)
        before = os.stat(final).st_ino
        revisions.store(data)
        self.assertEqual(os.stat(final).st_ino, before, "the same bytes again keep the stored file, and the links to it")
        os.chmod(final, 0o640)
        final.write_bytes(b"X" * len(data))   # damaged on disk, the same size
        os.chmod(final, 0o440)
        loose = DATA_DIR / f"loose-{new_id()}" / "same.bin"
        loose.parent.mkdir(parents=True)
        loose.write_bytes(data)
        self.assertFalse(revisions.link(loose, digest), "never a link to a damaged file")
        self.assertEqual(loose.read_bytes(), data)
        revisions.store(data)
        self.assertEqual(final.read_bytes(), data, "put right")


if __name__ == "__main__":
    unittest.main()
