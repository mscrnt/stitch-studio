"""Reading approved written patterns in projects (ADR-031, ST-101C1), run by test_reading.py in a fresh process with
disposable storage. Invented patterns and accounts only."""
import hashlib
import json
import unittest

import native_fixtures as nf
from app.core.database import database
from fastapi.testclient import TestClient
from app.main import app
import native_scenarios
from project_scenarios import Household, new_id


class Reading(Household):
    # The helpers of the written-draft scenarios, without their tests.
    for _name in ("setUp", "text_pattern", "extracted", "create", "wait", "drafted", "document", "save", "approve", "resolved"):
        locals()[_name] = getattr(native_scenarios.Native, _name)

    # ── helpers ──
    def approved_project(self, client=None):
        """A project pinned to a version with an approved written pattern, and one pinned to the version it was read from."""
        client = client or self.ana
        recipe, source_revision, _extraction, draft = self.drafted(client=client, terminology="us")
        saved = self.ok(self.save(draft, self.resolved(draft), client=client))
        approved = self.ok(self.approve(saved, client=client))["revision"]
        project = self.ok(client.post("/api/projects", json={"recipe_id": recipe, "revision_id": approved["id"], "creation_key": new_id()}))
        older = self.ok(client.post("/api/projects", json={"recipe_id": recipe, "revision_id": source_revision, "creation_key": new_id()}))
        return recipe, project, older

    def written(self, project, client=None):
        native = project["revision"]["native"]
        data = (client or self.ana).get(f"/api/projects/{project['id']}/assets/{native['file']['id']}")
        self.assertEqual(data.status_code, 200, data.text)
        return json.loads(data.content)

    @staticmethod
    def steps(doc, kind=None):
        return [item for section in doc["sections"] for item in section["items"] if item["type"] in ("setup", "row", "ref", "prose") and kind in (None, item["type"])]

    def place(self, project, node, **more):
        return {"v": 1, "document": project["revision"]["native"]["sha256"], "size": 0, "node": node, "range": 0, "repeats": [], **more}

    def position(self, project, base, **values):
        return self.ana.put(f"/api/projects/{project['id']}/position", json={"base_revision": base, **values})

    def record(self, project, kind, record_id, base, values, client=None):
        return (client or self.ana).post(f"/api/projects/{project['id']}/records", json={"op_id": new_id(), "kind": kind, "id": record_id,
                                                                                         "base_version": base, "set": values})

    def counted(self, project_id):
        with database() as conn:
            return (conn.execute("SELECT counter_revision FROM project_sessions WHERE id=?", (project_id,)).fetchone()[0],
                    conn.execute("SELECT COUNT(*) FROM project_counter_events WHERE project_id=?", (project_id,)).fetchone()[0],
                    conn.execute("SELECT COUNT(*) FROM project_work WHERE project_id=?", (project_id,)).fetchone()[0],
                    conn.execute("SELECT COUNT(*) FROM project_parts WHERE project_id=? AND done=1", (project_id,)).fetchone()[0])

    # ── scenarios ──
    def test_a_project_reads_the_written_pattern_of_its_own_version_only(self):
        _recipe, project, older = self.approved_project()
        native = project["revision"]["native"]
        self.assertEqual((native["schema"], native["version"], native["file"]["id"]), ("stitch-native", 1, "native-" + native["sha256"]))
        [text] = [item["original"] for item in project["revision"]["sources"] if item["source"] == "text"]
        self.assertEqual(native["source"], {"file": text, "role": "text", "sha256": text["sha256"], "previews": False})
        self.assertIsNone(older["revision"]["native"])
        address = f"/api/projects/{project['id']}/assets/{native['file']['id']}"
        answer = self.ana.get(address)
        self.assertEqual((hashlib.sha256(answer.content).hexdigest(), len(answer.content)), (native["sha256"], native["size"]))
        self.assertEqual(answer.headers["cache-control"], "private, no-cache")
        self.assertEqual(self.ana.get(address, headers={"If-None-Match": answer.headers["etag"]}).status_code, 304)
        # Nobody else, also not with the right ETag, and not through another project or another hash.
        self.refused(self.ben.get(address, headers={"If-None-Match": answer.headers["etag"]}), 404, "project_not_found")
        self.refused(self.admin.get(address), 404, "project_not_found")
        self.assertEqual(TestClient(app).get(address).status_code, 401)
        self.refused(self.ana.get(f"/api/projects/{older['id']}/assets/{native['file']['id']}"), 404, "asset_not_found")
        self.refused(self.ana.get(f"/api/projects/{project['id']}/assets/native-{'0' * 64}"), 404, "asset_not_found")
        self.refused(self.ana.get(f"/api/projects/{project['id']}/assets/native-{text['sha256']}"), 404, "asset_not_found")

    def test_reading_places_are_checked_and_one_value(self):
        _recipe, project, older = self.approved_project()
        doc = self.written(project)
        before = self.counted(project["id"])
        row7 = next(item for item in self.steps(doc, "row") if item["from"] == 7)
        [group] = [c for c in row7["clauses"] if c["type"] == "repeat"]
        wanted = self.place(project, row7["id"], size=4, repeats=[{"node": group["id"], "turn": 2}])
        saved = self.ok(self.position(project, 0, native=wanted))
        self.assertEqual(saved["native"], {**wanted, "view": "native"})
        # An earlier app does not name it, and leaves it as it is.
        kept = self.ok(self.position(project, saved["revision"], source="text", page=1, section="Back"))
        self.assertEqual((kept["native"], kept["page"]), ({**wanted, "view": "native"}, 1))
        shown = self.ok(self.position(project, kept["revision"], native={**wanted, "view": "source"}))
        self.assertEqual(shown["native"]["view"], "source")
        self.refused(self.position(project, shown["revision"], native=self.place(project, "row:p9r9:9")), 400, "anchor_unknown")
        self.refused(self.position(project, shown["revision"], native={**wanted, "size": 6}), 400, "anchor_unknown")
        self.refused(self.position(project, shown["revision"], native={**wanted, "document": "a" * 64}), 400, "anchor_stale")
        self.refused(self.position(older, 0, native=self.place(project, row7["id"])), 400, "anchor_stale")   # its version has none
        self.refused(self.position(project, 0, native=wanted), 409, "stale")
        cleared = self.ok(self.position(project, shown["revision"], native=""))
        self.assertEqual(cleared["native"], "")
        self.assertEqual(self.counted(project["id"]), before, "reading changes no count, time or part")

    def test_steps_and_bookmarks_keep_one_place(self):
        _recipe, project, _older = self.approved_project()
        doc = self.written(project)
        row7 = next(item for item in self.steps(doc, "row") if item["from"] == 7)
        at = self.place(project, row7["id"], quote="[k2tog, k2] 3 times")
        cue = self.ok(self.record(project, "cue", "cue-native-1", 0, {"body": "Count the decreases", "position": 1, "native": at}))["record"]
        self.assertEqual((cue["native"], cue["source"], cue["asset"]), (at, "", ""))
        mark = self.ok(self.record(project, "bookmark", "mark-native-1", 0, {"name": "Decreases", "position": 1, "native": at}))["record"]
        self.assertEqual(mark["native"], at)
        renamed = self.ok(self.record(project, "bookmark", "mark-native-1", mark["version"], {"name": "Waist"}))["record"]
        self.assertEqual(renamed["native"], at)   # no place named: the place stays
        [text] = [item["original"] for item in project["revision"]["sources"] if item["source"] == "text"]
        moved = self.ok(self.record(project, "bookmark", "mark-native-1", renamed["version"],
                                    {"source": "text", "asset": text["id"], "page": 0, "page_offset": 0, "zoom": 1, "quote": ""}))["record"]
        self.assertEqual((moved["source"], moved["native"]), ("text", ""))   # an earlier app moves it to a part of the text: one place
        self.refused(self.record(project, "bookmark", "mark-native-2", 0, {"name": "Both", "position": 2, "native": at, "source": "text",
                                                                           "asset": text["id"]}), 400, "anchor_unknown")
        self.refused(self.record(project, "bookmark", "mark-native-3", 0, {"name": "Nowhere", "position": 3, "native": ""}), 400, "anchor_unknown")
        self.refused(self.record(project, "cue", "cue-native-2", 0, {"body": "x", "position": 2, "native": {**at, "quote": "sew the seams"}}), 400, "anchor_unknown")
        exported = self.ok(self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "json"}))
        self.assertEqual([item["native"] for item in exported["project"]["working_steps"]], [at])
        self.assertIn("native", exported["project"]["reading_position"])

    def test_a_retired_pattern_still_reads_through_the_pin(self):
        recipe, project, _older = self.approved_project()
        with database(write=True) as conn:   # gone from the library as far as this person is concerned
            conn.execute("UPDATE recipes SET deleted_at='2026-12-18T00:00:00Z' WHERE id=?", (recipe,))
        seen = self.ok(self.ana.get(f"/api/projects/{project['id']}"))
        self.assertEqual(seen["revision"]["native"]["sha256"], project["revision"]["native"]["sha256"])
        self.assertEqual(self.written(project)["schema"], "stitch-native")


if __name__ == "__main__":
    unittest.main()
