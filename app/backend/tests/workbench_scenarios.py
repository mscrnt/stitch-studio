"""Working steps, bookmarks, the selected step and personal preferences (ADR-026), run by test_workbench.py in a fresh
process with disposable storage. Invented patterns and accounts only."""
import io
import json
import sqlite3
import unittest
import zipfile
from contextlib import closing

from app.core.paths import DB_PATH
from project_scenarios import Household, new_id, picture

TEXT = "# Tiny hat\n\nRound 1: 6 sc in a **magic ring**.\n\nRound 2: 2 sc in each st around. (12)\n\nFasten off.\n"
# Shown exactly as it is, in four parts (the third one empty, as the reader shows it): the stars stay stars.
PLAIN = "Round 1: 6 sc *in* ring\nslst\n\nRound 2: inc x6 (12)\n\n\nRound 3: sc around\n"


class Workbench(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        case = cls("runTest")
        cls.pdf_recipe = case.pattern()
        cls.text_recipe = case.pattern(("hat.md", TEXT.encode(), "text/markdown"), title="Tiny hat")
        cls.plain_recipe = case.pattern(("hat.txt", PLAIN.encode(), "text/plain"), title="Plain hat")
        cls.image_recipe = case.pattern(("a.png", picture("red"), "image/png"), ("b.png", picture("blue"), "image/png"), title="Chart")

    def runTest(self):
        pass

    # ── helpers ──
    def send(self, project, kind, record, base, op=None, client=None, **values):
        return (client or self.ana).post(f"/api/projects/{project}/records", json={
            "op_id": op or new_id(), "kind": kind, "id": record, "base_version": base, "set": values})

    def source(self, project, kind):
        return next(item for item in project["revision"]["sources"] if item["source"] == kind)

    def place(self, project, **values):
        return {"source": "", "asset": "", "page": 0, "page_offset": 0, "zoom": 1, "quote": "", **values}

    def rows_of(self, table, project_id):
        return self.rows(f"SELECT * FROM {table} WHERE project_id=?", project_id)

    # ── steps and bookmarks ──
    def test_steps_and_bookmarks_keep_to_the_pinned_revision(self):
        project = self.project(self.text_recipe)
        text = self.source(project, "text")["original"]
        step = self.ok(self.send(project["id"], "cue", "cue-00000001", 0, label="Round 1", body="6 sc in the ring", position=1,
                                 **self.place(project, source="text", asset=text["id"], page=1, quote="6 sc in a magic ring")))
        self.assertEqual((step["record"]["label"], step["record"]["quote"], step["record"]["version"]), ("Round 1", "6 sc in a magic ring", 1))
        own = self.ok(self.send(project["id"], "cue", "cue-00000002", 0, body="Count the stitches", position=2))
        self.assertEqual((own["record"]["source"], own["record"]["asset"]), ("", ""))
        mark = self.ok(self.send(project["id"], "bookmark", "mark-0000001", 0, name="Increase", position=1,
                                 **self.place(project, source="text", asset=text["id"], page=2, page_offset=0.25)))
        self.assertEqual([item["id"] for item in mark["records"]["cues"]], ["cue-00000001", "cue-00000002"])
        self.assertEqual([item["name"] for item in mark["records"]["bookmarks"]], ["Increase"])
        detail = self.read(project["id"])
        self.assertEqual([item["id"] for item in detail["records"]["cues"]], ["cue-00000001", "cue-00000002"])
        # The pattern itself does not change, and its own text knows nothing of the steps.
        self.assertNotIn("6 sc in the ring", self.ana.get(f"/api/recipes/{self.text_recipe}/export?format=text").text)

    def test_a_place_outside_the_pinned_revision_is_refused_before_anything_is_written(self):
        project, other = self.project(self.text_recipe), self.project(self.pdf_recipe)
        pdf = self.source(other, "pdf")["original"]
        text = self.source(project, "text")["original"]
        before = self.rows("SELECT COUNT(*) FROM project_aid_ops")[0][0]
        for values in (
                self.place(project, source="pdf", asset=pdf["id"]),                       # another project's file
                self.place(project, source="pdf", asset=text["id"]),                      # the right file as something else
                self.place(project, source="text", asset="not-an-asset"),                 # unknown
                self.place(project, source="text", asset=text["id"], quote="not in this pattern at all"),
                self.place(project, source="", asset=text["id"]),                         # a file without a place
                self.place(project, page=3)):
            self.refused(self.send(project["id"], "cue", new_id(), 0, body="Step", position=1, **values), 400, "anchor_unknown")
        self.refused(self.send(project["id"], "bookmark", new_id(), 0, name="Nowhere", position=1, **self.place(project)), 400, "anchor_unknown")
        # Somebody else's project, also with a place in it, is the ordinary "not found".
        self.refused(self.send(other["id"], "cue", new_id(), 0, client=self.ben, body="Mine?", position=1), 404, "project_not_found")
        self.refused(self.send(other["id"], "cue", new_id(), 0, client=self.admin, body="Mine?", position=1), 404, "project_not_found")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM project_aid_ops")[0][0], before)
        self.assertEqual(self.rows_of("project_cues", project["id"]) + self.rows_of("project_bookmarks", project["id"]), [])

    def test_a_text_place_is_one_part_with_its_own_words(self):
        """The part that the reader shows, and words inside that part: the same words elsewhere are another place."""
        before = self.rows("SELECT COUNT(*) FROM project_aid_ops")[0][0]
        markdown, plain = self.project(self.text_recipe), self.project(self.plain_recipe)
        self.assertEqual(self.source(plain, "text")["format"], "plain")
        self.assertNotEqual(self.source(markdown, "text")["format"], "plain")
        for project, good, bad in (
                (markdown,
                 # heading, three paragraphs; marks and spacing as the screen shows them
                 [dict(page=0, quote="Tiny hat"), dict(page=1, quote="6 sc in a magic ring."), dict(page=3, quote=""),
                  dict(page=2, quote="2 sc in each st around.\n(12)")],
                 [dict(page=4, quote=""), dict(page=9999, quote=""), dict(page=0, quote="6 sc in a magic ring"),
                  dict(page=2, quote="6 sc"), dict(page=1, quote="magic ring. Round 2"), dict(page=3, quote="Fasten on")]),
                (plain,
                 [dict(page=0, quote="6 sc *in* ring slst"), dict(page=1, quote="inc x6 (12)"), dict(page=3, quote="Round 3")],
                 [dict(page=4, quote=""), dict(page=0, quote="inc x6"), dict(page=1, quote="(12) Round 3")])):
            text = self.source(project, "text")["original"]
            for values in good:
                with self.subTest(project=project["id"], good=values):
                    self.ok(self.send(project["id"], "bookmark", new_id(), 0, name="Here", position=1,
                                      **self.place(project, source="text", asset=text["id"], **values)))
            for values in bad:
                with self.subTest(project=project["id"], bad=values):
                    self.refused(self.send(project["id"], "cue", new_id(), 0, body="Step", position=1,
                                           **self.place(project, source="text", asset=text["id"], **values)), 400, "anchor_unknown")
        # Refused before anything was written: only the good ones are there.
        self.assertEqual(self.rows("SELECT COUNT(*) FROM project_aid_ops")[0][0], before + 7)
        self.assertEqual(self.rows_of("project_cues", markdown["id"]) + self.rows_of("project_cues", plain["id"]), [])

    def test_a_page_or_picture_has_to_be_there(self):
        images = self.project(self.image_recipe)
        first, second = self.source(images, "images")["pages"]
        self.ok(self.send(images["id"], "bookmark", new_id(), 0, name="Chart 2", position=1, **self.place(images, source="images", asset=second["id"], page=1, zoom=2)))
        self.refused(self.send(images["id"], "bookmark", new_id(), 0, name="Wrong", position=1, **self.place(images, source="images", asset=first["id"], page=1)), 400, "anchor_unknown")
        self.refused(self.send(images["id"], "bookmark", new_id(), 0, name="Words", position=1,
                               **self.place(images, source="images", asset=first["id"], quote="sc")), 400, "anchor_unknown")
        pdf = self.project(self.pdf_recipe)
        original = self.source(pdf, "pdf")
        pages = len(original["pages"])
        self.ok(self.send(pdf["id"], "bookmark", new_id(), 0, name="Last", position=1, **self.place(pdf, source="pdf", asset=original["original"]["id"], page=max(pages - 1, 0))))
        self.refused(self.send(pdf["id"], "bookmark", new_id(), 0, name="Beyond", position=1,
                               **self.place(pdf, source="pdf", asset=original["original"]["id"], page=max(pages, 1))), 400, "anchor_unknown")

    def test_a_missing_file_is_not_a_new_place(self):
        project = self.project(self.image_recipe)
        picture_file = self.source(project, "images")["pages"][0]
        from app.projects import revisions
        path = revisions.blob_path(picture_file["sha256"])
        kept = path.read_bytes()
        path.unlink()
        try:
            self.refused(self.send(project["id"], "bookmark", new_id(), 0, name="Gone", position=1,
                                   **self.place(project, source="images", asset=picture_file["id"])), 409, "anchor_unavailable")
        finally:
            path.write_bytes(kept)

    def test_a_repeated_change_is_carried_out_once_and_an_op_id_once_in_both_logs(self):
        project = self.project(self.pdf_recipe)
        change = {"kind": "cue", "id": "cue-repeated", "base_version": 0, "op_id": "op-for-a-cue-1", "set": {"body": "Row 4", "position": 1}}
        first = self.ok(self.ana.post(f"/api/projects/{project['id']}/records", json=change))
        again = self.ok(self.ana.post(f"/api/projects/{project['id']}/records", json=change))
        self.assertEqual((first["replayed"], again["replayed"], again["applied_version"]), (False, True, 1))
        self.assertEqual(len(self.rows_of("project_aid_ops", project["id"])), 1)
        self.refused(self.ana.post(f"/api/projects/{project['id']}/records", json={**change, "set": {"body": "Row 5", "position": 1}}), 409, "op_id_reused")
        # The same op id for a part: one id, one change, whichever log it is in.
        self.refused(self.ana.post(f"/api/projects/{project['id']}/records", json={**change, "kind": "part", "id": "part-xxxx1", "set": {"name": "Body", "position": 1}}),
                     409, "op_id_reused")
        part = self.ok(self.send(project["id"], "part", "part-00001", 0, op="op-for-a-part", name="Body", position=1))
        self.refused(self.ana.post(f"/api/projects/{project['id']}/records", json={**change, "op_id": "op-for-a-part"}), 409, "op_id_reused")
        # The two logs number one sequence: every change has its own revision.
        revisions = sorted([row[0] for row in self.rows("SELECT revision FROM project_record_ops WHERE project_id=?", project["id"])]
                           + [row[0] for row in self.rows("SELECT revision FROM project_aid_ops WHERE project_id=?", project["id"])])
        self.assertEqual(revisions, list(range(1, len(revisions) + 1)))
        self.assertEqual(part["records"]["revision"], revisions[-1])

    def test_changes_made_elsewhere_are_not_overwritten(self):
        project = self.project(self.text_recipe)
        made = self.ok(self.send(project["id"], "cue", "cue-shared", 0, label="Row", body="5 dc", position=1))["record"]
        self.ok(self.send(project["id"], "cue", "cue-shared", made["version"], body="6 dc"))
        stale = self.refused(self.send(project["id"], "cue", "cue-shared", made["version"], body="7 dc"), 409, "stale")
        self.assertEqual((stale["current"]["body"], stale["current"]["version"]), ("6 dc", 2))
        # A field nobody else changed goes in as it is when it was written on the latest version.
        self.ok(self.send(project["id"], "cue", "cue-shared", 2, label="Row 5"))
        # Removed: hidden from the list, kept in the log, and it can be brought back.
        self.ok(self.send(project["id"], "cue", "cue-shared", 3, removed=True))
        self.assertEqual(self.read(project["id"])["records"]["cues"], [])
        self.refused(self.send(project["id"], "cue", "cue-shared", 3, body="late"), 409, "stale")
        self.refused(self.send(project["id"], "cue", "never-there", 4, body="late"), 409, "record_missing")
        back = self.ok(self.send(project["id"], "cue", "cue-shared", 4, removed=False))
        self.assertEqual(back["record"]["body"], "6 dc")
        # From before a restore nothing is known about the version: only accepted when it changes nothing.
        self.refused(self.send(project["id"], "cue", "cue-shared", None, body="other"), 409, "stale")
        self.ok(self.send(project["id"], "cue", "cue-shared", None, body="6 dc"))

    def test_bounds(self):
        project = self.project(self.pdf_recipe)
        for values, field in (({"body": "x" * 2001, "position": 1}, "body"), ({"body": " ", "position": 1}, "body"),
                              ({"body": "a", "label": "x" * 81, "position": 1}, "label"), ({"body": "a", "position": 1, "zoom": 9}, "zoom"),
                              ({"body": "a", "position": 1, "page_offset": 1.5}, "page_offset"), ({"body": "a", "position": 1, "quote": "x" * 121}, "quote")):
            detail = self.refused(self.send(project["id"], "cue", new_id(), 0, **values), 400, "invalid_request")
            self.assertIn(field, detail["message"])
        self.refused(self.send(project["id"], "cue", new_id(), 0, label="no body", position=1), 400, "invalid_request")
        from app.projects import records
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.executemany("INSERT INTO project_bookmarks (project_id, id, name, position, source, asset, version, created_at, updated_at) "
                             "VALUES (?,?,?,?,?,?,1,'t','t')", [(project["id"], f"mark-{number:05d}", "x", number, "pdf", "a") for number in range(records.MOST["bookmark"])])
        pdf = self.source(self.read(project["id"]), "pdf")["original"]
        self.refused(self.send(project["id"], "bookmark", new_id(), 0, name="One more", position=1, **self.place(project, source="pdf", asset=pdf["id"])),
                     409, "too_many_records")

    def test_removing_a_step_changes_no_count_and_moves_no_place(self):
        project = self.project(self.text_recipe)
        for number in (1, 2):
            self.ok(self.send(project["id"], "cue", f"cue-step-{number}", 0, body=f"Round {number}", position=number))
        self.ok(self.count(project["id"], "row", 3))
        place = self.ok(self.ana.put(f"/api/projects/{project['id']}/position", json={"base_revision": 0, "source": "text", "page": 2, "cue": "cue-step-1"}))
        self.assertEqual(place["cue"], "cue-step-1")
        before = self.read(project["id"])
        self.ok(self.send(project["id"], "cue", "cue-step-1", 1, removed=True))
        after = self.read(project["id"])
        self.assertEqual((after["counters"], after["position"]), (before["counters"], before["position"]))
        self.assertEqual([item["id"] for item in after["records"]["cues"]], ["cue-step-2"])
        # A window of the version before knows nothing of steps: its place leaves the step as it is.
        moved = self.ok(self.ana.put(f"/api/projects/{project['id']}/position", json={"base_revision": place["revision"], "source": "text", "page": 3}))
        self.assertEqual((moved["page"], moved["cue"]), (3, "cue-step-1"))
        self.refused(self.ana.put(f"/api/projects/{project['id']}/position", json={"base_revision": moved["revision"], "cue": "not an id!"}), 400, "invalid_request")
        # Moving through the pattern and choosing steps counts nothing.
        self.assertEqual(self.values(self.read(project["id"])["counters"]), self.values(before["counters"]))

    def test_steps_and_bookmarks_go_with_the_project(self):
        project = self.project(self.text_recipe)
        text = self.source(project, "text")["original"]
        self.ok(self.send(project["id"], "cue", "cue-exported", 0, label="Mine", body="Own working step", position=1))
        self.ok(self.send(project["id"], "bookmark", "mark-exported", 0, name="Own bookmark", position=1, **self.place(project, source="text", asset=text["id"], page=2)))
        with zipfile.ZipFile(io.BytesIO(self.ana.get(f"/api/projects/{project['id']}/export?format=zip").content)) as package:
            manifest = json.loads(package.read("manifest.json"))
        self.assertEqual([item["body"] for item in manifest["project"]["working_steps"]], ["Own working step"])
        self.assertEqual([(item["name"], item["asset"]) for item in manifest["project"]["bookmarks"]], [("Own bookmark", text["id"])])
        self.assertIn("own_working_steps_and_project_bookmarks", manifest["included"])
        for address in (f"/api/recipes/{self.text_recipe}/export?format=json", f"/api/recipes/{self.text_recipe}/export?format=markdown"):
            content = self.ana.get(address).content
            self.assertNotIn(b"Own working step", content)
            self.assertNotIn(b"Own bookmark", content)
        self.assertEqual(self.ben.get(f"/api/projects/{project['id']}/export?format=json").status_code, 404)
        self.ok(self.ana.delete(f"/api/projects/{project['id']}"))
        for table in ("project_cues", "project_bookmarks", "project_aid_ops"):
            self.assertEqual(self.rows_of(table, project["id"]), [], table)

    # ── preferences ──
    def test_preferences_are_personal_and_versioned(self):
        fresh = self.ok(self.ben.get("/api/me/preferences"))
        self.assertEqual((fresh["schema"], fresh["version"], fresh["hidden"], fresh["reading_scale"], fresh['start_page']), (1, 0, [], 1.0, 'library'))   # ST-164: My Library unless chosen otherwise
        self.assertNotIn("home", fresh["hideable"])
        self.assertNotIn("settings", fresh["hideable"])
        saved = self.ok(self.ben.put("/api/me/preferences", json={"base_version": 0, "hidden": ["timeline", "stats", "timeline"]}))
        self.assertEqual((saved["version"], saved["hidden"]), (1, ["timeline", "stats"]))
        # A lost answer: the same again changes nothing.
        self.assertEqual(self.ok(self.ben.put("/api/me/preferences", json={"base_version": 0, "hidden": ["stats", "timeline"]}))["version"], 1)
        stale = self.refused(self.ben.put("/api/me/preferences", json={"base_version": 0, "hidden": []}), 409, "stale")
        self.assertEqual(stale["current"]["hidden"], ["timeline", "stats"])
        for refused in ({"base_version": 1, "hidden": ["home"]}, {"base_version": 1, "hidden": ["settings"]}, {"base_version": 1, "hidden": "stats"},
                        {"base_version": 1, "reading_scale": 9}, {"base_version": 1}, {"base_version": 1, "hidden": [], "menu": []}):
            self.refused(self.ben.put("/api/me/preferences", json=refused), 400, "invalid_request")
        self.refused(self.ben.put("/api/me/preferences", json={"schema": 2, "base_version": 1, "hidden": []}), 400, "preferences_schema")
        self.ok(self.ben.put("/api/me/preferences", json={"base_version": 1, "reading_scale": 1.5, 'start_page': 'projects'}))
        self.refused(self.ben.put('/api/me/preferences', json={'base_version': 2, 'start_page': 'admin'}), 400, 'invalid_request')
        # Other settings and moving around the app write nothing here.
        self.ok(self.ben.put("/api/auth/settings", json={"theme": "dark"}))
        self.ok(self.ben.put("/api/auth/settings", json={"theme": "light"}))
        self.ok(self.ben.put("/api/auth/navigation-progress", json={"activeView": "inventory"}))
        now = self.ok(self.ben.get("/api/me/preferences"))
        self.assertEqual((now["version"], now["hidden"], now["reading_scale"], now['start_page']), (2, ["timeline", "stats"], 1.5, 'projects'))
        # Nobody else reads or changes them.
        self.assertEqual(self.ok(self.ana.get("/api/me/preferences"))["hidden"], [])
        self.assertEqual(self.ok(self.admin.get("/api/me/preferences"))["hidden"], [])
        self.assertEqual(len(self.rows("SELECT * FROM user_preferences WHERE user_id=(SELECT id FROM users WHERE username='ben')")), 1)

    def test_a_turned_off_account_changes_nothing(self):
        project = self.project(self.pdf_recipe)
        ana = self.ana_user["id"]
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute("UPDATE users SET disabled_at='2026-12-17T00:00:00Z' WHERE id=?", (ana,))
        try:
            from unittest import mock
            from app.projects import preferences, records
            user = {**self.ana_user}
            with mock.patch("app.projects.records._own", return_value={"revision_id": project["revision_id"]}):
                with self.assertRaises(Exception) as caught:
                    records.change(project["id"], {"op_id": new_id(), "kind": "cue", "id": new_id(), "base_version": 0, "set": {"body": "x", "position": 1}}, user)
            self.assertEqual(caught.exception.detail["code"], "account_not_active")
            with self.assertRaises(Exception) as caught:
                preferences.save_preferences({"base_version": 0, "hidden": ["stats"]}, user)
            self.assertEqual(caught.exception.detail["code"], "account_not_active")
        finally:
            with closing(sqlite3.connect(DB_PATH)) as conn, conn:
                conn.execute("UPDATE users SET disabled_at=NULL WHERE id=?", (ana,))
        self.assertEqual(self.rows_of("project_cues", project["id"]), [])


if __name__ == "__main__":
    unittest.main()
