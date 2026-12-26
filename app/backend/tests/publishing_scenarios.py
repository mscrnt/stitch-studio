"""Remixes and reviewed Community publication, run by test_publishing.py in a fresh process.

The people of sharing_scenarios: Ana and Ben are members, Cara too, admin is an administrator, and a guest has no account.
Every name, word, picture and PDF is invented; the starters are the app's own, under their bundled MIT terms."""
import io
import json
import unittest
import zipfile
from unittest import mock

from fastapi.testclient import TestClient

from app.core.database import database
from app.main import app
from app.projects import revisions
from project_scenarios import PASSWORD, new_id, picture
import sharing_scenarios
from test_stitch_foundation import tiny_pdf

BALL, POUCH, SQUARE, RUG = "stitch-studio/amigurumi-ball", "stitch-studio/drawstring-pouch", "stitch-studio/granny-square", "stitch-studio/sc-mug-rug"
CLEARED = ("blocks", "share_endings", "publish_requests", "submission_media", "submission_rounds", "community_submissions", "remix_requests", "pattern_remixes")
WORDS = "# Invented lace\n\nRound 1: 6 sc in a ring.\nRound 2: inc in each.\n"
CONDITION = "Invented condition: credit Ida Invented and never sell it"


class Publishing(sharing_scenarios.Sharing):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guest = TestClient(app)
        cls.ben_user = cls.ben.get("/api/auth/me").json()

    def tidy(self):
        with database(write=True) as conn:
            for table in CLEARED:
                conn.execute(f"DELETE FROM {table}")
        super().tidy()

    # ── helpers ──
    def remix(self, client, source, title="Invented remix", credit="Invented Remixer", changes="Invented changes", op=None):
        return client.post("/api/remixes", json={"op_id": op or new_id(), "source": source, "title": title, "credit": credit, "changes": changes})

    def text_pattern(self, client=None, title="Invented lace", words=WORDS):
        return self.pattern(("lace.md", words.encode(), "text/markdown"), title=title, client=client)

    def choices(self, recipe, **more):
        return {"recipe": recipe, "credit": "Invented Contributor", "summary": "An invented summary", "craft": "crochet", "language": "en",
                "terms_name": "Invented terms", "terms": "Invented terms text: credit the contributor.", "others_may": {"remix": True, "publish": True}, **more}

    def preview(self, client, recipe, **more):
        return client.post("/api/publishing/preview", json=self.choices(recipe, **more))

    def send(self, client, recipe, op=None, **more):
        seen = self.ok(self.preview(client, recipe, **more))
        return self.ok(client.post("/api/publishing/submissions", json={**self.choices(recipe, **more), "op_id": op or new_id(),
                                                                         "expect": seen["expect"], "confirm": True}))["submission"]

    def review(self, submission_id, client=None):
        return self.ok((client or self.admin).get(f"/api/admin/submissions/{submission_id}"))

    def decide(self, submission_id, action, feedback="Invented feedback", client=None, **override):
        seen = self.review(submission_id)
        body = {"version": seen["version"], "round": seen["round"], "action": action, "feedback": feedback, **override}
        return (client or self.admin).post(f"/api/admin/submissions/{submission_id}/decision", json=body)

    def offered(self, client=None):
        return {entry["id"] for entry in self.ok((client or self.ben).get("/api/community"))["entries"]}

    def guests(self, browse, community):
        policy = self.ok(self.admin.get("/api/admin/access"))
        policy.pop("effective")
        self.ok(self.admin.put("/api/admin/access", json={**policy, "allow_guest_browsing": browse, "community_visible_to_guests": community}))

    def count(self, table):
        with database() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    # ── rights ──
    def test_only_recorded_rights_allow_a_remix(self):
        own = self.text_pattern(title='An invented long pattern title for a cosy cardigan with sleeves and a generous collar')
        self.assertGreater(len(own), 64)
        self.ok(self.preview(self.ana, own, basis='own_work'))
        self.refused(self.remix(self.ana, {"recipe": own}), 409, "remix_not_permitted")   # imported: nothing recorded allows it
        self.assertFalse(self.ok(self.ana.post("/api/remixes/check", json={"source": {"recipe": own}}))["allowed"])
        _, looking = self.offer("pattern", own, basis="own_work")
        self.refused(self.remix(self.ben, {"share": looking["id"]}), 409, "remix_not_permitted")   # a view-only share
        self.refused(self.remix(self.cara, {"share": looking["id"]}), 404, "share_not_found")   # not shared with her
        self.refused(self.remix(self.ben, {"recipe": own}), 404, "pattern_not_found")   # somebody else's pattern
        self.refused(self.remix(self.ben, {"community": "local/never-was", "version": 1}), 404, "community_not_found")
        # A parent, rights or lineage sent along is not looked at: it is refused.
        answer = self.ben.post("/api/remixes", json={"op_id": new_id(), "source": {"share": looking["id"]}, "title": "x", "credit": "x",
                                                     "rights": {"derive": True}})
        self.assertEqual(answer.status_code, 400)
        _, allowed = self.offer("pattern", self.text_pattern(title="Remixable lace"), basis="own_work", rights={"copy": True, "derive": True})
        made = self.ok(self.remix(self.ben, {"share": allowed["id"]}))
        self.assertTrue(made["created"])
        steps = made["remix"]["lineage"]
        self.assertEqual([step["kind"] for step in steps], ["shared", "remix"])
        self.assertEqual((steps[0]["shared_by"], steps[1]["by"], made["remix"]["rights"]["publish"]), ("ana", "Invented Remixer", False))
        # Somebody's curated version allows reading and adding, not remixing.
        curated = self.ok(self.admin.post("/api/admin/community", json={"key": new_id(), "title": "Curated ball", "summary": "Invented", "content": "Round 1",
                                                                         "format": "plain", "craft": "crochet", "language": "en", "tested": False,
                                                                         "attribution": "Invented curator", "permission": "Invented", "terms_name": "Invented",
                                                                         "terms": "Invented terms"}))
        self.ok(self.admin.put(f"/api/admin/community/state/{curated['id']}", json={"revision": curated["revision"], "action": "publish", "version": 1}))
        self.refused(self.remix(self.ben, {"community": curated["id"], "version": 1}), 409, "remix_not_permitted")
        self.ok(self.ben.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": curated["id"], "version": 1}))

    def test_the_six_starters_allow_remixes_only_exactly_as_shipped(self):
        with database() as conn:
            bound = {row["entry_id"] for row in conn.execute("SELECT entry_id FROM community_version_rights WHERE basis='starter'")}
        self.assertEqual(len(bound), 6)
        shown = self.ok(self.ben.get(f"/api/community/entries/{SQUARE}"))
        self.assertEqual((shown["allows"], shown["instructions"], shown["remix_of"]), ({"remix": True, "publish": True}, "text", False))
        # An administrator changes a starter: the new version is theirs, with no rights; the shipped one keeps its own.
        entry = self.ok(self.admin.get(f"/api/admin/community/entries/{SQUARE}"))
        body = {key: entry[key] for key in ("title", "summary", "content", "craft", "language", "attribution", "permission", "terms_name", "terms")}
        changed = self.ok(self.admin.put(f"/api/admin/community/entries/{SQUARE}", json={**body, "format": "markdown", "tested": False,
                                                                                          "details": entry["details"], "content": body["content"] + "\nInvented row",
                                                                                          "revision": entry["revision"]}))
        self.ok(self.admin.put(f"/api/admin/community/state/{SQUARE}", json={"revision": changed["revision"], "action": "publish", "version": 2}))
        self.refused(self.remix(self.ben, {"community": SQUARE, "version": 1}), 409, "community_changed")
        self.refused(self.remix(self.ben, {"community": SQUARE, "version": 2}), 409, "remix_not_permitted")
        self.assertEqual(self.ok(self.ben.get(f"/api/community/entries/{SQUARE}"))["allows"], {"remix": False, "publish": False})

    def test_publishing_is_a_right_of_its_own_and_old_pass_it_on_is_not_it(self):
        recipe = self.text_pattern(title="Passed lace")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "own_work",
                                                                 "rights": {"publish": True}}), 400, "share_publish_needs_derive")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "own_work",
                                                                 "rights": {"derive": True, "publish": True}}), 400, "share_public_credit_needed")
        # Pass it on, as before: a copy, remixed, stays private.
        _, passed = self.offer("pattern", recipe, basis="own_work", rights={"copy": True, "derive": True, "republish": True})
        copy = self.ok(self.ben.post(f"/api/shared/{passed['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        self.refused(self.preview(self.ben, copy), 409, "publication_not_permitted")
        remix = self.ok(self.remix(self.ben, {"recipe": copy}))["recipe_id"]
        self.refused(self.preview(self.ben, remix), 409, "publication_not_permitted")
        self.refused(self.preview(self.ben, remix, basis="own_work"), 409, "publication_basis_fixed")
        # Given explicitly, with the credit Ana chose: the public lineage names that, never her sharing name.
        _, open_ = self.offer("pattern", self.text_pattern(title="Open lace"), to="cara", basis="own_work",
                              rights={"copy": True, "derive": True, "publish": True}, public_credit="Ana Invented Designs")
        self.assertEqual(self.ok(self.cara.get(f"/api/shared/{open_['id']}"))["public_credit"], "Ana Invented Designs")
        mine = self.ok(self.remix(self.cara, {"share": open_["id"]}, credit="Cara Invented"))["recipe_id"]
        seen = self.ok(self.preview(self.cara, mine))["shown"]
        self.assertEqual([(step["kind"], step.get("by")) for step in seen["lineage"]], [("shared", "Ana Invented Designs"), ("remix", "Cara Invented")])
        self.assertNotIn("ana", json.dumps(seen))
        # A grant stored without the version-14 scope gives no publication, whatever it says.
        from app.sharing import access
        self.assertFalse(access.granted({"copy": True, "derive": True, "publish": True})["publish"])
        self.assertFalse(access.granted({"derive": True, "publish": True, "scope": 2})["publish"])

    # ── remixes ──
    def test_remixes_of_remixes_keep_every_credit_and_retries_make_one(self):
        op = new_id()
        first = self.ok(self.remix(self.ben, {"community": BALL, "version": 1}, title="Ben's ball", op=op))
        self.assertEqual(self.ok(self.remix(self.ben, {"community": BALL, "version": 1}, title="Ben's ball", op=op)), {**first, "created": False})
        self.refused(self.remix(self.ben, {"community": BALL, "version": 1}, title="Another", op=op), 409, "operation_reused")
        second = self.ok(self.remix(self.ben, {"community": BALL, "version": 1}, title="Ben's other ball"))   # another, deliberately
        self.assertNotEqual(first["recipe_id"], second["recipe_id"])
        deeper = self.ok(self.remix(self.ben, {"recipe": first["recipe_id"]}, title="Ben's ball, again", credit="Ben B."))["remix"]
        self.assertEqual(([step["kind"] for step in deeper["lineage"]], deeper["depth"]), (["community", "remix", "remix"], 2))
        self.assertIn("MIT License", deeper["lineage"][0]["terms_name"])
        self.assertIn("Permission is hereby granted", deeper["lineage"][0]["terms"])
        # The remix starts untested, whatever its source was.
        self.assertFalse(deeper["lineage"][-1]["tested"])
        # Deleted, it is not made again by the old request.
        self.ok(self.ben.delete(f"/api/recipes/{first['recipe_id']}"))
        self.refused(self.remix(self.ben, {"community": BALL, "version": 1}, title="Ben's ball", op=op), 409, "remix_deleted")
        # Too long a chain is refused, never cut short; nothing is made.
        before = self.count("pattern_remixes")
        with mock.patch("app.publishing.rights.MOST_STEPS", 2):
            self.refused(self.remix(self.ben, {"recipe": second["recipe_id"]}, title="One too many"), 409, "remix_lineage_too_long")
        self.assertEqual(self.count("pattern_remixes"), before)

    def test_a_remix_is_its_own_pattern_and_its_exports_carry_every_credit(self):
        made = self.ok(self.remix(self.ben, {"community": POUCH, "version": 1}, title="Ben's pouch", changes="Longer strap"))["recipe_id"]
        text = self.ok(self.ben.get(f"/api/recipes/{made}/text-version"))
        self.ok(self.ben.put(f"/api/recipes/{made}/text-version", json={"content_markdown": text["content_markdown"] + "\nInvented strap row\n",
                                                                         "base_updated_at": text["updated_at"]}))
        project = self.ok(self.ben.post("/api/projects", json={"recipe_id": made}))
        self.assertIn("Invented strap row", self.ok(self.ben.get(f"/api/recipes/{made}/text-version"))["content_markdown"])
        self.assertNotIn("Invented strap row", self.ok(self.ben.get(f"/api/community/entries/{POUCH}"))["content"])   # the source is untouched
        manifest = self.ok(self.ben.get(f"/api/recipes/{made}/export?format=json"))
        self.assertEqual(manifest["pattern"]["remix"]["credit"], "Invented Remixer")
        self.assertIn("Permission is hereby granted", json.dumps(manifest["pattern"]["remix"]))
        for wanted in ("markdown", "text"):
            words = self.ben.get(f"/api/recipes/{made}/export?format={wanted}").content.decode()
            self.assertIn("Remix by: Invented Remixer", words)
            self.assertIn("Permission is hereby granted", words)
        with zipfile.ZipFile(io.BytesIO(self.ben.get(f"/api/recipes/{made}/export?format=original").content)) as archive:
            self.assertIn("remix.txt", archive.namelist())
            self.assertIn("Longer strap", archive.read("remix.txt").decode())
        with zipfile.ZipFile(io.BytesIO(self.ben.get(f"/api/projects/{project['id']}/export?format=zip").content)) as archive:
            self.assertIn("remix.txt", archive.namelist())
        self.assertEqual(self.ben.get(f"/api/recipes/{made}/export?format=pdf").status_code, 200)

    def test_a_shared_remix_keeps_its_whole_chain_for_the_next_person(self):
        made = self.ok(self.remix(self.ben, {"community": RUG, "version": 1}, title="Ben's rug", credit="Ben Invented"))["recipe_id"]
        _, given = self.offer("pattern", made, client=self.ben, to="cara", rights={"copy": True, "derive": True})
        seen = self.ok(self.cara.get(f"/api/shared/{given['id']}"))
        self.assertEqual((seen["basis"], [step["kind"] for step in seen["inherited"]["remix"]]), ("permitted", ["community", "remix"]))
        self.assertIn("Permission is hereby granted", seen["inherited"]["remix"][0]["terms"])
        copy = self.ok(self.cara.post(f"/api/shared/{given['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        kept = self.ok(self.cara.get(f"/api/recipes/{copy}"))["shared_copy"]
        self.assertEqual([step.get("by") for step in kept["earlier"]["remix"]], [None, "Ben Invented"])
        words = self.cara.get(f"/api/recipes/{copy}/export?format=text").text
        self.assertIn("Ben Invented", words)
        again = self.ok(self.remix(self.cara, {"recipe": copy}, credit="Cara Invented"))["remix"]
        self.assertEqual([step["kind"] for step in again["lineage"]], ["community", "remix", "shared", "remix"])
        # Ben may not give more than the starter gave him, nor anything he was not given.
        self.refused(self.ben.post("/api/sharing/preview", json={"kind": "pattern", "id": made, "recipient": "cara", "basis": "own_work"}), 409, "share_basis_fixed")

    # ── submissions ──
    def test_a_submission_is_exactly_what_was_previewed_and_nothing_else(self):
        recipe = self.text_pattern(title="Ana's lace")
        self.refused(self.preview(self.ana, recipe), 409, "publication_basis_needed")
        self.refused(self.preview(self.ana, recipe, basis="permitted"), 400, "publication_statement_needed")
        seen = self.ok(self.preview(self.ana, recipe, basis="own_work"))
        self.assertEqual((seen["shown"]["instructions"], seen["audience"]), ("text", {"members": True, "guests": False}))
        self.assertIn("Round 2", seen["shown"]["content"])
        for private in (self.ana_user["username"], self.ana_user["id"], recipe, "ana"):
            self.assertNotIn(private, json.dumps(seen["shown"]))
        body = {**self.choices(recipe, basis="own_work"), "op_id": new_id(), "expect": seen["expect"]}
        self.refused(self.ana.post("/api/publishing/submissions", json=body), 400, "publication_confirm_needed")
        self.refused(self.ana.post("/api/publishing/submissions", json={**body, "confirm": True, "expect": "another"}), 409, "publication_changed")
        sent = self.ok(self.ana.post("/api/publishing/submissions", json={**body, "confirm": True}))
        self.assertEqual(self.ok(self.ana.post("/api/publishing/submissions", json={**body, "confirm": True})), {**sent, "created": False})
        self.refused(self.ana.post("/api/publishing/submissions", json={**body, "confirm": True, "summary": "Other"}), 409, "operation_reused")
        submission = sent["submission"]["id"]
        # Editing the pattern afterwards changes nothing that was sent.
        text = self.ok(self.ana.get(f"/api/recipes/{recipe}/text-version"))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": "Invented later words", "base_updated_at": text["updated_at"]}))
        self.assertIn("Round 2", self.review(submission)["shown"]["content"])
        # Nobody else finds it: not other members, not Community, not guests.
        self.refused(self.ben.get(f"/api/publishing/submissions/{submission}"), 404, "submission_not_found")
        self.refused(self.ben.get(f"/api/admin/submissions/{submission}"), 403, "admin_required")
        self.assertEqual(self.ok(self.ben.get("/api/publishing/submissions"))["submissions"], [])
        self.assertNotIn("Ana's lace", json.dumps(self.ok(self.ben.get("/api/community"))))
        self.guests(True, True)
        try:
            self.assertNotIn("Ana's lace", self.guest.get("/api/public/community").text)
        finally:
            self.guests(False, False)

    def test_changes_are_asked_for_sent_again_and_exactly_that_round_is_published(self):
        recipe = self.text_pattern(title="Round lace")
        submission = self.send(self.ana, recipe, basis="own_work")["id"]
        self.refused(self.decide(submission, "request_changes", feedback=""), 400, "submission_feedback_needed")
        stale = self.review(submission)
        self.ok(self.decide(submission, "request_changes", feedback="Invented: say which hook"))
        self.refused(self.admin.post(f"/api/admin/submissions/{submission}/decision", json={"version": stale["version"], "round": 1, "action": "approve"}),
                     409, "stale")
        mine = self.ok(self.ana.get(f"/api/publishing/submissions/{submission}"))
        self.assertEqual((mine["state"], mine["rounds"][0]["feedback"]), ("changes_requested", "Invented: say which hook"))
        text = self.ok(self.ana.get(f"/api/recipes/{recipe}/text-version"))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": WORDS + "Use a 4 mm hook.\n", "base_updated_at": text["updated_at"]}))
        seen = self.ok(self.preview(self.ana, recipe, basis="own_work"))
        again = {**self.choices(recipe, basis="own_work"), "op_id": new_id(), "version": mine["version"], "expect": seen["expect"], "confirm": True}
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission}/resubmit", json=again))
        reviewed = self.review(submission)
        self.assertEqual((reviewed["round"], reviewed["earlier"][0]["outcome"]), (2, "changes_requested"))
        self.refused(self.admin.post(f"/api/admin/submissions/{submission}/decision", json={"version": reviewed["version"], "round": 1, "action": "approve"}),
                     409, "stale")
        approved = self.ok(self.decide(submission, "approve", feedback=""))
        entry = approved["entry_id"]
        self.assertEqual(self.ok(self.decide(submission, "approve", feedback="")), approved)   # the same answer, nothing more
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM community_versions WHERE entry_id=?", (entry,)).fetchone()[0], 1)
        shown = self.ok(self.ben.get(f"/api/community/entries/{entry}"))
        self.assertIn("4 mm hook", shown["content"])
        self.assertEqual((shown["tested"], shown["attribution"], shown["terms_name"]), (False, "Invented Contributor", "Invented terms"))
        copy = self.ok(self.ben.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": entry, "version": 1}))
        self.assertTrue(copy["created"])
        self.assertIn(entry, self.offered())

    def test_pdf_and_picture_patterns_are_published_as_files_for_the_right_audience(self):
        pdf = self.pattern(("ball.pdf", tiny_pdf("Invented PDF round"), "application/pdf"), title="PDF ball")
        submission = self.send(self.ana, pdf, basis="own_work")["id"]
        self.assertEqual(self.review(submission)["shown"]["instructions"], "pdf")
        self.assertEqual(self.ana.get(f"/api/publishing/submissions/{submission}/files/1/0").status_code, 200)
        self.assertEqual(self.ben.get(f"/api/publishing/submissions/{submission}/files/1/0").status_code, 404)
        entry = self.ok(self.decide(submission, "approve", feedback=""))["entry_id"]
        answer = self.ben.get(f"/api/community/files/0/{entry}")
        self.assertEqual((answer.status_code, answer.headers["content-type"], answer.headers["cache-control"]), (200, "application/pdf", "private, no-cache"))
        tag = answer.headers["etag"]
        self.assertEqual(self.ben.get(f"/api/community/files/0/{entry}", headers={"If-None-Match": tag}).status_code, 304)
        self.refused(self.guest.get(f"/api/public/community/files/0/{entry}", headers={"If-None-Match": tag}), 403, "community_not_public")
        self.guests(True, True)
        try:
            self.assertEqual(self.guest.get(f"/api/public/community/files/0/{entry}").status_code, 200)
            self.assertEqual(self.ok(self.guest.get(f"/api/public/community/entries/{entry}"))["instructions"], "pdf")
            state = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
            self.ok(self.admin.put(f"/api/admin/community/state/{entry}", json={"revision": state["revision"], "action": "archive"}))
            for client, prefix in ((self.guest, "/api/public/community"), (self.ben, "/api/community")):
                self.refused(client.get(f"{prefix}/files/0/{entry}", headers={"If-None-Match": tag}), 404, "community_not_found")
        finally:
            self.guests(False, False)
        pictures = self.pattern(("1.png", picture("red"), "image/png"), ("2.png", picture("blue"), "image/png"), title="Picture square")
        entry = self.ok(self.decide(self.send(self.ana, pictures, basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        shown = self.ok(self.ben.get(f"/api/community/entries/{entry}"))
        self.assertEqual((shown["instructions"], [item["role"] for item in shown["files"]]), ("images", ["image", "image"]))
        copy = self.ok(self.ben.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": entry, "version": 1}))["recipe_id"]
        self.assertEqual(self.ok(self.ben.get(f"/api/recipes/{copy}"))["file_type"], "images")

    def test_a_card_shows_the_first_page_or_picture_of_a_file_pattern_to_its_audience(self):
        """ST-179: the list says which patterns have a picture and the day each was added; the picture is the first page
        of the PDF or the first picture, as a JPEG, with the same checks as the files themselves."""
        import io
        from PIL import Image
        listed = lambda entry: next(item for item in self.ok(self.ben.get("/api/community"))["entries"] if item["id"] == entry)
        today = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).date().isoformat()
        pdf = self.pattern(("cover.pdf", tiny_pdf("Invented cover round"), "application/pdf"), title="Cover ball")
        entry = self.ok(self.decide(self.send(self.ana, pdf, basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        self.assertEqual((listed(entry)["cover"], listed(entry)["shared"]), (True, today))
        self.assertEqual(self.ok(self.ben.get(f"/api/community/entries/{entry}"))["cover"], True)
        answer = self.ben.get(f"/api/community/covers/{entry}")
        self.assertEqual((answer.status_code, answer.headers["content-type"], answer.headers["cache-control"]), (200, "image/jpeg", "private, no-cache"))
        self.assertEqual(Image.open(io.BytesIO(answer.content)).format, "JPEG")
        self.assertLessEqual(Image.open(io.BytesIO(answer.content)).width, 640)
        tag = answer.headers["etag"]
        self.assertEqual(self.ben.get(f"/api/community/covers/{entry}", headers={"If-None-Match": tag}).status_code, 304)
        from app.community import catalog
        with database() as conn:
            blob = conn.execute("SELECT sha256 FROM community_version_media WHERE entry_id=? AND number=1 AND role IN ('pdf', 'image') ORDER BY position LIMIT 1",
                                (entry,)).fetchone()[0]
        # ST-193: the list gives the cover's mark; asked for under it, the browser keeps the cover without asking again.
        self.assertEqual((listed(entry)["cover_tag"], self.ok(self.ben.get(f"/api/community/entries/{entry}"))["cover_tag"]), (blob[:20], blob[:20]))
        kept = lambda mark: self.ben.get(f"/api/community/covers/{entry}", params={"v": mark}).headers["cache-control"]
        self.assertEqual((kept(blob[:20]), kept("0" * 20)), ("private, max-age=86400", "private, no-cache"))
        self.assertIn(blob, catalog._covers)   # made once and kept, by the file it was made of
        self.assertEqual(self.ben.get(f"/api/community/covers/{entry}").content, answer.content)
        self.refused(self.guest.get(f"/api/public/community/covers/{entry}", headers={"If-None-Match": tag}), 403, "community_not_public")
        self.guests(True, True)
        try:
            self.assertEqual(self.guest.get(f"/api/public/community/covers/{entry}").content, answer.content)
            guest_list = self.ok(self.guest.get("/api/public/community"))["entries"]
            self.assertEqual(next(item for item in guest_list if item["id"] == entry)["cover"], True)
            self.assertEqual(next(item for item in guest_list if item["id"] == entry)["cover_tag"], blob[:20])
            self.assertEqual(self.guest.get(f"/api/public/community/covers/{entry}", params={"v": blob[:20]}).headers["cache-control"],
                             "private, max-age=86400")
            state = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
            self.ok(self.admin.put(f"/api/admin/community/state/{entry}", json={"revision": state["revision"], "action": "archive"}))
            for client, prefix in ((self.guest, "/api/public/community"), (self.ben, "/api/community")):
                self.refused(client.get(f"{prefix}/covers/{entry}", headers={"If-None-Match": tag}), 404, "community_not_found")
        finally:
            self.guests(False, False)
        pictures = self.pattern(("1.png", picture("red"), "image/png"), ("2.png", picture("blue"), "image/png"), title="Cover square")
        entry = self.ok(self.decide(self.send(self.ana, pictures, basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        shown = Image.open(io.BytesIO(self.ben.get(f"/api/community/covers/{entry}").content)).convert("RGB")
        red, green, blue = shown.getpixel((shown.width // 2, shown.height // 2))
        self.assertGreater(red, 200); self.assertLess(blue, 60)   # the first picture, not the second
        words = self.ok(self.decide(self.send(self.ana, self.text_pattern(title="Cover words"), basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        self.assertEqual(listed(words)["cover"], False)
        self.refused(self.ben.get(f"/api/community/covers/{words}"), 404, "community_not_found")

    def test_a_shared_link_shows_a_guest_s_view_of_the_pattern_where_it_is_pasted(self):
        """ST-181: every page names the app; a link to a pattern tells its title, summary and cover only while guests may see
        Community, with whole addresses only from an address an administrator stated, never from the request."""
        import html
        from app.core.paths import STATIC_DIR
        if not (STATIC_DIR / "index.html").is_file():
            self.skipTest("no frontend build in this environment")
        meta = lambda page, key: next((html.unescape(found) for found in __import__("re").findall(rf'<meta (?:property|name)="{key}" content="([^"]*)"', page)), None)
        pdf = self.pattern(("cover.pdf", tiny_pdf("Invented link round"), "application/pdf"), title='Linked "tapir" <ball>')
        entry = self.ok(self.decide(self.send(self.ana, pdf, basis="own_work", summary="An invented summary to paste")["id"], "approve", feedback=""))["entry_id"]
        link = f"/community/patterns/{entry}"
        with database() as conn:   # what this test starts from; another may have left an address or guests in
            kept = conn.execute("SELECT value FROM app_settings WHERE key='mail_origin'").fetchone()
        with database(write=True) as conn:
            conn.execute("DELETE FROM app_settings WHERE key='mail_origin'")
        self.guests(False, False)
        home = self.guest.get("/")
        self.assertEqual(self.guest.get("/", headers={"If-None-Match": home.headers["etag"]}).status_code, 304)
        self.assertEqual(self.guest.get("/index.html").content, (STATIC_DIR / "index.html").read_bytes(), "the offline worker checks this file by its hash")
        self.assertEqual((home.status_code, meta(home.text, "og:title"), meta(home.text, "og:site_name")), (200, "Stitch Studio", "Stitch Studio"))
        self.assertIsNone(meta(home.text, "og:image"), "no whole address is guessed from the request")
        closed = self.guest.get(link)
        self.assertEqual((closed.status_code, meta(closed.text, "og:title")), (200, "Stitch Studio"))
        self.assertNotIn("tapir", closed.text); self.assertNotIn("invented summary", closed.text)
        self.assertIn('<div id="root">', closed.text)   # the app itself, which opens the pattern
        with database(write=True) as conn:
            conn.execute("INSERT INTO app_settings (key,value) VALUES ('mail_origin','https://stitch.example.test')")
        self.guests(True, True)
        try:
            shown = self.guest.get(link, headers={"Host": "evil.example.test"})
            self.assertEqual(meta(shown.text, "og:title"), 'Linked "tapir" <ball>')
            self.assertNotIn('<ball>', shown.text.split("</head>")[0].split("<title>")[1])   # escaped, never markup
            self.assertEqual(meta(shown.text, "og:description"), "An invented summary to paste")
            self.assertEqual(meta(shown.text, "og:image"), f"https://stitch.example.test/api/public/community/covers/{entry}")
            self.assertEqual(meta(shown.text, "og:url"), f"https://stitch.example.test{link}")
            self.assertEqual(meta(shown.text, "twitter:card"), "summary_large_image")
            self.assertNotIn("evil.example.test", shown.text)
            self.assertEqual(self.guest.get(f"/api/public/community/covers/{entry}").status_code, 200)   # what the site then fetches
            self.assertEqual(meta(self.guest.get("/").text, "og:image"), "https://stitch.example.test/brand-logo.png")
            self.assertEqual(meta(self.guest.get("/community/patterns/local/no.such.pattern").text, "og:title"), "Stitch Studio")
            state = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
            self.ok(self.admin.put(f"/api/admin/community/state/{entry}", json={"revision": state["revision"], "action": "archive"}))
            gone = self.guest.get(link)
            self.assertEqual(meta(gone.text, "og:title"), "Stitch Studio"); self.assertNotIn("tapir", gone.text)
        finally:
            self.guests(False, False)
            with database(write=True) as conn:
                conn.execute("DELETE FROM app_settings WHERE key='mail_origin'")
                if kept:
                    conn.execute("INSERT INTO app_settings (key,value) VALUES ('mail_origin',?)", (kept[0],))

    def test_only_its_contributor_updates_an_entry_and_withdrawing_it_stops_new_readers(self):
        recipe = self.text_pattern(title="Updated lace")
        entry = self.ok(self.decide(self.send(self.ana, recipe, basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        copy = self.ok(self.ben.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": entry, "version": 1}))["recipe_id"]
        own = self.text_pattern(client=self.ben, title="Ben's lace")
        self.refused(self.preview(self.ben, own, basis="own_work", target_entry=entry), 404, "community_not_found")
        managed = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
        body = {key: managed[key] for key in ("title", "summary", "content", "craft", "language", "attribution", "permission", "terms_name", "terms")}
        self.refused(self.admin.put(f"/api/admin/community/entries/{entry}", json={**body, "format": "markdown", "tested": True, "details": managed["details"],
                                                                                     "revision": managed["revision"]}), 409, "community_contributed")
        update = self.send(self.ana, recipe, basis="own_work", target_entry=entry, summary="Invented second summary")["id"]
        self.assertEqual(self.ok(self.decide(update, "approve", feedback=""))["entry_id"], entry)
        self.assertEqual(self.ok(self.ben.get(f"/api/community/entries/{entry}"))["version"], 2)
        self.assertEqual(self.ok(self.ben.get(f"/api/recipes/{copy}"))["id"], copy)   # Ben's copy stays as it was
        self.ok(self.ana.post(f"/api/publishing/entries/withdraw/{entry}", json={"confirm": True}))
        self.refused(self.ben.get(f"/api/community/entries/{entry}"), 404, "community_not_found")
        self.refused(self.cara.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": entry, "version": 2}), 404, "community_not_found")
        self.assertEqual(self.ok(self.ben.get(f"/api/recipes/{copy}"))["id"], copy)
        managed = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
        self.refused(self.admin.put(f"/api/admin/community/state/{entry}", json={"revision": managed["revision"], "action": "restore"}),
                     409, "community_author_withdrawn")
        self.refused(self.ben.post(f"/api/publishing/entries/withdraw/{entry}", json={"confirm": True}), 404, "community_not_found")
        # Ana sends it again: that is her consent, and it is offered once approved.
        again = self.send(self.ana, recipe, basis="own_work", target_entry=entry, summary="Invented third summary")["id"]
        self.ok(self.decide(again, "approve", feedback=""))
        self.assertIn(entry, self.offered())

    def test_a_remix_of_a_contribution_is_its_own_entry_with_the_whole_credit(self):
        recipe = self.text_pattern(title="Mother lace")
        parent = self.ok(self.decide(self.send(self.ana, recipe, basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        child = self.ok(self.remix(self.ben, {"community": parent, "version": 1}, title="Daughter lace", credit="Ben Invented"))["recipe_id"]
        submission = self.send(self.ben, child, credit="Ben Invented")["id"]
        lineage = self.review(submission)["shown"]["lineage"]
        self.assertEqual([(step["kind"], step.get("by") or step["credit"].get("attribution")) for step in lineage],
                         [("community", "Invented Contributor"), ("remix", "Ben Invented")])
        entry = self.ok(self.decide(submission, "approve", feedback=""))["entry_id"]
        self.assertNotEqual(entry, parent)
        shown = self.ok(self.cara.get(f"/api/community/entries/{entry}"))
        self.assertTrue(shown["remix_of"])
        self.assertEqual(shown["lineage"][0]["terms"], "Invented terms text: credit the contributor.")
        self.assertEqual(self.ok(self.cara.get(f"/api/community/entries/{parent}"))["version"], 1)
        # What a contributor did not allow cannot be remixed.
        closed = self.ok(self.decide(self.send(self.ana, self.text_pattern(title="Closed lace"), basis="own_work",
                                               others_may={"remix": False, "publish": False})["id"], "approve", feedback=""))["entry_id"]
        self.refused(self.remix(self.ben, {"community": closed, "version": 1}), 409, "remix_not_permitted")

    def test_ended_grants_inactive_contributors_and_blocks(self):
        _, given = self.offer("pattern", self.text_pattern(title="Granted lace"), basis="own_work",
                              rights={"copy": True, "derive": True, "publish": True}, public_credit="Ana Invented Designs")
        remix = self.ok(self.remix(self.ben, {"share": given["id"]}))["recipe_id"]
        submission = self.send(self.ben, remix)["id"]
        self.ok(self.ana.post(f"/api/shares/{given['id']}/end"))
        self.refused(self.remix(self.ben, {"share": given["id"]}), 404, "share_not_found")   # no new remix from an ended grant
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-01-01' WHERE username='ben'")
        self.refused(self.decide(submission, "approve", feedback=""), 409, "submission_contributor_inactive")
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at=NULL WHERE username='ben'")
        # The remix was made lawfully and keeps the terms it was made with.
        self.assertTrue(self.ok(self.decide(submission, "approve", feedback=""))["entry_id"])
        _, other = self.offer("pattern", self.text_pattern(title="Blocked lace"), basis="own_work", rights={"copy": True, "derive": True})
        self.ok(self.ben.post("/api/social/blocks", json={"target": {"share": other["id"]}}))
        self.refused(self.remix(self.ben, {"share": other["id"]}), 404, "share_not_found")

    # ── keeping and forgetting ──
    def test_withdrawn_and_rejected_submissions_are_forgotten_and_not_made_again(self):
        pdf = self.pattern(("gone.pdf", tiny_pdf("Invented gone round"), "application/pdf"), title="Gone ball")
        op = new_id()
        submission = self.send(self.ana, pdf, op=op, basis="own_work")
        with database() as conn:
            sha = conn.execute("SELECT sha256, size FROM submission_media WHERE submission_id=?", (submission["id"],)).fetchone()
        self.ok(self.ana.delete(f"/api/recipes/{pdf}"))
        self.assertTrue(revisions.is_present(dict(sha)))   # the snapshot keeps its file after the pattern went
        self.refused(self.ana.post(f"/api/publishing/submissions/{submission['id']}/forget"), 409, "submission_not_closed")
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/withdraw", json={"version": submission["version"]}))
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/forget"))
        self.assertFalse(revisions.is_present(dict(sha)))
        mine = self.ok(self.ana.get(f"/api/publishing/submissions/{submission['id']}"))
        self.assertEqual((mine["state"], mine["purged"], mine["shown"], mine["rounds"][0]["kept"]), ("withdrawn", True, None, False))
        self.refused(self.admin.get(f"/api/admin/submissions/{submission['id']}/files/1/0"), 404, "submission_not_found")
        replay = {**self.choices(pdf, basis="own_work"), "op_id": op, "expect": "x", "confirm": True}
        self.assertEqual(self.ana.post("/api/publishing/submissions", json=replay).status_code, 409)
        # Rejected, then its 90 days are over: forgotten when anybody looks.
        rejected = self.send(self.ana, self.text_pattern(title="Rejected lace"), basis="own_work")["id"]
        self.ok(self.decide(rejected, "reject", feedback="Invented distinctive rejection"))
        with database(write=True) as conn:
            conn.execute("UPDATE community_submissions SET purge_after='2000-01-01T00:00:00+00:00' WHERE id=?", (rejected,))
        self.assertTrue(self.ok(self.ana.get(f"/api/publishing/submissions/{rejected}"))["purged"])
        with database() as conn:
            rows = [tuple(row) for row in conn.execute("SELECT snapshot_json, feedback, decided_by FROM submission_rounds WHERE submission_id=?", (rejected,))]
        self.assertEqual(rows, [(None, None, None)])
        # An approved one keeps its catalog version and files when its submission is forgotten.
        picture_pattern = self.pattern(("1.png", picture("green"), "image/png"), title="Kept square")
        approved = self.send(self.ana, picture_pattern, basis="own_work")["id"]
        entry = self.ok(self.decide(approved, "approve", feedback=""))["entry_id"]
        self.ok(self.ana.post(f"/api/publishing/submissions/{approved}/forget"))
        self.assertEqual(self.ben.get(f"/api/community/files/0/{entry}").status_code, 200)

    def test_deleting_an_account_withdraws_what_waits_and_keeps_what_was_published(self):
        self.ok(self.admin.post("/api/admin/users", json={"username": "dora", "password": PASSWORD}))
        dora = self.sign_in("/api/auth/login", "dora")
        published = self.text_pattern(client=dora, title="Dora's lace")
        entry = self.ok(self.decide(self.send(dora, published, basis="own_work", credit="Dora Invented")["id"], "approve", feedback=""))["entry_id"]
        waiting = self.text_pattern(client=dora, title="Dora's waiting lace")
        pending = self.send(dora, waiting, basis="own_work")["id"]
        for recipe in (published, waiting):
            self.ok(dora.delete(f"/api/recipes/{recipe}"))
        user = dora.get("/api/auth/me").json()["id"]
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-01-01' WHERE id=?", (user,))
        self.ok(self.admin.delete(f"/api/admin/users/{user}"))
        with database() as conn:
            row = conn.execute("SELECT state, user_id, purged_at FROM community_submissions WHERE id=?", (pending,)).fetchone()
            contributor = conn.execute("SELECT contributor_id FROM community_entries WHERE id=?", (entry,)).fetchone()[0]
        self.assertEqual((row["state"], row["user_id"], row["purged_at"] is not None, contributor), ("withdrawn", None, True, None))
        self.assertEqual(self.ok(self.ben.get(f"/api/community/entries/{entry}"))["attribution"], "Dora Invented")
        # Still hers as published: nobody edits it in her place.
        managed = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
        self.assertTrue(managed["contributed"])
        body = {key: managed[key] for key in ("title", "summary", "content", "craft", "language", "attribution", "permission", "terms_name", "terms")}
        self.refused(self.admin.put(f"/api/admin/community/entries/{entry}", json={**body, "format": "markdown", "tested": True, "details": managed["details"],
                                                                                     "revision": managed["revision"]}), 409, "community_contributed")

    # ── revision 2: what an approval may still publish, what is public, who is asking, file names ──
    def stated(self, recipe, **values):
        from app.recipes import details
        with database(write=True) as conn:
            details.save(conn, recipe, details.check(values))

    def update(self, recipe, entry, summary):
        return self.send(self.ana, recipe, basis="own_work", target_entry=entry, summary=summary)["id"]

    def test_an_update_is_approved_only_for_the_entry_state_it_was_sent_for(self):
        pdf = self.pattern(("lace.pdf", tiny_pdf("Invented bound round"), "application/pdf"), title="Bound lace")
        entry = self.ok(self.decide(self.send(self.ana, pdf, basis="own_work")["id"], "approve", feedback=""))["entry_id"]
        # Sent, then the entry is withdrawn by its author: the update waiting from before cannot offer it again.
        queued = self.update(pdf, entry, "Invented queued summary")
        self.ok(self.ana.post(f"/api/publishing/entries/withdraw/{entry}", json={"confirm": True}))
        self.assertIs(self.review(queued)["target_current"], False)
        before = self.count("community_versions")
        answer = self.refused(self.decide(queued, "approve", feedback=""), 409, "submission_target_changed")
        self.assertTrue(answer["withdrawn"])
        self.assertEqual((self.count("community_versions"), self.review(queued)["state"]), (before, "pending"))
        self.refused(self.ben.get(f"/api/community/entries/{entry}"), 404, "community_not_found")
        self.guests(True, True)
        try:
            for path in (f"/api/public/community/entries/{entry}", f"/api/public/community/files/0/{entry}"):
                self.refused(self.guest.get(path), 404, "community_not_found")
            self.refused(self.ben.get(f"/api/community/files/0/{entry}"), 404, "community_not_found")
            # Sent again after the withdrawal, confirmed again: that offers it once approved.
            self.ok(self.decide(queued, "request_changes", feedback="Invented: send it again"))
            mine = self.ok(self.ana.get(f"/api/publishing/submissions/{queued}"))
            seen = self.ok(self.preview(self.ana, pdf, basis="own_work", target_entry=entry, summary="Invented fresh summary"))
            self.ok(self.ana.post(f"/api/publishing/submissions/{queued}/resubmit", json={
                **self.choices(pdf, basis="own_work", target_entry=entry, summary="Invented fresh summary"), "op_id": new_id(),
                "version": mine["version"], "expect": seen["expect"], "confirm": True}))
            self.assertIs(self.review(queued)["target_current"], True)
            self.ok(self.decide(queued, "approve", feedback=""))
            self.assertEqual(self.guest.get(f"/api/public/community/files/0/{entry}").status_code, 200)
            self.assertEqual(self.ok(self.guest.get(f"/api/public/community/entries/{entry}"))["summary"], "Invented fresh summary")
        finally:
            self.guests(False, False)
        # Two updates sent for the same state: the one approved first wins, the other is refused, never laid over it.
        first, second = self.update(pdf, entry, "Invented first rival"), self.update(pdf, entry, "Invented second rival")
        self.ok(self.decide(second, "approve", feedback=""))
        self.refused(self.decide(first, "approve", feedback=""), 409, "submission_target_changed")
        self.assertEqual(self.ok(self.ben.get(f"/api/community/entries/{entry}"))["summary"], "Invented second rival")
        # A preview made before the entry changed cannot be sent after it.
        seen = self.ok(self.preview(self.ana, pdf, basis="own_work", target_entry=entry, summary="Invented late summary"))
        state = self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
        self.ok(self.admin.put(f"/api/admin/community/state/{entry}", json={"revision": state["revision"], "action": "archive"}))
        self.refused(self.ana.post("/api/publishing/submissions", json={**self.choices(pdf, basis="own_work", target_entry=entry, summary="Invented late summary"),
                                                                        "op_id": new_id(), "expect": seen["expect"], "confirm": True}), 409, "publication_changed")
        # The rounds published before stay exactly as they were.
        with database() as conn:
            kept = [row[0] for row in conn.execute("SELECT summary FROM community_versions WHERE entry_id=? ORDER BY number", (entry,))]
        self.assertEqual(kept, ["An invented summary", "Invented fresh summary", "Invented second rival"])

    def test_the_public_lineage_shows_only_what_each_sharer_allowed(self):
        recipe = self.text_pattern(title="Okapi private title")
        private = {"designer": "Ida Invented", "source_name": "Invented Book", "source_url": "https://intranet.local/binder/okapi"}
        self.stated(recipe, **private)
        grant = {"rights": {"copy": True, "derive": True, "republish": True, "publish": True}, "public_credit": "Ana Public Alias",
                 "basis": "permitted", "statement": "Invented okapi permission note", "public_conditions": CONDITION}
        body = {"kind": "pattern", "id": recipe, "recipient": "ben", **grant}
        self.refused(self.ana.post("/api/sharing/preview", json=body), 409, "share_reference_private")   # nobody could follow it
        self.stated(recipe, **{**private, "source_url": "https://patterns.example.org/okapi"})
        preview, given = self.offer("pattern", recipe, **grant)
        allowed = {"title": "Okapi private title", "designer": "Ida Invented", "source_name": "Invented Book", "source_url": "https://patterns.example.org/okapi"}
        self.assertEqual(preview["shown"]["public_reference"], {**allowed, "conditions": CONDITION})   # what the owner confirmed by sharing
        # Passed on by Ben with his own public alias, remixed by Cara, approved.
        copy = self.ok(self.ben.post(f"/api/shared/{given['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        _, onward = self.offer("pattern", copy, client=self.ben, to="cara", rights={"copy": True, "derive": True, "publish": True},
                               public_credit="Ben Public Alias")
        remix = self.ok(self.remix(self.cara, {"share": onward["id"]}, credit="Cara Invented"))["recipe_id"]
        submission = self.send(self.cara, remix, credit="Cara Invented")["id"]
        entry = self.ok(self.decide(submission, "approve", feedback=""))["entry_id"]
        shown = self.ok(self.admin.get(f"/api/community/entries/{entry}"))
        steps = [(step["kind"], step.get("by", ""), step.get("title", "")) for step in shown["lineage"]]
        self.assertEqual(steps, [("shared", "Ana Public Alias", "Okapi private title"), ("shared", "Ben Public Alias", "Okapi private title"),
                                 ("remix", "Cara Invented", "Invented remix")])
        self.assertEqual(shown["lineage"][0]["credit"], {key: allowed[key] for key in ("designer", "source_name", "source_url")})
        # Later remixes of it carry exactly that, and nothing private comes back in along the way.
        later = self.ok(self.remix(self.ben, {"community": entry, "version": 1}, credit="Ben Later"))["recipe_id"]
        again = self.ok(self.decide(self.send(self.ben, later, credit="Ben Later")["id"], "approve", feedback=""))["entry_id"]
        with database() as conn:
            ids = [row[0] for table in ("users", "recipes", "shares") for row in conn.execute(f"SELECT id FROM {table}")]
        # What was reviewed and published, and what later remixes carry.
        for public in (self.review(submission)["shown"], shown, self.ok(self.cara.get(f"/api/community/entries/{again}")),
                       self.ok(self.ben.get(f"/api/recipes/{later}"))["remix"]):
            words = json.dumps(public, ensure_ascii=False)
            for secret in ("ana", "Invented okapi permission note", "intranet.local", *ids):
                self.assertNotIn(secret, words)
            self.assertIn(CONDITION, words)   # the conditions Ana gave go along, through Ben's copy, to every later generation
        self.assertIn(f"Conditions: {CONDITION}", self.ben.get(f"/api/recipes/{later}/export?format=text").text)
        # A credit that was not allowed that way is not dropped to publish: it is refused.
        # A grant recorded without a public reference (as revision 1 of this slice recorded them; a share never changes).
        unreferenced = mock.patch("app.publishing.rights.public_reference", return_value={})
        older_recipe = self.text_pattern(title="Older grant lace")
        with unreferenced:
            _, older = self.offer("pattern", older_recipe, to="cara", **{**grant, "basis": "own_work", "statement": "", "public_conditions": "",
                                                                         "rights": {"copy": True, "derive": True, "publish": True}})
        old_remix = self.ok(self.remix(self.cara, {"share": older["id"]}))["recipe_id"]
        self.ok(self.preview(self.cara, old_remix))   # no credit and no stated permission to hide: it may go
        self.stated(old_remix, designer="Invented")   # Cara's own statement about her remix is hers
        self.ok(self.preview(self.cara, old_remix))
        self.stated(older_recipe, designer="Ida Invented")
        with unreferenced:
            _, newer = self.offer("pattern", older_recipe, to="ben", **{**grant, "rights": {"copy": True, "derive": True, "publish": True}})
        hidden = self.ok(self.remix(self.ben, {"share": newer["id"]}))["recipe_id"]
        self.assertEqual(self.refused(self.preview(self.ben, hidden), 409, "publication_credit_private")["titles"], ["Older grant lace"])
        # One's own details: an address of one's own network, or something of this library, is not published.
        own = self.text_pattern(title="Own lace")
        for wrong in ("http://192.168.1.20/notes", "https://localhost/okapi", "https://nas.home/okapi"):
            self.stated(own, source_url=wrong)
            self.refused(self.preview(self.ana, own, basis="own_work"), 409, "publication_reference_private")
        self.stated(own, designer=recipe)
        self.refused(self.preview(self.ana, own, basis="own_work"), 409, "publication_private_reference")
        self.stated(own, source_url="https://203.0.113.9/okapi")   # documentation addresses are not on the internet either
        self.refused(self.preview(self.ana, own, basis="own_work"), 409, "publication_reference_private")
        self.stated(own, source_url="https://patterns.example.org/own")
        self.ok(self.preview(self.ana, own, basis="own_work"))

    def test_the_conditions_of_a_shared_permission_go_along_only_as_their_owner_gave_them(self):
        letter = "Invented private letter: Ida said yes over tea"
        recipe = self.text_pattern(title="Conditioned lace")
        grant = {"rights": {"copy": True, "derive": True, "publish": True}, "public_credit": "Ana Public Alias", "basis": "permitted", "statement": letter}
        # A stated permission with publishing needs its conditions for Community, said separately; nothing is assumed.
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "pattern", "id": recipe, "recipient": "cara", **grant}), 400,
                     "share_public_conditions_needed")
        preview, given = self.offer("pattern", recipe, to="cara", **grant, public_conditions=CONDITION)
        self.assertEqual(preview["shown"]["public_reference"]["conditions"], CONDITION)
        self.assertEqual(self.ok(self.cara.get(f"/api/shared/{given['id']}"))["public_reference"]["conditions"], CONDITION)
        remix = self.ok(self.remix(self.cara, {"share": given["id"]}, credit="Cara Invented"))
        self.assertEqual((remix["remix"]["lineage"][0]["conditions"], remix["remix"]["lineage"][0]["statement"]), (CONDITION, letter))   # her chain
        submission = self.send(self.cara, remix["recipe_id"], credit="Cara Invented")["id"]
        reviewed = self.review(submission)["shown"]
        entry = self.ok(self.decide(submission, "approve", feedback=""))["entry_id"]
        later = self.ok(self.remix(self.ben, {"community": entry, "version": 1}, credit="Ben Later"))
        again = self.ok(self.decide(self.send(self.ben, later["recipe_id"], credit="Ben Later")["id"], "approve", feedback=""))["entry_id"]
        for public in (reviewed, self.ok(self.ben.get(f"/api/community/entries/{entry}")), later["remix"], self.ok(self.cara.get(f"/api/community/entries/{again}"))):
            shared = [step for step in public["lineage"] if step["kind"] == "shared"]
            self.assertEqual([step.get("conditions") for step in shared], [CONDITION])
            self.assertNotIn(letter, json.dumps(public, ensure_ascii=False))   # what Ana wrote about her permission stays private
        for wanted in ("text", "markdown"):
            self.assertIn(f"Conditions: {CONDITION}", self.ben.get(f"/api/recipes/{later['recipe_id']}/export?format={wanted}").text)
        # A grant recorded without them (as before this correction) is not taken to have none: nothing is sent, nothing published.
        with mock.patch("app.publishing.rights.public_reference", return_value={}):
            _, older = self.offer("pattern", self.text_pattern(title="Older conditioned lace"), to="ben", **grant, public_conditions=CONDITION)
        stale = self.ok(self.remix(self.ben, {"share": older["id"]}))["recipe_id"]
        before = [self.count(table) for table in ("community_entries", "community_versions", "community_submissions", "submission_rounds")]
        self.assertEqual(self.refused(self.preview(self.ben, stale), 409, "publication_terms_private")["titles"], ["Older conditioned lace"])
        self.refused(self.ben.post("/api/publishing/submissions", json={**self.choices(stale), "op_id": new_id(), "expect": "x", "confirm": True}),
                     409, "publication_terms_private")
        self.assertEqual([self.count(table) for table in ("community_entries", "community_versions", "community_submissions", "submission_rounds")], before)
        # A permission stated as one's own work with nothing more needs no conditions invented for it.
        _, plain = self.offer("pattern", self.text_pattern(title="Plain lace"), to="ben", rights={"copy": True, "derive": True, "publish": True},
                              public_credit="Ana Public Alias", basis="own_work")
        self.ok(self.preview(self.ben, self.ok(self.remix(self.ben, {"share": plain["id"]}))["recipe_id"]))

    def test_member_requests_read_the_account_again_inside_their_transaction(self):
        import threading
        import types
        from fastapi import HTTPException
        from app.community import catalog
        from app.core import assets
        from app.publishing import remixes, submissions

        class Gate:
            """The lock a request waits for, telling the test when the request got there: signed in, nothing read yet."""
            def __init__(self):
                self.reached = threading.Event()
            def __enter__(self):
                self.reached.set()
                assets.LIBRARY.acquire()
            def __exit__(self, *exc):
                assets.LIBRARY.release()

        tables = ("recipes", "pattern_remixes", "remix_requests", "community_submissions", "submission_rounds", "submission_media", "publish_requests")
        counted = lambda: [self.count(table) for table in tables]
        # An admitted account is turned off, never sent back to admission (the database refuses that), so these are the two changes.
        changes = {"disabled": "disabled_at='2026-01-01'", "temporary": "temporary_until='2999-01-01'"}
        ready = self.text_pattern(client=self.ben, title="Ben's waiting lace")
        seen = self.ok(self.preview(self.ben, ready, basis="own_work"))
        for name, change in changes.items():
            for module, attribute, ask in (
                    (remixes, "SOURCE_LOCK", lambda: self.remix(self.ben, {"community": BALL, "version": 1})),
                    (submissions, "assets", lambda: self.ben.post("/api/publishing/submissions", json={**self.choices(ready, basis="own_work"), "op_id": new_id(),
                                                                                                      "expect": seen["expect"], "confirm": True}))):
                with self.subTest(change=name, route=module.__name__):
                    gate, answers, before = Gate(), [], counted()
                    with mock.patch.object(module, attribute, gate if attribute == "SOURCE_LOCK" else types.SimpleNamespace(LIBRARY=gate)):
                        assets.LIBRARY.acquire()
                        try:
                            asking = threading.Thread(target=lambda: answers.append(ask()))
                            asking.start()
                            self.assertTrue(gate.reached.wait(30))
                            with database(write=True) as conn:
                                conn.execute(f"UPDATE users SET {change} WHERE username='ben'")
                        finally:
                            assets.LIBRARY.release()
                        asking.join(60)
                    self.refused(answers[0], 403, "account_not_active")
                    self.assertEqual(counted(), before)
                    with database(write=True) as conn:
                        conn.execute("UPDATE users SET disabled_at=NULL, admission='active', temporary_until=NULL WHERE username='ben'")
        # Every other member route of this slice, called with the account as it was when the request came in.
        made = self.ok(self.remix(self.ben, {"community": BALL, "version": 1}))["recipe_id"]
        pdf = self.pattern(("mine.pdf", tiny_pdf("Invented member round"), "application/pdf"), client=self.ben, title="Ben's file lace")
        sent = self.send(self.ben, pdf, basis="own_work")
        entry = self.ok(self.decide(self.send(self.ben, self.text_pattern(client=self.ben, title="Ben's entry"), basis="own_work")["id"],
                                    "approve", feedback=""))["entry_id"]
        with database() as conn:
            then = dict(conn.execute("SELECT * FROM users WHERE username='ben'").fetchone())
        request = types.SimpleNamespace(headers={})
        calls = {"check": lambda: remixes.check({"source": {"recipe": made}}, current_user=then),
                 "preview": lambda: submissions.preview(self.choices(ready, basis="own_work"), current_user=then),
                 "resubmit": lambda: submissions.resubmit(sent["id"], {**self.choices(pdf, basis="own_work"), "op_id": new_id(), "version": sent["version"],
                                                                       "expect": "x", "confirm": True}, current_user=then),
                 "withdraw": lambda: submissions.withdraw(sent["id"], {"version": sent["version"]}, current_user=then),
                 "forget": lambda: submissions.forget(sent["id"], current_user=then),
                 "withdraw_entry": lambda: submissions.withdraw_entry(entry, {"confirm": True}, current_user=then),
                 "mine": lambda: submissions.mine(current_user=then),
                 "mine_one": lambda: submissions.mine_one(sent["id"], current_user=then),
                 "mine_file": lambda: submissions.mine_file(sent["id"], "1", "0", request, current_user=then),
                 "entries_mine": lambda: submissions.entries_mine(current_user=then),
                 "export": lambda: submissions.export(current_user=then),
                 "community_file": lambda: catalog.file(entry, "0", request, current_user=then)}
        for name, change in changes.items():
            with database(write=True) as conn:
                conn.execute(f"UPDATE users SET {change} WHERE username='ben'")
            before = counted()
            for route, call in calls.items():
                with self.subTest(change=name, route=route):
                    with self.assertRaises(HTTPException) as refused:
                        call()
                    self.assertEqual((refused.exception.status_code, refused.exception.detail["code"]), (403, "account_not_active"))
            self.assertEqual(counted(), before)
            with database(write=True) as conn:
                conn.execute("UPDATE users SET disabled_at=NULL, admission='active', temporary_until=NULL WHERE username='ben'")
        self.assertEqual(self.ok(self.ben.get(f"/api/publishing/submissions/{sent['id']}"))["state"], "pending")   # nothing was withdrawn
        self.assertIn(entry, self.offered())
        # A member whose profile is off is an ordinary member here: no profile needs to be on.
        self.ok(self.cara.put("/api/social/me/state", json={"state": "off"}))
        with database() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM social_profiles p JOIN users u ON u.id=p.user_id WHERE u.username='cara' AND p.state='on'").fetchone())
        self.assertTrue(self.ok(self.remix(self.cara, {"community": BALL, "version": 1}))["created"])
        self.ok(self.cara.put("/api/social/me/state", json={"state": "on"}))

    def test_files_keep_their_names_in_any_script(self):
        from urllib.parse import quote
        data, name = tiny_pdf("Invented autumn round"), "Kötött ősz – 編み図.pdf"
        pdf = self.pattern((name, data, "application/pdf"), title="Named lace")
        submission = self.send(self.ana, pdf, basis="own_work")["id"]
        picture_data = picture("purple")
        pictures = self.pattern(("Gyűrű ő.png", picture_data, "image/png"), title="Named square")
        other = self.send(self.ana, pictures, basis="own_work")["id"]
        # A PDF is kept as recipe.pdf; pictures keep their own names, in any script.
        name, picture_name = (self.review(found)["shown"]["files"][0]["filename"] for found in (submission, other))
        self.assertRaises(UnicodeEncodeError, picture_name.encode, "latin-1")
        answers = [(self.ana.get(f"/api/publishing/submissions/{found}/files/1/0"), stored, content) for found, stored, content in
                   ((submission, name, data), (other, picture_name, picture_data))]
        answers += [(self.admin.get(f"/api/admin/submissions/{found}/files/1/0"), stored, content) for found, stored, content in
                    ((submission, name, data), (other, picture_name, picture_data))]
        entry = self.ok(self.decide(submission, "approve", feedback=""))["entry_id"]
        images = self.ok(self.decide(other, "approve", feedback=""))["entry_id"]
        self.guests(True, True)
        try:
            answers += [(client.get(f"/api/{prefix}community/files/0/{found}"), stored, content) for client, prefix in ((self.ben, ""), (self.guest, "public/"))
                        for found, stored, content in ((entry, name, data), (images, picture_name, picture_data))]
        finally:
            self.guests(False, False)
        for answer, wanted, content in answers:
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertEqual(answer.content, content)
            header = answer.headers["content-disposition"]
            header.encode("latin-1")   # a header that a browser can read
            self.assertIn(f"filename*=UTF-8''{quote(wanted, safe='')}", header)
            self.assertTrue(header.startswith("inline; filename=\""))


for _name in [name for name in dir(sharing_scenarios.Sharing) if name.startswith("test_")]:
    setattr(Publishing, _name, None)   # those run in test_sharing.py


if __name__ == "__main__":
    unittest.main()
