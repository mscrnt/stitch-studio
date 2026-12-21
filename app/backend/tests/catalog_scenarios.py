"""The shared barcode catalog (ADR-016, ADR-027), run by test_catalog.py in a fresh process with disposable storage.
Invented products, barcodes and accounts only."""
import json
import sqlite3
import io
from unittest import mock
import unittest
from contextlib import closing

from app.backups import archive
from app.core.paths import DB_PATH
from app.inventory import barcodes
from app.projects import revisions
from project_scenarios import Household, new_id
from test_stitch_foundation import PRELUDE  # noqa: F401  (the same password)

PASSWORD = "a-disposable-password"


def ean13(body: str) -> str:
    """Twelve invented digits and the check digit that makes them a valid EAN-13."""
    total = sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(body))
    return body + str((10 - total % 10) % 10)


SERIAL = iter(range(1, 10**6))


def fresh() -> str:
    return ean13(f"200{next(SERIAL):09d}")   # 200-299: numbers a shop makes for itself, never a real product


def facts(**more):
    return {"kind": "yarn", "name": "Sea Wool", "brand": "Invented Mill", "colour": "Teal", "fibre": "wool", "weight_class": "4",
            "package_weight_g": "50", "package_length_m": "100", **more}


class Catalog(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ben_user = cls.ben.get("/api/auth/me").json()
        assert cls.admin.post("/api/admin/users", json={"username": "cleo", "password": PASSWORD, "is_admin": True}).status_code == 200
        cls.cleo = cls.sign_in("/api/auth/login", "cleo")

    def runTest(self):
        pass

    # ── helpers ──
    def suggest(self, barcode, fields=None, client=None, op=None, kind="new", barcode_type="", **more):
        return (client or self.ana).post("/api/catalog/submissions", json={
            "op_id": op or new_id(), "kind": kind, "barcode": barcode, "barcode_type": barcode_type, "fields": fields or facts(),
            "confirm": True, **more})

    def decide(self, submission, action="approve", feedback="", client=None, op=None, expect=None):
        seen = self.ok((client or self.admin).get(f"/api/admin/catalog/submissions/{submission['id']}"))
        return (client or self.admin).post(f"/api/admin/catalog/submissions/{submission['id']}/decision", json={
            "op_id": op or new_id(), "version": seen["version"], "round": seen["round"],
            "expect_revision": seen["current_revision"] or 0 if expect is None else expect, "action": action, "feedback": feedback})

    def find(self, barcode, client=None, type=""):
        return self.ok((client or self.ana).get("/api/inventory/barcode", params={"barcode": barcode, "type": type}))

    def lot(self, client=None, **fields):
        return self.ok((client or self.ana).post("/api/inventory", json={
            "type": "yarn", "unit": "g", "name": "Merino", "quantity": "10", "operation_id": new_id(), **fields}))

    def stock(self):
        return self.rows("SELECT (SELECT COUNT(*) FROM inventory_items), (SELECT COUNT(*) FROM stock_movements), "
                         "(SELECT COUNT(*) FROM stock_operations), (SELECT group_concat(version) FROM inventory_items)")[0]

    def approved(self, barcode, client=None):
        """A product in the catalog: suggested by Ana and approved."""
        made = self.ok(self.suggest(barcode, client=client))["submission"]
        return self.ok(self.decide(made))

    def upload(self, text: str | bytes, client=None, op=None, name="products.csv"):
        data = text if isinstance(text, bytes) else text.encode("utf-8")
        return (client or self.admin).post("/api/admin/catalog/imports", files={"file": (name, data, "text/csv")}, data={"op_id": op or new_id()})

    def preview(self, made, mapping, client=None, op=None, units=None, kind="yarn"):
        return (client or self.admin).post(f"/api/admin/catalog/imports/{made['id']}/preview", json={
            "op_id": op or new_id(), "version": made["version"], "mapping": mapping, "units": units or {}, "kind": kind})

    def confirm(self, seen, client=None, op=None, skip=False, replace=()):
        return (client or self.admin).post(f"/api/admin/catalog/imports/{seen['id']}/confirm", json={
            "op_id": op or new_id(), "preview_sha256": seen["preview_sha256"], "skip_problem_rows": skip, "replace": list(replace)})

    # ── who may do what ──
    def test_catalog_photo_is_copied_privately_only_from_the_current_approved_product(self):
        from PIL import Image
        from app.core import outbound
        from app.inventory import products
        number=fresh();url='https://images.example.test/yarn.png'
        made=self.ok(self.suggest(number,facts(image_url=url)))['submission']
        approved=self.ok(self.decide(made))
        reference=self.find(number)['references'][0]
        self.assertEqual(reference['image_url'],url)
        endpoint=f"/api/catalog/entries/{reference['entry_id']}/picture"
        picture=io.BytesIO();Image.new('RGB',(12,12),'teal').save(picture,format='PNG')
        with mock.patch.object(products,'fetch',return_value=outbound.Answer(url,200,'image/png',body=picture.getvalue())) as fetch:
            self.refused(self.ana.post(endpoint,json={'revision':2}),409,'catalog_changed');fetch.assert_not_called()
            photo=self.ok(self.ana.post(endpoint,json={'revision':reference['revision']}))['picture']
            self.assertTrue(photo.endswith('.jpg'))
            self.assertEqual(fetch.call_args.args[0],url)
        lot=self.lot(picture=photo,barcode=number)
        self.assertEqual(lot['picture'],photo)
        self.assertEqual(self.ben.get('/api/inventory/pictures/'+photo).status_code,404)
        with mock.patch.object(products,'fetch',side_effect=outbound.OutboundError('unavailable','fixture')):
            self.refused(self.ana.post(endpoint,json={'revision':reference['revision']}),422,'picture_unavailable')
        self.assertEqual(self.ok(self.ana.get('/api/inventory/'+lot['id']))['picture'],photo)
        invalid=self.suggest(fresh(),facts(image_url='file:///tmp/private.png'))
        self.assertEqual(invalid.status_code,400)

    def test_guests_get_nothing_and_members_are_not_reviewers(self):
        from fastapi.testclient import TestClient
        from app.main import app
        guest = TestClient(app)
        for method, path in (("GET", "/api/inventory/barcode?barcode=" + fresh()), ("GET", "/api/catalog/submissions"),
                             ("POST", "/api/catalog/submissions"), ("GET", "/api/catalog/entries/x"), ("GET", "/api/admin/catalog/entries")):
            self.assertEqual(guest.request(method, path, json={}).status_code, 401, path)
        for path in ("/api/admin/catalog/submissions", "/api/admin/catalog/entries", "/api/admin/catalog/imports", "/api/admin/catalog/submissions/x"):
            self.refused(self.ana.get(path), 403, "admin_required")
        self.refused(self.ana.post("/api/admin/catalog/imports", files={"file": ("a.csv", b"barcode,name\n", "text/csv")}, data={"op_id": new_id()}),
                     403, "admin_required")

    def test_a_new_library_has_an_empty_catalog_and_ones_own_lots_come_first(self):
        number = fresh()
        mine = self.lot(name="My teal", barcode=number)
        found = self.find(number)
        self.assertEqual(([item["id"] for item in found["matches"]], found["references"], found["mine"]), ([mine["id"]], [], []))
        self.approved(number)
        found = self.find(number)
        self.assertEqual([item["id"] for item in found["matches"]], [mine["id"]])
        [reference] = found["references"]
        self.assertEqual(set(reference), {"reading", "entry_id", "revision", "barcode", "barcode_type", "lot", *facts()} | {"category", "line", "product_code",
                                                                                                                             "hook_type", "hook_size_mm", "gauge_stitches_10cm", "gauge_rows_10cm"})
        self.assertEqual(reference["lot"], {"type": "yarn", "name": "Sea Wool", "brand": "Invented Mill", "colour": "Teal", "fibre": "wool",
                                            "weight_class": "4", "skein_weight": "50", "skein_length": "100", "barcode": number, "barcode_type": "ean13"})
        # Ben has no lot of it: he gets the suggestion, never Ana's lot.
        found = self.find(number, self.ben)
        self.assertEqual((found["matches"], [item["entry_id"] for item in found["references"]]), ([], [reference["entry_id"]]))

    # ── suggesting ──
    def test_only_the_allowed_facts_are_taken_and_only_when_confirmed(self):
        number, before = fresh(), self.stock()
        self.refused(self.ana.post("/api/catalog/submissions", json={"op_id": new_id(), "kind": "new", "barcode": number, "barcode_type": "", "fields": facts()}),
                     400, "catalog_confirm_needed")
        for wrong in ("dye_lot", "notes", "quantity", "price", "picture", "location", "item_id", "url"):
            detail = self.refused(self.suggest(number, facts(**{wrong: "x"})), 400, "catalog_field_not_allowed")
            self.assertEqual(detail["fields"], [wrong])
        for fields, issue in ((facts(name=""), "required"), (facts(kind="car"), "unknown_choice"), (facts(package_weight_g="50g"), "not_a_number"),
                              (facts(package_weight_g="1.0005"), "not_a_number"), (facts(kind="tool", weight_class="4"), "yarn_only"),
                              (facts(brand="x" * 201), "too_long")):
            self.assertEqual(self.refused(self.suggest(number, fields), 400, "catalog_field_invalid")["issue"], issue)
        self.refused(self.suggest("1234567890123"), 400, "invalid_barcode")
        double = next(text for value in range(10**6) if len(barcodes.readings(text := f"0{value:07d}")) == 2)
        self.refused(self.suggest(double), 400, "ambiguous_barcode")
        made = self.ok(self.suggest(double, barcode_type="upce"))["submission"]
        self.assertEqual((made["barcode"], made["barcode_type"], made["state"]), (double, "upce", "pending"))
        self.assertEqual(self.rows("SELECT number FROM catalog_submissions WHERE id=?", made["id"])[0][0], barcodes.readings(double, "upce")[0].number)
        self.assertEqual(self.stock(), before)

    def test_what_waits_is_seen_only_by_its_author_and_administrators(self):
        number = fresh()
        made = self.ok(self.suggest(number, facts(name="Secret Sea")))["submission"]
        self.assertEqual([item["id"] for item in self.find(number)["mine"]], [made["id"]])
        seen = self.find(number, self.ben)
        self.assertEqual((seen["references"], seen["mine"]), ([], []))
        self.assertNotIn(made["id"], json.dumps(self.ok(self.ben.get("/api/catalog/submissions"))))
        self.refused(self.ben.put(f"/api/catalog/submissions/{made['id']}", json={"op_id": new_id(), "version": 1, "barcode": number, "barcode_type": "",
                                                                                  "fields": facts(), "confirm": True}), 404, "catalog_submission_not_found")
        self.refused(self.ben.post(f"/api/catalog/submissions/{made['id']}/withdraw", json={"op_id": new_id(), "version": 1}), 404, "catalog_submission_not_found")
        self.refused(self.ben.delete(f"/api/catalog/submissions/{made['id']}"), 404, "catalog_submission_not_found")
        # Ben may suggest the same product himself; he learns nothing of Ana's.
        his = self.ok(self.suggest(number, facts(name="Sea"), client=self.ben))
        self.assertNotIn("Secret", json.dumps(his))
        self.assertNotIn("Secret", self.ben.get("/api/catalog/submissions/export").text)
        queue = self.ok(self.admin.get("/api/admin/catalog/submissions"))["submissions"]
        self.assertLessEqual({made["id"], his["submission"]["id"]}, {item["id"] for item in queue})
        self.assertNotIn("ana", json.dumps(self.ok(self.admin.get(f"/api/admin/catalog/submissions/{made['id']}"))))
        self.assertEqual(self.ok(self.admin.get("/api/admin/catalog/entries", params={"q": "Secret"}))["entries"], [])

    def test_approving_publishes_exactly_that_round_once_with_nobody_named(self):
        number, before = fresh(), self.stock()
        made = self.ok(self.suggest(number))["submission"]
        other = self.ok(self.suggest(number, facts(name="Other Sea"), client=self.ben))["submission"]
        seen = self.ok(self.admin.get(f"/api/admin/catalog/submissions/{made['id']}"))
        body = {"op_id": new_id(), "version": seen["version"], "round": seen["round"], "expect_revision": 0, "action": "approve", "feedback": ""}
        decided = self.ok(self.admin.post(f"/api/admin/catalog/submissions/{made['id']}/decision", json=body))
        self.assertEqual((decided["state"], decided["published_revision"]), ("approved", 1))
        again = self.ok(self.admin.post(f"/api/admin/catalog/submissions/{made['id']}/decision", json=body))   # the lost answer, asked again
        self.assertEqual((again["published_revision"], again["version"]), (1, decided["version"]))
        self.refused(self.admin.post(f"/api/admin/catalog/submissions/{made['id']}/decision", json={**body, "action": "reject", "feedback": "No"}),
                     409, "operation_reused")
        self.refused(self.decide(made), 409, "catalog_submission_not_open")   # a second reviewer
        self.refused(self.decide(other, expect=0), 409, "catalog_stale")   # the number is taken now
        self.refused(self.decide(other, "reject"), 400, "catalog_feedback_needed")
        self.ok(self.decide(other, "reject", "Already in the catalog"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM catalog_revisions r JOIN catalog_entries e ON e.id=r.entry_id WHERE e.number=?", number)[0][0], 1)
        entry = self.find(number, self.ben)["references"][0]
        self.assertNotIn(self.ana_user["id"], json.dumps(entry))
        self.assertEqual(self.ok(self.ben.get(f"/api/catalog/entries/{entry['entry_id']}"))["name"], "Sea Wool")
        mine = {item["id"]: item for item in self.ok(self.ben.get("/api/catalog/submissions"))["submissions"]}
        self.assertEqual((mine[other["id"]]["state"], mine[other["id"]]["rounds"][0]["feedback"]), ("rejected", "Already in the catalog"))
        self.assertEqual(self.stock(), before)
        # Suggesting the product as new now is refused with the approved description; a correction is the way.
        self.assertEqual(self.refused(self.suggest(number, client=self.ben), 409, "catalog_exists")["current"]["revision"], 1)

    def test_requests_by_their_own_id(self):
        number, op = fresh(), new_id()
        first = self.ok(self.suggest(number, op=op))
        again = self.ok(self.suggest(number, op=op))
        self.assertEqual((first["created"], again["created"], again["submission"]["id"]), (True, False, first["submission"]["id"]))
        self.refused(self.suggest(number, facts(name="Changed"), op=op), 409, "operation_reused")
        self.refused(self.suggest(number), 409, "catalog_submission_open")
        sub = first["submission"]
        self.ok(self.ana.post(f"/api/catalog/submissions/{sub['id']}/withdraw", json={"op_id": new_id(), "version": sub["version"]}))
        self.ok(self.ana.delete(f"/api/catalog/submissions/{sub['id']}"))
        self.refused(self.suggest(number, op=op), 409, "catalog_submission_purged")   # never made again
        self.assertEqual(self.rows("SELECT fields_json, feedback FROM catalog_rounds WHERE submission_id=?", sub["id"]), [(None, None)])

    def test_a_correction_names_the_revision_it_corrects(self):
        number = fresh()
        entry = self.approved(number)
        entry_id = entry["entry_id"]
        self.refused(self.suggest(number, kind="correction", entry_id=entry_id, base_revision=1), 409, "catalog_unchanged")
        bens = self.ok(self.suggest(number, facts(colour="Deep teal"), client=self.ben, kind="correction", entry_id=entry_id, base_revision=1))["submission"]
        anas = self.ok(self.suggest(number, facts(colour="Sea teal"), kind="correction", entry_id=entry_id, base_revision=1))["submission"]
        seen = self.ok(self.admin.get(f"/api/admin/catalog/submissions/{bens['id']}"))
        self.assertEqual((seen["current"]["colour"], seen["fields"]["colour"], seen["current_revision"]), ("Teal", "Deep teal", 1))
        self.assertEqual(self.ok(self.decide(bens))["published_revision"], 2)
        # Ana's still names revision 1: approving it would undo Ben's.
        self.refused(self.decide(anas, expect=1), 409, "catalog_stale")
        self.refused(self.decide(anas, expect=2), 409, "catalog_stale")
        self.assertTrue(self.ok(self.ana.get("/api/catalog/submissions"))["submissions"][0]["stale"])
        self.refused(self.suggest(number, kind="correction", entry_id=entry_id, base_revision=1, client=self.cleo), 409, "catalog_stale")
        # She looks again and changes her suggestion: a new round; a review of the old one is stale.
        old = self.ok(self.admin.get(f"/api/admin/catalog/submissions/{anas['id']}"))
        changed = self.ok(self.ana.put(f"/api/catalog/submissions/{anas['id']}", json={
            "op_id": new_id(), "version": anas["version"], "barcode": number, "barcode_type": "", "base_revision": 2,
            "fields": facts(colour="Sea teal", line="Coast"), "confirm": True}))["submission"]
        self.assertEqual((changed["round"], [item["outcome"] for item in changed["rounds"]]), (2, ["superseded", None]))
        self.refused(self.admin.post(f"/api/admin/catalog/submissions/{anas['id']}/decision", json={
            "op_id": new_id(), "version": old["version"], "round": old["round"], "expect_revision": 2, "action": "approve"}), 409, "stale")
        self.assertEqual(self.ok(self.decide(anas))["published_revision"], 3)
        self.assertEqual(self.find(number, self.ben)["references"][0]["colour"], "Sea teal")
        history = self.ok(self.admin.get(f"/api/admin/catalog/entries/{entry_id}"))["revisions"]
        self.assertEqual([(item["revision"], item["origin"]) for item in history], [(3, "submission"), (2, "submission"), (1, "submission")])
        self.assertNotIn("submission_id", json.dumps(history))

    def test_a_later_revision_never_changes_a_saved_lot(self):
        number = fresh()
        self.approved(number)
        lot = self.lot(name="Sea Wool", colour="Teal", barcode=number)
        reference = self.find(number)["references"][0]
        made = self.ok(self.suggest(number, facts(colour="Night"), client=self.ben, kind="correction", entry_id=reference["entry_id"],
                                    base_revision=reference["revision"]))["submission"]
        self.ok(self.decide(made))
        self.assertEqual(self.ok(self.ana.get(f"/api/inventory/{lot['id']}"))["colour"], lot["colour"])

    def test_archiving_only_stops_suggesting(self):
        number = fresh()
        self.approved(number)
        entry_id = self.find(number)["references"][0]["entry_id"]
        self.refused(self.admin.post(f"/api/admin/catalog/entries/{entry_id}/archive", json={"op_id": new_id(), "revision": 9}), 409, "catalog_stale")
        self.ok(self.admin.post(f"/api/admin/catalog/entries/{entry_id}/archive", json={"op_id": new_id(), "revision": 1}))
        self.assertEqual(self.find(number)["references"], [])
        self.refused(self.ana.get(f"/api/catalog/entries/{entry_id}"), 404, "catalog_not_found")
        self.refused(self.suggest(number, client=self.ben), 409, "catalog_exists")
        self.ok(self.admin.post(f"/api/admin/catalog/entries/{entry_id}/restore", json={"op_id": new_id(), "revision": 1}))
        self.assertEqual(len(self.find(number)["references"]), 1)

    # ── keeping and forgetting ──
    def test_closed_suggestions_and_replaced_rounds_are_forgotten_after_90_days(self):
        number = fresh()
        made = self.ok(self.suggest(number, facts(name="Old idea")))["submission"]
        self.ok(self.ana.put(f"/api/catalog/submissions/{made['id']}", json={"op_id": new_id(), "version": 1, "barcode": number, "barcode_type": "",
                                                                             "fields": facts(name="Newer idea"), "confirm": True}))
        self.ok(self.decide(made, "reject", "No, thanks"))
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("UPDATE catalog_rounds SET purge_after='2000-01-01' WHERE submission_id=? AND number=1", (made["id"],))
            conn.commit()
        mine = next(item for item in self.ok(self.ana.get("/api/catalog/submissions"))["submissions"] if item["id"] == made["id"])
        self.assertEqual([(item["kept"], item["fields"] is not None) for item in mine["rounds"]], [(False, False), (True, True)])
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("UPDATE catalog_submissions SET purge_after='2000-01-01' WHERE id=?", (made["id"],))
            conn.commit()
        mine = next(item for item in self.ok(self.ana.get("/api/catalog/submissions"))["submissions"] if item["id"] == made["id"])
        self.assertEqual((mine["purged"], mine["fields"], [item["feedback"] for item in mine["rounds"]]), (True, None, [None, None]))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM catalog_rounds WHERE submission_id=? AND (fields_json IS NOT NULL OR decided_by IS NOT NULL)", made["id"])[0][0], 0)

    def test_what_is_due_is_never_shown_even_before_it_is_deleted(self):
        """A scan right after a deadline, with no cleanup before it: the lookup itself never runs expire()."""
        number, first, second = fresh(), new_id(), new_id()
        made = self.ok(self.suggest(number, facts(name="Expired first idea"), op=first))["submission"]
        change = {"op_id": second, "version": 1, "barcode": number, "barcode_type": "", "fields": facts(name="Kept second idea"), "confirm": True}
        self.ok(self.ana.put(f"/api/catalog/submissions/{made['id']}", json=change))
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("UPDATE catalog_rounds SET purge_after='2000-01-01' WHERE submission_id=? AND number=1", (made["id"],))
            conn.commit()
        found = self.find(number)
        self.assertNotIn("Expired first idea", json.dumps(found))
        self.assertEqual([(item["kept"], item["fields"]) for item in found["mine"][0]["rounds"]][0], (False, None))
        self.assertEqual(found["mine"][0]["fields"]["name"], "Kept second idea")   # the round that waits is shown
        self.assertEqual(self.rows("SELECT purged_at IS NULL FROM catalog_rounds WHERE submission_id=? AND number=1", made["id"]), [(1,)], "not deleted yet")
        self.assertNotIn("Expired first idea", self.ana.put(f"/api/catalog/submissions/{made['id']}", json=change).text)   # the change, asked again
        # Closed with feedback, then due: neither a replayed request nor a reviewer's view shows its facts or feedback.
        seen = self.ok(self.admin.get(f"/api/admin/catalog/submissions/{made['id']}"))
        decision = {"op_id": new_id(), "version": seen["version"], "round": seen["round"], "expect_revision": 0, "action": "reject", "feedback": "Invented private note"}
        self.ok(self.admin.post(f"/api/admin/catalog/submissions/{made['id']}/decision", json=decision))
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("UPDATE catalog_submissions SET purge_after='2000-01-01' WHERE id=?", (made["id"],))
            conn.commit()
        self.refused(self.suggest(number, facts(name="Expired first idea"), op=first), 409, "catalog_submission_purged")
        for answer in (self.admin.post(f"/api/admin/catalog/submissions/{made['id']}/decision", json=decision),
                       self.admin.get(f"/api/admin/catalog/submissions/{made['id']}"),
                       self.ana.get("/api/inventory/barcode", params={"barcode": number, "type": ""})):
            self.assertNotIn("Invented private note", answer.text)
            self.assertNotIn("Kept second idea", answer.text)
        self.assertTrue(self.ok(self.admin.get(f"/api/admin/catalog/submissions/{made['id']}"))["purged"])

    def test_deleting_an_account_forgets_its_suggestions_and_keeps_what_was_approved(self):
        dora = self.ok(self.admin.post("/api/admin/users", json={"username": f"dora-{new_id()[:6]}", "password": PASSWORD}))
        client = self.sign_in("/api/auth/login", dora["username"])
        kept, waiting = fresh(), fresh()
        self.ok(self.decide(self.ok(self.suggest(kept, client=client))["submission"]))
        pending = self.ok(self.suggest(waiting, facts(name="Dora's secret"), client=client))["submission"]
        self.ok(self.admin.put(f"/api/admin/users/{dora['id']}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{dora['id']}"))
        self.assertEqual(self.rows("SELECT state, user_id, purged_at IS NOT NULL FROM catalog_submissions WHERE id=?", pending["id"]), [("withdrawn", None, 1)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM catalog_submissions WHERE user_id=?", dora["id"])[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM catalog_requests WHERE user_id=?", dora["id"])[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM catalog_rounds r JOIN catalog_submissions s ON s.id=r.submission_id WHERE s.number IN (?,?) "
                                   "AND r.fields_json IS NOT NULL", kept, waiting)[0][0], 0)
        self.assertEqual(len(self.find(kept)["references"]), 1)

    def test_the_personal_export_has_ones_own_suggestions_only(self):
        mine = self.ok(self.suggest(fresh(), facts(name="Ana's export")))["submission"]
        self.ok(self.suggest(fresh(), facts(name="Ben's export"), client=self.ben))
        exported = self.ana.get("/api/catalog/submissions/export")
        self.assertEqual(exported.headers["cache-control"], "no-store")
        data = exported.json()
        self.assertIn(mine["id"], {item["id"] for item in data["suggestions"]})
        self.assertNotIn("Ben's export", exported.text)
        self.assertNotIn("decided_by", exported.text)

    # ── imports ──
    def test_an_import_is_previewed_and_confirmed_exactly(self):
        known, differs, double = fresh(), fresh(), next(text for value in range(10**6) if len(barcodes.readings(text := f"0{value:07d}")) == 2)
        self.approved(known)
        self.approved(differs)
        same, fresh_one, dup, zeros = fresh(), fresh(), fresh(), ean13("000000012345")
        csv_text = ("﻿Barcode,Name,Brand,Weight (oz),Length\n"
                    f"{known},Sea Wool,Invented Mill,1.7637,100\n"
                    f"{differs},\"Sea Wool, Deluxe\",Invented Mill,,\n"
                    f"{fresh_one},\"Quoted \"\"name\"\"\",Mill,2,50\n"
                    f"{zeros},Zeros,Mill,,\n"
                    f"{dup},First,Mill,,\n"
                    f"{dup},Second,Mill,,\n"
                    f"{double},Two readings,Mill,,\n"
                    "not-a-barcode,Broken,Mill,,\n"
                    f"{same},Short row\n")
        made = self.ok(self.upload(csv_text))
        self.assertEqual((made["state"], made["rows"], made["columns"]), ("uploaded", 9, ["Barcode", "Name", "Brand", "Weight (oz)", "Length"]))
        self.assertEqual(made["sample"][3][0], zeros)   # leading zeros stay
        mapping = {"barcode": 0, "name": 1, "brand": 2, "package_weight_g": 3, "package_length_m": 4}
        self.refused(self.preview(made, mapping), 400, "catalog_import_unit_needed")
        self.refused(self.preview(made, {**mapping, "notes": 4}), 400, "catalog_field_not_allowed")
        self.refused(self.preview(made, mapping, client=self.cleo, units={"package_weight_g": "oz", "package_length_m": "m"}), 409, "catalog_import_gone")
        seen = self.ok(self.preview(made, mapping, units={"package_weight_g": "oz", "package_length_m": "m"}))
        relations = {item["row"]: item["relation"] for item in seen["rows_shown"]}
        self.assertEqual(relations, {1: "differs", 2: "differs", 3: "new", 4: "new", 5: "duplicate", 6: "duplicate", 7: "invalid", 8: "invalid", 9: "invalid"})
        rows = {item["row"]: item for item in seen["rows_shown"]}
        self.assertEqual(rows[1]["fields"]["package_weight_g"], "50")   # 1.7637 oz, to the nearest thousandth of a gram
        self.assertEqual(rows[3]["fields"]["name"], 'Quoted "name"')
        self.assertEqual({issue["code"] for item in (rows[7], rows[8], rows[9]) for issue in item["issues"]},
                         {"ambiguous_barcode", "invalid_barcode", "cells"})
        before = self.stock()
        self.refused(self.confirm(seen), 409, "catalog_import_problems")
        self.refused(self.confirm(seen, skip=True, replace=[3]), 400, "catalog_import_replace")
        self.refused(self.confirm({**seen, "preview_sha256": "0" * 64}, skip=True), 409, "catalog_import_stale")
        # A correction is approved after the preview: confirming the old preview writes nothing.
        entry = self.find(differs)["references"][0]
        self.ok(self.decide(self.ok(self.suggest(differs, facts(colour="Moss"), client=self.ben, kind="correction", entry_id=entry["entry_id"],
                                                 base_revision=1))["submission"]))
        stale = self.refused(self.confirm(seen, skip=True, replace=[2]), 409, "catalog_import_stale")
        self.assertEqual(stale["rows"], [2])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM catalog_entries WHERE number IN (?,?)", fresh_one, zeros)[0][0], 0)
        seen = self.ok(self.preview(self.ok(self.admin.get(f"/api/admin/catalog/imports/{made['id']}")), mapping,
                                    units={"package_weight_g": "oz", "package_length_m": "m"}))
        op = new_id()
        done = self.ok(self.confirm(seen, op=op, skip=True, replace=[1]))
        self.assertEqual(done["counts"]["outcomes"], {"published": 3, "kept": 1, "skipped": 5})
        self.assertEqual(self.ok(self.confirm(seen, op=op, skip=True, replace=[1]))["counts"], done["counts"])   # asked again
        opened = self.ok(self.admin.get(f"/api/admin/catalog/imports/{seen['id']}"))   # opened again later: each row with what was done with it
        self.assertEqual({item["row"]: item["outcome"] for item in opened["rows_shown"]},
                         {1: "published", 2: "kept", 3: "published", 4: "published", **dict.fromkeys(range(5, 10), "skipped")})
        self.assertEqual(self.find(differs)["references"][0]["colour"], "Moss")   # the newer correction stays
        self.assertEqual(self.find(known)["references"][0]["revision"], 2)
        self.assertEqual(self.find(zeros)["references"][0]["barcode"], zeros)
        provenance = self.ok(self.admin.get(f"/api/admin/catalog/entries/{self.find(fresh_one)['references'][0]['entry_id']}"))["revisions"][0]
        self.assertEqual((provenance["origin"], provenance["import_id"], provenance["import_row"]), ("import", made["id"], 3))
        self.assertEqual(self.stock(), before)
        # The same file again: nothing is published twice.
        again = self.ok(self.upload(csv_text))
        seen = self.ok(self.preview(again, mapping, units={"package_weight_g": "oz", "package_length_m": "m"}))
        self.assertEqual({item["row"]: item["relation"] for item in seen["rows_shown"] if item["row"] in (1, 3, 4)}, {1: "same", 3: "same", 4: "same"})
        self.assertEqual(self.ok(self.confirm(seen, skip=True))["counts"]["outcomes"], {"unchanged": 3, "kept": 1, "skipped": 5})
        # Backups carry the file of a confirmed import; the catalog itself is in the database.
        with closing(sqlite3.connect(DB_PATH)) as conn:
            sha = conn.execute("SELECT upload_sha256 FROM catalog_imports WHERE id=?", (made["id"],)).fetchone()[0]
            self.assertIn(f"revisions/blobs/{sha[:2]}/{sha}", archive.references(conn))

    def test_every_row_of_a_long_file_is_shown_and_can_be_chosen(self):
        """More rows than one page: every row can be read, page by page or by its relation, with its facts in the catalog's
        units; a correction after the first page is published only because it was chosen."""
        late = fresh()
        self.approved(late)
        numbers = [fresh() for _ in range(240)]
        numbers[230] = late   # row 231 changes an approved product
        lines = ["Barcode,Name,Weight"] + [f"{number},Invented {row},{'3.5' if row == 231 else '1'}" for row, number in enumerate(numbers, start=1)]
        made = self.ok(self.upload("\n".join(lines) + "\n"))
        seen = self.ok(self.preview(made, {"barcode": 0, "name": 1, "package_weight_g": 2}, units={"package_weight_g": "oz"}))
        self.assertEqual((seen["rows"], len(seen["rows_shown"]), seen["counts"]), (240, 200, {"new": 239, "differs": 1}))
        page = self.ok(self.admin.get(f"/api/admin/catalog/imports/{seen['id']}/rows", params={"offset": 200}))["rows"]
        self.assertEqual([item["row"] for item in page], list(range(201, 241)))
        late_row = page[30]
        self.assertEqual((late_row["row"], late_row["relation"], late_row["base_revision"], late_row["fields"]["name"], late_row["fields"]["package_weight_g"]),
                         (231, "differs", 1, "Invented 231", "99.223"))   # 3.5 oz in grams
        chosen = self.ok(self.admin.get(f"/api/admin/catalog/imports/{seen['id']}/rows", params={"relation": "differs"}))["rows"]
        self.assertEqual([item["row"] for item in chosen], [231])
        self.assertEqual(self.ok(self.confirm(seen, replace=[231]))["counts"]["outcomes"], {"published": 240})
        self.assertEqual(self.find(late)["references"][0]["package_weight_g"], "99.223")
        done = self.ok(self.admin.get(f"/api/admin/catalog/imports/{seen['id']}/rows", params={"offset": 200}))["rows"][30]
        self.assertEqual((done["outcome"], done["revision"]), ("published", 2))

    def test_an_upload_is_read_only_as_utf8_csv_within_limits(self):
        self.refused(self.upload("barcode,name\n".encode("utf-16")), 400, "catalog_import_encoding")
        self.refused(self.upload("barcode,name\n"), 400, "catalog_import_empty")
        self.refused(self.upload("a\n" + "b\n" * 10_001), 413, "catalog_import_rows")
        self.refused(self.upload(",".join(f"c{n}" for n in range(41)) + "\n1\n"), 400, "catalog_import_columns")
        self.refused(self.upload("barcode,name\n1," + "x" * 16_385 + "\n"), 400, "catalog_import_cell")
        made = self.ok(self.upload(f'barcode,name,more_images,size\n{fresh()},Example yarn,' + 'x' * 976 + ',3.5 ounces\n'))
        seen = self.ok(self.preview(made, {'barcode': 0, 'name': 1}))
        self.assertEqual(seen['counts'].get('invalid', 0), 0)
        labelled = self.ok(self.preview(seen, {'barcode': 0, 'name': 1, 'package_weight_g': 3}, units={'package_weight_g': 'label'}))
        self.assertEqual(labelled['rows_shown'][0]['fields']['package_weight_g'], '99.223')
        self.ok(self.admin.delete(f"/api/admin/catalog/imports/{made['id']}"))
        long_name = self.ok(self.upload(f'barcode,name,size\n{fresh()},' + 'x' * 501 + ',100\n'))
        refused = self.ok(self.preview(long_name, {'barcode': 0, 'name': 1, 'package_weight_g': 2}, units={'package_weight_g': 'label'}))
        self.assertGreater(refused['counts']['invalid'], 0)
        self.assertIn({'field': 'package_weight_g', 'code': 'unit_needed'}, refused['rows_shown'][0]['issues'])
        self.ok(self.admin.delete(f"/api/admin/catalog/imports/{long_name['id']}"))
        self.refused(self.upload(b"x" * (5 * 1024 * 1024 + 1)), 413, "catalog_import_too_large")
        op, text = new_id(), f"barcode,name\n{fresh()},A\n"
        first = self.ok(self.upload(text, op=op))
        self.assertEqual(self.ok(self.upload(text, op=op))["id"], first["id"])   # asked again
        self.refused(self.upload(f"barcode,name\n{fresh()},B\n", op=op), 409, "operation_reused")

    def test_an_open_preview_expires_and_its_file_goes(self):
        for item in self.ok(self.admin.get("/api/admin/catalog/imports"))["imports"]:
            if item["state"] in ("uploaded", "previewed"):
                self.ok(self.admin.delete(f"/api/admin/catalog/imports/{item['id']}"))
        made = [self.ok(self.upload(f"barcode,name\n{fresh()},Item {n}\n")) for n in range(3)]
        self.refused(self.upload(f"barcode,name\n{fresh()},Too many\n"), 429, "catalog_import_limit")
        sha = self.rows("SELECT upload_sha256 FROM catalog_imports WHERE id=?", made[0]["id"])[0][0]
        self.assertTrue(revisions.blob_path(sha).exists())
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("UPDATE catalog_imports SET expires_at='2000-01-01' WHERE id=?", (made[0]["id"],))
            conn.commit()
        self.assertEqual(self.ok(self.admin.get(f"/api/admin/catalog/imports/{made[0]['id']}"))["state"], "expired")
        self.assertFalse(revisions.blob_path(sha).exists())
        gone = self.ok(self.admin.get(f"/api/admin/catalog/imports/{made[0]['id']}"))
        self.refused(self.preview(gone, {"barcode": 0, "name": 1}), 409, "catalog_import_closed")   # said as such, not as a wrong column
        self.assertEqual(self.ok(self.admin.delete(f"/api/admin/catalog/imports/{made[1]['id']}"))["state"], "discarded")
        # A copy of the data (a backup) holds no preview that could be confirmed.
        with closing(sqlite3.connect(DB_PATH)) as live, closing(sqlite3.connect(":memory:")) as copy:
            live.backup(copy)
            copy.row_factory = sqlite3.Row
            archive.forget_sign_ins(copy)
            self.assertEqual(copy.execute("SELECT state, upload_sha256 FROM catalog_imports WHERE id=?", (made[2]["id"],)).fetchone()[:], ("expired", None))
            self.assertNotIn(made[2]["id"], json.dumps(list(archive.references(copy))))
        self.ok(self.admin.delete(f"/api/admin/catalog/imports/{made[2]['id']}"))


if __name__ == "__main__":
    unittest.main()
