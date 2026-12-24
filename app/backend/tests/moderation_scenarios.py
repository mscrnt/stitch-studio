"""Blocking, reports and their review, run by test_moderation.py in a fresh process.

The people of social_scenarios: Ana posts, Ben follows her, Cara waits to, Dan is chosen, Eve has nothing to do with
her, admin is an administrator and a guest has no account. Every name, word and picture is invented."""
import hashlib
import io
import json
import zipfile
import unittest
from datetime import datetime, timedelta, timezone

from app.core.database import database
from app.projects import revisions
from project_scenarios import PASSWORD, new_id, picture
import social_scenarios
from social_scenarios import photo_with_secrets
from test_stitch_foundation import tiny_pdf

MODERATION = ("report_media", "reports", "social_holds", "blocks", "share_endings", "share_requests", "shares", "share_names")


class Moderation(social_scenarios.Social):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ben_user = cls.ben.get("/api/auth/me").json()

    def tidy(self):
        with database(write=True) as conn:
            for table in MODERATION:
                conn.execute(f"DELETE FROM {table}")
            conn.execute("UPDATE users SET is_admin=1 WHERE username='admin'")
        super().tidy()

    # ── helpers ──
    def comment(self, client, post_id, body="Invented comment"):
        return self.ok(client.post(f"/api/social/posts/{post_id}/comments", json={"op_id": new_id(), "body": body}))

    def thread(self, client, post_id):
        return self.ok(client.get(f"/api/social/posts/{post_id}"))

    def block(self, client, **target):
        return self.ok(client.post("/api/social/blocks", json={"target": target}))

    def report(self, client, kind, subject, reason="Invented reason", op_id=None):
        return client.post("/api/reports", json={"op_id": op_id or new_id(), "kind": kind, "subject": subject, "reason": reason})

    def detail(self, report_id, client=None):
        return self.ok((client or self.admin).get(f"/api/admin/reports/{report_id}"))

    def decide(self, report_id, action, reason="Invented decision", client=None, **override):
        seen = self.detail(report_id)
        body = {"report_version": seen["version"], "subject_version": seen["subject_version"], "action": action, "reason": reason, **override}
        return (client or self.admin).post(f"/api/admin/reports/{report_id}/decision", json=body)

    def names(self):
        for client, name in ((self.ana, "ana"), (self.ben, "ben")):
            self.ok(client.put("/api/sharing/name", json={"name": name}))

    def offer(self, kind, resource, client, to, **more):
        body = {"kind": kind, "id": resource, "recipient": to, **more}
        preview = self.ok(client.post("/api/sharing/preview", json=body))
        return self.ok(client.post("/api/shares", json={**body, "operation_id": new_id(), "expect": preview["expect"]}))["share"]

    def shares_of(self, client):
        return {share["id"]: share for share in self.ok(client.get("/api/shares"))["shares"]}

    # ── blocking ──
    def test_a_block_hides_both_ways_for_members_and_changes_nothing_for_guests(self):
        posts = self.world()
        self.ok(self.ana.post("/api/social/me/avatar", files={"file": ("a.jpg", photo_with_secrets(), "image/jpeg")}))
        ben_id = self.ok(self.ben.get("/api/social/me"))["profile"]["id"]
        cara_id = self.ok(self.cara.get("/api/social/me"))["profile"]["id"]
        public = posts["public"]
        self.comment(self.ben, public, "Ben's invented words")
        cara_says = self.comment(self.cara, public, "Cara's invented words")
        self.ok(self.cara.put(f"/api/social/posts/{public}/like", json={"liked": True}))
        media = self.thread(self.ben, public)["media"][0]["id"]
        tag = self.ben.get(f"/api/social/media/{media}/small").headers["etag"]
        self.assertEqual(self.sees(self.ben, posts), {"public", "followers"})
        # Ben blocks Cara, whom he knows only from a comment on Ana's post: her words and her like leave his view of it, both ways.
        made = self.block(self.ben, person=cara_id)
        self.assertEqual(set(made["block"]), {"handle", "label", "since"})
        self.assertEqual(made["block"]["label"], "Cara")
        self.assertEqual(self.block(self.ben, person=cara_id)["block"], made["block"])   # the answer got lost: the same again
        seen = self.thread(self.ben, public)
        self.assertEqual(([c["body"] for c in seen["thread"]], seen["comments"], seen["likes"]), (["Ben's invented words"], 1, 0))
        seen = self.thread(self.cara, public)
        self.assertEqual(([c["body"] for c in seen["thread"]], seen["comments"]), (["Cara's invented words"], 1))
        self.assertEqual(len(self.thread(self.ana, public)["thread"]), 2)   # Ana blocked nobody
        self.refused(self.cara.get(f"/api/social/people/{ben_id}"), 404, "social_person_not_found")
        self.refused(self.ben.post("/api/reports", json={"op_id": new_id(), "kind": "comment", "subject": cara_says["thread"][-1]["id"], "reason": "x"}),
                     404, "report_subject_not_found")
        # Now Ben blocks Ana herself: her posts, pictures, page and picture are gone for him, and he for her. Following ends.
        self.block(self.ben, person=self.ana_id)
        self.assertEqual(self.sees(self.ben, posts), set())
        self.refused(self.ben.get(f"/api/social/media/{media}/small", headers={"If-None-Match": tag}), 404, "social_media_not_found")
        for path in (f"/api/social/people/{self.ana_id}", f"/api/social/people/{self.ana_id}/avatar"):
            self.assertEqual(self.ben.get(path).status_code, 404)
        self.refused(self.ana.get(f"/api/social/people/{ben_id}"), 404, "social_person_not_found")
        self.assertEqual([c["body"] for c in self.thread(self.ana, public)["thread"]], ["Cara's invented words"])
        self.refused(self.ben.put(f"/api/social/people/{self.ana_id}/follow", json={"following": True}), 404, "social_person_not_found")
        self.refused(self.ana.post("/api/social/posts", json={"op_id": new_id(), "audience": "selected", "people": [ben_id], "body": "x"}),
                     404, "social_person_not_found")
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM social_follows WHERE follower_id=? OR author_id=?",
                                          (self.ben_user["id"], self.ben_user["id"])).fetchone()[0], 0)
        # Guests are nobody: what Ana shows in Public stays theirs to read.
        self.guests(True, False)
        self.assertEqual(self.sees(self.guest, posts), {"public"})
        # The list is private, says only the name he saw, and blocking oneself, or nobody, is refused.
        listed = self.ok(self.ben.get("/api/social/blocks"))["blocks"]
        self.assertEqual([item["label"] for item in listed], ["Ana Invented", "Cara"])
        text = json.dumps(listed)
        for private in (self.ana_user["id"], self.ana_id, "ana", cara_id):
            self.assertNotIn(private, text)
        self.assertEqual(self.ok(self.ana.get("/api/social/blocks"))["blocks"], [])
        self.refused(self.ben.post("/api/social/blocks", json={"target": {"person": ben_id}}), 409, "block_self")
        for nobody in ("x" * 22, "y" * 64):
            self.refused(self.ben.post("/api/social/blocks", json={"target": {"person": nobody}}), 404, "social_person_not_found")
        self.refused(self.ben.post("/api/social/blocks", json={"target": {"user": self.ana_user["id"]}}), 400, "invalid_request")
        self.assertEqual(self.guest.get("/api/social/blocks").status_code, 401)
        # Unblocking gives back only what anybody may see: no following, no chosen place, no likes.
        handle = listed[0]["handle"]
        self.assertEqual(len(self.ok(self.ben.delete(f"/api/social/blocks/{handle}"))["blocks"]), 1)
        self.assertEqual(len(self.ok(self.ben.delete(f"/api/social/blocks/{handle}"))["blocks"]), 1)
        self.assertEqual(self.sees(self.ben, posts), {"public"})
        with database() as conn:
            logged = [json.loads(row[0] or "{}") for row in conn.execute("SELECT metadata_json FROM user_action_log WHERE action LIKE 'social_%block%'")]
        self.assertEqual(len(logged), 3)
        self.assertNotIn("Cara", json.dumps(logged))

    def test_a_block_ends_shares_both_ways_and_unblocking_brings_none_back(self):
        self.names()
        self.profile(self.ana, "Ana Invented")
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Sea wool", "quantity": "50", "operation_id": new_id()}))
        recipe = self.pattern(("ball.pdf", tiny_pdf("Block round 1"), "application/pdf"), title="Blocked ball")
        given = self.offer("item", item["id"], self.ana, "ben", fields=["quantity"])
        copied = self.offer("pattern", recipe, self.ana, "ben", basis="own_work", statement="I made it", rights={"copy": True})
        copy = self.ok(self.ben.post(f"/api/shared/{copied['id']}/copy", json={"operation_id": new_id()}))
        returned = self.offer("pattern", self.pattern(title="Ben's ball", client=self.ben), self.ben, "ana")
        # Ben blocks Ana through a share he can see; his own profile need not be on.
        self.assertEqual(self.ok(self.ben.put("/api/social/me/state", json={"state": "off"}))["profile"]["state"], "off")
        made = self.block(self.ben, share=given["id"])
        self.assertEqual(made["block"]["label"], "ana")
        self.assertEqual(self.block(self.ben, share=given["id"])["block"], made["block"])   # also after the share ended
        for share in (given, copied):
            self.refused(self.ben.get(f"/api/shared/{share['id']}"), 404, "share_not_found")
        self.refused(self.ben.post(f"/api/shared/{copied['id']}/copy", json={"operation_id": new_id()}), 404, "share_not_found")
        self.refused(self.ana.get(f"/api/shared/{returned['id']}"), 404, "share_not_found")
        self.assertEqual({key: share["ended_by"] for key, share in self.shares_of(self.ana).items()}, {given["id"]: "recipient", copied["id"]: "recipient"})
        self.assertEqual(self.shares_of(self.ben)[returned["id"]]["ended_by"], "blocked")
        # Neither finds the other by name any more: the same answer as for nobody.
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "item", "id": item["id"], "recipient": "ben"}), 404, "share_name_unknown")
        self.refused(self.ben.post("/api/sharing/preview", json={"kind": "pattern", "id": recipe, "recipient": "ana"}), 404, "share_name_unknown")
        # What Ben copied is his, with its credit.
        self.assertEqual(self.ok(self.ben.get(f"/api/recipes/{copy['recipe_id']}"))["shared_copy"]["credit"]["shared_by"], "ana")
        # Unblocking ends nothing more and brings nothing back; sharing anew is possible.
        self.ok(self.ben.delete(f"/api/social/blocks/{made['block']['handle']}"))
        self.refused(self.ben.get(f"/api/shared/{given['id']}"), 404, "share_not_found")
        self.offer("item", item["id"], self.ana, "ben", fields=["quantity"])

    # ── reports ──
    def test_a_report_keeps_exactly_what_its_reporter_saw(self):
        posts = self.world()
        public, followers = posts["public"], posts["followers"]
        version = self.ok(self.ana.get("/api/social/me"))["profile"]["version"]
        self.ok(self.ana.put("/api/social/me", json={"version": version, "name": "Ana Invented", "bio": "Invented private bio", "visibility": "private"}))
        ben_says = self.comment(self.ben, public, "Ben's invented words")["thread"][-1]["id"]
        made = self.ok(self.report(self.dan, "comment", ben_says, "Invented comment reason"))
        self.assertTrue(made["created"])
        self.assertEqual(set(made["report"]), {"id", "kind", "reason", "created_at", "disposition", "decided_at"})
        evidence = self.detail(made["report"]["id"])["evidence"]
        self.assertEqual((evidence["author"], evidence["body"], evidence["post"]), ("Ben", "Ben's invented words", {"author": "Ana Invented", "body": "For public"}))
        self.assertEqual(evidence["author_username"], "ben")   # the public identity it was said under
        post = self.detail(self.ok(self.report(self.ben, "post", followers))["report"]["id"])
        self.assertEqual((post["evidence"]["body"], post["evidence"]["audience"], [item["role"] for item in post["files"]]), ("For followers", "followers", ["picture"]))
        person = self.detail(self.ok(self.report(self.ben, "profile", self.ana_id))["report"]["id"])
        self.assertEqual((person["evidence"]["name"], person["evidence"]["page_open"], "bio" in person["evidence"]), ("Ana Invented", False, False))
        for report in (post, person):
            text = json.dumps(report)
            for private in (self.ana_user["id"], self.ben_user["id"], "Invented private bio", "Ben's invented words", "For private"):
                self.assertNotIn(private, text)
        # Somebody who cannot see it, something that is not there, and one's own: the same answer, and nothing kept.
        with database() as conn:
            before = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0], conn.execute("SELECT COUNT(*) FROM report_media").fetchone()[0]
        for client, kind, subject in ((self.eve, "post", followers), (self.eve, "post", posts["private"]), (self.ben, "post", "x" * 22),
                                      (self.ana, "post", public), (self.ana, "profile", self.ana_id), (self.ben, "share", "x" * 22)):
            self.refused(self.report(client, kind, subject), 404, "report_subject_not_found")
        with database() as conn:
            self.assertEqual((conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0], conn.execute("SELECT COUNT(*) FROM report_media").fetchone()[0]), before)
        self.assertEqual(self.report(self.guest, "post", public).status_code, 401)
        # Asking again: the same report; another report under the same operation, or the same thing again while open: no.
        op = new_id()
        first = self.ok(self.report(self.cara, "post", public, op_id=op))
        self.assertEqual(self.ok(self.report(self.cara, "post", public, op_id=op)), {**first, "created": False})
        self.refused(self.report(self.cara, "post", public, "Another reason", op_id=op), 409, "operation_reused")
        self.refused(self.report(self.cara, "post", public), 409, "report_open")
        self.refused(self.report(self.cara, "post", followers, "x" * 2001), 400, "invalid_request")
        # A report hides nothing, and its reporter sees only their own reason, date and what became of it.
        self.assertIn("public", self.sees(self.cara, posts))
        mine = self.ok(self.ben.get("/api/reports"))
        self.assertEqual([item["disposition"] for item in mine["reports"]], ["open", "open"])
        self.assertNotIn("For followers", json.dumps(mine))
        with database() as conn:
            logged = [row[0] for row in conn.execute("SELECT metadata_json FROM user_action_log WHERE action='report_sent'")]
        self.assertEqual(len(logged), 4)
        self.assertNotIn("reason", " ".join(logged))

    def test_a_shared_item_is_reported_with_its_chosen_fields_and_stays_reviewable(self):
        self.names()
        stock = self.ok(self.ana.post("/api/inventory/pictures", files={"file": ("p.jpg", photo_with_secrets(), "image/jpeg")}))["picture"]
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Sea wool", "quantity": "50", "operation_id": new_id(),
                                                             "purchase_price": "120 kr", "notes": "Invented private note", "picture": stock}))
        share = self.offer("item", item["id"], self.ana, "ben", fields=["picture"])
        recipe = self.pattern(("ball.pdf", tiny_pdf("Reported round 1"), "application/pdf"), title="Reported ball")
        pattern = self.offer("pattern", recipe, self.ana, "ben", basis="own_work", statement="I made it")
        self.refused(self.report(self.cara, "share", share["id"]), 404, "report_subject_not_found")
        self.refused(self.report(self.ana, "share", share["id"]), 404, "report_subject_not_found")   # only who it was shared with
        made = self.detail(self.ok(self.report(self.ben, "share", share["id"]))["report"]["id"])
        self.assertEqual([item["role"] for item in made["files"]], ["item_picture"])
        self.assertNotIn("Invented private note", json.dumps(made))
        self.assertNotIn("120 kr", json.dumps(made))
        kept = self.detail(self.ok(self.report(self.ben, "share", pattern["id"]))["report"]["id"])
        for term in ('"own_work"', '"I made it"', '"ana"', '"Reported ball"'):
            self.assertIn(term, json.dumps(kept["evidence"]))
        self.assertEqual({item["role"] for item in kept["files"]}, {"pattern_file"})
        roles = {(item["role"], item["kept"]) for item in kept["evidence"]["pattern"]["files"]}
        self.assertIn(("pdf", True), roles)
        self.assertNotIn(("thumbnail", True), roles)   # what the app draws from the file is not evidence
        self.assertNotIn(("page", True), roles)   # the pages are drawn from the PDF that is kept
        self.assertEqual((made["source_now"], kept["source_now"]), ("same", "same"))
        # Ana renames the item: the report keeps what Ben saw, says only that it changed, and cannot end the share any more.
        self.ok(self.ana.put(f"/api/inventory/{item['id']}", json={"name": "Invented new name"}))
        changed = self.detail(made["id"])
        self.assertEqual((changed["source_now"], changed["evidence"]["item"]["name"]), ("changed", "Sea wool"))
        self.assertNotIn("Invented new name", json.dumps(changed))
        self.refused(self.decide(made["id"], "hide"), 400, "invalid_request")
        self.refused(self.decide(made["id"], "end_grant"), 409, "report_source_changed")
        self.assertEqual(self.shares_of(self.ana)[share["id"]]["state"], "active")
        self.ok(self.decide(made["id"], "dismiss"))
        # Reported again as it is now, the share can be ended: once, for good, and the owner is told it was the administrators.
        again = self.ok(self.report(self.ben, "share", share["id"]))["report"]["id"]
        ended = self.ok(self.decide(again, "end_grant"))
        self.assertEqual((ended["state"], ended["outcome"], ended["source_now"]), ("closed", "grant_ended", "ended"))
        self.refused(self.ben.get(f"/api/shared/{share['id']}"), 404, "share_not_found")
        self.assertEqual(self.shares_of(self.ana)[share["id"]]["ended_by"], "moderated")
        # The pattern share is pinned to its version: still as reported, so it can be ended too.
        self.assertEqual(self.ok(self.decide(kept["id"], "end_grant"))["outcome"], "grant_ended")
        # Ana takes the picture away and deletes the pattern: the administrators still see what Ben saw.
        self.ok(self.ana.put(f"/api/inventory/{item['id']}", json={"picture": ""}))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        answer = self.admin.get(f"/api/admin/reports/{made['id']}/files/0")
        self.assertEqual((answer.status_code, answer.headers["cache-control"], "etag" in answer.headers), (200, "no-store", False))
        with database() as conn:
            self.assertEqual(hashlib.sha256(answer.content).hexdigest(), conn.execute("SELECT sha256 FROM report_media WHERE report_id=?", (made["id"],)).fetchone()[0])
        self.assertEqual(self.admin.get(f"/api/admin/reports/{kept['id']}/files/{kept['files'][0]['position']}").status_code, 200)
        self.assertEqual({r["id"]: r["disposition"] for r in self.ok(self.ben.get("/api/reports"))["reports"]},
                         {made["id"]: "dismissed", again: "actioned", kept["id"]: "actioned"})

    def test_a_shared_item_report_follows_what_was_shown_and_not_the_rest_of_the_item(self):
        self.names()
        stock = self.ok(self.ana.post("/api/inventory/pictures", files={"file": ("p.jpg", picture("teal", "JPEG"), "image/jpeg")}))["picture"]
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Sea wool", "quantity": "50", "operation_id": new_id(),
                                                             "colour": "Sea green", "notes": "Invented private note", "picture": stock}))
        share = self.offer("item", item["id"], self.ana, "ben", fields=["colour", "picture"])
        first = self.ok(self.report(self.ben, "share", share["id"]))["report"]["id"]
        # What was not shared changes: the report is still about what Ben sees.
        self.ok(self.ana.put(f"/api/inventory/{item['id']}", json={"notes": "Another invented note", "purchase_price": "99 kr"}))
        self.assertEqual(self.detail(first)["source_now"], "same")
        # A chosen field changes.
        self.ok(self.ana.put(f"/api/inventory/{item['id']}", json={"colour": "Invented blue"}))
        self.assertEqual(self.detail(first)["source_now"], "changed")
        self.refused(self.decide(first, "end_grant"), 409, "report_source_changed")
        self.ok(self.decide(first, "dismiss"))
        # The chosen picture changes.
        second = self.ok(self.report(self.ben, "share", share["id"]))["report"]["id"]
        other = self.ok(self.ana.post("/api/inventory/pictures", files={"file": ("q.jpg", picture("navy", "JPEG"), "image/jpeg")}))["picture"]
        self.ok(self.ana.put(f"/api/inventory/{item['id']}", json={"picture": other}))
        seen = self.detail(second)
        self.assertEqual(seen["source_now"], "changed")
        self.assertNotIn(other, json.dumps(seen))
        self.assertNotIn("Another invented note", json.dumps(seen))
        self.refused(self.decide(second, "end_grant"), 409, "report_source_changed")
        self.assertEqual(self.shares_of(self.ana)[share["id"]]["state"], "active")

    def test_a_report_that_cannot_keep_everything_that_was_seen_is_not_sent(self):
        from unittest import mock
        from app.inventory import pictures as item_pictures
        from app.moderation import reports
        self.names()
        stock = self.ok(self.ana.post("/api/inventory/pictures", files={"file": ("p.jpg", picture("olive", "JPEG"), "image/jpeg")}))["picture"]
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Moss wool", "quantity": "50", "operation_id": new_id(), "picture": stock}))
        given = self.offer("item", item["id"], self.ana, "ben", fields=["picture"])
        recipe = self.pattern(("ball.pdf", tiny_pdf("Whole round 1", "Whole round 2"), "application/pdf"), title="Whole ball")
        pattern = self.offer("pattern", recipe, self.ana, "ben", basis="own_work", statement="I made it")
        copy = hashlib.sha256((item_pictures.FOLDER / stock).read_bytes()).hexdigest()
        with database() as conn:
            pdf = dict(conn.execute("SELECT a.sha256, a.size FROM pattern_revision_assets a JOIN shares s ON s.revision_id=a.revision_id "
                                    "WHERE s.id=? AND a.role='pdf'", (pattern["id"],)).fetchone())

        def refused(share, status, code):
            with database() as conn:
                before = [conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("reports", "report_media", "user_action_log")]
            self.refused(self.report(self.ben, "share", share), status, code)
            with database() as conn:
                self.assertEqual([conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("reports", "report_media", "user_action_log")], before)
            self.assertFalse(revisions.is_present({"sha256": copy, "size": (item_pictures.FOLDER / stock).stat().st_size}))

        # More files, or more bytes, than a report keeps: refused, never a report without some of them.
        with mock.patch.object(reports, "MOST_FILES", 0):
            refused(pattern["id"], 413, "report_too_large")
            refused(given["id"], 413, "report_too_large")
        with mock.patch.object(reports, "MOST_BYTES", pdf["size"] - 1):
            refused(pattern["id"], 413, "report_too_large")
        # The chosen stock picture, or the pattern's file, cannot be read: refused, nothing kept.
        moved = item_pictures.FOLDER / (stock + ".away")
        (item_pictures.FOLDER / stock).rename(moved)
        try:
            self.refused(self.report(self.ben, "share", given["id"]), 410, "report_file_missing")
        finally:
            moved.rename(item_pictures.FOLDER / stock)
        blob = revisions.blob_path(pdf["sha256"])
        blob.rename(blob.with_name(blob.name + ".away"))
        try:
            refused(pattern["id"], 410, "report_file_missing")
        finally:
            blob.with_name(blob.name + ".away").rename(blob)
        # Whole, both are kept: the picture as a copy of its own, the PDF and not the pages drawn from it.
        shown = self.detail(self.ok(self.report(self.ben, "share", given["id"]))["report"]["id"])
        self.assertEqual([(item["role"], item["size"]) for item in shown["files"]], [("item_picture", (item_pictures.FOLDER / stock).stat().st_size)])
        whole = self.detail(self.ok(self.report(self.ben, "share", pattern["id"]))["report"]["id"])
        self.assertEqual([item["media_type"] for item in whole["files"]], ["application/pdf"])
        kept = {(item["role"], item["kept"]) for item in whole["evidence"]["pattern"]["files"]}
        self.assertIn(("pdf", True), kept)
        self.assertIn(("page", False), kept)

    def test_share_history_never_reads_the_name_of_somebody_blocked_again(self):
        self.names()
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Sea wool", "quantity": "50", "operation_id": new_id()}))
        body, op = {"kind": "item", "id": item["id"], "recipient": "ben", "fields": ["quantity"]}, new_id()
        expect = self.ok(self.ana.post("/api/sharing/preview", json=body))["expect"]
        given = self.ok(self.ana.post("/api/shares", json={**body, "operation_id": op, "expect": expect}))["share"]
        back = self.offer("pattern", self.pattern(title="Ben's ball", client=self.ben), self.ben, "ana")
        self.assertEqual((given["to"], self.shares_of(self.ben)[back["id"]]["to"]), ("ben", "ana"))
        handle = self.block(self.ben, share=given["id"])["block"]["handle"]
        # Both choose other names after the block. Neither history, ending nor an answer given again tells them.
        with database(write=True) as conn:
            conn.execute("UPDATE users SET username='ana.after', username_key='ana.after' WHERE id=?",(self.ana_user['id'],))
            conn.execute("UPDATE users SET username='ben.after', username_key='ben.after' WHERE id=?",(self.ben_user['id'],))
        def restore_usernames():
            with database(write=True) as conn:
                conn.execute("UPDATE users SET username='ana', username_key='ana' WHERE id=?",(self.ana_user['id'],))
                conn.execute("UPDATE users SET username='ben', username_key='ben' WHERE id=?",(self.ben_user['id'],))
        self.addCleanup(restore_usernames)
        answers = [self.shares_of(self.ana)[given["id"]], self.shares_of(self.ben)[back["id"]], self.ok(self.ana.post(f"/api/shares/{given['id']}/end")),
                   self.ok(self.ben.post(f"/api/shares/{back['id']}/end")),
                   self.ok(self.ana.post("/api/shares", json={**body, "operation_id": op, "expect": expect}))["share"]]
        self.assertEqual([answer["to"] for answer in answers], [""] * 5)
        for name in ("ana.after", "ben.after", "ana", '"ben"'):
            self.assertNotIn(name, json.dumps(answers))
        # Unblocked, each sees the other's name as it is now.
        self.ok(self.ben.delete(f"/api/social/blocks/{handle}"))
        self.assertEqual((self.shares_of(self.ana)[given["id"]]["to"], self.shares_of(self.ben)[back["id"]]["to"]), ("ben.after", "ana.after"))

    # ── review ──
    def test_only_an_active_administrator_reviews_read_again_for_every_answer(self):
        posts = self.world()
        report = self.ok(self.report(self.ben, "post", posts["public"]))["report"]["id"]
        queue = self.ok(self.admin.get("/api/admin/reports"))
        self.assertEqual([item["id"] for item in queue["reports"]], [report])
        text = json.dumps(self.detail(report))
        for private in (self.ben_user["id"], self.ben_user["username"], "Ben"):
            self.assertNotIn(private, text)
        paths = ("/api/admin/reports", f"/api/admin/reports/{report}", f"/api/admin/reports/{report}/files/0", "/api/admin/holds")
        for client in (self.ben, self.ana):
            for path in paths:
                self.refused(client.get(path), 403, "admin_required")
            self.refused(client.post(f"/api/admin/reports/{report}/decision", json={"report_version": 1, "subject_version": 1, "action": "dismiss", "reason": "x"}),
                         403, "admin_required")
        for path in paths:
            self.assertEqual(self.guest.get(path).status_code, 401)
        # Taken away while signed in: the very next answer and file say no. So does a temporary password.
        mod = self.sign_in("/api/auth/login", "admin")
        self.assertEqual(mod.get(paths[2]).status_code, 200)
        with database(write=True) as conn:
            conn.execute("UPDATE users SET is_admin=0 WHERE username='admin'")
        for path in paths:
            self.refused(mod.get(path), 403, "admin_required")
        with database(write=True) as conn:
            conn.execute("UPDATE users SET is_admin=1, temporary_until='2999-01-01T00:00:00+00:00' WHERE username='admin'")
        self.assertEqual(mod.get(paths[1]).status_code, 403)   # refused already when the session is read

    def test_a_decision_needs_the_versions_it_saw_and_a_hold_outlasts_what_its_author_does(self):
        posts = self.world()
        public = posts["public"]
        old = self.ok(self.report(self.ben, "post", public))["report"]["id"]
        self.ok(self.ana.put(f"/api/social/posts/{public}/body", json={"version": 1, "body": "Changed invented words"}))
        # The words changed after the report: it can only be dismissed, and reported anew.
        self.assertEqual(self.detail(old)["source_now"], "changed")
        self.refused(self.decide(old, "hide"), 409, "report_source_changed")
        self.refused(self.decide(old, "dismiss", report_version=7), 409, "stale")
        self.refused(self.decide(old, "dismiss", reason=""), 400, "invalid_request")
        dismissed = self.ok(self.decide(old, "dismiss"))
        self.assertEqual((dismissed["outcome"], dismissed["purge_after"][:10]),
                         ("dismissed", (datetime.now(timezone.utc) + timedelta(days=90)).date().isoformat()))
        new = self.ok(self.report(self.ben, "post", public))["report"]["id"]
        hidden = self.ok(self.decide(new, "hide"))
        again = self.ok(self.decide(new, "hide", report_version=1))   # its answer got lost: the same decision again
        self.assertEqual((again["outcome"], again["version"]), ("hidden", hidden["version"]))
        self.refused(self.decide(new, "dismiss", report_version=1), 409, "report_decided")
        self.assertEqual([item["disposition"] for item in self.ok(self.ben.get("/api/reports"))["reports"]], ["actioned", "dismissed"])
        # Hidden for everybody but Ana, who is told; her edits, a wider post made from it, or withdrawing and back change nothing.
        self.guests(True, False)
        for client in (self.ben, self.cara, self.dan, self.guest):
            self.assertNotIn("public", self.sees(client, posts))
        self.assertTrue(self.thread(self.ana, public)["held"])
        self.assertFalse(self.thread(self.ana, posts["followers"])["held"])
        self.ok(self.ana.put(f"/api/social/posts/{public}/body", json={"version": 2, "body": "Changed again"}))
        self.assertNotIn("public", self.sees(self.ben, posts))
        hold = self.ok(self.admin.get("/api/admin/holds"))["holds"]
        self.assertEqual([(item["kind"], item["report_id"]) for item in hold], [("post", new)])
        # Lifting is a decision of its own: Ana's post is shown as she has it now.
        self.refused(self.admin.post(f"/api/admin/holds/{hold[0]['id']}/lift", json={"reason": ""}), 400, "invalid_request")
        self.assertEqual(self.ok(self.admin.post(f"/api/admin/holds/{hold[0]['id']}/lift", json={"reason": "Invented lift"}))["holds"], [])
        self.assertEqual(self.ok(self.admin.post(f"/api/admin/holds/{hold[0]['id']}/lift", json={"reason": "Invented lift"}))["holds"], [])
        self.assertEqual(self.thread(self.ben, public)["body"], "Changed again")

    def test_a_held_post_cannot_be_published_anew_and_a_held_comment_leaves_every_count(self):
        posts = self.world()
        followers = posts["followers"]
        report = self.ok(self.report(self.ben, "post", followers))["report"]["id"]
        self.ok(self.decide(report, "hide"))
        picture_of = self.thread(self.ana, followers)["media"][0]["id"]
        for more in ({"broadened_from": followers}, {"pictures": [{"post_media": picture_of}]}):
            self.refused(self.ana.post("/api/social/posts", json={"op_id": new_id(), "audience": "public", "body": "Again", **more}), 409, "social_post_held")
        self.ok(self.ana.post(f"/api/social/posts/{followers}/withdraw"))
        self.assertTrue(self.thread(self.ana, followers)["held"])
        # A comment of Ben's under Ana's public post: hidden, so neither its words nor its count remain; Ben is told.
        public = posts["public"]
        said = self.comment(self.ben, public, "Ben's invented words")["thread"][-1]["id"]
        self.ok(self.decide(self.ok(self.report(self.dan, "comment", said))["report"]["id"], "hide"))
        for client in (self.ana, self.dan):
            seen = self.thread(client, public)
            self.assertEqual((seen["thread"], seen["comments"]), ([], 0))
        self.assertEqual([item["held"] for item in self.thread(self.ben, public)["thread"]], [True])

    def test_a_hidden_profile_takes_away_only_social_presence_and_survives_a_new_profile(self):
        posts = self.world()
        report = self.ok(self.report(self.ben, "profile", self.ana_id))["report"]["id"]
        self.ok(self.decide(report, "hide"))
        self.assertEqual(self.sees(self.ben, posts), set())
        self.refused(self.ben.get(f"/api/social/people/{self.ana_id}"), 404, "social_person_not_found")
        self.assertTrue(self.ok(self.ana.get("/api/social/me"))["held"])
        self.ok(self.ana.get("/api/recipes"))   # her account works as before
        # Turning it off and on, or leaving and turning it on anew, does not end the hold.
        self.ok(self.ana.put("/api/social/me/state", json={"state": "off"}))
        self.ok(self.ana.put("/api/social/me/state", json={"state": "on"}))
        self.ok(self.ana.post("/api/social/me/delete", json={"id": self.ana_id}))
        self.ok(self.ana.put("/api/social/me/state", json={"state": "on"}))
        fresh = self.profile(self.ana, "Ana Anew", "public")["id"]
        post = self.post("public")["id"]
        self.refused(self.ben.get(f"/api/social/people/{fresh}"), 404, "social_person_not_found")
        self.refused(self.ben.get(f"/api/social/posts/{post}"), 404, "social_post_not_found")
        self.assertTrue(self.ok(self.ana.get("/api/social/me"))["held"])
        # The evidence of the report outlives her old profile, pictures included.
        self.assertEqual(self.detail(report)["evidence"]["name"], "Ana Invented")

    # ── retention ──
    def test_decided_reports_are_forgotten_after_their_time_and_what_was_decided_stays(self):
        posts = self.world()
        report = self.ok(self.report(self.ben, "post", posts["public"]))["report"]["id"]
        files = self.detail(report)["files"]
        self.refused(self.admin.post(f"/api/admin/reports/{report}/purge"), 409, "report_open")
        self.ok(self.decide(report, "hide"))
        # Ana leaves: her pictures stay for the report until it is forgotten.
        self.ok(self.ana.post("/api/social/me/delete", json={"id": self.ana_id}))
        with database() as conn:
            sha = conn.execute("SELECT sha256, size FROM report_media WHERE report_id=?", (report,)).fetchone()
        self.assertTrue(revisions.is_present({"sha256": sha["sha256"], "size": sha["size"]}))
        self.assertEqual(self.admin.get(f"/api/admin/reports/{report}/files/{files[0]['position']}").status_code, 200)
        with database(write=True) as conn:
            conn.execute("UPDATE reports SET purge_after='2000-01-01T00:00:00+00:00' WHERE id=?", (report,))
        self.refused(self.admin.get(f"/api/admin/reports/{report}"), 404, "report_not_found")
        self.refused(self.admin.get(f"/api/admin/reports/{report}/files/0"), 404, "report_not_found")
        self.assertFalse(revisions.is_present({"sha256": sha["sha256"], "size": sha["size"]}))
        closed = self.ok(self.admin.get("/api/admin/reports?state=closed"))["reports"]
        self.assertEqual([(item["id"], item["outcome"], item["purged"]) for item in closed], [(report, "hidden", True)])
        self.assertEqual(self.ok(self.ben.get("/api/reports"))["reports"], [])
        self.assertEqual(len(self.ok(self.admin.get("/api/admin/holds"))["holds"]), 1)
        with database() as conn:
            row = conn.execute("SELECT reason, evidence_json, note, reporter_id, decided_by FROM reports WHERE id=?", (report,)).fetchone()
        self.assertEqual(tuple(row), (None,) * 5)
        # An administrator may forget one sooner; again answers the same.
        other = self.ok(self.report(self.cara, "post", self.post("public", client=self.dan, body="Dan's invented post")["id"]))["report"]["id"]
        self.ok(self.decide(other, "dismiss"))
        self.assertTrue(self.ok(self.admin.post(f"/api/admin/reports/{other}/purge"))["purged"])
        self.assertTrue(self.ok(self.admin.post(f"/api/admin/reports/{other}/purge"))["purged"])

    def test_the_note_of_showing_something_again_is_forgotten_with_its_report(self):
        import tempfile
        from pathlib import Path
        from app.backups import capture
        from app.core.paths import DATA_ROOT
        posts = self.world()
        note, late = "Invented distinctive lift note", "Invented note after the purge"
        first = self.ok(self.report(self.ben, "post", posts["public"]))["report"]["id"]
        self.ok(self.decide(first, "hide"))
        hold = self.ok(self.admin.get("/api/admin/holds"))["holds"][0]["id"]
        self.refused(self.admin.post(f"/api/admin/holds/{hold}/lift", json={"reason": " "}), 400, "invalid_request")
        self.ok(self.admin.post(f"/api/admin/holds/{hold}/lift", json={"reason": note}))
        with database() as conn:
            self.assertEqual(tuple(conn.execute("SELECT lift_reason, lifted_by IS NOT NULL FROM social_holds WHERE id=?", (hold,)).fetchone()), (note, 1))
        # Purged on request: the hold says what, when and that it was lifted; no note and nobody.
        self.ok(self.admin.post(f"/api/admin/reports/{first}/purge"))
        # A second one is hidden, its report forgotten when its time is up, and then shown again.
        second = self.ok(self.report(self.ben, "post", posts["followers"]))["report"]["id"]
        self.ok(self.decide(second, "hide"))
        other = [item["id"] for item in self.ok(self.admin.get("/api/admin/holds"))["holds"]]
        with database(write=True) as conn:
            conn.execute("UPDATE reports SET purge_after='2000-01-01T00:00:00+00:00' WHERE id=?", (second,))
        self.ok(self.admin.post(f"/api/admin/holds/{other[0]}/lift", json={"reason": late}))
        with database() as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM social_holds ORDER BY created_at")]
        self.assertEqual([(row["kind"], row["lifted_at"] is not None, row["lift_reason"], row["lifted_by"], row["created_by"]) for row in rows],
                         [("post", True, None, None, None)] * 2)
        self.assertEqual(self.ok(self.admin.get("/api/admin/holds"))["holds"], [])
        self.assertTrue({"public", "followers"} <= self.sees(self.ben, posts))
        # Nor is either note in a backup.
        work = Path(tempfile.mkdtemp(dir=DATA_ROOT))
        target = DATA_ROOT.parent / f"moderation-{new_id()}.zip"
        capture.take({"id": "disposable", "kind": "manual"}, work, target)
        with zipfile.ZipFile(target) as archive:
            for name in archive.namelist():
                data = archive.read(name)
                for text in (note, late, "Invented decision"):
                    self.assertNotIn(text.encode(), data, name)
        target.unlink()

    def test_deleting_an_account_detaches_it_and_exports_hold_only_ones_own(self):
        posts = self.world()
        self.ok(self.admin.post("/api/admin/users", json={"username": "fay", "password": PASSWORD}))
        fay = self.sign_in("/api/auth/login", "fay")
        self.profile(fay, "Fay")
        report = self.ok(self.report(fay, "post", posts["public"], "Fay's invented reason"))["report"]["id"]
        self.block(fay, person=self.ana_id)
        self.ok(self.report(self.ben, "post", posts["followers"], "Ben's invented reason"))
        data = json.loads(zipfile.ZipFile(io.BytesIO(fay.get("/api/social/me/export").content)).read("social.json"))
        self.assertEqual([item["name"] for item in data["blocked"]], ["Ana Invented"])
        self.assertEqual([item["reason"] for item in data["reports"]], ["Fay's invented reason"])
        self.assertNotIn("For public", json.dumps(data))
        self.assertNotIn("Ben's invented reason", json.dumps(data))
        fay_id = next(user["id"] for user in self.ok(self.admin.get("/api/admin/users")) if user["username"] == "fay")
        self.ok(self.admin.put(f"/api/admin/users/{fay_id}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{fay_id}"))
        with database() as conn:
            self.assertEqual(tuple(conn.execute("SELECT reporter_id, reason FROM reports WHERE id=?", (report,)).fetchone()), (None, "Fay's invented reason"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0], 0)
        self.assertEqual(self.detail(report)["evidence"]["body"], "For public")


for name in [name for name in dir(social_scenarios.Social) if name.startswith("test_")]:
    setattr(Moderation, name, None)   # those are social_scenarios' own; only the people and helpers are borrowed


if __name__ == "__main__":
    unittest.main()
