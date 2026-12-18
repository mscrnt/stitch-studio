"""Pinned chart places and files. Invented patterns only, in a fresh test library."""
import copy
import json
import unittest

from chart_scenarios import Charts
from project_scenarios import new_id
from app.core.database import database
from app.projects import records


class Reading(Charts):
    def chart_project(self):
        recipe, source, _asset = self.chart_pattern()
        _draft, approved = self.approved(recipe, source)
        project = self.project(recipe, revision_id=approved["id"])
        detail = self.read(project["id"])
        chart = detail["revision"]["charts"][0]
        place = {"v": 1, "document": chart["sha256"], "size": 0, "row": 1, "column": 1, "repeats": [], "view": "chart"}
        return project["id"], chart, place

    def position(self, project, place, base=0):
        return self.ana.put(f"/api/projects/{project}/position", json={"base_revision": base, "chart": place})

    def test_pinned_files_places_replay_and_access(self):
        project, chart, place = self.chart_project()
        before = self.rows("SELECT * FROM project_counter_events WHERE project_id=?", project)
        saved = self.ok(self.position(project, place))
        self.assertEqual(saved["chart"], place)
        self.assertEqual(self.ok(self.position(project, place)), saved)  # lost answer, old base
        later = self.ok(self.position(project, {**place, "column": 2}, saved["revision"]))
        response = self.position(project, place, saved["revision"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["current"]["chart"], later["chart"])
        for file in (chart["file"], chart["preview"], chart["source"]):
            self.assertIsNotNone(file)
            url = f"/api/projects/{project}/assets/{file['id']}"
            data = self.ana.get(url)
            self.assertEqual(data.status_code, 200, data.text[:100] if file == chart["file"] else '')
            self.assertEqual(self.ana.get(url, headers={"If-None-Match": data.headers["etag"]}).status_code, 304)
            for other in (self.ben, self.admin):
                self.assertEqual(other.get(url, headers={"If-None-Match": data.headers["etag"]}).status_code, 404)
            self.assertIn(self.guest.get(url).status_code, (401, 403))
        self.assertEqual(self.rows("SELECT * FROM project_counter_events WHERE project_id=?", project), before)

    def test_wrong_document_and_bad_coordinates_write_nothing(self):
        project, _chart, place = self.chart_project()
        before = self.read(project)["position"]
        for patch in ({"document": "a" * 64}, {"row": 0}, {"column": 999}, {"size": True}, {"v": True},
                      {"repeats": [{"id": "r1", "turn": 0}]}, {"other": "no"}):
            self.assertEqual(self.position(project, {**place, **patch}).status_code, 400, patch)
            self.assertEqual(self.read(project)["position"], before)

    def test_bookmark_anchor_group_replay_and_switch_to_files(self):
        project, _chart, place = self.chart_project()
        chart = {k: v for k, v in place.items() if k != "view"}
        operation = {"op_id": new_id(), "id": new_id(), "kind": "bookmark", "base_version": 0,
                     "set": {"name": "My chart place", "position": 1, "chart": chart}}
        url = f"/api/projects/{project}/records"
        first = self.ok(self.ana.post(url, json=operation))
        self.assertEqual(first["record"]["chart"], chart)
        self.assertEqual(first["record"]["native"], "")
        self.assertTrue(self.ok(self.ana.post(url, json=operation))["replayed"])
        mixed = copy.deepcopy(operation); mixed.update(op_id=new_id(), id=new_id()); mixed["set"].update(source="pdf", asset="not-a-file")
        self.assertEqual(self.ana.post(url, json=mixed).status_code, 400)
        source = self.read(project)["revision"]["sources"][0]["original"]
        changed = {"op_id": new_id(), "kind": "bookmark", "id": operation["id"], "base_version": first["record"]["version"],
                   "set": {"source": "pdf", "asset": source["id"], "page": 0}}
        seen = self.ok(self.ana.post(url, json=changed))["record"]
        self.assertEqual((seen["source"], seen["chart"], seen["native"]), ("pdf", "", ""))
        changed["set"] = {"chart": chart}; changed["op_id"] = new_id(); changed["base_version"] = seen["version"]
        self.assertEqual(self.ok(self.ana.post(url, json=changed))["record"]["chart"], chart)

    def test_an_old_queued_anchor_request_keeps_its_fingerprint(self):
        project, _chart, _place = self.chart_project()
        source = self.read(project)["revision"]["sources"][0]["original"]
        request = {"op_id": new_id(), "kind": "cue", "id": new_id(), "base_version": 0,
                   "set": {"body": "Continue", "position": 1, "source": "pdf", "asset": source["id"], "page": 0}}
        made = self.ok(self.ana.post(f"/api/projects/{project}/records", json=request))
        values = {"source": "", "asset": "", "page": 0, "page_offset": 0.0, "zoom": 1.0, "quote": "", "native": "", **request["set"], "position": 1.0}
        with database() as conn:
            row = conn.execute("SELECT fingerprint FROM project_aid_ops WHERE project_id=? AND op_id=?", (project, request["op_id"])).fetchone()
        self.assertEqual(row["fingerprint"], records.fingerprint("cue", request["id"], values))
        self.assertTrue(self.ok(self.ana.post(f"/api/projects/{project}/records", json=request))["replayed"])
        self.assertEqual(made["record"]["chart"], "")


if __name__ == '__main__':
    suite = unittest.TestSuite(Reading(name) for name in Reading.__dict__ if name.startswith('test_'))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
