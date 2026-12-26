"""Project workbench rules, run by test_projects.py in a fresh process with disposable storage."""
import hashlib
import io
import os
import sqlite3
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.core.paths import DATA_DIR, DB_PATH
from app.main import app
from app.projects import revisions, service
import earlier_accounts
from test_stitch_foundation import tiny_pdf

PASSWORD = "a-disposable-password"


def picture(colour, kind="PNG", size=(60, 80)):
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, kind)
    return buffer.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def put_in_place(path, data):
    """A changed library file as the app makes one (core/assets.replace): a new file put in place. ST-187: the old one may
    be a read-only link to a stored file, which is never written into."""
    staged = path.with_name(f".{uuid.uuid4().hex}.tmp")
    staged.write_bytes(data)
    os.replace(staged, path)


def new_id():
    return str(uuid.uuid4())


class Household(unittest.TestCase):
    """An administrator and two members, with what every scenario needs to ask and check."""

    @classmethod
    def setUpClass(cls):
        earlier_accounts.readers()
        if earlier_accounts.earlier():   # a test fills a database of a schema before v0046 with these: see there
            for name in ("admin", "ana", "ben"):
                earlier_accounts.account(name, is_admin=name == "admin")
            cls.admin = cls.sign_in("/api/auth/login", "admin")
        else:
            cls.admin = cls.sign_in("/api/setup/admin", "admin")
            for name in ("ana", "ben"):
                assert cls.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}).status_code == 200
        cls.ana, cls.ben = (cls.sign_in("/api/auth/login", name) for name in ("ana", "ben"))
        cls.ana_user = cls.ana.get("/api/auth/me").json()

    @staticmethod
    def sign_in(path, username):
        if path == "/api/auth/login" and earlier_accounts.earlier():
            return earlier_accounts.signed_in(TestClient(app), username)
        client = TestClient(app)
        response = client.post(path, json={"username": username, "password": PASSWORD})
        assert response.status_code == 200, response.text
        client.headers["X-CSRF-Token"] = client.cookies["knitting_csrf"]
        return client

    # ── helpers ──
    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def refused(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["detail"]["code"], code)
        return response.json()["detail"]

    def pattern(self, *files, title="Tiny ball", client=None):
        files = files or [("ball.pdf", tiny_pdf(new_id()), "application/pdf")]
        return self.ok((client or self.ana).post("/api/recipes", data={"title": title}, files=[("files", item) for item in files]))["id"]

    def project(self, recipe_id, client=None, **fields):
        return self.ok((client or self.ana).post("/api/projects", json={"recipe_id": recipe_id, **fields}))

    def read(self, project_id):
        return self.ok(self.ana.get(f"/api/projects/{project_id}"))

    def add(self, project_id, recipe_id, client=None, status=None):
        """ST-160: add a pattern to a project. 201 when new, 200 when it was there already."""
        answer = (client or self.ana).post(f"/api/projects/{project_id}/patterns", json={"recipe_id": recipe_id})
        self.assertIn(answer.status_code, (status,) if status else (200, 201), answer.text)
        return answer.json()

    def count(self, project_id, counter="row", delta=1, event_id=None, client=None):
        return (client or self.ana).post(f"/api/projects/{project_id}/counter-events", json={
            "event_id": event_id or new_id(), "kind": "delta", "counter": counter, "delta": delta})

    def reverse(self, project_id, kind, target, event_id=None):
        return self.ana.post(f"/api/projects/{project_id}/counter-events", json={
            "event_id": event_id or new_id(), "kind": kind, "target_event_id": target})

    def values(self, counters):
        return {item["key"]: item["value"] for item in counters["items"]}

    def rows(self, sql, *params):
        with closing(sqlite3.connect(DB_PATH)) as conn:
            return conn.execute(sql, params).fetchall()


class ProjectScenarios(Household):
    def assert_ledger(self, project_id):
        """Values equal the event log, and every event has exactly one server revision."""
        for key, initial, value in self.rows(
                "SELECT key, initial_value, value FROM project_counters WHERE project_id=?", project_id):
            total = self.rows("SELECT COALESCE(SUM(delta), 0) FROM project_counter_events WHERE project_id=? AND counter_key=?",
                              project_id, key)[0][0]
            self.assertEqual(value, initial + total, key)
        events = self.rows("SELECT revision FROM project_counter_events WHERE project_id=? ORDER BY id", project_id)
        self.assertEqual([row[0] for row in events], list(range(1, len(events) + 1)))

    # ── projects ──
    def test_two_projects_of_one_pattern_share_nothing_but_the_pattern(self):
        recipe = self.pattern(title="Shared bear")
        first, second = self.project(recipe), self.project(recipe)
        self.assertEqual((first["name"], second["name"]), ("Shared bear", "Shared bear (2)"))
        self.assertEqual(first["revision_id"], second["revision_id"])
        self.ok(self.count(first["id"], "round", 5))
        self.ok(self.count(second["id"], "stitch", 12))
        self.ok(self.ana.put(f"/api/projects/{first['id']}/notes", json={"base_revision": 0, "body": "green yarn"}))
        self.ok(self.ana.put(f"/api/projects/{second['id']}/position", json={
            "base_revision": 0, "source": "pdf", "page": 1, "page_offset": 0.25, "zoom": 1.5, "section": "Left ear"}))
        first, second = self.read(first["id"]), self.read(second["id"])
        self.assertEqual(self.values(first["counters"]), {"row": 0, "round": 5, "stitch": 0, "repeat": 0})
        self.assertEqual(self.values(second["counters"]), {"row": 0, "round": 0, "stitch": 12, "repeat": 0})
        self.assertEqual((first["notes"]["body"], second["notes"]["body"]), ("green yarn", ""))
        self.assertEqual((first["position"]["section"], second["position"]["section"]), ("", "Left ear"))
        self.assertEqual((second["position"]["page"], second["position"]["page_offset"]), (1, 0.25))
        listed = self.ok(self.ana.get("/api/projects", params={"recipe_id": recipe, "status": "active"}))["projects"]
        self.assertEqual({item["id"] for item in listed}, {first["id"], second["id"]})

    def test_repeated_create_requests_make_one_project(self):
        recipe, key = self.pattern(), new_id()
        with ThreadPoolExecutor(8) as pool:
            ids = set(pool.map(lambda _: service.start(self.ana_user, recipe, creation_key=key), range(8)))
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.project(recipe, creation_key=key)["id"], ids.pop())
        self.refused(self.ana.post("/api/projects", json={"recipe_id": self.pattern(), "creation_key": key}),
                     409, "creation_key_reused")

    def test_status_and_name_changes_are_versioned(self):
        project = self.project(self.pattern(), status="planned")
        url = f"/api/projects/{project['id']}"
        active = self.ok(self.ana.put(url, json={"version": 1, "status": "active"}))
        self.assertGreater(active["started_at"], project["started_at"])
        self.assertEqual(self.refused(self.ana.put(url, json={"version": 1, "name": "Old tab"}), 409, "stale")
                         ["current"]["status"], "active")
        for status in ("paused", "completed", "abandoned", "frogged", "active"):
            current = self.ok(self.ana.put(url, json={"version": self.read(project["id"])["version"], "status": status}))
            self.assertEqual(current["status"], status)
            self.assertEqual(current["finished_at"] is not None, status in service.ENDED_STATUSES)
        for body in ({"version": 1, "revision_id": "x"}, {"version": 7, "status": "done"}, {"version": 7, "name": " "},
                     {"name": "No version"}):
            self.refused(self.ana.put(url, json=body), 400, "invalid_request")

    def test_ended_projects_do_not_count_and_old_routes_agree_on_status(self):
        recipe = self.pattern()
        project, event = self.project(recipe)["id"], new_id()
        self.ok(self.count(project, event_id=event))
        self.ok(self.ana.post(f"/api/recipes/{recipe}/finish", json={"session_id": project}))
        self.assertEqual(self.read(project)["status"], "completed")
        self.refused(self.count(project), 409, "project_ended")
        self.assertTrue(self.ok(self.count(project, event_id=event))["replayed"])   # a late retry is still answered
        self.project(recipe)   # another open project does not stop this one from being reopened
        self.ok(self.ana.post(f"/api/recipes/{recipe}/sessions/{project}/reopen"))
        self.assertEqual((self.read(project)["status"], self.read(project)["finished_at"]), ("active", None))
        self.ok(self.count(project))

    def test_abandoned_projects_are_not_reported_as_finished_patterns(self):
        recipe = self.pattern()
        project = self.project(recipe)
        self.ok(self.ana.put(f"/api/projects/{project['id']}", json={"version": 1, "status": "frogged"}))
        seen = self.ok(self.ana.get(f"/api/recipes/{recipe}"))
        self.assertIn(seen["project_status"], ("abandoned", "frogged"))
        self.assertIsNone(seen["finished_session_id"])
        finished = self.ok(self.ana.get("/api/recipes", params={"status": "finished", "per_page": 200}))["recipes"]
        self.assertNotIn(recipe, [item["id"] for item in finished])

    def test_starting_a_project_never_changes_stock(self):
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "name": "Wool", "quantity": 5}))
        before = self.rows("SELECT * FROM stock_balances"), self.rows("SELECT * FROM stock_movements")
        self.assertEqual(len(before[1]), 1)
        recipe = self.pattern()
        self.project(recipe)
        self.ok(self.ana.post(f"/api/recipes/{recipe}/start", json={}))
        refused = self.ana.post(f"/api/recipes/{recipe}/start",
                                json={"inventory_item_id": item["id"], "skeins_used": 2})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(len(self.read_all(recipe)), 2)
        self.assertEqual(before, (self.rows("SELECT * FROM stock_balances"), self.rows("SELECT * FROM stock_movements")))

    def read_all(self, recipe):
        return self.ok(self.ana.get("/api/projects", params={"recipe_id": recipe}))["projects"]

    def test_a_draft_import_cannot_start_a_project(self):
        draft = self.ok(self.ana.post("/api/import/upload-group", data={"group_name": "draft.pdf"},
                                      files=[("files", ("draft.pdf", tiny_pdf("draft"), "application/pdf"))]))["recipe_id"]
        self.refused(self.ana.post("/api/projects", json={"recipe_id": draft}), 409, "pattern_not_ready")

    # ── revisions ──
    def test_a_project_keeps_its_files_when_the_pattern_changes(self):
        original, changed = tiny_pdf("Round 1 original"), tiny_pdf("Round 1 rewritten")
        recipe = self.pattern(("bear.pdf", original, "application/pdf"), title="Bear")
        old = self.project(recipe)
        library = DATA_DIR / recipe / "recipe.pdf"
        asset = old["revision"]["sources"][0]["original"]
        stored = revisions.blob_path(asset["sha256"])
        self.assertTrue(stored.samefile(library), "ST-187: one file on disk for the same bytes")
        with self.assertRaises(PermissionError, msg="read only: nothing can write into what a project keeps"):
            library.open("r+b")
        put_in_place(library, changed)
        self.assertFalse(stored.samefile(library))
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "Bear, second edition"}))

        url = f"/api/projects/{old['id']}/assets/{asset['id']}"
        answer = self.ana.get(url)
        self.assertEqual((answer.status_code, sha(answer.content)), (200, sha(original)))
        self.assertEqual(answer.headers["cache-control"], "private, no-cache")
        self.assertEqual(self.ana.get(url, headers={"If-None-Match": answer.headers["etag"]}).status_code, 304)
        saved = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))
        self.assertIsNone(saved["current_revision_id"])   # the changed pattern is not captured yet

        new = self.project(recipe)
        self.assertEqual((old["revision"]["title"], old["revision_number"]), ("Bear", 1))
        self.assertEqual((new["revision"]["title"], new["revision_number"]), ("Bear, second edition", 2))
        self.assertEqual(new["revision"]["sources"][0]["original"]["sha256"], sha(changed))
        self.assertEqual(self.read(old["id"])["revision"], {**old["revision"], "latest_number": 2})
        chosen = self.project(recipe, revision_id=old["revision_id"])   # the earlier one can still be chosen
        self.assertEqual(chosen["revision"]["sources"][0]["original"]["sha256"], sha(original))
        self.refused(self.ana.post("/api/projects", json={"recipe_id": self.pattern(), "revision_id": old["revision_id"]}),
                     404, "revision_not_found")

    def test_image_patterns_keep_their_order_and_files(self):
        images = [picture(colour) for colour in ("red", "green")]
        recipe = self.pattern(("1.png", images[0], "image/png"), ("2.png", images[1], "image/png"))
        names = self.ok(self.ana.get(f"/api/recipes/{recipe}"))["images"]
        expected = [sha((DATA_DIR / recipe / name).read_bytes()) for name in names]
        old = self.project(recipe)
        self.ok(self.ana.put(f"/api/recipes/{recipe}/image-order", json={"order": names[::-1]}))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}/images/{names[0]}"))

        def pinned(project):
            source = next(item for item in project["revision"]["sources"] if item["source"] == "images")
            return [sha(self.ana.get(f"/api/projects/{project['id']}/assets/{page['id']}").content) for page in source["pages"]]
        self.assertEqual(pinned(self.read(old["id"])), expected)
        self.assertEqual(pinned(self.project(recipe)), expected[1:])

    def test_capturing_an_unchanged_pattern_reuses_the_revision(self):
        recipe = self.pattern()
        first = self.ok(self.ana.post(f"/api/recipes/{recipe}/revisions"))
        self.assertEqual(first, self.ok(self.ana.post(f"/api/recipes/{recipe}/revisions")))
        self.assertEqual(self.project(recipe)["revision_id"], first["id"])
        listed = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))
        self.assertEqual((listed["current_revision_id"], len(listed["revisions"])), (first["id"], 1))

    def test_missing_and_damaged_files_are_errors_not_fallbacks(self):
        project = self.project(self.pattern())
        asset = project["revision"]["sources"][0]["original"]
        url, stored = f"/api/projects/{project['id']}/assets/{asset['id']}", revisions.blob_path(asset["sha256"])
        data = stored.read_bytes()
        stored.unlink()
        self.refused(self.ana.get(url), 410, "asset_missing")
        self.assertFalse(self.read(project["id"])["revision"]["sources"][0]["original"]["available"])
        stored.write_bytes(b"x" * len(data))
        self.refused(self.ana.get(url), 409, "asset_changed")
        empty = self.pattern()
        (DATA_DIR / empty / "recipe.pdf").unlink()
        self.refused(self.ana.post("/api/projects", json={"recipe_id": empty}), 409, "pattern_files_missing")
        self.assertEqual(self.read_all(empty), [])

    def test_pages_are_rendered_from_the_pinned_pdf(self):
        recipe = self.pattern()
        project = self.project(recipe)
        put_in_place(DATA_DIR / recipe / "recipe.pdf", tiny_pdf("not this one"))
        first = self.ok(self.ana.post(f"/api/projects/{project['id']}/render-pages"))["revision"]["sources"][0]["pages"]
        self.assertEqual(len(first), 1)
        self.assertEqual(self.ana.get(f"/api/projects/{project['id']}/assets/{first[0]['id']}").status_code, 200)
        again = self.ok(self.ana.post(f"/api/projects/{project['id']}/render-pages"))["revision"]["sources"][0]["pages"]
        self.assertEqual(first, again)

    def test_the_database_refuses_to_rewrite_history(self):
        project = self.project(self.pattern())
        other = self.project(self.pattern())
        self.ok(self.count(project["id"]))
        with closing(sqlite3.connect(DB_PATH)) as conn:
            for sql, params in (
                ("UPDATE pattern_revisions SET title='x' WHERE id=?", (project["revision_id"],)),
                ("UPDATE pattern_revision_assets SET sha256=sha256 WHERE revision_id=?", (project["revision_id"],)),
                ("UPDATE project_counter_events SET delta=9 WHERE project_id=?", (project["id"],)),
                ("UPDATE project_sessions SET revision_id=? WHERE id=?", (other["revision_id"], project["id"])),
            ):
                with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                    conn.execute(sql, params)

    # ── counters ──
    def test_a_retried_event_counts_once_and_a_reused_id_conflicts(self):
        project, event = self.project(self.pattern())["id"], new_id()
        first = self.ok(self.count(project, "row", 3, event))
        self.ok(self.count(project, "row", 1))
        again = self.ok(self.count(project, "row", 3, event))
        self.assertEqual((first["replayed"], again["replayed"], again["applied_revision"]), (False, True, 1))
        self.assertEqual((self.values(again["counters"])["row"], again["counters"]["revision"]), (4, 2))
        for counter, delta in (("row", 4), ("round", 3)):
            detail = self.refused(self.count(project, counter, delta, event), 409, "event_id_reused")
            self.assertEqual(self.values(detail["current"])["row"], 4)
        self.refused(self.reverse(project, "undo", event, event_id=event), 409, "event_id_reused")
        self.assert_ledger(project)

    def test_concurrent_requests_on_separate_connections(self):
        project = self.project(self.pattern())["id"]
        same, barrier = new_id(), threading.Barrier(24)

        def send(number):
            barrier.wait()
            event = same if number < 12 else new_id()
            return service.add_counter_event(project, {"event_id": event, "kind": "delta", "counter": "row", "delta": 1},
                                             self.ana_user)
        with ThreadPoolExecutor(24) as pool:
            answers = list(pool.map(send, range(24)))
        self.assertEqual(sum(answer["replayed"] for answer in answers), 11)
        self.assertEqual(self.values(self.read(project)["counters"])["row"], 13)   # one shared event, twelve distinct
        self.assert_ledger(project)

        target, barrier = new_id(), threading.Barrier(8)
        self.ok(self.count(project, "round", 1, target))

        def undo(_):
            barrier.wait()
            try:
                service.add_counter_event(project, {"event_id": new_id(), "kind": "undo", "target_event_id": target}, self.ana_user)
                return "done"
            except HTTPException as error:
                return error.detail["code"]
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sorted(pool.map(undo, range(8))), ["done"] + ["not_undoable"] * 7)
        self.assertEqual(self.values(self.read(project)["counters"])["round"], 0)
        self.assert_ledger(project)

    def test_undo_and_redo_reverse_each_change_exactly_once(self):
        project, first, second = self.project(self.pattern())["id"], new_id(), new_id()

        def counter(key="row"):
            return next(item for item in self.read(project)["counters"]["items"] if item["key"] == key)
        self.ok(self.count(project, "row", 2, first))
        self.ok(self.count(project, "row", 5, second))
        self.ok(self.count(project, "round", 1))
        self.assertEqual((counter()["undo"], counter()["redo"]), (second, None))
        undo_event = new_id()
        self.ok(self.reverse(project, "undo", second, undo_event))
        self.assertTrue(self.ok(self.reverse(project, "undo", second, undo_event))["replayed"])
        self.assertEqual((counter()["value"], counter()["undo"], counter()["redo"]), (2, first, second))
        self.refused(self.reverse(project, "undo", second), 409, "not_undoable")
        self.ok(self.reverse(project, "undo", first))
        self.assertEqual((counter()["value"], counter()["undo"], counter()["redo"]), (0, None, first))
        self.refused(self.reverse(project, "redo", second), 409, "not_redoable")   # redo follows reverse order
        self.ok(self.reverse(project, "redo", first))
        self.ok(self.reverse(project, "redo", second))
        self.refused(self.reverse(project, "redo", second), 409, "not_redoable")
        self.assertEqual((counter()["value"], counter()["undo"], counter()["redo"]), (7, second, None))
        self.ok(self.reverse(project, "undo", second))   # undo, redo, undo again
        self.ok(self.count(project, "row", 10))          # counting on ends the redo
        self.assertIsNone(counter()["redo"])
        self.refused(self.reverse(project, "redo", second), 409, "not_redoable")
        self.assertEqual((counter()["value"], counter("round")["value"]), (12, 1))
        other = self.project(self.pattern())["id"]
        for target in (first, new_id(), undo_event):
            self.refused(self.reverse(other, "undo", target), 409, "not_undoable")
        self.refused(self.reverse(project, "undo", undo_event), 409, "not_undoable")   # an undo is not a change
        self.assert_ledger(project)

    def test_counters_are_bounded_whole_numbers(self):
        project = self.project(self.pattern())["id"]
        self.refused(self.count(project, "row", -1), 409, "out_of_range")
        self.ok(self.count(project, "row", 999_999))
        self.refused(self.count(project, "row", 1), 409, "out_of_range")
        drop = new_id()
        up = new_id()
        self.ok(self.count(project, "stitch", 5, up))
        self.ok(self.count(project, "stitch", -5, drop))
        self.refused(self.reverse(project, "undo", up), 409, "out_of_range")   # would go below zero
        self.ok(self.reverse(project, "undo", drop))
        for delta in (0, 1.5, "1", True, None, 10**30, [1]):
            self.refused(self.count(project, "row", delta), 400, "invalid_request")
        self.refused(self.count(project, "sleeves"), 409, "unknown_counter")
        self.refused(self.count(project, event_id="short"), 400, "invalid_request")
        for body in ({}, {"event_id": new_id(), "kind": "set", "value": 3},
                     {"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 1, "user_id": "someone"},
                     {"event_id": new_id(), "kind": "undo", "target_event_id": up, "delta": 5}):
            self.refused(self.ana.post(f"/api/projects/{project}/counter-events", json=body), 400, "invalid_request")
        self.assert_ledger(project)

    def test_extra_counters(self):
        project, key = self.project(self.pattern())["id"], f"extra-{new_id()}"
        url = f"/api/projects/{project}/counters"
        for _ in range(2):   # the same request twice adds one counter
            counters = self.ok(self.ana.post(url, json={"key": key, "label": "Sleeve decreases"}))["counters"]
        self.assertEqual((len(counters["items"]), counters["items"][-1]["label"]), (5, "Sleeve decreases"))
        self.refused(self.ana.post(url, json={"key": key, "label": "Other"}), 409, "counter_key_reused")
        self.refused(self.ana.post(url, json={"key": "row", "label": "Other"}), 400, "invalid_request")
        self.ok(self.count(project, key, 4))
        self.refused(self.ana.delete(f"{url}/row"), 400, "invalid_request")
        for _ in range(2):
            self.assertEqual(len(self.ok(self.ana.delete(f"{url}/{key}"))["counters"]["items"]), 4)
        self.refused(self.count(project, key), 409, "unknown_counter")
        self.assertEqual(len(self.rows("SELECT 1 FROM project_counter_events WHERE project_id=?", project)), 1)

    def test_a_device_learns_which_changes_it_can_reverse_offline(self):
        project = self.project(self.pattern())["id"]
        events = [new_id() for _ in range(30)]
        for number, event in enumerate(events, 1):
            self.ok(self.count(project, "row", number, event))
        self.ok(self.count(project, "round", 1))

        def history():
            return next(item for item in self.read(project)["counters"]["items"] if item["key"] == "row")["history"]
        newest = [{"id": event, "delta": number} for number, event in enumerate(events, 1)][::-1]
        self.assertEqual(history(), {"undo": newest[:service.HISTORY], "redo": []})
        for item in newest[:3]:
            self.ok(self.reverse(project, "undo", item["id"]))
        self.assertEqual(history(), {"undo": newest[3:3 + service.HISTORY], "redo": newest[2::-1]})
        # Following that list one after the other is exactly what the server accepts.
        for item in newest[2::-1]:
            self.ok(self.reverse(project, "redo", item["id"]))
        self.assertEqual(history(), {"undo": newest[:service.HISTORY], "redo": []})
        self.assert_ledger(project)

    # ── notes and position ──
    def test_stale_notes_and_positions_return_the_newer_version(self):
        project = self.project(self.pattern())["id"]
        place = {"source": "pdf", "page": 2, "page_offset": 0.5, "zoom": 1.25, "section": "Body"}
        for name, mine, theirs in (("notes", {"body": "mine"}, {"body": "theirs"}),
                                   ("position", place, {**place, "page": 3})):
            url = f"/api/projects/{project}/{name}"
            other = f"/api/projects/{self.project(self.pattern())['id']}/{name}"
            self.assertEqual(self.ok(self.ana.put(other, json={"base_revision": None, **mine}))["revision"], 1)   # over nothing
            self.assertEqual(self.ok(self.ana.put(url, json={"base_revision": 0, **mine}))["revision"], 1)
            # The same save again (its answer was lost) succeeds without a new revision.
            self.assertEqual(self.ok(self.ana.put(url, json={"base_revision": 0, **mine}))["revision"], 1)
            detail = self.refused(self.ana.put(url, json={"base_revision": 0, **theirs}), 409, "stale")
            self.assertEqual(detail["current"]["revision"], 1)
            self.assertEqual({key: detail["current"][key] for key in mine}, mine)
            # Written on a version of which nobody knows any more whether it was this one.
            self.assertEqual(self.ok(self.ana.put(url, json={"base_revision": None, **mine}))["revision"], 1)
            self.assertEqual(self.refused(self.ana.put(url, json={"base_revision": None, **theirs}), 409, "stale")["current"], detail["current"])
            self.assertEqual(self.ok(self.ana.put(url, json={"base_revision": 1, **theirs}))["revision"], 2)
        state = self.read(project)
        self.assertEqual((state["notes"]["body"], state["position"]["page"]), ("theirs", 3))
        for name, body in (("notes", {"body": "no base"}), ("notes", {"base_revision": 2, "body": 5}),
                           ("notes", {"base_revision": 2, "body": "x" * 100_001}),
                           ("position", {"base_revision": 2, "page": -1}), ("position", {"base_revision": 2, "zoom": 99}),
                           ("position", {"base_revision": 2, "source": "file"}),
                           ("position", {"base_revision": 2, "client_time": 1})):
            self.refused(self.ana.put(f"/api/projects/{project}/{name}", json=body), 400, "invalid_request")

    def test_concurrent_note_saves_accept_one_and_report_the_rest(self):
        project, barrier = self.project(self.pattern())["id"], threading.Barrier(8)

        def save(number):
            barrier.wait()
            try:
                return service.save_notes(project, {"base_revision": 0, "body": f"from tab {number}"}, self.ana_user)["body"]
            except HTTPException as error:
                return error.detail["code"]
        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(save, range(8)))
        self.assertEqual(answers.count("stale"), 7)
        self.assertIn(self.read(project)["notes"]["body"], answers)

    # ── access ──
    def test_waiting_work_is_refused_when_somebody_else_is_signed_in(self):
        recipe = self.pattern()
        project = self.project(recipe)["id"]
        mine, theirs = ({"X-Stitch-User": client.get("/api/auth/me").json()["id"]} for client in (self.ana, self.ben))
        url = f"/api/projects/{project}"
        event = {"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 1}
        for client, headers in ((self.ana, theirs), (self.ben, mine)):
            self.refused(client.post(f"{url}/counter-events", json=event, headers=headers), 401, "different_user")
            self.refused(client.put(f"{url}/notes", json={"base_revision": 0, "body": "x"}, headers=headers), 401, "different_user")
            self.refused(client.get(url, headers=headers), 401, "different_user")
        # Naming the right person gives nobody access: that still takes their own session.
        self.refused(self.ben.post(f"{url}/counter-events", json=event, headers=theirs), 404, "project_not_found")
        self.assertEqual(TestClient(app).get(url, headers=mine).status_code, 401)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM project_counter_events WHERE project_id=?", project), [(0,)])
        self.ok(self.ana.post(f"{url}/counter-events", json=event, headers=mine))
        self.assertEqual(self.read(project)["notes"]["body"], "")

    def test_nobody_else_can_reach_a_project_not_even_an_administrator(self):
        recipe = self.pattern()
        project = self.project(recipe, name="Surprise gift")
        self.ok(self.ana.put(f"/api/projects/{project['id']}/notes", json={"base_revision": 0, "body": "private words"}))
        asset = project["revision"]["sources"][0]["original"]["id"]
        event = {"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 1}
        photo = {"data": {"photo_id": new_id()}, "files": {"file": ("a.png", picture("red"), "image/png")}}
        added = self.pattern(title="Added scarf")   # ST-160: a pattern added to it is just as private
        link = self.add(project["id"], added)["pattern"]
        linked = f"/patterns/{link['id']}"
        linked_asset = self.ok(self.ana.get(f"/api/projects/{project['id']}{linked}"))["revision"]["sources"][0]["original"]["id"]
        requests = [
            ("POST", "/patterns", {"recipe_id": added}), ("GET", linked, None), ("DELETE", linked, None),
            ("GET", f"{linked}/assets/{linked_asset}", None), ("POST", f"{linked}/render-pages", None),
            ("PUT", f"{linked}/position", {"base_revision": 0, "page": 1}),
            ("GET", "", None), ("PUT", "", {"version": 1, "status": "paused"}), ("DELETE", "", None), ("GET", f"/assets/{asset}", None),
            ("POST", "/render-pages", None), ("POST", "/earlier-progress", None), ("POST", "/counter-events", event),
            ("POST", "/counters", {"key": f"extra-{new_id()}", "label": "x"}), ("DELETE", "/counters/row", None),
            ("PUT", "/notes", {"base_revision": 1, "body": "x"}), ("PUT", "/position", {"base_revision": 0, "page": 1}),
            ("GET", "/materials", None), ("GET", "/materials.csv", None), ("GET", "/export", None), ("GET", "/native", None),
            ("PUT", "/materials/lot", {"operation_id": new_id(), "quantity": "1", "expected": "0"}),
            ("POST", "/materials/lot/use", {"operation_id": new_id(), "quantity": "1"}),
            ("POST", "/materials/lot/return", {"operation_id": new_id(), "quantity": "1"}),
            ("POST", "/needs", {"operation_id": new_id(), "name": "x", "unit": "g", "quantity": "1"}),
            ("PUT", "/needs/need", {"version": 1, "name": "x", "unit": "g", "quantity": "1"}), ("DELETE", "/needs/need", None),
            ("GET", "/records", None), ("GET", "/work", None), ("GET", "/work/x/history", None), ("GET", "/photos/x/full", None),
            ("POST", "/records", {"op_id": new_id(), "kind": "part", "id": new_id(), "base_version": 0, "set": {"name": "x", "position": 1}}),
            ("POST", "/photos", photo), ("PUT", "/photos/x", {"op_id": new_id(), "version": 1, "caption": "", "taken_on": ""}), ("DELETE", "/photos/x", None),
        ]
        covered = {(method, route.path) for route in app.routes for method in getattr(route, "methods", ())
                   if getattr(route, "path", "").startswith("/api/projects/{project_id}")}
        self.assertEqual(len(requests), len(covered), "a project route is missing from this test")
        before = self.read(project["id"])
        for client, status in ((self.ben, 404), (self.admin, 404), (TestClient(app), 401)):
            for method, path, body in requests:
                answer = client.request(method, f"/api/projects/{project['id']}{path}", **(body if body is photo else {"json": body}))
                self.assertEqual(answer.status_code, status, f"{method} {path}: {answer.text}")
                self.assertNotIn("private words", answer.text)
            if status == 404:
                self.assertNotIn(project["id"], client.get("/api/projects").text)
        self.assertEqual(self.read(project["id"]), before)
        # A file id only works inside the project that pins it, for its own owner.
        bens = self.project(self.pattern(client=self.ben), client=self.ben)
        self.assertEqual(self.ben.get(f"/api/projects/{bens['id']}/assets/{asset}").status_code, 404)
        other = self.project(self.pattern())
        self.refused(self.ana.get(f"/api/projects/{other['id']}/assets/{asset}"), 404, "asset_not_found")

        # Nobody else sees a trace of it, or of the pattern, in the library, the statistics or the activity log either.
        for client in (self.ben, self.admin):
            for path, params in (("/api/recipes", {}), ("/api/recipes", {"project_scope": "global", "status": "active"}),
                                 (f"/api/recipes/{recipe}", {}), ("/api/stats", {}), ("/api/admin/user-actions", {}),
                                 ("/api/admin/logs", {"source": "user_actions"}), ("/api/admin/logs", {})):
                text = client.get(path, params=params).text
                for private in ("Surprise gift", project["id"], "private words", *([] if path.endswith(recipe) else [recipe])):
                    self.assertNotIn(private, text, path)
                if "admin" not in path:   # her account is no secret
                    self.assertNotIn('"ana"', text, path)
        self.refused(self.ben.put(f"/api/recipes/{recipe}", data={"title": "Renamed"}), 404, "pattern_not_found")
        self.assertNotIn("project_started", "".join(item["action"] for item in self.ok(
            self.admin.get("/api/admin/user-actions", params={"user": "ana"}))["items"]))

    def test_the_older_routes_follow_the_same_rule(self):
        """They once let administrators edit, finish and delete what other people were making."""
        pattern = {client: self.pattern(client=client) for client in (self.ana, self.ben, self.admin)}
        recipe = pattern[self.ana]
        project = self.project(recipe, name="Surprise gift")["id"]
        self.ok(self.count(project))
        self.ok(self.ana.post(f"/api/recipes/{recipe}/feedback", json={
            "session_id": project, "rating_recipe": 5, "rating_difficulty": 5, "rating_result": 5, "notes": "private words"}))
        theirs = {client: self.project(pattern[client], client=client)["id"] for client in (self.ben, self.admin)}
        tables = ("project_sessions", "project_feedback", "project_counters", "project_counter_events", "project_notes", "project_positions")
        hers = lambda: [self.rows(f"SELECT * FROM {table} WHERE {'id' if table == 'project_sessions' else 'session_id' if table == 'project_feedback' else 'project_id'}=?", project)
                        for table in tables]
        before = hers()
        rating = {"rating_recipe": 1, "rating_difficulty": 1, "rating_result": 1, "finish_session": True}
        for client, own in theirs.items():
            base = f"/api/recipes/{pattern[client]}"
            for method, path, body in (
                    ("PUT", "/sessions/{}", {"started_at": "2020-01-01T00:00"}), ("POST", "/sessions/{}/reopen", None), ("DELETE", "/sessions/{}", None),
                    ("GET", "/feedback/{}", None), ("POST", "/feedback", {**rating, "session_id": "{}"}), ("POST", "/finish", {"session_id": "{}"})):
                answers = []
                for target in (project, new_id()):   # a hidden project answers exactly like one that does not exist
                    sent = {key: target if value == "{}" else value for key, value in body.items()} if body else None
                    answer = client.request(method, base + path.format(target), json=sent)
                    answers.append((answer.status_code, answer.text))
                self.assertEqual(answers[0], answers[1], f"{method} {path}")
                self.assertIn(answers[0][0], (400, 404), f"{method} {path}")
                at_hers = client.request(method, f"/api/recipes/{recipe}" + path.format(project), json=sent)
                self.assertEqual(at_hers.status_code, 404, f"{method} {path}")
            self.assertEqual([row["id"] for row in self.ok(client.get(base))["sessions"]], [own])
            self.ok(client.post(f"{base}/finish"))   # without an id only their own is found
            self.assertEqual(self.ok(client.delete(f"{base}/sessions"))["sessions"], [])
            self.ok(client.delete(f"{base}/sessions"))   # and a second time there is nothing left to delete or to write down
            self.assertEqual(hers(), before)
            person = client.get("/api/auth/me").json()["id"]
            self.assertEqual(self.rows("SELECT action, metadata_json FROM user_action_log WHERE user_id=? AND recipe_id=? AND action LIKE '%cleared'", person, pattern[client]),
                             [("project_sessions_cleared", '{"projects": 1}')])
        self.ok(self.ana.delete(f"/api/recipes/{recipe}/sessions/{project}"))
        self.refused(self.ana.get(f"/api/projects/{project}"), 404, "project_not_found")

    def test_the_library_and_the_statistics_tell_the_real_status(self):
        def told(client, recipe):
            listed = next(item for item in self.ok(client.get("/api/recipes", params={"per_page": 200}))["recipes"] if item["id"] == recipe)
            opened = self.ok(client.get(f"/api/recipes/{recipe}"))
            keys = ("project_status", "active_session_id", "active_started_at", "finished_session_id", "finished_at")
            self.assertEqual([listed[key] for key in keys], [opened[key] for key in keys])
            return listed["project_status"]

        for person in (self.ana, self.admin):
            before = self.ok(person.get("/api/stats"))
            recipe = self.pattern(client=person)
            self.assertEqual(told(person, recipe), "none")
            statuses = ("frogged", "abandoned", "completed", "planned", "paused", "active")
            for seen, status in enumerate(statuses, 1):   # each one matters more than those before it
                project = self.project(recipe, client=person)
                self.ok(person.put(f"/api/projects/{project['id']}", json={"version": 1, "status": status}))
                self.assertEqual(told(person, recipe), status)
                self.assertNotIn(recipe, self.ben.get("/api/recipes", params={"per_page": 200}).text)
                for wanted, matches in ((status, True), ("open", seen > 3), ("started", status == "active"), ("finished", seen > 2)):
                    found = self.ok(person.get("/api/recipes", params={"status": wanted, "per_page": 200}))["recipes"]
                    self.assertEqual(recipe in {item["id"] for item in found}, matches, (status, wanted))
                    if matches and wanted in statuses:
                        self.assertEqual(next(item for item in found if item["id"] == recipe)["project_status"], wanted)
            after = self.ok(person.get("/api/stats"))
            self.assertEqual({status: after["projects"][status] - before["projects"][status] for status in statuses}, dict.fromkeys(statuses, 1))
            self.assertEqual([after[key] - before[key] for key in ("open_projects", "active_projects", "finished_projects", "total_projects")], [3, 1, 1, 6])

    def test_statistics_are_about_ones_own_things(self):
        assert self.admin.post("/api/admin/users", json={"username": "cleo", "password": PASSWORD}).status_code == 200
        cleo = self.sign_in("/api/auth/login", "cleo")
        self.project(self.pattern())
        empty = self.ok(cleo.get("/api/stats"))
        self.assertEqual((set(empty["projects"].values()), empty["total_projects"], empty["completion_rate"]), ({0}, 0, 0))
        self.assertIsNone(empty["ai"])
        self.assertFalse({"most_active_users", "users"} & empty.keys())
        counted = ("recipes", "categories", "tags", "recipes_with_categories", "recipes_with_tags", "uncategorized_recipes")
        self.assertEqual([empty[key] for key in counted], [0] * 6)
        hers = self.ok(self.ana.get("/api/stats"))
        # An import that is still waiting is no pattern of hers yet, and nobody else's business.
        waiting = self.ok(self.ana.post("/api/import/text", json={"title": "Secret hat", "text": "Round 1: 6 sc"}))["recipe_id"]
        self.ok(self.ana.put(f"/api/recipes/{waiting}", data={"title": "Secret hat", "categories": new_id(), "tags": new_id()}))
        self.assertEqual(self.ok(cleo.get("/api/stats")), empty)
        now = self.ok(self.ana.get("/api/stats"))
        self.assertEqual([now[key] for key in counted], [hers[key] + (key in ("categories", "tags")) for key in counted])

    def test_writes_need_the_csrf_token(self):
        project = self.project(self.pattern())["id"]
        for method, path, body in (("PUT", "/notes", {"base_revision": 0, "body": "x"}),
                                   ("POST", "/counter-events", {"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 1}),
                                   ("DELETE", "/counters/row", None)):
            answer = self.ana.request(method, f"/api/projects/{project}{path}", json=body, headers={"X-CSRF-Token": "wrong"})
            self.assertEqual(answer.status_code, 403)

    # ── deleting and export ──
    def test_a_pattern_with_projects_cannot_be_deleted_and_shared_files_survive(self):
        data = tiny_pdf("shared bytes")
        first, second = (self.pattern((name, data, "application/pdf")) for name in ("a.pdf", "b.pdf"))
        gone, kept = self.project(first), self.project(second)
        self.ok(self.count(gone["id"]))
        stored = revisions.blob_path(sha(data))
        refused = self.refused(self.ana.delete(f"/api/recipes/{first}"), 409, "pattern_in_use")
        expected_use = {"own": 1, "project_ids": [gone['id']], "attached": 0}
        self.assertEqual((refused["projects"], self.ok(self.ana.get(f"/api/recipes/{first}/project-use"))), (expected_use, expected_use))
        for client in (self.ben, self.admin):
            for path in ("", "/project-use"):
                method = "GET" if path else "DELETE"
                hidden, unknown = (client.request(method, f"/api/recipes/{recipe}{path}") for recipe in (first, new_id()))
                self.assertEqual((hidden.status_code, hidden.text), (404, unknown.text), method)
        self.assertTrue((DATA_DIR / first / "recipe.pdf").is_file())
        self.ok(self.ana.delete(f"/api/recipes/{first}/sessions/{gone['id']}"))
        for table in ("project_counters", "project_counter_events", "project_notes", "project_positions"):
            self.assertEqual(self.rows(f"SELECT 1 FROM {table} WHERE project_id=?", gone["id"]), [])
        self.ok(self.ana.delete(f"/api/recipes/{first}"))
        self.assertEqual(self.rows("SELECT username, recipe_title FROM user_action_log WHERE action='recipe_deleted' AND recipe_id=?", first), [("ana", "Tiny ball")])
        self.assertEqual(self.rows("SELECT 1 FROM pattern_revisions WHERE recipe_id=?", first), [])
        self.assertTrue(stored.is_file())
        self.assertEqual(self.read(kept["id"])["id"], kept["id"])
        together = self.pattern(('together.pdf', data, 'application/pdf'))
        chosen = self.project(together)
        extra = self.project(together)
        self.refused(self.ana.request('DELETE', f'/api/recipes/{together}', json={'project_ids': [chosen['id']]}), 409, 'pattern_in_use')
        self.assertEqual(self.read(chosen['id'])['id'], chosen['id'])
        self.refused(self.ben.request('DELETE', f'/api/recipes/{together}', json={'project_ids': [chosen['id'], extra['id']]}), 404, 'pattern_not_found')
        self.ok(self.ana.request('DELETE', f'/api/recipes/{together}', json={'project_ids': [chosen['id'], extra['id']]}))
        self.assertEqual(self.rows('SELECT id FROM project_sessions WHERE recipe_id=?', together), [])
        self.assertEqual(self.read(kept['id'])['id'], kept['id'])
        self.assertTrue(stored.exists())
        retain = self.pattern(('retained.pdf', data, 'application/pdf'))
        pinned = self.project(retain)
        self.ok(self.ana.request('DELETE', f'/api/recipes/{retain}', json={'keep_projects': True}))
        self.assertEqual(self.read(pinned['id'])['revision']['id'], pinned['revision']['id'])
        self.ok(self.ana.delete(f"/api/projects/{pinned['id']}"))
        self.ok(self.ana.delete(f"/api/recipes/{second}/sessions"))
        self.ok(self.ana.delete(f"/api/recipes/{second}"))
        self.assertFalse(stored.exists())

    # ── ST-160: patterns added to a project ──
    def kept(self, project):
        """What a project is, apart from the patterns added to it and when it was last changed."""
        return {key: value for key, value in project.items() if key not in ("patterns", "pattern_ids", "updated_at")}

    def test_adding_a_pattern_changes_nothing_of_the_project_and_happens_once(self):
        own, other = self.pattern(title="Own blanket"), self.pattern(title="Edging")
        project = self.project(own)
        self.ok(self.count(project["id"], delta=3))
        self.ok(self.ana.put(f"/api/projects/{project['id']}/notes", json={"base_revision": 0, "body": "Blue first"}))
        self.ok(self.ana.put(f"/api/projects/{project['id']}/position", json={"base_revision": 0, "source": "pdf", "page": 1, "zoom": 2}))
        before = self.read(project["id"])
        self.assertEqual((before["patterns"], before["pattern_ids"]), ([], [own]))
        made = self.add(project["id"], other, status=201)
        versions = self.rows("SELECT COUNT(*) FROM pattern_revisions")
        self.assertTrue(made["created"])
        link = made["pattern"]
        self.assertEqual({key: link[key] for key in ("recipe_id", "number", "title", "pattern_deleted", "latest_number")},
                         {"recipe_id": other, "number": 1, "title": "Edging", "pattern_deleted": False, "latest_number": 1})
        after = self.read(project["id"])
        self.assertEqual(self.kept(after), self.kept(before))   # own pattern, version, counts, notes and place as they were
        self.assertEqual((after["patterns"], after["pattern_ids"]), ([link], [own, other]))
        self.assertEqual(next(item for item in self.read_all(own) if item["id"] == project["id"])["pattern_ids"], [own, other])

        # A second press, a retry after a lost answer and several at once: the one link, and no new version of the pattern.
        self.assertEqual(self.add(project["id"], other, status=200), {"pattern": link, "created": False})
        with ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda _: self.ana.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": other}), range(4)))
        self.assertEqual({(answer.status_code, answer.json()["pattern"]["id"]) for answer in answers}, {(200, link["id"])})
        self.assertEqual(self.rows("SELECT COUNT(*) FROM project_patterns WHERE project_id=?", project["id"]), [(1,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revisions"), versions)

        # Its own pattern is there already; what is not one's own, or not ready, is not added.
        self.assertEqual(self.refused(self.ana.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": own}), 409, "pattern_is_primary")["project_id"], project["id"])
        self.refused(self.ana.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": self.pattern(client=self.ben)}), 404, "pattern_not_found")
        self.refused(self.ben.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": other}), 404, "project_not_found")
        draft = self.ok(self.ana.post("/api/import/upload-group", data={"group_name": "draft.pdf"},
                                      files=[("files", ("draft.pdf", tiny_pdf("draft"), "application/pdf"))]))["recipe_id"]
        self.refused(self.ana.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": draft}), 409, "pattern_not_ready")
        self.refused(self.ana.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": other, "version": 1}), 400, "invalid_request")
        with closing(sqlite3.connect(DB_PATH)) as conn:   # nor can anything else write one that the database would not take
            conn.execute("PRAGMA foreign_keys=ON")
            bens = self.pattern(client=self.ben)
            ben_revision = self.project(bens, client=self.ben)["revision_id"]
            for recipe, revision, reason in ((bens, ben_revision, "own pattern"), (own, before["revision_id"], "own pattern"),
                                             (other, ben_revision, "version of that pattern")):
                with self.assertRaisesRegex(sqlite3.IntegrityError, reason):
                    conn.execute("INSERT INTO project_patterns VALUES (?,?,?,?,?)", (new_id(), project["id"], recipe, revision, "now"))
            with self.assertRaisesRegex(sqlite3.IntegrityError, "keeps its version"):
                conn.execute("UPDATE project_patterns SET revision_id=revision_id WHERE id=?", (link["id"],))

    def test_a_pinned_picture_is_kept_for_a_day_and_signing_out_asks_to_clear_it(self):
        """ST-196: a pinned file never changes, so its pictures need not be asked for again; signing out asks the browser
        to clear them."""
        project = self.project(self.pattern(("one.png", picture("teal"), "image/png"), title="Kept pictures"))
        page = project["revision"]["sources"][0]["pages"][0]
        url = f"/api/projects/{project['id']}/assets/{page['id']}"
        answer = self.ana.get(url)
        self.assertEqual(answer.status_code, 200)
        self.assertTrue(answer.headers["content-type"].startswith("image/"), answer.headers["content-type"])
        self.assertEqual(answer.headers["cache-control"], "private, max-age=86400")
        again = self.ana.get(url, headers={"If-None-Match": answer.headers["etag"]})
        self.assertEqual((again.status_code, again.headers["cache-control"]), (304, "private, max-age=86400"))
        # The PDF of a pinned version is still asked for every time (test_a_project_keeps_its_files_when_the_pattern_changes).
        other = self.sign_in("/api/auth/login", "ana")   # a session of its own, so that Ana's stays signed in
        left = other.post("/api/auth/logout")
        self.assertEqual((left.status_code, left.headers.get("clear-site-data")), (200, '"cache"'))

    def test_an_added_pattern_is_read_as_it_was_added_with_its_own_place(self):
        original, changed = tiny_pdf("Edging as added"), tiny_pdf("Edging rewritten")
        own, other = self.pattern(title="Shawl"), self.pattern(("edging.pdf", original, "application/pdf"), title="Edging")
        first, second = self.project(own), self.project(own)
        early = self.add(first["id"], other)["pattern"]
        put_in_place(DATA_DIR / other / "recipe.pdf", changed)
        self.ok(self.ana.put(f"/api/recipes/{other}", data={"title": "Edging, second edition"}))
        late = self.add(second["id"], other)["pattern"]
        self.assertEqual((early["number"], late["number"], early["title"], late["title"]), (1, 2, "Edging", "Edging, second edition"))

        def pinned(project, link):
            read = self.ok(self.ana.get(f"/api/projects/{project['id']}/patterns/{link['id']}"))
            asset = read["revision"]["sources"][0]["original"]
            body = self.ana.get(f"/api/projects/{project['id']}/patterns/{link['id']}/assets/{asset['id']}")
            self.assertEqual(body.headers["cache-control"], "private, no-cache")
            return read, asset, sha(body.content)
        early_read, early_asset, early_bytes = pinned(first, early)
        late_read, late_asset, late_bytes = pinned(second, late)
        self.assertEqual((early_bytes, late_bytes), (sha(original), sha(changed)))
        self.assertEqual((early_read["revision"]["number"], early_read["revision"]["latest_number"], early_read["pattern"]["latest_number"]), (1, 2, 2))
        # A file of one link is not a file of the project, or of another link, or of another project's link.
        self.refused(self.ana.get(f"/api/projects/{first['id']}/assets/{early_asset['id']}"), 404, "asset_not_found")
        self.refused(self.ana.get(f"/api/projects/{first['id']}/patterns/{early['id']}/assets/{late_asset['id']}"), 404, "asset_not_found")
        self.refused(self.ana.get(f"/api/projects/{first['id']}/patterns/{late['id']}"), 404, "project_pattern_not_found")
        self.refused(self.ana.get(f"/api/projects/{first['id']}/patterns/{early['id']}/assets/{first['revision']['sources'][0]['original']['id']}"), 404, "asset_not_found")

        # Reading writes nothing; each link has its own place, apart from the project's own and the other version's.
        blank = {"source": "", "page": 0, "page_offset": 0, "scroll_y": 0, "zoom": 1, "section": "", "native": "", "chart": "", "revision": 0}
        self.assertEqual(early_read["position"], blank)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM project_pattern_positions WHERE pattern_id IN (?, ?)", early["id"], late["id"]), [(0,)])
        own_place = self.read(first["id"])["position"]
        saved = self.ok(self.ana.put(f"/api/projects/{first['id']}/patterns/{early['id']}/position", json={"base_revision": 0, "source": "pdf", "page": 3, "zoom": 1.5}))
        self.assertEqual((saved["page"], saved["zoom"], saved["revision"]), (3, 1.5, 1))
        self.assertEqual(self.ok(self.ana.put(f"/api/projects/{first['id']}/patterns/{early['id']}/position", json={"base_revision": 0, "source": "pdf", "page": 3, "zoom": 1.5})), saved)   # a retry
        self.assertEqual(self.refused(self.ana.put(f"/api/projects/{first['id']}/patterns/{early['id']}/position", json={"base_revision": 0, "page": 9}), 409, "stale")["current"], saved)
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{second['id']}/patterns/{late['id']}"))["position"], blank)
        self.assertEqual(self.read(first["id"])["position"], own_place)
        self.refused(self.ana.put(f"/api/projects/{first['id']}/patterns/{early['id']}/position", json={"base_revision": 1, "cue": "x"}), 400, "invalid_request")

    def test_a_named_version_is_added_as_it_is_and_a_link_never_changes_its_version(self):
        """ST-160-FIX-001: an approved written pattern or chart is a version of its own, added by naming it."""
        data = tiny_pdf("Yoke as first saved")
        own, other = self.pattern(title="Sweater"), self.pattern(("yoke.pdf", data, "application/pdf"), title="Yoke")
        older = self.ok(self.ana.post(f"/api/recipes/{other}/revisions"))["id"]
        self.ok(self.ana.put(f"/api/recipes/{other}", data={"title": "Yoke, second edition"}))
        newer = self.ok(self.ana.post(f"/api/recipes/{other}/revisions"))["id"]
        self.assertNotEqual(older, newer)
        project, plain = self.project(own), self.project(own)
        self.ok(self.count(project["id"], delta=2))
        before = self.read(project["id"])
        url = f"/api/projects/{project['id']}/patterns"

        # Not one's own, or not of this pattern: refused, and nothing is added.
        bens = self.pattern(client=self.ben)
        ben_revision = self.ok(self.ben.post(f"/api/recipes/{bens}/revisions"))["id"]
        self.refused(self.ana.post(url, json={"recipe_id": bens, "revision_id": ben_revision}), 404, "pattern_not_found")
        self.refused(self.ana.post(url, json={"recipe_id": other, "revision_id": ben_revision}), 404, "revision_not_found")
        self.refused(self.ana.post(url, json={"recipe_id": other, "revision_id": before["revision_id"]}), 404, "revision_not_found")
        self.refused(self.ben.post(url, json={"recipe_id": other, "revision_id": older}), 404, "project_not_found")
        self.refused(self.ana.post(url, json={"recipe_id": own, "revision_id": before["revision_id"]}), 409, "pattern_is_primary")
        self.refused(self.ana.post(url, json={"recipe_id": other, "revision_id": ""}), 400, "invalid_request")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM project_patterns WHERE project_id=?", project["id"]), [(0,)])

        # The version named, not the pattern as it is now; no new version is captured for it.
        versions = self.rows("SELECT COUNT(*) FROM pattern_revisions")
        answer = self.ana.post(url, json={"recipe_id": other, "revision_id": older})
        self.assertEqual(answer.status_code, 201, answer.text)
        made = answer.json()
        link = made["pattern"]
        self.assertEqual((made["created"], link["revision_id"], link["number"], link["title"], link["latest_number"]), (True, older, 1, "Yoke", 2))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revisions"), versions)
        asset = self.ok(self.ana.get(f"{url}/{link['id']}"))["revision"]["sources"][0]["original"]["id"]
        self.assertEqual(sha(self.ana.get(f"{url}/{link['id']}/assets/{asset}").content), sha(data))
        # Asked again for the same version: the same link. Asked without one: the link as it is, whatever its version.
        self.assertEqual(self.ok(self.ana.post(url, json={"recipe_id": other, "revision_id": older})), {"pattern": link, "created": False})
        self.assertEqual(self.add(project["id"], other, status=200), {"pattern": link, "created": False})
        # Another version of a pattern the project has: a conflict that names the one it has; nothing is pinned anew.
        conflict = self.refused(self.ana.post(url, json={"recipe_id": other, "revision_id": newer}), 409, "pattern_added_other_version")
        self.assertEqual((conflict["pattern_id"], conflict["revision_id"], conflict["project_id"]), (link["id"], older, project["id"]))
        self.assertEqual(self.rows("SELECT revision_id FROM project_patterns WHERE project_id=?", project["id"]), [(older,)])
        self.assertEqual(self.kept(self.read(project["id"])), self.kept(before))   # the project's own as it was

        # Without a version, a new link still takes the pattern as it is now.
        self.assertEqual(self.add(plain["id"], other, status=201)["pattern"]["revision_id"], newer)

        # Deleted from the library, a retry of the add whose answer was lost still finds the link of that version.
        self.ok(self.ana.delete(f"/api/recipes/{other}"))   # only added to projects: they keep their copy
        self.assertEqual(self.ok(self.ana.post(url, json={"recipe_id": other, "revision_id": older}))["pattern"]["id"], link["id"])
        self.refused(self.ana.post(url, json={"recipe_id": other, "revision_id": newer}), 409, "pattern_added_other_version")
        self.refused(self.ana.post(f"/api/projects/{self.project(own)['id']}/patterns", json={"recipe_id": other, "revision_id": older}), 404, "pattern_not_found")

    def meanwhile(self, project_id, recipe_id, revision_id, *changes):
        """What another request does between this one's first look and its write: it adds the link, then `changes`."""
        link_id = new_id()
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("INSERT INTO project_patterns (id, project_id, recipe_id, revision_id, added_at) VALUES (?,?,?,?,?)",
                         (link_id, project_id, recipe_id, revision_id, "2026-12-23T00:00:00+00:00"))
            for sql, *values in changes:
                conn.execute(sql, values)
            conn.commit()
        return link_id

    def versions_of(self, recipe_id):
        return self.rows("SELECT (SELECT COUNT(*) FROM pattern_revisions WHERE recipe_id=?), "
                         "(SELECT COUNT(*) FROM pattern_revision_assets a JOIN pattern_revisions r ON r.id=a.revision_id WHERE r.recipe_id=?)",
                         recipe_id, recipe_id)

    def test_an_add_that_finds_the_link_made_meanwhile_records_no_version(self):
        """ST-160-FIX-002: the pattern is added and changed by another request after this one first looked. This one
        finds that link in its write and answers with it; it records no version of the changed pattern."""
        from unittest import mock
        own, other = self.pattern(title="Hood"), self.pattern(title="Brim")
        project = self.project(own)
        first = self.ok(self.ana.post(f"/api/recipes/{other}/revisions"))["id"]
        before, real, made = self.versions_of(other), service._capture, []

        def capture(recipe_id, user, use):   # the first look found nothing; the capture is next
            if not made:
                made.append(self.meanwhile(project["id"], other, first, ("UPDATE recipes SET title=? WHERE id=?", "Brim, changed meanwhile", other)))
            return real(recipe_id, user, use)
        with mock.patch.object(service, "_capture", capture):
            answer = self.ana.post(f"/api/projects/{project['id']}/patterns", json={"recipe_id": other})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual((answer.json()["created"], answer.json()["pattern"]["id"], answer.json()["pattern"]["revision_id"]), (False, made[0], first))
        self.assertEqual(self.versions_of(other), before, "a version of the changed pattern was recorded")
        self.assertEqual(self.rows("SELECT id, revision_id FROM project_patterns WHERE project_id=?", project["id"]), [(made[0], first)])

    def test_a_named_version_finds_its_link_made_meanwhile_though_the_pattern_went(self):
        """ST-160-FIX-002: the named version is added by another request, and the pattern then deleted, after this one
        first looked. This one finds that link in its write, before it would ask for the pattern: the link, not a 404."""
        from unittest import mock
        from app.projects import linked
        own, other = self.pattern(title="Mitt"), self.pattern(title="Cuff")
        project = self.project(own)
        first = self.ok(self.ana.post(f"/api/recipes/{other}/revisions"))["id"]
        before, real, made = self.versions_of(other), linked.database, []

        def database(*args, **kwargs):   # just before this request's write
            if kwargs.get("write") and not made:
                made.append(self.meanwhile(project["id"], other, first, ("DELETE FROM pattern_owners WHERE recipe_id=?", other),
                                           ("UPDATE recipes SET deleted_at=? WHERE id=?", "2026-12-23T00:00:01+00:00", other)))
            return real(*args, **kwargs)
        url = f"/api/projects/{project['id']}/patterns"
        with mock.patch.object(linked, "database", database):
            answer = self.ana.post(url, json={"recipe_id": other, "revision_id": first})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual((answer.json()["created"], answer.json()["pattern"]["id"], answer.json()["pattern"]["revision_id"]), (False, made[0], first))
        self.assertEqual(self.versions_of(other), before)
        # Still no other version through it, and none for somebody else.
        other_version = self.refused(self.ana.post(url, json={"recipe_id": other, "revision_id": new_id()}), 409, "pattern_added_other_version")
        self.assertEqual(other_version["revision_id"], first)
        self.refused(self.ben.post(url, json={"recipe_id": other, "revision_id": first}), 404, "project_not_found")
        self.assertEqual(self.rows("SELECT id, revision_id FROM project_patterns WHERE project_id=?", project["id"]), [(made[0], first)])

    def test_an_added_pattern_outlives_its_deletion_until_the_last_link_goes(self):
        data = tiny_pdf("Collar kept in projects")
        own, other = self.pattern(title="Coat"), self.pattern(("collar.pdf", data, "application/pdf"), title="Collar")
        project, second = self.project(own), self.project(own)
        link, again = self.add(project["id"], other)["pattern"], self.add(second["id"], other)["pattern"]
        stored = revisions.blob_path(sha(data))
        # Only added, so nothing is lost by deleting it: the pattern goes from the library and the projects keep their copy.
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{other}/project-use")), {"own": 0, "project_ids": [], "attached": 2})
        self.ok(self.ana.delete(f"/api/recipes/{other}"))
        self.refused(self.ana.get(f"/api/recipes/{other}"), 404, "pattern_not_found")
        self.assertNotIn(other, self.ana.get("/api/recipes").text)
        read = self.ok(self.ana.get(f"/api/projects/{project['id']}/patterns/{link['id']}"))
        self.assertEqual((read["pattern"]["pattern_deleted"], read["pattern"]["title"], "latest_number" in read["pattern"]), (True, "Collar", False))
        asset = read["revision"]["sources"][0]["original"]["id"]
        self.assertEqual(sha(self.ana.get(f"/api/projects/{project['id']}/patterns/{link['id']}/assets/{asset}").content), sha(data))
        # A retry of the add whose answer was lost still finds the link, though the pattern is gone; a new add does not.
        self.assertEqual(self.add(project["id"], other, status=200)["pattern"]["id"], link["id"])
        self.refused(self.ana.post(f"/api/projects/{self.project(own)['id']}/patterns", json={"recipe_id": other}), 404, "pattern_not_found")

        self.ok(self.ana.delete(f"/api/projects/{project['id']}/patterns/{link['id']}"))
        self.refused(self.ana.delete(f"/api/projects/{project['id']}/patterns/{link['id']}"), 404, "project_pattern_not_found")
        self.assertTrue(stored.is_file())   # the other project still holds it
        self.assertEqual(len(self.rows("SELECT 1 FROM recipes WHERE id=?", other)), 1)
        self.ok(self.ana.delete(f"/api/projects/{second['id']}"))   # deleting the project takes its link with it
        self.assertEqual(self.rows("SELECT 1 FROM project_patterns WHERE recipe_id=?", other), [])
        self.assertEqual(self.rows("SELECT 1 FROM recipes WHERE id=?", other), [])
        self.assertEqual(self.rows("SELECT 1 FROM pattern_revisions WHERE recipe_id=?", other), [])
        self.assertFalse(stored.exists())
        self.assertEqual(self.read(project["id"])["patterns"], [])

    def test_a_project_package_carries_its_added_patterns_and_a_pattern_export_none(self):
        import json
        import zipfile
        own_data, added_data = tiny_pdf("Body of the cardigan"), tiny_pdf("Pocket as added")
        own = self.pattern(("cardigan.pdf", own_data, "application/pdf"), title="Cardigan")
        other = self.pattern(("pocket.pdf", added_data, "application/pdf"), title="Pocket")
        project = self.project(own)
        link = self.add(project["id"], other)["pattern"]
        self.ok(self.ana.put(f"/api/projects/{project['id']}/patterns/{link['id']}/position", json={"base_revision": 0, "source": "pdf", "page": 2}))
        answer = self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "zip"})
        self.assertEqual(answer.status_code, 200, answer.text)
        with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            [attached] = manifest["attachments"]
            self.assertEqual((attached["id"], attached["revision"]["id"], attached["pattern"]["title"], attached["reading_position"]["page"]),
                             (link["id"], link["revision_id"], "Pocket", 2))
            self.assertIn("patterns_added_to_the_project", manifest["included"])
            self.assertEqual(manifest["pattern"]["title"], "Cardigan")   # the project's own pattern is still the pattern
            for item in manifest["files"] + attached["files"]:
                self.assertEqual(sha(archive.read(item["path"])), item["sha256"], item["path"])
            originals = [item for item in attached["files"] if item["role"] == "original"]
            self.assertEqual([(item["path"].split("/")[:2], item["sha256"]) for item in originals], [(["attachments", "01"], sha(added_data))])
        listed = self.ok(self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "json"}))
        self.assertEqual([item["id"] for item in listed["attachments"]], [link["id"]])
        self.assertTrue(all("path" not in item for item in listed["attachments"][0]["files"]))
        # One file is the project's own pattern, as before; and the added pattern's own export knows of no project.
        self.assertEqual(sha(self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "original"}).content), sha(own_data))
        alone = self.ok(self.ana.get(f"/api/recipes/{other}/export", params={"format": "json"}))
        self.assertNotIn("attachments", alone)
        self.assertNotIn(project["id"], json.dumps(alone))
        bare = self.ok(self.ana.get(f"/api/projects/{self.project(own)['id']}/export", params={"format": "json"}))
        self.assertEqual((bare["attachments"], "patterns_added_to_the_project" in bare["included"]), ([], False))
        self.refused(self.ben.get(f"/api/projects/{project['id']}/export", params={"format": "zip"}), 404, "project_not_found")

    def test_an_account_with_added_patterns_keeps_refusing_and_a_project_deleted_from_its_pattern_lets_them_go(self):
        user = self.ok(self.admin.post("/api/admin/users", json={"username": "dora", "password": PASSWORD}))["id"]
        dora = self.sign_in("/api/auth/login", "dora")
        own, other = self.pattern(title="Hat", client=dora), self.pattern(title="Pompom", client=dora)
        project, kept = self.project(own, dora)["id"], self.project(own, dora)["id"]
        for one in (project, kept):
            self.add(one, other, client=dora, status=201)
        self.ok(dora.delete(f"/api/recipes/{other}"))   # only added, so it goes from the library; both projects keep their copy
        # Deleted from its pattern's page: its link goes with it, and the copy stays for the other project.
        self.ok(dora.delete(f"/api/recipes/{own}/sessions/{project}"))
        self.assertEqual([row[0] for row in self.rows("SELECT project_id FROM project_patterns WHERE recipe_id=?", other)], [kept])
        self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
        self.refused(self.admin.delete(f"/api/admin/users/{user}"), 409, "has_history")
        self.assertEqual((len(self.rows("SELECT 1 FROM project_patterns WHERE recipe_id=?", other)), len(self.rows("SELECT 1 FROM recipes WHERE id=?", other))), (1, 1))

    def test_a_live_added_pattern_stays_when_it_is_taken_out(self):
        own, other = self.pattern(title="Cushion"), self.pattern(title="Tassel")
        project = self.project(own)
        link = self.add(project["id"], other)["pattern"]
        self.ok(self.ana.put(f"/api/projects/{project['id']}/patterns/{link['id']}/position", json={"base_revision": 0, "page": 1}))
        self.ok(self.ana.delete(f"/api/projects/{project['id']}/patterns/{link['id']}"))
        self.assertEqual(self.rows("SELECT 1 FROM project_pattern_positions WHERE pattern_id=?", link["id"]), [])
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{other}"))["title"], "Tassel")
        again = self.add(project["id"], other, status=201)["pattern"]   # adding it again is a new link, with a new place
        self.assertNotEqual(again["id"], link["id"])
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{project['id']}/patterns/{again['id']}"))["position"]["revision"], 0)
        # Deleting the project's own pattern and its project leaves the added one in the library.
        self.ok(self.ana.request("DELETE", f"/api/recipes/{own}", json={"project_ids": [project["id"]]}))
        self.assertEqual(self.rows("SELECT 1 FROM project_patterns WHERE id=?", again["id"]), [])
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{other}"))["title"], "Tassel")

    def test_the_place_to_resume_includes_the_project(self):
        self.ok(self.ana.put("/api/auth/navigation-progress", json={"activeView": "projects", "projectId": "p1"}))
        saved = self.ok(self.ana.get("/api/auth/navigation-progress"))
        self.assertEqual((saved["activeView"], saved["projectId"]), ("projects", "p1"))


if __name__ == "__main__":
    unittest.main()
