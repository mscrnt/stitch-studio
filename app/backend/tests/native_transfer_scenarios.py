"""Passing on approved written patterns (ADR-032, ST-101C2), run by test_native_transfer.py in a fresh process with
disposable storage. Ana approves and passes on, Ben receives, Cara is another member, admin is an administrator and
curator, guest has no account. Invented patterns and accounts only; every answer is read through the API."""
import hashlib
import io
import json
import sqlite3
import unittest
from unittest import mock
import zipfile
from contextlib import closing

import native_fixtures as nf
import native_scenarios
import sharing_scenarios
from app.backups import archive
from app.core.database import DB_PATH, database
from app.main import app
from app.native import transfer, transfers
from fastapi.testclient import TestClient
from project_scenarios import new_id

PRIVATE = ("PRIVATE-REASON-c1", "PRIVATE-NOTE-k1", "PRIVATE-PAGE-NOTE")
EXPLAINED = "The printed XL count is wrong; this is the count the stitches give."
CLEARED = ("blocks", "share_endings", "publish_requests", "submission_media", "submission_rounds", "community_submissions",
           "remix_requests", "pattern_remixes", "reports")


class Transfer(sharing_scenarios.Sharing):
    maxDiff = None
    # The helpers of the written-draft scenarios, without their tests.
    for _name in ("text_pattern", "extracted", "create", "wait", "drafted", "document", "save", "approve", "resolved", "figure_draft"):
        locals()[_name] = getattr(native_scenarios.Native, _name)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guest = TestClient(app)

    def setUp(self):
        native_scenarios.service._paused.clear()
        native_scenarios.service.wake()
        super().setUp()

    def tidy(self):
        with database(write=True) as conn:
            for table in CLEARED:
                conn.execute(f"DELETE FROM {table}")
        super().tidy()

    # ── helpers ──
    def approved(self, client=None):
        """Ana's pattern with an approved written pattern whose review has private notes. Returns (recipe, source revision,
        approved revision, the approved document)."""
        client = client or self.ana
        recipe, source, _extraction, draft = self.drafted(client=client, terminology="us")
        review = self.resolved(draft)
        review["corrections"][0]["reason"] = PRIVATE[0]
        review["classifications"][0]["note"] = PRIVATE[1]
        review["pages"] = [{"id": "p1", "page": 1, "decision": "order_reviewed", "note": PRIVATE[2]}]
        saved = self.ok(self.save(draft, review, client=client))
        revision = self.ok(self.approve(saved, client=client))["revision"]
        doc = self.ok(client.get(f"/api/native-drafts/{draft['id']}/document"))["document"]
        return recipe, source, revision["id"], doc

    def native_offer(self, recipe, revision, explanations=None, client=None, to="ben", rights=None, **more):
        body = {"kind": "pattern", "id": recipe, "recipient": to, "basis": "own_work", "rights": rights or {},
                "native": {"revision": revision, **({"explanations": explanations} if explanations is not None else {})}, **more}
        preview = self.ok((client or self.ana).post("/api/sharing/preview", json=body))
        made = self.ok((client or self.ana).post("/api/shares", json={**body, "operation_id": new_id(), "expect": preview["expect"]}))
        return preview, made["share"]

    def private_free(self, text: str, *more: str):
        for secret in (*PRIVATE, *more):
            self.assertNotIn(secret, text)

    def secrets(self, approved_revision):
        """What must never reach anybody else: the approved bytes' hash, the manifest's, and the marked fingerprint."""
        with database() as conn:
            row = conn.execute("SELECT n.native_sha256, n.manifest_sha256, r.fingerprint FROM pattern_revision_native n "
                               "JOIN pattern_revisions r ON r.id=n.revision_id WHERE n.revision_id=?", (approved_revision,)).fetchone()
        return tuple(row)

    def choices(self, recipe, **more):
        return {"recipe": recipe, "credit": "Invented Contributor", "summary": "An invented summary", "craft": "knitting", "language": "en",
                "terms_name": "Invented terms", "terms": "Invented terms text: credit the contributor.", "others_may": {"remix": True, "publish": True},
                "basis": "own_work", **more}

    def guests(self, browse, community):
        policy = self.ok(self.admin.get("/api/admin/access"))
        policy.pop("effective")
        self.ok(self.admin.put("/api/admin/access", json={**policy, "allow_guest_browsing": browse, "community_visible_to_guests": community}))

    def count(self, table, where="1=1", *args):
        with database() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]

    def edit_text(self, client, recipe, words):
        text = self.ok(client.get(f"/api/recipes/{recipe}/text-version"))
        self.ok(client.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": words, "base_updated_at": text["updated_at"]}))
        return text["content_markdown"]

    # ── what goes, and what never does ──
    def test_the_owner_passes_on_exactly_the_reviewed_pattern_without_anything_private(self):
        recipe, _source, revision, approved_doc = self.approved()
        approved_sha, manifest_sha, marked = self.secrets(revision)
        preview, share = self.native_offer(recipe, revision, {"c1": EXPLAINED})
        sent = preview["shown"]["native"]["document"]
        self.assertEqual(sent["schema"], "stitch-native-transfer")
        transfer.validate(sent)
        self.assertEqual(sent["provenance"], {"conversion": "reviewed_before_transfer"})
        for key in ("sections", "sizes", "settings", "accounting"):   # the effective instructions and counts are the approved ones
            self.assertEqual(sent[key], approved_doc[key], key)
        self.assertEqual(sent["decisions"]["corrections"][0]["explanation"], EXPLAINED)
        self.assertEqual(sent["source"]["regions"], approved_doc["source"]["regions"])   # all of the source wording: not anonymized
        self.assertNotIn("other_files", sent["source"])
        self.assertTrue(preview["expect"].startswith("native:"))
        self.assertTrue(share["native"])
        # Ben reads exactly the prepared bytes, and nothing that was Ana's alone.
        seen = self.seen(share["id"])
        self.assertEqual(seen["native"]["sha256"], preview["shown"]["native"]["sha256"])
        data = self.ben.get(f"/api/shared/{share['id']}/native")
        self.assertEqual(data.status_code, 200, data.text)
        self.assertEqual(data.content, transfer.encode(sent))
        self.assertEqual(hashlib.sha256(data.content).hexdigest(), seen["native"]["sha256"])
        for text in (data.text, json.dumps(seen), json.dumps(preview)):
            self.private_free(text, approved_sha, manifest_sha, marked)
        tag = data.headers["etag"]
        self.assertEqual(self.ben.get(f"/api/shared/{share['id']}/native", headers={"If-None-Match": tag}).status_code, 304)
        for client in (self.cara, self.admin, self.ana, self.guest):   # nobody else: also not the administrator
            self.assertIn(client.get(f"/api/shared/{share['id']}/native", headers={"If-None-Match": tag}).status_code, (401, 404))
        # The private original is untouched and still the owner's.
        own = self.ana.get(f"/api/recipes/{recipe}/revisions/{revision}/native")
        self.assertEqual(hashlib.sha256(own.content).hexdigest(), approved_sha)
        # Unlike text-only transfers, this runs the child projection over retained
        # pixels, then creates a recipient revision without the private figure note.
        illustrated, _source, _extraction, draft = self.figure_draft(profile='community-en/11')
        native = self.document(draft['id'])['document']
        version = self.ok(self.approve(draft))['revision']['id']
        preview, offered = self.native_offer(illustrated, version, rights={'copy': True})
        portable = preview['shown']['native']['document']
        self.assertEqual(portable['figures'], native['figures'])
        self.assertNotIn('My private schematic check.', json.dumps(portable))
        copied = self.ok(self.ben.post(f"/api/shared/{offered['id']}/copy", json={'operation_id': new_id()}))
        project = self.ok(self.ben.post('/api/projects', json={'recipe_id': copied['recipe_id'],
            'revision_id': copied['native_revision_id'], 'creation_key': new_id()}))
        received = self.ok(self.ben.get(f"/api/projects/{project['id']}/native"))
        self.assertEqual(received, portable)
        transfer.validate(received)

    def test_the_choice_binds_the_version_its_files_the_explanations_and_the_person(self):
        recipe, source, revision, _doc = self.approved()
        body = {"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "own_work", "rights": {}}
        plain = self.ok(self.ana.post("/api/sharing/preview", json=body))
        self.assertEqual(plain["expect"], source)   # without a written pattern, as always
        self.assertNotIn("native", plain["shown"])
        chosen = {**body, "native": {"revision": revision, "explanations": {"c1": EXPLAINED}}}
        seen = self.ok(self.ana.post("/api/sharing/preview", json=chosen))
        # Other explanations, another person or other rights are another confirmation.
        for changed in ({**chosen, "native": {"revision": revision, "explanations": {"c1": "Something else"}}}, {**chosen, "recipient": "cara"},
                        {**chosen, "rights": {"copy": True}}):
            self.refused(self.ana.post("/api/shares", json={**changed, "operation_id": new_id(), "expect": seen["expect"]}), 409, "share_changed")
        self.refused(self.ana.post("/api/sharing/preview", json={**body, "native": {"revision": source}}), 404, "native_not_found")
        self.refused(self.ana.post("/api/sharing/preview", json={**body, "native": {"revision": revision, "explanations": {"c9": "x"}}}), 400, "invalid_request")
        self.refused(self.ana.post("/api/sharing/preview", json={**body, "native": {"revision": revision, "explanations": {"c1": "x" * 501}}}), 400,
                     "invalid_request")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "item", "id": self.item()["id"], "recipient": "ben", "native": {"revision": revision}}),
                     400, "invalid_request")
        self.assertEqual(self.cara.post("/api/sharing/preview", json={**chosen, "id": recipe}).status_code, 404)
        # The same request again answers the same share; nothing was made by the refusals.
        operation = new_id()
        first = self.ok(self.ana.post("/api/shares", json={**chosen, "operation_id": operation, "expect": seen["expect"]}))
        again = self.ok(self.ana.post("/api/shares", json={**chosen, "operation_id": operation, "expect": seen["expect"]}))
        self.assertEqual((first["created"], again["created"], again["share"]["id"]), (True, False, first["share"]["id"]))
        self.assertEqual(self.count("share_native"), 1)
        # A newer approval does not touch the chosen one; changed files refuse it, with the plain share still possible.
        self.edit_text(self.ana, recipe, "# Invented other words\n\nRow 1: k4.\n")
        self.refused(self.ana.post("/api/sharing/preview", json={**chosen, "recipient": "cara"}), 409, "native_source_changed")
        self.ok(self.ana.post("/api/sharing/preview", json={**body, "recipient": "cara"}))
        replayed = self.ok(self.ana.post("/api/shares", json={**chosen, "operation_id": operation, "expect": seen["expect"]}))
        self.assertEqual((replayed["created"], replayed["share"]["id"]), (False, first["share"]["id"]))   # answered as it was
        self.assertEqual(self.seen(first["share"]["id"])["native"]["sha256"], seen["shown"]["native"]["sha256"])

    def test_a_request_answered_already_is_answered_again_without_preparing_anything(self):
        """Share, replace, submit, resubmit and an own remix, each with a written pattern: the same request again gives its
        recorded answer (or its tombstone) after the pattern changed or went, without choosing or making anything."""
        recipe, _source, revision, _doc = self.approved()
        native = {"revision": revision, "explanations": {"c1": EXPLAINED}}
        body = {"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "own_work", "rights": {"copy": True, "derive": True}, "native": native}
        shared = {**body, "operation_id": new_id(), "expect": self.ok(self.ana.post("/api/sharing/preview", json=body))["expect"]}
        first = self.ok(self.ana.post("/api/shares", json=shared))
        copy = self.ok(self.ben.post(f"/api/shared/{first['share']['id']}/copy", json={"operation_id": new_id()}))
        kept = {key: value for key, value in body.items() if key not in ("kind", "id", "recipient")}
        replaced = {**kept, "rights": {}, "operation_id": new_id(),
                    "expect": self.ok(self.ana.post("/api/sharing/preview", json={**body, "rights": {}}))["expect"]}
        second = self.ok(self.ana.post(f"/api/shares/{first['share']['id']}/replace", json=replaced))
        seen = self.ok(self.ana.post("/api/publishing/preview", json=self.choices(recipe, native=native)))
        submitted = {**self.choices(recipe, native=native), "op_id": new_id(), "expect": seen["expect"], "confirm": True}
        submission = self.ok(self.ana.post("/api/publishing/submissions", json=submitted))["submission"]
        self.ok(self.admin.post(f"/api/admin/submissions/{submission['id']}/decision", json={
            "version": self.ok(self.admin.get(f"/api/admin/submissions/{submission['id']}"))["version"], "round": 1,
            "action": "request_changes", "feedback": "Invented feedback"}))
        again = self.ok(self.ana.get(f"/api/publishing/submissions/{submission['id']}"))
        seen = self.ok(self.ana.post("/api/publishing/preview", json=self.choices(recipe, native=native)))
        resubmitted = {**self.choices(recipe, native=native), "op_id": new_id(), "version": again["version"], "expect": seen["expect"], "confirm": True}
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/resubmit", json=resubmitted))
        remixed = {"op_id": new_id(), "source": {"recipe": copy["recipe_id"]}, "title": "Invented remix", "credit": "Invented Ben", "changes": "",
                   "native": {"revision": copy["native_revision_id"]}}
        remix = self.ok(self.ben.post("/api/remixes", json=remixed))   # Ben's own copy, with the written pattern it received
        for client, pattern in ((self.ana, recipe), (self.ben, copy["recipe_id"])):   # what was chosen is no longer current
            self.edit_text(client, pattern, "# Invented other words\n\nRow 1: k4.\n")

        class Trapped(Exception):
            pass

        def trap(*_args, **_kwargs):
            raise Trapped("a replayed request chose or made a written pattern")

        with mock.patch.object(transfers, "select", trap), mock.patch.object(transfers, "Kept", trap):
            answers = (self.ok(self.ana.post("/api/shares", json=shared)),
                       self.ok(self.ana.post(f"/api/shares/{first['share']['id']}/replace", json=replaced)),
                       self.ok(self.ana.post("/api/publishing/submissions", json=submitted)),
                       self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/resubmit", json=resubmitted)),
                       self.ok(self.ben.post("/api/remixes", json=remixed)))
            self.assertEqual([answer["created"] for answer in answers], [False] * 5)
            self.assertEqual((answers[0]["share"]["id"], answers[1]["share"]["id"], answers[2]["submission"]["id"], answers[4]["recipe_id"]),
                             (first["share"]["id"], second["share"]["id"], submission["id"], remix["recipe_id"]))
            # Another body under a used operation, and other people's operations, are refused or new, never answered.
            self.refused(self.ana.post("/api/shares", json={**shared, "native": {"revision": revision}}), 409, "operation_reused")
            self.assertEqual(self.cara.post("/api/remixes", json=remixed).status_code, 404)   # each person's own requests only
            with self.assertRaises(Trapped):   # a fresh request is checked against the pattern as it is now
                self.ana.post("/api/shares", json={**shared, "operation_id": new_id(), "recipient": "cara"})
        # Fresh requests still check the current pattern and refuse the stale preview.
        self.refused(self.ana.post("/api/shares", json={**shared, "operation_id": new_id(), "recipient": "cara"}), 409, "native_source_changed")
        # Deleted or purged since: the tombstone, still without preparing anything.
        self.ok(self.ben.delete(f"/api/recipes/{remix['recipe_id']}"))
        current = self.ok(self.ana.get(f"/api/publishing/submissions/{submission['id']}"))
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/withdraw", json={"version": current["version"]}))
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/forget"))
        with mock.patch.object(transfers, "select", trap), mock.patch.object(transfers, "Kept", trap):
            self.refused(self.ben.post("/api/remixes", json=remixed), 409, "remix_deleted")
            self.refused(self.ana.post("/api/publishing/submissions", json=submitted), 409, "submission_purged")
            self.refused(self.ana.post(f"/api/publishing/submissions/{submission['id']}/resubmit", json=resubmitted), 409, "submission_purged")
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))   # the shared pattern itself goes, and its shares with it
        with mock.patch.object(transfers, "select", trap), mock.patch.object(transfers, "Kept", trap):
            # As for a share without a written pattern: the request is not made again, and nothing is prepared.
            self.refused(self.ana.post("/api/shares", json=shared), 409, "operation_reused")
            self.refused(self.ana.post(f"/api/shares/{first['share']['id']}/replace", json=replaced), 404, "share_not_found")

    def test_view_only_stays_view_only_and_an_ended_or_blocked_share_answers_nothing(self):
        recipe, _source, revision, _doc = self.approved()
        _preview, share = self.native_offer(recipe, revision)
        self.refused(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}), 409, "share_copy_not_allowed")
        tag = self.ben.get(f"/api/shared/{share['id']}/native").headers["etag"]
        ben_id, ana_id = self.ben.get("/api/auth/me").json()["id"], self.ana.get("/api/auth/me").json()["id"]
        with database(write=True) as conn:   # as a block from the social pages records it
            conn.execute("INSERT INTO blocks (blocker_id, blocked_id, handle, created_at) VALUES (?,?,?, '2026-12-18T00:00:00Z')", (ana_id, ben_id, "h" * 22))
        self.refused(self.ben.get(f"/api/shared/{share['id']}/native", headers={"If-None-Match": tag}), 404, "share_not_found")
        with database(write=True) as conn:
            conn.execute("DELETE FROM blocks")
        self.assertEqual(self.ben.get(f"/api/shared/{share['id']}/native", headers={"If-None-Match": tag}).status_code, 304)
        self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.refused(self.ben.get(f"/api/shared/{share['id']}/native", headers={"If-None-Match": tag}), 404, "share_not_found")
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-12-01' WHERE username='ben'")
        self.assertIn(self.ben.get(f"/api/shared/{share['id']}/native").status_code, (401, 403, 404))

    # ── a copy of one's own ──
    def test_a_copy_keeps_it_in_a_revision_of_its_own_that_outlives_the_share_and_edits_do_not_carry(self):
        recipe, _source, revision, approved_doc = self.approved()
        approved_sha, manifest_sha, marked = self.secrets(revision)
        preview, share = self.native_offer(recipe, revision, {"c1": EXPLAINED}, rights={"copy": True, "republish": True, "derive": True})
        operation = new_id()
        made = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": operation}))
        again = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": operation}))
        self.assertEqual(again["native_revision_id"], made["native_revision_id"])
        copy, native_revision = made["recipe_id"], made["native_revision_id"]
        listed = self.ok(self.ben.get(f"/api/recipes/{copy}/revisions"))["revisions"]
        by_id = {item["id"]: item for item in listed}
        self.assertEqual(by_id[native_revision]["native"]["schema"], "stitch-native-transfer")
        self.assertEqual(by_id[native_revision]["native"]["sha256"], preview["shown"]["native"]["sha256"])
        self.assertIsNone(by_id[native_revision]["native"]["approved_at"])   # nobody claims the new owner reviewed it
        source_only = [item for item in listed if item["native"] is None]
        self.assertEqual(len(source_only), 1)
        with database() as conn:
            self.assertNotEqual(conn.execute("SELECT fingerprint FROM pattern_revisions WHERE id=?", (native_revision,)).fetchone()[0], marked)
        # Its project reads it with nothing derived, parsed or counted.
        project = self.ok(self.ben.post("/api/projects", json={"recipe_id": copy, "revision_id": native_revision, "creation_key": new_id()}))
        native = project["revision"]["native"]
        self.assertEqual((native["schema"], native["file"]["filename"]), ("stitch-native-transfer", "pattern.stitch-native-transfer.json"))
        self.assertIsNotNone(native["source"]["file"])   # the very file it was read from came along
        written = self.ben.get(f"/api/projects/{project['id']}/assets/{native['file']['id']}")
        self.assertEqual(json.loads(written.content)["sections"], approved_doc["sections"])
        steps = [item for section in approved_doc["sections"] for item in section["items"] if item["type"] == "row"]
        place = {"v": 1, "document": native["sha256"], "size": 0, "node": steps[0]["id"], "range": 0, "repeats": []}
        moved = self.ben.put(f"/api/projects/{project['id']}/position", json={"base_revision": 0, "native": place})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(self.count("project_counter_events", "project_id=?", project["id"]), 0)   # reading counts nothing
        self.assertEqual(self.count("project_work", "project_id=?", project["id"]), 0)
        # The share ends and Ana's pattern goes: the copy and what it carries stay Ben's.
        self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.ben.get(f"/api/projects/{project['id']}/assets/{native['file']['id']}").content, written.content)
        exported = self.ben.get(f"/api/projects/{project['id']}/export", params={"format": "zip"})
        self.assertEqual(exported.status_code, 200, exported.text)
        with zipfile.ZipFile(io.BytesIO(exported.content)) as kept:
            names = kept.namelist()
            self.assertIn("native/pattern.stitch-native-transfer.json", names)
            self.assertEqual(kept.read("native/pattern.stitch-native-transfer.json"), written.content)
            for name in names:
                self.private_free(kept.read(name).decode("utf-8", "replace"), approved_sha, manifest_sha, marked)
        # The package of the version itself, and every other format of it, say the same and nothing of Ana's.
        version = project["revision"]["id"]
        for wanted in ("original", "text", "markdown", "pdf", "textpdf", "json", "zip"):   # exporting.FORMATS
            answer = self.ben.get(f"/api/recipes/{copy}/export", params={"format": wanted, "revision_id": version})
            self.assertEqual(answer.status_code, 200, f"{wanted}: {answer.text[:200]}")
            if wanted == "zip":
                with zipfile.ZipFile(io.BytesIO(answer.content)) as package:
                    self.assertEqual(package.read("native/pattern.stitch-native-transfer.json"), written.content)
                    for name in package.namelist():
                        self.private_free(package.read(name).decode("utf-8", "replace"), approved_sha, manifest_sha, marked)
            else:
                self.private_free(answer.content.decode("latin-1"), approved_sha, manifest_sha, marked)
        # Editing the copy's files makes a revision without it; going back to the same files is the source-only one again.
        before = {item["id"] for item in listed}
        old = self.edit_text(self.ben, copy, "# Invented changed\n\nRow 1: k4.\n")
        self.ok(self.ben.post(f"/api/recipes/{copy}/revisions"))
        self.edit_text(self.ben, copy, old)
        self.ok(self.ben.post(f"/api/recipes/{copy}/revisions"))
        after = self.ok(self.ben.get(f"/api/recipes/{copy}/revisions"))
        added = [item for item in after["revisions"] if item["id"] not in before]
        self.assertEqual([item["native"] for item in added], [None] * len(added))
        self.assertNotEqual(after.get("current"), native_revision)
        self.assertEqual(self.ok(self.ben.get(f"/api/projects/{project['id']}"))["revision_id"], native_revision)   # the pin stays

        # Keep both earlier profiles; one extra input checks the newer extraction
        # through the bounded child, approval, transfer and independent-copy path.
        for layout_profile, version, syntax, text in ((None, '1.0', 'community-en/1', nf.COMMUNITY),
                ('community-layout/1', '1.1', 'community-en/1', nf.COMMUNITY),
                ('community-layout/1', '1.1', 'community-en/2', nf.SPACES),
                ('community-layout/1', '1.1', 'community-en/3', nf.JOINS),
                ('community-layout/1', '1.1', 'community-en/4', nf.GROUPS),
                ('community-layout/1', '1.1', 'community-en/5', nf.GROUPS.replace('[2 dc(tr), ch 2, 3 dc(tr)] in each', '[2 dc(tr),\nch 2, 3 dc(tr)]\nin each')),
                ('community-layout/1', '1.1', 'community-en/6', nf.LOOP_TRANSFER)):
            profiled, _source, _extraction, draft = self.drafted(text, craft='crochet', profile=syntax, extraction_profile=layout_profile)
            approved = self.ok(self.approve(draft))
            _preview, offered = self.native_offer(profiled, approved['revision']['id'], rights={'copy': True})
            copied = self.ok(self.ben.post(f"/api/shared/{offered['id']}/copy", json={'operation_id': new_id()}))
            project = self.ok(self.ben.post('/api/projects', json={'recipe_id': copied['recipe_id'], 'revision_id': copied['native_revision_id'], 'creation_key': new_id()}))
            self.ok(self.ana.post(f"/api/shares/{offered['id']}/end"))
            passed = self.ok(self.ben.get(f"/api/projects/{project['id']}/native"))
            self.assertEqual(passed['grammar']['profile'], syntax)
            self.assertEqual(passed['source']['extractor_version'], version)
            self.assertEqual([size['label'] for size in passed['sizes']['labels']], ['XS', 'S', 'M', 'L', '2XL'])
            if syntax in ('community-en/2', 'community-en/3', 'community-en/4', 'community-en/5', 'community-en/6'):
                space_row = next(item for section in passed['sections'] for item in section['items'] if item['type']=='row' and item['from']==5)
                self.assertEqual(space_row['clauses'][0]['target'], {'kind':'space', 'where':'next', 'chains':2})
                self.assertEqual(space_row['computed'], [None] * 5)
            if syntax in ('community-en/3', 'community-en/4', 'community-en/5', 'community-en/6'):
                joined=next(item for section in passed['sections'] for item in section['items'] if item['type']=='row' and item['from']==6)
                self.assertEqual(joined['clauses'][-1]['target'],{'kind':'join','where':'beginning_chain','chains':2})
                self.assertEqual(joined['computed'],[None]*5)
            if syntax in ('community-en/4', 'community-en/5', 'community-en/6'):
                grouped=next(item for section in passed['sections'] for item in section['items'] if item['type']=='row' and item['from']==7)
                self.assertEqual(grouped['clauses'][0]['mode'],'to_end')
                self.assertEqual([c['name'] for c in grouped['clauses'][0]['body']],['dc(tr)','ch','dc(tr)'])
                self.assertEqual(grouped['computed'],[None]*5)
            if syntax == 'community-en/6':
                looped=[i for s in passed['sections'] for i in s['items'] if i['type']=='row' and any('loop' in c for c in i['clauses'])]
                self.assertEqual(len(looped),1);self.assertEqual(looped[0]['clauses'][0]['loop'],'back')
                self.assertEqual(looped[0]['computed'],[8]*5)

    def test_a_pinned_copy_keeps_the_version_its_received_pattern_names_when_the_copy_is_deleted(self):
        """ST-101D1: the received row names its source-only version (ON DELETE CASCADE), so a pattern deleted under an
        older project pinned only to the carrier keeps that version too, until the last such project goes."""
        recipe, _source, revision, _doc = self.approved()
        _preview, share = self.native_offer(recipe, revision, {"c1": EXPLAINED}, rights={"copy": True})
        made = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))
        copy, carrier = made["recipe_id"], made["native_revision_id"]
        received = lambda: self.rows("SELECT source_revision_id, transfer_sha256 FROM pattern_revision_native_received WHERE revision_id=?", carrier)
        before = received()
        self.assertEqual(len(before), 1)
        pinned = self.ok(self.ana.post("/api/projects", json={"recipe_id": self.text_pattern(), "creation_key": new_id()}))["id"]
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:   # from before version 8, a project can be of somebody else's pattern
            names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='project_sessions'")]
            triggers = [conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0] for name in names]
            for name in names:
                conn.execute(f"DROP TRIGGER {name}")
            conn.execute("UPDATE project_sessions SET recipe_id=?, revision_id=? WHERE id=?", (copy, carrier, pinned))
            for sql in triggers:
                conn.execute(sql)
        self.ok(self.ben.delete(f"/api/recipes/{copy}"))
        self.assertEqual(received(), before)
        self.assertEqual({row[0] for row in self.rows("SELECT id FROM pattern_revisions WHERE recipe_id=?", copy)}, {carrier, before[0][0]})
        self.ok(self.ana.get(f"/api/projects/{pinned}"))
        self.ok(self.ana.delete(f"/api/projects/{pinned}"))   # the last pin takes the rest with it
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revisions WHERE recipe_id=?", copy)[0][0], 0)
        self.assertEqual(received(), [])

    def test_passed_on_again_with_new_explanations_and_remixed_without_the_first_owner(self):
        recipe, _source, revision, _doc = self.approved()
        approved_sha, manifest_sha, marked = self.secrets(revision)
        _preview, share = self.native_offer(recipe, revision, {"c1": EXPLAINED}, rights={"copy": True, "republish": True, "derive": True})
        made = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))
        with database(write=True) as conn:   # Ana's private row and files are not needed for what Ben does with his copy
            conn.execute("DELETE FROM shares WHERE id=?", (share["id"],))
        again, onward = self.native_offer(made["recipe_id"], made["native_revision_id"], {"c1": "Ben's own words"}, client=self.ben, to="cara",
                                          basis=None)
        doc = again["shown"]["native"]["document"]
        self.assertEqual(doc["decisions"]["corrections"][0]["explanation"], "Ben's own words")
        self.assertNotIn(EXPLAINED, json.dumps(doc))
        data = self.cara.get(f"/api/shared/{onward['id']}/native")
        self.assertEqual(data.status_code, 200, data.text)
        self.private_free(data.text, approved_sha, manifest_sha, marked, EXPLAINED)
        remix = self.ok(self.ben.post("/api/remixes", json={"op_id": new_id(), "source": {"recipe": made["recipe_id"]}, "title": "Invented remix",
                                                            "credit": "Invented Ben", "changes": "", "native": {"revision": made["native_revision_id"]}}))
        self.assertIn("native_revision_id", remix)
        self.private_free(json.dumps(remix), approved_sha, manifest_sha, marked)
        # A remix of the shared version carries it too, by its public fingerprint.
        checked = self.ok(self.cara.post("/api/remixes/check", json={"source": {"share": onward["id"]}}))
        self.assertFalse(checked["allowed"])

    # ── Community ──
    def test_contributor_curator_member_and_guest_see_exactly_the_sent_written_pattern(self):
        recipe, _source, revision, _doc = self.approved()
        approved_sha, manifest_sha, marked = self.secrets(revision)
        native = {"revision": revision, "explanations": {"c1": EXPLAINED}}
        plain = self.ok(self.ana.post("/api/publishing/preview", json=self.choices(recipe)))
        seen = self.ok(self.ana.post("/api/publishing/preview", json=self.choices(recipe, native=native)))
        self.assertIsNone(plain["shown"]["native"])
        self.assertNotEqual(plain["expect"], seen["expect"])
        sent_doc = seen["shown"]["native"]["document"]
        transfer.validate(sent_doc)
        self.refused(self.ana.post("/api/publishing/submissions", json={**self.choices(recipe, native={**native, "explanations": {}}), "op_id": new_id(),
                                                                          "expect": seen["expect"], "confirm": True}), 409, "publication_changed")
        submission = self.ok(self.ana.post("/api/publishing/submissions", json={**self.choices(recipe, native=native), "op_id": new_id(),
                                                                                 "expect": seen["expect"], "confirm": True}))["submission"]
        review = self.ok(self.admin.get(f"/api/admin/submissions/{submission['id']}"))
        self.assertEqual(review["shown"]["native"]["sha256"], seen["shown"]["native"]["sha256"])
        curated = self.admin.get(f"/api/admin/submissions/{submission['id']}/native/1")
        self.assertEqual(curated.content, transfer.encode(sent_doc))
        self.assertEqual(self.ben.get(f"/api/admin/submissions/{submission['id']}/native/1").status_code, 403)
        self.refused(self.ben.get(f"/api/publishing/submissions/{submission['id']}/native/1"), 404, "submission_not_found")
        exported = self.ana.get("/api/publishing/export")   # the contributor's own file: what was sent, nothing private
        self.assertIn(seen["shown"]["native"]["sha256"], exported.text)
        for text in (curated.text, json.dumps(review), exported.text):
            self.private_free(text, approved_sha, manifest_sha, marked)
        self.guests(True, True)
        self.ok(self.admin.post(f"/api/admin/submissions/{submission['id']}/decision",
                                json={"version": review["version"], "round": 1, "action": "approve", "feedback": ""}))
        entry_id = self.ok(self.ana.get(f"/api/publishing/submissions/{submission['id']}"))["entry_id"]
        entry = self.ok(self.ben.get(f"/api/community/entries/{entry_id}"))
        self.assertEqual(entry["native"]["sha256"], seen["shown"]["native"]["sha256"])
        member = self.ben.get(f"/api/community/native/{entry_id}")
        self.assertEqual(member.content, curated.content)
        guest = self.guest.get(f"/api/public/community/native/{entry_id}")
        self.assertEqual(guest.content, curated.content)
        tag = guest.headers["etag"]
        self.guests(True, False)   # both switches, before any byte or 304
        self.refused(self.guest.get(f"/api/public/community/native/{entry_id}", headers={"If-None-Match": tag}), 403, "community_not_public")
        self.guests(True, True)
        self.assertEqual(self.guest.get(f"/api/public/community/native/{entry_id}", headers={"If-None-Match": tag}).status_code, 304)
        with database() as conn:
            version = dict(conn.execute("SELECT * FROM community_versions WHERE entry_id=?", (entry_id,)).fetchone())
        from app.community import catalog
        self.assertEqual(version["sha256"], catalog.digest({**version, "native_sha256": seen["shown"]["native"]["sha256"]}))
        self.assertNotEqual(version["sha256"], catalog.digest(version))   # the digest covers it
        adopted = self.ok(self.ben.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": entry_id, "version": version["number"]}))
        self.assertIn("native_revision_id", adopted)
        # The contributor withdraws it: no new reads, the copy stays with what it carries.
        self.ok(self.ana.post(f"/api/publishing/entries/withdraw/{entry_id}", json={"confirm": True}))
        self.refused(self.ben.get(f"/api/community/native/{entry_id}"), 404, "community_not_found")
        self.refused(self.guest.get(f"/api/public/community/native/{entry_id}", headers={"If-None-Match": tag}), 404, "community_not_found")
        project = self.ok(self.ben.post("/api/projects", json={"recipe_id": adopted["recipe_id"], "revision_id": adopted["native_revision_id"],
                                                               "creation_key": new_id()}))
        self.assertEqual(project["revision"]["native"]["sha256"], seen["shown"]["native"]["sha256"])
        self.guests(False, False)

    def test_starter_and_plain_versions_keep_their_hashes(self):
        from app.community import catalog
        with database() as conn:
            rows = conn.execute("SELECT * FROM community_versions").fetchall()
            self.assertTrue(any(row["seed_version"] for row in rows))
            for row in rows:   # every version hashes as it did; one with a written pattern also covers that
                native = catalog.native_sha256(conn, row["entry_id"], row["number"])
                self.assertEqual(catalog.digest({**dict(row), **({"native_sha256": native} if native else {})}), row["sha256"], row["entry_id"])
                if row["seed_version"]:
                    self.assertIsNone(native)

    # ── reports, deletion and backups ──
    def test_a_report_keeps_the_passed_on_written_pattern_and_never_the_private_one(self):
        recipe, _source, revision, _doc = self.approved()
        approved_sha, manifest_sha, _marked = self.secrets(revision)
        preview, share = self.native_offer(recipe, revision)
        made = self.ok(self.ben.post("/api/reports", json={"op_id": new_id(), "kind": "share", "subject": share["id"], "reason": "Invented reason"}))
        with database() as conn:
            media = conn.execute("SELECT role, sha256, media_type FROM report_media").fetchall()
        self.assertIn(("pattern_file", preview["shown"]["native"]["sha256"], "application/json"), [tuple(row) for row in media])
        self.assertNotIn(approved_sha, [row[1] for row in media])
        self.assertNotIn(manifest_sha, [row[1] for row in media])
        self.assertTrue(made)

    def test_what_nothing_uses_any_more_goes_and_backups_keep_what_is_used(self):
        recipe, _source, revision, _doc = self.approved()
        # An explanation only this test writes, so that nothing else keeps the same bytes
        preview, share = self.native_offer(recipe, revision, explanations={"c1": "Only for the sweep test"}, rights={"copy": True})
        sha = preview["shown"]["native"]["sha256"]
        made = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))
        with database() as conn:
            self.assertIn(sha, set(archive.references(conn).values()))
        self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.count("native_projections", "sha256=?", sha), 1)   # Ben's copy still uses it
        self.ok(self.ben.delete(f"/api/recipes/{made['recipe_id']}"))
        self.assertEqual(self.count("pattern_revision_native_received", "revision_id=?", made["native_revision_id"]), 0)
        self.assertEqual(self.count("native_projections", "sha256=?", sha), 0)
        from app.projects import revisions
        self.assertFalse(revisions.blob_path(sha).exists())
        # A failed confirmation keeps no grant and no file.
        recipe, _source, revision, _doc = self.approved()
        body = {"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "own_work", "rights": {},
                "native": {"revision": revision, "explanations": {"c1": "Only for the failed confirmation"}}}
        seen = self.ok(self.ana.post("/api/sharing/preview", json=body))
        self.refused(self.ana.post("/api/shares", json={**body, "recipient": "cara", "operation_id": new_id(), "expect": seen["expect"]}), 409, "share_changed")
        self.assertEqual(self.count("native_projections", "sha256=?", seen["shown"]["native"]["sha256"]), 0)
        self.assertFalse(revisions.blob_path(seen["shown"]["native"]["sha256"]).exists())

    def test_a_purged_submission_lets_go_of_its_written_pattern(self):
        recipe, _source, revision, _doc = self.approved()
        native = {"revision": revision}
        seen = self.ok(self.ana.post("/api/publishing/preview", json=self.choices(recipe, native=native)))
        submission = self.ok(self.ana.post("/api/publishing/submissions", json={**self.choices(recipe, native=native), "op_id": new_id(),
                                                                                 "expect": seen["expect"], "confirm": True}))["submission"]
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/withdraw", json={"version": submission["version"]}))
        self.ok(self.ana.post(f"/api/publishing/submissions/{submission['id']}/forget"))
        sha = seen["shown"]["native"]["sha256"]
        self.assertEqual(self.count("submission_round_native"), 0)
        self.assertEqual(self.count("native_projections", "sha256=?", sha), 0)
        self.refused(self.admin.get(f"/api/admin/submissions/{submission['id']}/native/1"), 404, "submission_not_found")

    def test_upgraded_tables_are_immutable(self):
        recipe, _source, revision, _doc = self.approved()
        _preview, share = self.native_offer(recipe, revision)
        with closing(sqlite3.connect(DB_PATH)) as conn:
            for statement in ("UPDATE native_projections SET size=size", "UPDATE share_native SET created_at=created_at"):
                with self.assertRaises(sqlite3.DatabaseError):
                    conn.execute(statement)


# The sharing scenarios lend their helpers, not their tests (test_sharing.py runs those).
for _name in dir(sharing_scenarios.Sharing):
    if _name.startswith("test_"):
        setattr(Transfer, _name, None)


if __name__ == "__main__":
    unittest.main()
