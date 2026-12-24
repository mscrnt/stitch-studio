"""Private source-text extraction (ADR-029, ST-101A), run by test_extraction.py in a fresh process with disposable storage.
Invented pages, texts and accounts only."""
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import extraction_fixtures as fx
from app.backups import archive, restore, service as backups
from app.core.database import database
from app.core.paths import DB_PATH
from app.extraction import layout, manifest, service
from app.projects import revisions
from fastapi.testclient import TestClient
from app.main import app
from project_scenarios import PASSWORD, Household, new_id

UNTOUCHED = ("inventory_items", "project_counters", "project_counter_events", "recipe_text_versions", "pattern_search", "recipes",
             "pattern_revisions", "pattern_revision_assets", "pattern_originals", "project_sessions", "shopping_items")


class Extraction(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guest = TestClient(app)

    def runTest(self):
        pass

    def setUp(self):
        service._paused.clear()
        service.wake()

    # ── helpers ──
    def pdf_pattern(self, *pages, client=None, title=None):
        return self.pattern(("sheet.pdf", fx.pdf(*(pages or (fx.single,))), "application/pdf"), title=title or f"Sheet {new_id()}", client=client)

    def text_pattern(self, text=fx.TEXT, client=None):
        title = f"Text {new_id()}"
        waiting = self.ok((client or self.ana).post("/api/import/text", json={"text": text, "title": title, "format": "markdown"}))
        return self.ok((client or self.ana).post(f"/api/import/confirm/{waiting['recipe_id']}", json={"title": title}))["recipe_id"]

    def source(self, recipe, kind="pdf", client=None):
        """The newest saved version and a file of it, saving the pattern as it is now first."""
        self.ok((client or self.ana).post(f"/api/recipes/{recipe}/revisions"))
        listed = self.ok((client or self.ana).get(f"/api/recipes/{recipe}/extraction-sources"))
        revision = listed["revisions"][0]
        self.assertEqual(listed["current_revision_id"], revision["id"])
        return revision["id"], next(item for item in revision["files"] if item["kind"] == kind)

    def create(self, recipe, revision, asset, op=None, client=None, profile=None):
        return (client or self.ana).post(f"/api/recipes/{recipe}/extractions", json={"operation_id": op or new_id(), "revision_id": revision,
                     "asset_id": asset["asset_id"] if isinstance(asset, dict) else asset, **({'profile': profile} if profile is not None else {})})

    def wait(self, extraction_id, client=None, until=("complete", "partial", "needs_ocr", "failed", "cancelled", "interrupted")):
        for _ in range(400):
            seen = self.ok((client or self.ana).get(f"/api/extractions/{extraction_id}"))
            if seen["status"] in until:
                return seen
            time.sleep(0.025)
        self.fail(f"still {seen['status']}")

    def extracted(self, recipe=None, kind="pdf", pages=None):
        recipe = recipe or self.pdf_pattern(*(pages or (fx.single,)))
        revision, asset = self.source(recipe, kind)
        made = self.ok(self.create(recipe, revision, asset))
        return recipe, revision, asset, self.wait(made["id"])

    def snapshot(self):
        with closing(sqlite3.connect(DB_PATH)) as conn:
            return {table: conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in UNTOUCHED}

    def blocked(self):
        """A finished result waits before it is published until released: a late result, to cancel or delete something first."""
        release, running = threading.Event(), threading.Event()
        real = service._publish

        def slow(*args):
            running.set()
            release.wait(10)
            return real(*args)
        return mock.patch.object(service, "_publish", slow), release, running

    def identity(self, extraction_id):
        with database() as conn:
            return manifest.identity(dict(conn.execute(service._JOB + "WHERE j.id=?", (extraction_id,)).fetchone()))

    @staticmethod
    def children():
        """Extraction processes that still exist, zombies too."""
        found = []
        for entry in Path("/proc").iterdir():
            try:
                if entry.name.isdigit() and b"app.extraction.child" in (entry / "cmdline").read_bytes():
                    found.append(int(entry.name))
            except OSError:
                pass
        return found

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return Path(f"/proc/{pid}/status").exists() and "zombie" not in Path(f"/proc/{pid}/status").read_text()

    def stored(self):
        """The manifests that the worker stored, by watching revisions.store."""
        seen, real = [], revisions.store

        def watch(data):
            digest, size = real(data)
            seen.append(digest)
            return digest, size
        return mock.patch.object(revisions, "store", watch), seen

    # ── the owner's own extraction ──
    def test_the_owner_reads_every_page_and_downloads_both_files(self):
        pages = (fx.two_columns, fx.single, fx.scan) + (fx.single,) * 9
        recipe, revision, asset, done = self.extracted(pages=pages)
        self.assertEqual((done["status"], done["page_count"], done["needs_ocr_pages"], done["revision_id"]), ("partial", 12, 1, revision))
        self.assertEqual((done["source_sha256"], done["filename"]), (asset["sha256"], asset["filename"]))
        seen = []
        for first in (1, 6, 11):
            answer = self.ok(self.ana.get(f"/api/extractions/{done['id']}/pages", params={"first": first, "count": 5}))
            self.assertEqual(answer["total"], 12)
            seen += [page["number"] for page in answer["pages"]]
            self.assertTrue(all("words" not in page and page["word_count"] >= 0 for page in answer["pages"]))
        self.assertEqual(seen, list(range(1, 13)))
        self.refused(self.ana.get(f"/api/extractions/{done['id']}/pages", params={"first": 1, "count": 11}), 400, "invalid_request")
        third = self.ok(self.ana.get(f"/api/extractions/{done['id']}/pages", params={"first": 3, "count": 1}))["pages"][0]
        self.assertEqual((third["status"], third["regions"]), ("needs_ocr", []))

        written = self.ana.get(f"/api/extractions/{done['id']}/text", params={"language": "hu"})
        self.assertEqual(written.status_code, 200)
        self.assertEqual(written.headers["cache-control"], "private, no-store")
        self.assertIn("filename*=UTF-8''", written.headers["content-disposition"])
        self.assertTrue(written.text.startswith(manifest.LABELS["hu"]["title"]))
        self.assertEqual(written.text.count("===== Oldal "), 12)
        plain = self.ana.get(f"/api/extractions/{done['id']}/manifest")
        self.assertEqual((plain.status_code, plain.headers["cache-control"]), (200, "private, no-store"))
        document = plain.json()
        manifest.validate(document, self.identity(done["id"]))
        self.assertEqual((document["extraction_id"], document["source"]["recipe_id"]), (done["id"], recipe))
        self.assertEqual(hashlib.sha256(plain.content).hexdigest(), self.rows("SELECT result_sha256 FROM extraction_jobs WHERE id=?", done["id"])[0][0])
        picture = self.ana.get(f"/api/extractions/{done['id']}/pages/1/picture")
        if self.rows("SELECT 1 FROM pattern_revision_assets WHERE revision_id=? AND role='page'", revision):
            self.assertEqual((picture.status_code, picture.headers["cache-control"]), (200, "private, no-store"))
        else:
            self.refused(picture, 404, "page_picture_unavailable")
        listed = self.ok(self.ana.get(f"/api/recipes/{recipe}/extractions"))
        self.assertEqual(([item["id"] for item in listed["items"]], listed["days"]), ([done["id"]], 30))

    def test_a_text_pattern_keeps_its_text_exactly(self):
        recipe = self.text_pattern()
        _, _, asset, done = self.extracted(recipe, kind="text")
        self.assertEqual(done["status"], "complete")
        document = self.ana.get(f"/api/extractions/{done['id']}/manifest").json()
        kept = revisions.read_asset({"sha256": asset["sha256"], "size": asset["size"]}).decode("utf-8").removeprefix("﻿")
        self.assertEqual(layout.rebuild(document["pages"]), kept)
        self.assertIn("🧶", kept)
        self.assertIn("é", kept)

    def test_extracting_changes_nothing_else(self):
        recipe = self.pdf_pattern(fx.single)
        self.project(recipe)
        self.source(recipe)
        before = self.snapshot()
        self.extracted(recipe)
        self.assertEqual(self.snapshot(), before)

    # ── requests by their own id ──
    def test_a_repeated_request_answers_the_same_and_a_reused_id_is_refused(self):
        recipe = self.text_pattern("one\ntwo\n")
        revision, asset = self.source(recipe, "text")
        op = new_id()
        first = self.ok(self.create(recipe, revision, asset, op))
        again = self.ok(self.create(recipe, revision, asset, op))
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?", recipe)[0][0], 1)
        # The same source under a chosen layout profile is a distinct, pinned job.
        self.refused(self.create(recipe, revision, asset, op, profile=manifest.LAYOUT_PROFILE), 409, 'operation_reused')
        self.refused(self.create(recipe, revision, asset, profile='unknown-layout'), 400, 'invalid_request')
        modern_op = new_id()
        modern = self.ok(self.create(recipe, revision, asset, modern_op, profile=manifest.LAYOUT_PROFILE))
        self.assertEqual(self.ok(self.create(recipe, revision, asset, modern_op, profile=manifest.LAYOUT_PROFILE))['id'], modern['id'])
        self.wait(modern['id'])
        modern_manifest = self.ok(self.ana.get(f"/api/extractions/{modern['id']}/manifest"))
        self.assertEqual(modern_manifest['extractor']['version'], '1.1')
        self.assertEqual(modern_manifest['extractor']['settings_sha256'], manifest.settings_sha256('text', '1.1'))
        self.assertEqual(layout.rebuild(modern_manifest['pages']), 'one\ntwo\n')
        previous=self.ok(self.create(recipe,revision,asset,profile=manifest.PREVIOUS_LAYOUT_PROFILE))
        self.wait(previous['id'])
        previous_manifest=self.ok(self.ana.get(f"/api/extractions/{previous['id']}/manifest"))
        self.assertEqual(previous_manifest['extractor']['version'],'1.3')
        self.assertEqual(layout.rebuild(previous_manifest['pages']),'one\ntwo\n')
        latest_op = new_id()
        latest = self.ok(self.create(recipe, revision, asset, latest_op, profile=manifest.CURRENT_LAYOUT_PROFILE))
        self.wait(latest['id'])
        latest_manifest = self.ok(self.ana.get(f"/api/extractions/{latest['id']}/manifest"))
        self.assertEqual(latest_manifest['extractor']['version'], '1.5')
        self.assertEqual(layout.rebuild(latest_manifest['pages']), 'one\ntwo\n')
        self.assertEqual(self.ok(self.create(recipe, revision, asset, latest_op, profile=manifest.CURRENT_LAYOUT_PROFILE))['id'], latest['id'])
        self.refused(self.create(recipe, revision, asset, latest_op, profile=manifest.LAYOUT_PROFILE), 409, 'operation_reused')
        self.ok(self.ana.post(f"/api/extractions/{latest['id']}/delete", json={'operation_id': new_id()}))
        other_file = self.rows("SELECT id FROM pattern_revision_assets WHERE revision_id=? AND id<>?", revision, asset["asset_id"])[0][0]
        self.refused(self.create(recipe, revision, other_file, op), 409, "operation_reused")
        self.wait(first["id"])
        cancel = new_id()
        self.ok(self.ana.post(f"/api/extractions/{first['id']}/cancel", json={"operation_id": cancel}))
        self.refused(self.ana.post(f"/api/extractions/{first['id']}/delete", json={"operation_id": cancel}), 409, "operation_reused")
        removal = new_id()
        self.assertEqual(self.ok(self.ana.post(f"/api/extractions/{first['id']}/delete", json={"operation_id": removal})), {"deleted": True})
        self.assertEqual(self.ok(self.ana.post(f"/api/extractions/{first['id']}/delete", json={"operation_id": removal})), {"deleted": True})
        self.refused(self.create(recipe, revision, asset, op), 410, "extraction_gone")   # never made again
        self.refused(self.ana.get(f"/api/extractions/{first['id']}"), 404, "extraction_not_found")
        self.ok(self.ana.post(f"/api/extractions/{modern['id']}/delete", json={'operation_id': new_id()}))
        self.ok(self.ana.post(f"/api/extractions/{previous['id']}/delete", json={'operation_id':new_id()}))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?", recipe)[0][0], 0)
        # Another person's request with the same id is theirs alone and reaches nothing of Ana's.
        self.refused(self.create(recipe, revision, asset, op, client=self.ben), 404, "pattern_not_found")

    # ── nobody else ──
    def test_nobody_else_reaches_an_extraction_or_its_source(self):
        recipe, revision, asset, done = self.extracted()
        extraction = done["id"]
        reads = [("get", f"/api/extractions/{extraction}"), ("get", f"/api/extractions/{extraction}/pages"), ("get", f"/api/extractions/{extraction}/text"),
                 ("get", f"/api/extractions/{extraction}/manifest"), ("get", f"/api/extractions/{extraction}/pages/1/picture")]
        changes = [("post", f"/api/extractions/{extraction}/cancel"), ("post", f"/api/extractions/{extraction}/delete")]
        unknown = [("get", f"/api/extractions/{new_id()}")]
        for client in (self.ben, self.admin):
            for method, path in reads + unknown:
                self.refused(getattr(client, method)(path), 404, "extraction_not_found")
            for method, path in changes:
                self.refused(getattr(client, method)(path, json={"operation_id": new_id()}), 404, "extraction_not_found")
            for path in (f"/api/recipes/{recipe}/extraction-sources", f"/api/recipes/{recipe}/extractions"):
                self.refused(client.get(path), 404, "pattern_not_found")
            self.refused(self.create(recipe, revision, asset, client=client), 404, "pattern_not_found")
        for method, path in reads + changes + [("get", f"/api/recipes/{recipe}/extractions")]:
            self.assertEqual(getattr(self.guest, method)(path, **({"json": {"operation_id": new_id()}} if method == "post" else {})).status_code, 401, path)
        # Ben's own pattern cannot read a file of Ana's, and Ana cannot name a file of another version or pattern.
        mine = self.pdf_pattern(client=self.ben)
        ben_revision, _ = self.source(mine, client=self.ben)
        self.refused(self.create(mine, ben_revision, asset, client=self.ben), 404, "source_not_found")
        self.refused(self.create(recipe, ben_revision, asset), 404, "source_not_found")
        thumbnail = self.rows("SELECT id FROM pattern_revision_assets WHERE revision_id=? AND role NOT IN ('pdf','source','text')", revision)
        if thumbnail:
            self.refused(self.create(recipe, revision, thumbnail[0][0]), 404, "source_not_found")
        self.ok(self.ana.get(f"/api/extractions/{extraction}"))

    def member(self, prefix):
        name = f"{prefix}{new_id()[:6]}"
        self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))
        return self.sign_in("/api/auth/login", name), self.rows("SELECT id FROM users WHERE username=?", name)[0][0]

    def test_a_turned_off_account_reaches_nothing(self):
        dee, user = self.member("dee")
        recipe = self.pdf_pattern(client=dee)
        revision, asset = self.source(recipe, client=dee)
        done = self.wait(self.ok(self.create(recipe, revision, asset, client=dee))["id"], client=dee)
        self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
        answer = dee.get(f"/api/extractions/{done['id']}")
        self.assertIn(answer.status_code, (401, 403), answer.text)

    # ── stopping, failing and starting again ──
    def test_cancelling_wins_over_a_late_result(self):
        recipe = self.pdf_pattern()
        revision, asset = self.source(recipe)
        slow, release, running = self.blocked()
        watch, seen = self.stored()
        with slow, watch:
            made = self.ok(self.create(recipe, revision, asset))
            self.assertTrue(running.wait(5))
            self.assertEqual(self.wait(made["id"], until=("running",))["status"], "running")
            cancelled = self.ok(self.ana.post(f"/api/extractions/{made['id']}/cancel", json={"operation_id": new_id()}))
            self.assertTrue(cancelled["cancel_requested"])
            release.set()
            done = self.wait(made["id"], until=("cancelled", "complete", "failed"))
        self.assertEqual((done["status"], done["has_result"]), ("cancelled", False))
        # The job says cancelled when that is committed; the late result's file is let go of just after, under the same
        # lock (service._publish). Wait for that, a bounded time, and then still require that every file is gone.
        self.assertTrue(seen, "the late result was stored before it was let go of")
        deadline = time.monotonic() + 10
        while any(revisions.blob_path(digest).exists() for digest in seen) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(all(not revisions.blob_path(digest).exists() for digest in seen), "a cancelled result's file is still kept")
        retry = self.wait(self.ok(self.create(recipe, revision, asset))["id"])   # a new extraction of the same file
        self.assertEqual((retry["status"], retry["source_sha256"], retry["revision_id"]), ("complete", asset["sha256"], revision))

    def test_deleting_the_pattern_wins_and_removes_everything(self):
        recipe, revision, asset, done = self.extracted()
        result = self.rows("SELECT result_sha256 FROM extraction_jobs WHERE id=?", done["id"])[0][0]
        slow, release, running = self.blocked()
        watch, seen = self.stored()
        with slow, watch:
            late = self.ok(self.create(recipe, revision, asset))
            self.assertTrue(running.wait(5))
            self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
            release.set()
            for _ in range(200):
                if not service._still_wanted(late["id"]) and not self.rows("SELECT 1 FROM extraction_jobs WHERE id=?", late["id"]):
                    break
                time.sleep(0.025)
            time.sleep(0.3)
        for extraction in (done["id"], late["id"]):
            self.refused(self.ana.get(f"/api/extractions/{extraction}"), 404, "extraction_not_found")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?", recipe)[0][0], 0)
        self.assertFalse(revisions.blob_path(result).exists())
        self.assertTrue(all(not revisions.blob_path(digest).exists() for digest in seen))

    def test_a_failure_says_why_and_a_retry_is_new(self):
        recipe = self.pdf_pattern()
        revision, asset = self.source(recipe)

        with mock.patch.object(manifest, "SECONDS_PER_JOB", 0.05):   # the process is ended, whatever it is doing
            failed = self.wait(self.ok(self.create(recipe, revision, asset))["id"])
        self.assertEqual((failed["status"], failed["failure_code"], failed["has_result"]), ("failed", "timeout", False))
        again = self.wait(self.ok(self.create(recipe, revision, asset))["id"])
        self.assertNotEqual(again["id"], failed["id"])
        self.assertEqual(again["status"], "complete")
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder) / "other"
            other.write_bytes(b"x" * asset["size"])   # as long as the recorded file, but not it
            with mock.patch.object(revisions, "blob_path", lambda digest: other):
                damaged = self.wait(self.ok(self.create(recipe, revision, asset))["id"])
        self.assertEqual(damaged["failure_code"], "asset_changed")
        with mock.patch.object(service.subprocess, "Popen", wraps=service.subprocess.Popen) as spawned:
            self.wait(self.ok(self.create(recipe, revision, asset))["id"])
        for call in spawned.call_args_list:   # nothing of this process runs in the new one before it starts
            self.assertIsInstance(call.args[0], list)
            self.assertNotIn("preexec_fn", call.kwargs)
            self.assertTrue(call.kwargs["start_new_session"] and call.kwargs["close_fds"])
            self.assertEqual(set(call.kwargs["env"]), {"PATH", "LC_ALL"})

    def test_a_restart_interrupts_and_never_starts_again_by_itself(self):
        recipe = self.pdf_pattern()
        revision, asset = self.source(recipe)
        service._paused.set()
        waiting = [self.ok(self.create(recipe, revision, asset)) for _ in range(service.MOST_OPEN_EACH)]
        self.refused(self.create(recipe, revision, asset), 429, "extraction_busy")
        service.recover()
        service._paused.clear()
        service.wake()
        time.sleep(0.3)
        for item in waiting:
            seen = self.ok(self.ana.get(f"/api/extractions/{item['id']}"))
            self.assertEqual((seen["status"], seen["has_result"]), ("interrupted", False))
        self.assertEqual(self.wait(self.ok(self.create(recipe, revision, asset))["id"])["status"], "complete")

    # ── keeping and letting go ──
    def age(self, *extraction_ids):
        with database(write=True) as conn:
            conn.executemany("UPDATE extraction_jobs SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", [(i,) for i in extraction_ids])

    def gone_everywhere(self, extraction_id, recipe):
        """Every route says that an extraction is not there."""
        for path in ("", "/pages", "/pages/1/picture", "/text", "/manifest"):
            self.refused(self.ana.get(f"/api/extractions/{extraction_id}{path}"), 404, "extraction_not_found")
        for path in ("/cancel", "/delete"):
            self.refused(self.ana.post(f"/api/extractions/{extraction_id}{path}", json={"operation_id": new_id()}), 404, "extraction_not_found")
        self.assertNotIn(extraction_id, [item["id"] for item in self.ok(self.ana.get(f"/api/recipes/{recipe}/extractions"))["items"]])

    def test_an_expired_result_is_gone_before_and_after_clean_up_and_no_old_request_brings_it_back(self):
        recipe = self.pdf_pattern()
        revision, asset = self.source(recipe)
        made_by, cancelled_by = new_id(), new_id()
        done = self.wait(self.ok(self.create(recipe, revision, asset, made_by))["id"])
        self.ok(self.ana.post(f"/api/extractions/{done['id']}/cancel", json={"operation_id": cancelled_by}))   # finished: stays as it is
        self.assertGreater(done["expires_at"], done["finished_at"])
        self.ok(self.ana.get(f"/api/extractions/{done['id']}/pages"))   # its checked manifest is now kept in memory
        result = self.rows("SELECT result_sha256 FROM extraction_jobs WHERE id=?", done["id"])[0][0]
        self.assertIn(result, service._parsed)
        other = self.wait(self.ok(self.create(recipe, revision, asset))["id"])
        deleted_by = new_id()
        self.ok(self.ana.post(f"/api/extractions/{other['id']}/delete", json={"operation_id": deleted_by}))

        self.age(done["id"])   # 30 days later, before anything was cleaned up
        self.gone_everywhere(done["id"], recipe)   # the kept manifest too
        self.refused(self.create(recipe, revision, asset, made_by), 410, "extraction_gone")
        self.refused(self.ana.post(f"/api/extractions/{done['id']}/cancel", json={"operation_id": cancelled_by}), 410, "extraction_gone")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?", recipe)[0][0], 1)

        service.expire()
        self.assertFalse(revisions.blob_path(result).exists())
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?", recipe)[0][0], 0)
        self.gone_everywhere(done["id"], recipe)
        # The record of each request stays until the account goes: none of them starts anything again.
        self.refused(self.create(recipe, revision, asset, made_by), 410, "extraction_gone")
        self.refused(self.ana.post(f"/api/extractions/{done['id']}/cancel", json={"operation_id": cancelled_by}), 410, "extraction_gone")
        self.assertEqual(self.ok(self.ana.post(f"/api/extractions/{other['id']}/delete", json={"operation_id": deleted_by})), {"deleted": True})
        self.refused(self.create(recipe, revision, asset, deleted_by), 409, "operation_reused")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE recipe_id=?", recipe)[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_requests WHERE operation_id IN (?,?,?)", made_by, cancelled_by, deleted_by)[0][0], 3)
        fresh = self.wait(self.ok(self.create(recipe, revision, asset))["id"])   # a new request may
        self.assertEqual(fresh["status"], "complete")

    def test_a_running_extraction_is_stopped_in_its_own_process_and_the_worker_goes_on(self):
        text = "".join(f"Row {n}: knit {n % 7}, purl {n % 5}.\n" for n in range(28_000))   # under the 1 MB of a text pattern
        recipe = self.text_pattern(text)
        revision, asset = self.source(recipe, "text")
        project = self.project(self.pdf_pattern())
        made = self.ok(self.create(recipe, revision, asset))
        for _ in range(200):
            if made["id"] in service.running_child:
                break
            time.sleep(0.01)
        pid = service.running_child[made["id"]]
        started = time.monotonic()
        self.assertEqual(self.count(project["id"]).status_code, 200)   # the web process is not busy with it
        self.assertLess(time.monotonic() - started, 1.5)
        self.ok(self.ana.post(f"/api/extractions/{made['id']}/cancel", json={"operation_id": new_id()}))
        done = self.wait(made["id"], until=("cancelled", "complete", "partial"))
        self.assertEqual((done["status"], done["has_result"]), ("cancelled", False))
        self.assertFalse(self.alive(pid))
        small = self.wait(self.ok(self.create(*self.small_text()))["id"])
        self.assertEqual(small["status"], "complete")

    def small_text(self):
        recipe = self.text_pattern("Row 1: knit.\n")
        revision, asset = self.source(recipe, "text")
        return recipe, revision, asset

    def test_cancel_and_timeout_end_the_process_in_its_python_work(self):
        """No PDF tool runs for a text: a stop that comes after its layout ends the process in validation or encoding."""
        with tempfile.TemporaryDirectory() as folder:
            data = "".join(f"Row {n}: knit {n % 7}, purl {n % 5}.\n" for n in range(140_000)).encode()
            self.assertLess(len(data), manifest.MOST_TEXT_BYTES)
            source = Path(folder) / "source"
            source.write_bytes(data)
            identity = manifest.identity({"id": "invented", "created_at": "2026-12-18T00:00:00+00:00", "kind": "text", "recipe_id": "r", "revision_id": "v",
                                          "revision_number": 1, "asset_id": "a", "role": "source", "filename": "invented.txt", "media_type": "text/plain",
                                          "source_sha256": hashlib.sha256(data).hexdigest(), "source_size": len(data)})
            request = {"mode": "extract", "identity": identity, "source": str(source), "seconds": 60}
            laid_out = threading.Event()
            started = time.monotonic()
            said, result = service._child(request, laid_out.is_set, 60, lambda done, total: laid_out.set(), "invented")
            self.assertEqual((said, result), ({"failure": "cancelled"}, None))
            self.assertTrue(laid_out.is_set())
            self.assertLess(time.monotonic() - started, 30)
            said, result = service._child(request, lambda: False, 0.5, None, "invented-2")
            self.assertEqual((said, result), ({"failure": "timeout"}, None))
            self.assertEqual(service.running_child, {})
            self.assertEqual(self.children(), [])
            said, result = service._child(request, lambda: False, 60)   # the same work, not stopped, is done within its limits
            try:
                self.assertEqual(said["status"], "complete")
                self.assertEqual(said["counts"]["lines"], 140_000)
            finally:
                if result:
                    __import__("shutil").rmtree(result, ignore_errors=True)

    @staticmethod
    def folders():
        return sorted(path.name for path in Path(tempfile.gettempdir()).glob("extraction-*"))

    def test_the_folders_of_the_extraction_processes_do_not_stay(self):
        before = self.folders()
        recipe = self.text_pattern("Row 1: knit.\n")
        revision, asset = self.source(recipe, "text")
        made = [self.wait(self.ok(self.create(recipe, revision, asset))["id"]) for _ in range(3)]   # each checked before it is stored
        for item in made * 2:
            service._parsed.clear()   # each read checks the stored result anew
            self.ok(self.ana.get(f"/api/extractions/{item['id']}/pages"))
        self.assertEqual(self.folders(), before)

        with tempfile.TemporaryDirectory() as folder:
            data = b"Row 1: knit.\n"
            source = Path(folder) / "source"
            source.write_bytes(data)
            identity = manifest.identity({"id": "invented", "created_at": "2026-12-18T00:00:00+00:00", "kind": "text", "recipe_id": "r", "revision_id": "v",
                                          "revision_number": 1, "asset_id": "a", "role": "source", "filename": "invented.txt", "media_type": "text/plain",
                                          "source_sha256": hashlib.sha256(data).hexdigest(), "source_size": len(data)})
            request = {"mode": "extract", "identity": identity, "source": str(source), "seconds": 60}
            said, result = service._child(request, lambda: False, 60)   # a finished extraction: its caller owns the folder
            try:
                self.assertTrue((result / "result.json").is_file())
                checked, none = service._child({"mode": "check", "manifest": str(result / "result.json"), "sha256": said["result"], "size": said["size"],
                                                "identity": identity, "seconds": 60}, lambda: False, 60)
                self.assertEqual((checked["result"], none), (said["result"], None))
                self.assertTrue((result / "result.json").is_file())   # still there for its caller
            finally:
                __import__("shutil").rmtree(result, ignore_errors=True)
            self.assertEqual(self.folders(), before)
            for stop, seconds, failure in ((lambda: True, 60, "cancelled"), (lambda: False, 0, "timeout")):
                self.assertEqual(service._child(request, stop, seconds), ({"failure": failure}, None))
            changed = {**request, "identity": {**identity, "source": {**identity["source"], "sha256": "0" * 64}}}
            self.assertEqual(service._child(changed, lambda: False, 60), ({"failure": "asset_changed"}, None))
            self.assertEqual(service._child({"mode": "check", "manifest": str(Path(folder) / "none"), "sha256": "0" * 64, "size": 1,
                                             "identity": identity, "seconds": 60}, lambda: False, 60), ({"failure": "asset_missing"}, None))
        self.assertEqual(self.folders(), before)

    def test_a_backup_holds_only_results_that_are_still_kept(self):
        recipe, revision, asset, done = self.extracted()
        kept = self.wait(self.ok(self.create(recipe, revision, asset))["id"])
        old, new = (self.rows("SELECT result_sha256 FROM extraction_jobs WHERE id=?", item["id"])[0][0] for item in (done, kept))
        self.assertNotEqual(old, new)
        self.age(done["id"])
        run = backups._begin("manual", None)
        self.assertEqual(backups._run(run), "succeeded")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "restored"
            restore.restore(backups.FOLDER / run["file_name"], target)
            with closing(sqlite3.connect(target / "recipes.db")) as conn:
                self.assertEqual([row[0] for row in conn.execute("SELECT id FROM extraction_jobs WHERE recipe_id=?", (recipe,))], [kept["id"]])
                self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM extraction_requests WHERE extraction_id=?", (done["id"],)).fetchone()[0], 1)
            self.assertFalse((target / "revisions" / "blobs" / old[:2] / old).exists())
            self.assertTrue((target / "revisions" / "blobs" / new[:2] / new).exists())
        self.assertTrue(revisions.blob_path(old).exists())   # the library itself cleans up on its own time

    def test_deleting_an_account_forgets_its_requests(self):
        eve, user = self.member("eve")
        recipe = self.pdf_pattern(client=eve)
        revision, asset = self.source(recipe, client=eve)
        self.wait(self.ok(self.create(recipe, revision, asset, client=eve))["id"], client=eve)
        self.ok(eve.delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_jobs WHERE owner_id=?", user)[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_requests WHERE user_id=?", user)[0][0], 1)
        self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{user}"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM extraction_requests WHERE user_id=?", user)[0][0], 0)

    def test_a_backup_keeps_results_and_a_restored_copy_starts_nothing(self):
        recipe, revision, asset, done = self.extracted()
        result = self.rows("SELECT result_sha256 FROM extraction_jobs WHERE id=?", done["id"])[0][0]
        with database() as conn:
            self.assertEqual(archive.references(conn)[f"revisions/blobs/{result[:2]}/{result}"], result)
        service._paused.set()
        waiting = self.ok(self.create(recipe, revision, asset))
        run = backups._begin("manual", None)
        self.assertEqual(backups._run(run), "succeeded")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "restored"
            restore.restore(backups.FOLDER / run["file_name"], target)
            with closing(sqlite3.connect(target / "recipes.db")) as conn:
                states = dict(conn.execute("SELECT id, status FROM extraction_jobs WHERE id IN (?,?)", (done["id"], waiting["id"])).fetchall())
            self.assertEqual(states, {done["id"]: "complete", waiting["id"]: "interrupted"})
            self.assertEqual(hashlib.sha256((target / "revisions" / "blobs" / result[:2] / result).read_bytes()).hexdigest(), result)
        self.assertEqual(self.ok(self.ana.get(f"/api/extractions/{waiting['id']}"))["status"], "queued")   # the library itself goes on
        self.ok(self.ana.post(f"/api/extractions/{waiting['id']}/cancel", json={"operation_id": new_id()}))
        service._paused.clear()


if __name__ == "__main__":
    unittest.main()
