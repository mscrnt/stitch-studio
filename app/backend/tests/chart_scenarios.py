"""Charts through the API (ADR-033, ST-101D1), run by test_charts.py in a fresh process with disposable storage.
Invented charts, patterns and accounts only."""
import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock

import chart_fixtures as F
import chart_review as R
import native_fixtures as nf
from app.backups import restore, service as backups
from app.charts import document, service
from app.core.database import database
from app.core.paths import DB_PATH
from app.native import service as native
from app.projects import revisions
from fastapi.testclient import TestClient
from app.main import app
from project_scenarios import PASSWORD, Household, new_id

PDF = "application/pdf"
SECOND = ["ABCA", "CABB", "BCAA"]   # a second, smaller chart on the same page
SECOND_REGION = [390, 198, 474, 250]
UNTOUCHED = ("project_sessions", "project_counters", "project_counter_events", "recipe_text_versions", "pattern_originals")


def _second(c):
    for r, line in enumerate(SECOND):
        for col, key in enumerate(line):
            F._rgb(c, F.PALETTE_A[key][1])
            c.setStrokeColorRGB(0.25, 0.25, 0.25)
            c.setLineWidth(0.5)
            c.rect(400 + col * 16, 842 - 200 - (r + 1) * 16, 16, 16, fill=1, stroke=1)


DATA, META = F.colourwork(F.GRID_A, F.PALETTE_A, 24, 120, 200, extra=_second)
FIRST_REGION, LEGEND = META["region"], META["legend_region"]


class Charts(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guest = TestClient(app)

    def runTest(self):
        pass

    def setUp(self):
        for worker in (service, native):
            worker._paused.clear()
            worker.wake()

    # ── helpers ──
    def chart_pattern(self, client=None, text=None):
        """A pattern whose PDF has two charts on page 1 (and, if given, written text), saved as a version."""
        client = client or self.ana
        recipe = self.pattern(("charts.pdf", DATA, PDF), title=f"Invented charts {new_id()[:6]}", client=client)
        if text:
            self.ok(client.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": text}))
        revision = self.ok(client.post(f"/api/recipes/{recipe}/revisions"))["id"]
        return recipe, revision, self.source(recipe, revision, client)

    def source(self, recipe, revision, client=None):
        items = self.ok((client or self.ana).get(f"/api/recipes/{recipe}/revisions/{revision}/chart-sources"))["items"]
        return next(item["id"] for item in items if item["role"] == "pdf")

    def create(self, recipe, revision, asset, region=FIRST_REGION, legend=LEGEND, op=None, client=None, page=1, kind="auto"):
        return (client or self.ana).post(f"/api/recipes/{recipe}/chart-drafts", json={
            "operation_id": op or new_id(), "revision_id": revision, "asset_id": asset,
            "selection": {"page": page, "region": region, "legend_region": legend, "kind": kind}})

    def wait(self, draft_id, client=None):
        for _ in range(800):
            seen = self.ok((client or self.ana).get(f"/api/chart-drafts/{draft_id}"))
            if seen["status"] not in ("queued", "running"):
                return seen
            time.sleep(0.025)
        self.fail(f"still {seen['status']}")

    def drafted(self, recipe, revision, asset, client=None, **more):
        return self.wait(self.ok(self.create(recipe, revision, asset, client=client, **more))["id"], client)

    def document(self, draft_id, client=None):
        return self.ok((client or self.ana).get(f"/api/chart-drafts/{draft_id}/document"))["document"]

    def reviewed(self, draft, title="Chart A", client=None):
        return R.complete(self.document(draft["id"], client)["detection"], F.PALETTE_A, title=title)

    def save(self, draft, review, op=None, client=None):
        return (client or self.ana).post(f"/api/chart-drafts/{draft['id']}/save", json={
            "operation_id": op or new_id(), "base_version": draft["version"], "base_sha256": draft["document_sha256"], "review": review})

    def approve(self, draft, op=None, client=None, **more):
        return (client or self.ana).post(f"/api/chart-drafts/{draft['id']}/approve", json={
            "operation_id": op or new_id(), "version": draft["version"], "document_sha256": draft["document_sha256"],
            "source_revision_id": draft["revision_id"], "file_sha256": draft["file_sha256"], "source_reviewed": True, **more})

    def approved(self, recipe, revision, second=False, client=None, title=None):
        """Read, review and approve the first (or second) chart of this version. Returns (draft, new revision)."""
        region, named = (SECOND_REGION, "Chart B") if second else (FIRST_REGION, "Chart A")
        title = title or named
        draft = self.drafted(recipe, revision, self.source(recipe, revision, client), client=client, region=region)
        saved = self.ok(self.save(draft, self.reviewed(draft, title, client), client=client))
        self.assertEqual(saved["blocking"], 0)
        return saved, self.ok(self.approve(saved, client=client))["revision"]

    def written(self, recipe, revision_id, client=None):
        """Read the text of this version and approve it as a written pattern. Returns the new revision."""
        client = client or self.ana
        listed = self.ok(client.get(f"/api/recipes/{recipe}/extraction-sources"))["revisions"]
        asset = next(item for item in next(r for r in listed if r["id"] == revision_id)["files"] if item["kind"] == "text")
        made = self.ok(client.post(f"/api/recipes/{recipe}/extractions", json={"operation_id": new_id(), "revision_id": revision_id, "asset_id": asset["asset_id"]}))
        for _ in range(400):
            seen = self.ok(client.get(f"/api/extractions/{made['id']}"))
            if seen["status"] not in ("queued", "running"):
                break
            time.sleep(0.025)
        self.assertEqual(seen["status"], "complete")
        draft = self.ok(client.post(f"/api/recipes/{recipe}/native-drafts", json={"operation_id": new_id(), "extraction_id": seen["id"], "craft": "crochet",
                                                                                   "language": "en", "terminology": "unknown"}))
        for _ in range(400):
            draft = self.ok(client.get(f"/api/native-drafts/{draft['id']}"))
            if draft["status"] not in ("queued", "running"):
                break
            time.sleep(0.025)
        return self.ok(client.post(f"/api/native-drafts/{draft['id']}/approve", json={
            "operation_id": new_id(), "version": draft["version"], "document_sha256": draft["document_sha256"], "source_revision_id": draft["revision_id"],
            "manifest_sha256": draft["manifest_sha256"], "source_reviewed": True}))["revision"]

    def charts(self, recipe, revision, client=None):
        return self.ok((client or self.ana).get(f"/api/recipes/{recipe}/revisions/{revision}/charts"))["items"]

    def member(self, prefix):
        name = f"{prefix}{new_id()[:6]}"
        self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))
        return self.sign_in("/api/auth/login", name), self.rows("SELECT id FROM users WHERE username=?", name)[0][0]

    def snapshot(self):
        with closing(sqlite3.connect(DB_PATH)) as conn:
            return {table: conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in UNTOUCHED}

    def gone_everywhere(self, draft_id, client=None):
        for path in ("", "/document", "/versions", "/preview", "/download", "/page"):
            self.refused((client or self.ana).get(f"/api/chart-drafts/{draft_id}{path}"), 404, "chart_draft_not_found")

    # ── the owner's chart, from source to approval ──
    def test_a_region_is_read_reviewed_and_approved_into_a_new_revision(self):
        recipe, revision, asset = self.chart_pattern()
        before = self.snapshot()
        listed = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions/{revision}/chart-sources"))
        self.assertEqual(({item["role"] for item in listed["items"]}, listed["charts"]), ({"pdf", "source"}, 0))   # never the stored page pictures
        page = self.ana.get(f"/api/recipes/{recipe}/revisions/{revision}/chart-sources/{asset}/page", params={"page": 1})
        self.assertEqual((page.status_code, page.content[:4]), (200, b"\x89PNG"))
        about = json.loads(page.headers["X-Chart-About"])
        self.assertEqual(about["pages"], 1)
        self.refused(self.ana.get(f"/api/recipes/{recipe}/revisions/{revision}/chart-sources/{asset}/page", params={"page": 2}), 404, "page_not_found")
        draft = self.drafted(recipe, revision, asset)
        self.assertEqual((draft["status"], draft["version"]), ("open", 1))
        self.assertGreater(draft["blocking"], 0)   # nothing is assumed
        doc = self.document(draft["id"])
        self.assertEqual(R.letters(doc["detection"], F.PALETTE_A), F.GRID_A)
        self.assertEqual(doc["detection"]["source"]["file_sha256"], draft["file_sha256"])
        self.assertEqual(self.ana.get(f"/api/chart-drafts/{draft['id']}/preview").content[:4], b"\x89PNG")
        self.assertEqual(self.ana.get(f"/api/chart-drafts/{draft['id']}/page").content[:4], b"\x89PNG")
        self.refused(self.approve(draft), 409, "not_approvable")
        saved = self.ok(self.save(draft, self.reviewed(draft)))
        self.assertEqual((saved["version"], saved["saved_version"], saved["blocking"]), (2, 2, 0))
        self.refused(self.approve(saved, source_reviewed=False), 400, "source_not_reviewed")
        self.refused(self.approve(saved, file_sha256="0" * 64), 409, "stale_draft")
        operation = new_id()
        made = self.ok(self.approve(saved, op=operation))
        again = self.ok(self.approve(saved, op=operation))
        self.assertEqual(made["revision"]["id"], again["revision"]["id"])
        self.assertEqual((made["draft"]["status"], made["revision"]["source_number"]), ("approved", 1))
        new = made["revision"]["id"]
        [chart] = self.charts(recipe, new)
        self.assertEqual((chart["title"], chart["carried"], chart["source_kind"], chart["page"], chart["file_sha256"]),
                         ("Chart A", False, "pdf_vector", 1, draft["file_sha256"]))
        opened = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions/{new}/charts/0"))
        stored = self.ana.get(f"/api/chart-drafts/{draft['id']}/download").content
        self.assertEqual(json.loads(stored), opened["document"])   # exactly what was approved, nothing read again
        self.assertEqual(self.ana.get(f"/api/recipes/{recipe}/revisions/{new}/charts/0/download").content, stored)
        self.assertEqual(self.ana.get(f"/api/recipes/{recipe}/revisions/{new}/charts/0/preview").content[:4], b"\x89PNG")
        self.refused(self.ana.get(f"/api/recipes/{recipe}/revisions/{new}/charts/1"), 404, "chart_not_found")
        self.assertEqual(self.charts(recipe, revision), [])   # the version it was read from is unchanged
        by_id = {item["id"]: item for item in self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))["revisions"]}
        self.assertEqual((by_id[new]["charts"], by_id[revision]["charts"]), (1, 0))
        self.assertEqual({a[0] for a in self.rows("SELECT sha256 FROM pattern_revision_assets WHERE revision_id=?", new)},
                         {a[0] for a in self.rows("SELECT sha256 FROM pattern_revision_assets WHERE revision_id=?", revision)})
        self.refused(self.save(saved, self.reviewed(draft)), 409, "draft_approved")
        # The same reviewed chart of the same version is the same revision; on the new version it is already there.
        same = self.ok(self.save(self.drafted(recipe, revision, asset), self.reviewed(draft)))
        self.assertEqual(self.ok(self.approve(same))["revision"]["id"], new)
        there = self.drafted(recipe, new, self.source(recipe, new))
        there = self.ok(self.save(there, self.reviewed(there)))
        self.refused(self.approve(there), 409, "chart_already_there")
        self.assertEqual(self.snapshot(), before)   # no project, count, text or file of the pattern changes

    def test_repeats_answer_the_same_and_stale_or_reused_requests_are_refused(self):
        recipe, revision, asset = self.chart_pattern()
        operation = new_id()
        first = self.ok(self.create(recipe, revision, asset, op=operation))
        self.assertEqual(self.ok(self.create(recipe, revision, asset, op=operation))["id"], first["id"])
        self.refused(self.create(recipe, revision, asset, op=operation, region=SECOND_REGION), 409, "operation_reused")
        draft = self.wait(first["id"])
        review = self.reviewed(draft)
        saving = new_id()
        saved = self.ok(self.save(draft, review, op=saving))
        self.assertEqual(self.ok(self.save(draft, review, op=saving))["saved_version"], saved["version"])
        self.refused(self.save(draft, {**review, "notes": "other"}, op=saving), 409, "operation_reused")
        self.refused(self.save(draft, review), 409, "stale_draft")
        self.refused(self.approve(draft), 409, "stale_draft")
        self.refused(self.save(saved, {**review, "guess": True}), 400, "invalid_review")
        bad = {"page": 1, "region": [10, 10, 5, 5], "legend_region": None, "kind": "auto"}
        self.refused(self.ana.post(f"/api/recipes/{recipe}/chart-drafts", json={"operation_id": new_id(), "revision_id": revision, "asset_id": asset,
                                                                                "selection": bad}), 400, "invalid_selection")
        self.refused(self.create(recipe, revision, "0" * 32), 404, "asset_not_found")
        versions = self.ok(self.ana.get(f"/api/chart-drafts/{draft['id']}/versions"))["items"]
        self.assertEqual([(item["version"], item["origin"]) for item in versions], [(2, "edited"), (1, "extracted")])
        self.assertEqual(self.document(draft["id"])["review"], self.ok(self.ana.get(f"/api/chart-drafts/{draft['id']}/document",
                                                                                     params={"version": 2}))["document"]["review"])
        # Another region of the same file: decisions that depend on where cells are become outdated, nothing is moved.
        moved = self.ok(self.ana.post(f"/api/chart-drafts/{draft['id']}/reselect", json={
            "operation_id": new_id(), "base_version": saved["version"], "base_sha256": saved["document_sha256"],
            "selection": {"page": 1, "region": SECOND_REGION, "legend_region": LEGEND, "kind": "auto"}}))
        self.assertEqual(moved["status"], "queued")
        moved = self.wait(draft["id"])
        doc = self.document(draft["id"])
        self.assertEqual((moved["version"], doc["detection"]["grid"]["columns"], doc["detection"]["grid"]["rows"]), (3, 4, 3))
        self.assertEqual((doc["review"]["legend"], doc["review"]["rows"], doc["review"]["title"]), ([], [], "Chart A"))
        self.assertGreater(doc["review"]["outdated"], 0)
        self.assertIn("outdated_decisions", R.codes(doc, "advisory"))
        self.assertIn("grid_unconfirmed", R.codes(doc, "blocking"))
        # A page the file does not have fails and says why; choosing again from there reads.
        failed = self.drafted(recipe, revision, asset, page=2)
        self.assertEqual((failed["status"], failed["failure_code"], failed["version"]), ("failed", "page_outside", 0))
        self.ok(self.ana.post(f"/api/chart-drafts/{failed['id']}/reselect", json={
            "operation_id": new_id(), "base_version": 0, "base_sha256": None,
            "selection": {"page": 1, "region": FIRST_REGION, "legend_region": LEGEND, "kind": "raster"}}))
        read = self.wait(failed["id"])
        self.assertEqual((read["status"], read["version"]), ("open", 1))
        self.assertEqual(self.document(failed["id"])["detection"]["source"]["kind"], "pdf_raster")

    # ── nobody else ──
    def test_nobody_else_reaches_a_draft_or_an_approved_chart(self):
        recipe, revision, asset = self.chart_pattern()
        draft, approved = self.approved(recipe, revision)
        other = self.drafted(recipe, revision, asset)
        unknown = new_id()
        for client in (self.ben, self.admin):
            self.gone_everywhere(other["id"], client)
            self.gone_everywhere(unknown, client)
            for path in ("/cancel", "/delete"):
                self.refused(client.post(f"/api/chart-drafts/{other['id']}{path}", json={"operation_id": new_id()}), 404, "chart_draft_not_found")
            self.refused(self.save(other, self.reviewed(other), client=client), 404, "chart_draft_not_found")
            self.refused(self.approve(draft, client=client), 404, "chart_draft_not_found")
            for path in ("/chart-sources", f"/chart-sources/{asset}/page", "/charts", "/charts/0", "/charts/0/preview", "/charts/0/download"):
                self.refused(client.get(f"/api/recipes/{recipe}/revisions/{approved['id']}{path}"), 404, "pattern_not_found")
            self.refused(client.get(f"/api/recipes/{recipe}/chart-drafts"), 404, "pattern_not_found")
            self.refused(self.create(recipe, revision, asset, client=client), 404, "pattern_not_found")
        self.gone_everywhere(unknown)
        self.assertIn(self.guest.get(f"/api/chart-drafts/{other['id']}").status_code, (401, 403))
        self.assertEqual([item["id"] for item in self.ok(self.ana.get(f"/api/recipes/{recipe}/chart-drafts"))["items"]], [other["id"], draft["id"]])

    # ── what a revision keeps: written pattern, charts, carried as their own rows ──
    def test_components_are_carried_and_a_pinned_carrier_outlives_its_sources(self):
        recipe, source, _asset = self.chart_pattern(text=nf.ROUNDS)
        first = self.written(recipe, source)
        native_of = lambda revision: self.rows("SELECT native_sha256, approved_by, approved_at FROM pattern_revision_native WHERE revision_id=?", revision)
        _draft, chart_a = self.approved(recipe, first["id"])
        _draft, chart_b = self.approved(recipe, chart_a["id"], second=True)
        self.assertEqual(native_of(chart_a["id"]), native_of(first["id"]))   # the same approver and time: nobody approved it again
        self.assertEqual(native_of(chart_b["id"]), native_of(first["id"]))
        listed = self.charts(recipe, chart_b["id"])
        self.assertEqual([(c["position"], c["title"], c["carried"]) for c in listed], [(0, "Chart A", True), (1, "Chart B", False)])
        self.assertEqual(listed[0]["approved_at"], self.charts(recipe, chart_a["id"])[0]["approved_at"])
        later = self.written(recipe, chart_b["id"])
        kept = self.charts(recipe, later["id"])
        self.assertEqual([(c["title"], c["carried"], c["sha256"]) for c in kept], [("Chart A", True, listed[0]["sha256"]), ("Chart B", True, listed[1]["sha256"])])
        self.assertNotEqual(native_of(later["id"]), native_of(first["id"]))
        by_id = {item["id"]: item for item in self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))["revisions"]}
        self.assertEqual([by_id[r]["charts"] for r in (source, first["id"], chart_a["id"], chart_b["id"], later["id"])], [0, 0, 1, 2, 2])
        self.assertEqual(by_id[chart_b["id"]]["native"]["source_number"], by_id[source]["number"])
        # The package of the carrier has both charts, byte for byte.
        package = self.ana.get(f"/api/recipes/{recipe}/export", params={"format": "zip", "revision_id": chart_b["id"]})
        self.assertEqual(package.status_code, 200, package.text[:200])
        with zipfile.ZipFile(io.BytesIO(package.content)) as kept_zip:
            manifest = json.loads(kept_zip.read("manifest.json"))
            for position in (0, 1):
                data = kept_zip.read(f"charts/chart-{position + 1}.stitch-chart.json")
                self.assertEqual(data, self.ana.get(f"/api/recipes/{recipe}/revisions/{chart_b['id']}/charts/{position}/download").content)
        self.assertIn("approved_charts", json.dumps(manifest))
        exported = self.ok(self.ana.get(f"/api/recipes/{recipe}/export", params={"format": "json", "revision_id": chart_b["id"]}))
        self.assertEqual([c["sha256"] for c in exported["charts"]], [c["sha256"] for c in listed])
        # From before version 8 somebody else's project can be pinned to the carrier alone; the pattern is deleted.
        pinned = self.project(self.pattern(client=self.ben), self.ben)["id"]
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='project_sessions'")]
            triggers = [conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0] for name in names]
            for name in names:
                conn.execute(f"DROP TRIGGER {name}")
            conn.execute("UPDATE project_sessions SET recipe_id=?, revision_id=? WHERE id=?", (recipe, chart_b["id"], pinned))
            for sql in triggers:
                conn.execute(sql)
        hashes = {row[0] for row in self.rows("SELECT chart_sha256 FROM pattern_revision_chart UNION SELECT preview_sha256 FROM pattern_revision_chart "
                                              "UNION SELECT native_sha256 FROM pattern_revision_native")}
        carried_native = native_of(chart_b["id"])
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        left = [row[0] for row in self.rows("SELECT id FROM pattern_revisions WHERE recipe_id=?", recipe)]
        self.assertEqual(left, [chart_b["id"]])   # nothing it was made from is needed
        self.assertEqual((native_of(chart_b["id"]), len(carried_native)), (carried_native, 1))
        carried = self.rows("SELECT chart_sha256, preview_sha256 FROM pattern_revision_chart WHERE revision_id=? ORDER BY position", chart_b["id"])
        self.assertEqual([row[0] for row in carried], [c["sha256"] for c in listed])
        for row in carried:
            self.assertTrue(all(revisions.blob_path(sha).exists() for sha in row))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM chart_drafts WHERE recipe_id=?", recipe)[0][0], 0)
        self.ok(self.ben.get(f"/api/projects/{pinned}"))
        self.ok(self.ben.delete(f"/api/projects/{pinned}"))   # the last pin takes the rest with it
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revisions WHERE recipe_id=?", recipe)[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revision_chart WHERE revision_id=?", chart_b["id"])[0][0], 0)
        still = {row[0] for row in self.rows("SELECT chart_sha256 FROM pattern_revision_chart UNION SELECT preview_sha256 FROM pattern_revision_chart "
                                             "UNION SELECT native_sha256 FROM pattern_revision_native")}
        for sha in hashes - still:
            self.assertFalse(revisions.blob_path(sha).exists(), sha)

    # ── the worker: cancelling, late results, failures, restarts ──
    def test_cancelling_or_deleting_wins_over_a_late_result(self):
        recipe, revision, asset = self.chart_pattern()
        release, running, finished = threading.Event(), threading.Event(), threading.Event()
        real = service._publish

        def slow(*args):
            running.set()
            release.wait(10)
            try:
                return real(*args)
            finally:
                finished.set()
        with mock.patch.object(service, "_publish", slow):
            late = self.ok(self.create(recipe, revision, asset))
            running.wait(10)
            self.ok(self.ana.post(f"/api/chart-drafts/{late['id']}/cancel", json={"operation_id": new_id()}))
            release.set()
            done = self.wait(late["id"])
        self.assertEqual((done["status"], done["version"]), ("cancelled", 0))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM chart_draft_versions WHERE draft_id=?", late["id"])[0][0], 0)
        # The pattern deleted while its chart is read: the result arrives to nothing and its files go.
        gone, _revision, gone_asset = self.chart_pattern()
        for event in (release, running, finished):
            event.clear()
        blobs = set(p.name for p in revisions.blob_path("0" * 64).parent.parent.glob("*/*"))
        with mock.patch.object(service, "_publish", slow):
            orphan = self.ok(self.create(gone, _revision, gone_asset))
            running.wait(10)
            self.ok(self.ana.delete(f"/api/recipes/{gone}"))
            release.set()
            self.assertTrue(finished.wait(10))
        self.gone_everywhere(orphan["id"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM chart_draft_versions WHERE draft_id=?", orphan["id"])[0][0], 0)
        self.assertLessEqual(set(p.name for p in revisions.blob_path("0" * 64).parent.parent.glob("*/*")), blobs)
        service._paused.set()
        waiting = self.ok(self.create(recipe, revision, asset))
        self.assertEqual(self.ok(self.ana.post(f"/api/chart-drafts/{waiting['id']}/cancel", json={"operation_id": new_id()}))["status"], "cancelled")
        deleted = self.ok(self.create(recipe, revision, asset))
        removal = new_id()
        self.assertEqual(self.ok(self.ana.post(f"/api/chart-drafts/{deleted['id']}/delete", json={"operation_id": removal})), {"deleted": True})
        self.assertEqual(self.ok(self.ana.post(f"/api/chart-drafts/{deleted['id']}/delete", json={"operation_id": removal})), {"deleted": True})
        service._paused.clear()
        service.wake()
        self.gone_everywhere(deleted["id"])
        self.assertEqual(self.drafted(recipe, revision, asset)["status"], "open")

    def test_a_failure_says_why_and_a_restart_never_starts_anything_by_itself(self):
        recipe, revision, asset = self.chart_pattern()
        with mock.patch.object(service, "EXTRACT_SECONDS", 0):
            failed = self.drafted(recipe, revision, asset)
        self.assertEqual((failed["status"], failed["failure_code"]), ("failed", "timeout"))
        self.assertEqual(self.drafted(recipe, revision, asset, region=[20, 20, 60, 60], legend=None)["failure_code"], "no_lattice")
        service._paused.set()
        waiting = self.ok(self.create(recipe, revision, asset))
        service.recover()   # as at a start
        self.assertEqual(self.ok(self.ana.get(f"/api/chart-drafts/{waiting['id']}"))["status"], "interrupted")
        service._paused.clear()
        service.wake()
        time.sleep(0.3)
        seen = self.ok(self.ana.get(f"/api/chart-drafts/{waiting['id']}"))
        self.assertEqual(seen["status"], "interrupted")
        self.refused(self.save(seen, document.empty_review()), 409, "draft_not_open")
        again = self.ok(self.ana.post(f"/api/chart-drafts/{waiting['id']}/reselect", json={
            "operation_id": new_id(), "base_version": 0, "base_sha256": None,
            "selection": {"page": 1, "region": FIRST_REGION, "legend_region": LEGEND, "kind": "auto"}}))
        self.assertEqual(again["status"], "queued")   # only the owner starts it again
        self.assertEqual(self.wait(waiting["id"])["status"], "open")

    def test_limits_hold(self):
        recipe, revision, asset = self.chart_pattern()
        service._paused.set()
        try:
            for _ in range(service.MOST_OPEN_EACH):
                self.ok(self.create(recipe, revision, asset))
            self.refused(self.create(recipe, revision, asset), 429, "charts_busy")
        finally:
            for item in self.ok(self.ana.get(f"/api/recipes/{recipe}/chart-drafts"))["items"]:
                self.ok(self.ana.post(f"/api/chart-drafts/{item['id']}/cancel", json={"operation_id": new_id()}))
            service._paused.clear()
            service.wake()
        _draft, approved = self.approved(recipe, revision)
        second = self.drafted(recipe, approved["id"], self.source(recipe, approved["id"]), region=SECOND_REGION)
        second = self.ok(self.save(second, self.reviewed(second, "Chart B")))
        with mock.patch.object(service, "MOST_CHARTS", 1):
            self.refused(self.approve(second), 409, "too_many_charts")
        self.ok(self.approve(second))

    # ── backups, and what goes with an account ──
    def test_a_backup_keeps_drafts_and_charts_and_a_restored_copy_starts_nothing(self):
        recipe, revision, asset = self.chart_pattern()
        draft, approved = self.approved(recipe, revision)
        kept = self.drafted(recipe, revision, asset)
        expired = self.drafted(recipe, revision, asset)
        with database(write=True) as conn:
            conn.execute("UPDATE chart_drafts SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?", (expired["id"],))
        service._paused.set()
        waiting = self.ok(self.create(recipe, revision, asset))
        run = backups._begin("manual", None)
        self.assertEqual(backups._run(run), "succeeded")
        chart = self.rows("SELECT chart_sha256, preview_sha256 FROM pattern_revision_chart WHERE revision_id=?", approved["id"])[0]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "restored"
            restore.restore(backups.FOLDER / run["file_name"], target)
            with closing(sqlite3.connect(target / "recipes.db")) as conn:
                states = dict(conn.execute("SELECT id, status FROM chart_drafts WHERE recipe_id=?", (recipe,)).fetchall())
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM pattern_revision_chart WHERE revision_id=?", (approved["id"],)).fetchone()[0], 1)
            self.assertEqual(states, {draft["id"]: "approved", kept["id"]: "open", waiting["id"]: "interrupted"})
            for digest in (*chart, kept["document_sha256"]):
                self.assertTrue((target / "revisions" / "blobs" / digest[:2] / digest).exists(), digest)
        self.ok(self.ana.post(f"/api/chart-drafts/{waiting['id']}/cancel", json={"operation_id": new_id()}))
        service._paused.clear()

    def test_deleting_the_pattern_then_the_account_takes_drafts_charts_and_requests(self):
        eve, user = self.member("eve")
        recipe, revision, asset = self.chart_pattern(eve)
        _draft, approved = self.approved(recipe, revision, client=eve, title=f"Eve {new_id()[:6]}")   # its own bytes, used nowhere else
        open_draft = self.drafted(recipe, revision, asset, client=eve)
        chart = self.rows("SELECT chart_sha256 FROM pattern_revision_chart WHERE revision_id=?", approved["id"])[0][0]
        documents = [row[0] for row in self.rows("SELECT document_sha256 FROM chart_draft_versions WHERE draft_id=?", open_draft["id"])]
        self.assertGreaterEqual(self.rows("SELECT COUNT(*) FROM chart_requests WHERE user_id=?", user)[0][0], 3)
        self.ok(eve.delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM chart_drafts WHERE owner_id=?", user)[0][0], 0)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM pattern_revision_chart WHERE revision_id=?", approved["id"])[0][0], 0)
        self.assertFalse(revisions.blob_path(chart).exists())
        for digest in documents:   # gone, unless another draft has the very same bytes
            used = self.rows("SELECT COUNT(*) FROM chart_draft_versions WHERE document_sha256=? OR preview_sha256=?", digest, digest)[0][0]
            self.assertEqual(revisions.blob_path(digest).exists(), bool(used), digest)
        self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
        self.assertIn(eve.get(f"/api/chart-drafts/{open_draft['id']}").status_code, (401, 403))
        self.ok(self.admin.delete(f"/api/admin/users/{user}"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM chart_requests WHERE user_id=?", user)[0][0], 0)   # only ids and outcomes, until now

    def test_the_child_folders_do_not_stay(self):
        before = sorted(Path(tempfile.gettempdir()).glob("*"))
        recipe, revision, asset = self.chart_pattern()
        draft = self.drafted(recipe, revision, asset)
        self.ok(self.save(draft, self.reviewed(draft)))
        self.ana.get(f"/api/recipes/{recipe}/revisions/{revision}/chart-sources/{asset}/page")
        self.assertEqual([p for p in sorted(Path(tempfile.gettempdir()).glob("*")) if p not in before and p.is_dir()], [])


if __name__ == "__main__":
    unittest.main()
