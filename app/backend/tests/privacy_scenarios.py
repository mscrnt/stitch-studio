"""Everything belongs to one person. Run by test_privacy.py in a fresh process with disposable storage.

Three people each have one of everything. told() is the judge: it asks every route that there is, as each of the
others, with the ids of the first person and with ids that nobody has, and compares the answers. It finds the routes
in the app itself, so a new one cannot be forgotten.
"""
import hashlib
import json
import os
import re
import sqlite3
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

os.environ["STITCH_AI_ENABLED"] = "true"   # without it, its routes are not there to be asked
from app.charts import document as charts_document
from app.core import visibility
from app.core.paths import DATA_ROOT, DB_PATH, LOG_DIR
from app.db import upgrade
from app.inventory import materials, products, service as inventory, shopping, stock
from app.main import app
from app.yarns import service as yarns
from project_scenarios import PASSWORD, Household, new_id, picture

WORDS = {"ana": "zyxomma", "ben": "bandicoot", "admin": "thylacine"}
BARCODE = "4006381333931"   # they all bought the same product
# Routes about the server, the catalog for everybody, or the person who asks. They take no id of anybody's belongings.
# The approved product catalog is shared by every member, like Community; a suggestion is its author's (catalog_scenarios.py).
ABOUT_THE_SERVER = re.compile(r"/api/(admin|setup|auth|announcements|branding|health|version|community|access|public|catalog/entries|integrations/ravelry)\b")
# Ravelry search holds nobody's belongings, only shared metadata from Ravelry: ravelry_scenarios.py checks who may use it.
# Deleting twice is no error, and a yarn that is not there has no colours. Something hidden answers just like that.
ALSO_FINE = {("DELETE", "/api/shopping/{entry_id}"), ("DELETE", "/api/projects/{project_id}/needs/{need_id}"), ("GET", "/api/yarns/{yarn_id}/colours"),
             ("DELETE", "/api/social/uploads/{upload_id}"), ("DELETE", "/api/social/posts/{post_id}"), ("DELETE", "/api/social/comments/{comment_id}"),
             ("DELETE", "/api/social/blocks/{handle}")}
# A preview of one's own random picture is drawn by Gravatar from one's own profile (ST-183): it lists nothing and holds
# nobody's belongings, and answers 404 to somebody without a profile. Who sees which picture is gravatar_scenarios.py's.
OWN_PICTURES = {"/api/social/me/random-pictures/{style}"}
NO_IDS = {"page_key": "p1", "side": "small", "style": "identicon", "key": "row", "asset_path": "a/b.png", "position": "0", "chart_position": "0", "number": "1"}
# Posts, profiles, blocks and reports are made to be seen by others, or are nobody's belongings: they have rules of their own,
# in social_scenarios.py and moderation_scenarios.py. Here nobody has any, so asking with somebody's ids must answer as for nobody's.
SOCIAL_IDS = ("upload_id", "post_id", "comment_id", "media_id", "public_id", "request_id", "report_id", "hold_id", "handle", "attachment_id")
SOCIAL = ("/api/social/", "/api/public/social/", "/api/reports", "/api/admin/reports", "/api/admin/holds")
PNG = ("a.png", picture("red"), "image/png")


class Privacy(Household):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.people = {"ana": cls.ana, "ben": cls.ben, "admin": cls.admin}
        case = cls("runTest")
        cls.has = {name: case.equip(name) for name in cls.people}

    def runTest(self):
        pass

    # ── one of everything ──
    def equip(self, name: str) -> dict:
        client, word, ok = self.people[name], WORDS[name], self.ok
        own = {"recipe_id": self.pattern((f"{word}-front.png", *PNG[1:]), (f"{word}-back.png", picture("blue"), "image/png"), title=f"{word} pattern", client=client), "filename": f"{word}-front.png"}
        base = f"/api/recipes/{own['recipe_id']}"
        own['folder_id']=ok(client.post('/api/pattern-folders',json={'id':new_id(),'name':word+' private folder'}))['id']
        ok(client.post('/api/pattern-folders/move',json={'folder_id':own['folder_id'],'recipe_ids':[own['recipe_id']]}))
        ok(client.put(base, data={"title": f"{word} pattern", "description": f"{word} note", "categories": f"{word} category", "tags": f"{word}-tag"}))
        ok(client.put(f"{base}/text-version", json={"content_markdown": f"Round 1: {word} stitch"}))
        ok(client.put(f"{base}/favorite"))
        own["yarn_id"] = ok(client.post("/api/yarns", data={"name": f"{word} yarn", "seller": f"{word} shop"}, files={"image": PNG}))["id"]
        own["colour_id"] = ok(client.post(f"/api/yarns/{own['yarn_id']}/colours", json={"name": f"{word} colour"}))["id"]
        ok(client.post(f"/api/yarns/{own['yarn_id']}/colours/{own['colour_id']}/image", files={"file": PNG}))
        own["name"] = ok(client.post("/api/inventory/pictures", files={"file": ("a.png", picture(sorted(WORDS).index(name) * 1000), "image/png")}))["picture"]
        own["item_id"] = ok(client.post("/api/inventory", json={
            "type": "yarn", "unit": "g", "name": f"{word} lot", "quantity": "50", "operation_id": new_id(), "barcode": BARCODE, "location": f"{word} shelf",
            "yarn_id": own["yarn_id"], "yarn_colour_id": own["colour_id"], "picture": own["name"]}))["id"]
        started = self.project(own["recipe_id"], client, name=f"{word} project")
        ok(client.put(f"{base}/sessions/{started['id']}", json={"started_at": "2026-12-01T10:00", "yarn_id": own["yarn_id"], "yarn_colour_id": own["colour_id"]}))
        own["project_id"], own["asset_id"] = started["id"], started["revision"]["sources"][0]["pages"][0]["id"]
        own["revision_id"] = ok(client.get(f"{base}/revisions"))["revisions"][0]["id"]
        # ST-160: a second pattern of one's own added to the project, read from its own saved copy.
        added = self.pattern((f"{word}-added.png", picture("green"), "image/png"), title=f"{word} added pattern", client=client)
        own["pattern_id"] = self.add(own["project_id"], added, client=client, status=201)["pattern"]["id"]
        own["pattern_asset_id"] = ok(client.get(f"/api/projects/{own['project_id']}/patterns/{own['pattern_id']}"))["revision"]["sources"][0]["pages"][0]["id"]
        # A source-text extraction of the saved text: only the pattern's owner ever reaches it.
        source = ok(client.get(f"{base}/extraction-sources"))["revisions"][0]
        own["extraction_id"] = ok(client.post(f"{base}/extractions", json={"operation_id": new_id(), "revision_id": source["id"],
                                                                           "asset_id": next(f for f in source["files"] if f["kind"] == "text")["asset_id"]}))["id"]
        for _ in range(400):   # finished before anybody asks, so that what is compared stays as it is
            if ok(client.get(f"/api/extractions/{own['extraction_id']}"))["status"] == "complete":
                break
            time.sleep(0.025)
        # The source-image picker uses a PDF reading of the SAME owned pictures;
        # keep the text-only extraction above as a separate coverage input.
        from app.ocr import readings
        reading=readings.prepare(own['recipe_id'],own['revision_id'],{'id':ok(client.get('/api/auth/me'))['id']},lambda:False)
        own['source_extraction_id']=ok(client.post(f'{base}/extractions',json={'operation_id':new_id(),
            'revision_id':own['revision_id'],'asset_id':reading['id']}))['id']
        for _ in range(400):
            if ok(client.get(f"/api/extractions/{own['source_extraction_id']}"))['status']=='needs_ocr':break
            time.sleep(.025)
        else:self.fail('Image source extraction did not finish')
        # A written draft read from it: only the pattern's owner ever reaches it either.
        own["native_draft_id"] = ok(client.post(f"{base}/native-drafts", json={"operation_id": new_id(), "extraction_id": own["extraction_id"],
                                                                                "craft": "knitting", "language": "en", "terminology": "us"}))["id"]
        for _ in range(400):
            if ok(client.get(f"/api/native-drafts/{own['native_draft_id']}"))["status"] == "open":
                break
            time.sleep(0.025)
        # A chart draft of one of its pictures (nothing there is a chart, so it says so): only the pattern's owner reaches it.
        picture_asset = next(item["id"] for item in ok(client.get(f"{base}/revisions/{own['revision_id']}/chart-sources"))["items"] if item["role"] == "image")
        own["chart_draft_id"] = ok(client.post(f"{base}/chart-drafts", json={"operation_id": new_id(), "revision_id": own["revision_id"], "asset_id": picture_asset,
                                                                             "selection": {"page": None, "region": [0, 0, 60, 80], "legend_region": None, "kind": "auto"}}))["id"]
        for _ in range(400):
            if ok(client.get(f"/api/chart-drafts/{own['chart_draft_id']}"))["status"] not in ("queued", "running"):
                break
            time.sleep(0.025)
        base = f"/api/projects/{own['project_id']}"
        ok(client.put(f"{base}/notes", json={"base_revision": 0, "body": f"{word} thought"}))
        ok(self.count(own["project_id"], client=client))
        own["need_id"] = ok(client.post(f"{base}/needs", json={"operation_id": new_id(), "name": f"{word} need", "unit": "g", "quantity": "5", "item_id": own["item_id"]}))["needs"][0]["id"]
        ok(client.put(f"{base}/materials/{own['item_id']}", json={"operation_id": new_id(), "quantity": "20", "expected": "0"}))
        ok(client.post(f"{base}/materials/{own['item_id']}/use", json={"operation_id": new_id(), "quantity": "3", "note": word}))
        ok(client.post(f"/api/inventory/{own['item_id']}/purchases", json={"operation_id": new_id(), "quantity": "4", "note": f"{word} bought"}))
        own["movement_id"] = ok(client.get(f"/api/inventory/{own['item_id']}/log"))[0]["id"]
        own["entry_id"] = ok(client.post("/api/shopping", json={
            "operation_id": new_id(), "name": f"{word} wish", "unit": "g", "quantity": "9", "item_id": own["item_id"], "project_id": own["project_id"]}))["entries"][0]["id"]
        own["photo_id"], own["record_id"] = new_id(), new_id()
        ok(client.post(f"{base}/photos", data={"photo_id": own["photo_id"], "caption": f"{word} photo"}, files={"file": PNG}))
        for kind, record, values in (("work", own["record_id"], {"started_at": "2026-12-01T10:00:00.000Z", "ended_at": "2026-12-01T10:30:00.000Z", "source": "timer", "note": f"{word} evening"}),
                                     ("reminder", new_id(), {"note": f"{word} reminder", "due_at": "2026-12-01T10:00:00.000Z"})):
            ok(client.post(f"{base}/records", json={"op_id": new_id(), "kind": kind, "id": record, "base_version": 0, "set": values}))
        own["waiting"] = ok(client.post("/api/import/text", json={"text": f"{word} import", "title": f"{word} import", "format": "plain"}))["recipe_id"]
        own["copy"] = ok(client.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": "stitch-studio/granny-square", "version": 1}))["recipe_id"]
        # A pattern offered to Community and waiting for review: only its contributor and administrators see it.
        offer = {"recipe": own["recipe_id"], "basis": "own_work", "credit": f"{word} credit", "summary": f"{word} summary", "craft": "crochet", "language": "en",
                 "terms_name": f"{word} terms", "terms": f"{word} terms text", "others_may": {"remix": False, "publish": False}}
        own["submission_id"] = ok(client.post("/api/publishing/submissions", json={**offer, "op_id": new_id(), "confirm": True,
                                                                                    "expect": ok(client.post("/api/publishing/preview", json=offer))["expect"]}))["submission"]["id"]
        # A product suggestion for the shared catalog, waiting for review: only its author and administrators see it.
        own["suggestion_id"] = ok(client.post("/api/catalog/submissions", json={
            "op_id": new_id(), "kind": "new", "barcode": BARCODE, "barcode_type": "", "fields": {"kind": "yarn", "name": f"{word} product"}, "confirm": True}))["submission"]["id"]
        own["connection_id"] = ok(client.post('/api/import-ai/connections', json={
            'operation_id': new_id(), 'scope': 'personal', 'api_key': f'invented-key-{word}',
            'config': {'name': f'{word} connection', 'provider': 'openai_compatible', 'base_url': 'https://invented.example.test/v1',
                       'model': f'{word}-model', 'billing': 'hosted', 'currency': 'USD', 'input_rate': '0.1', 'output_rate': '0.1',
                       'rate_date': '2026-12-18', 'output_limit': 4096, 'enabled': True}}))['id']
        ok(client.put('/api/import-ai/limits',json={'operation_id':new_id(),'version':0,'currency':'USD','monthly_limit':'1','job_limit':'0.1'}))
        shown=ok(client.post(f"/api/recipes/{own['recipe_id']}/import-ai/preview",json={'operation_id':new_id(),
            'extraction_id':own['extraction_id'],'connection_id':own['connection_id'],'craft':'crochet','language':'en','terminology':'us'}))
        own['consent_id']=shown['id']
        from app.ai_import import accounting
        actor=ok(client.get('/api/auth/me'))['id']
        with closing(sqlite3.connect(DB_PATH)) as conn,conn:
            conn.row_factory=sqlite3.Row
            snapshot=json.loads(conn.execute('SELECT snapshot_json FROM ai_import_consents WHERE id=?',(shown['id'],)).fetchone()[0])
            conn.execute('BEGIN IMMEDIATE')
            made=accounting.reserve(conn,actor,new_id(),snapshot,shown['consent_sha256'])
            own['attempt_id']=made['id']
            accounting.begin(conn,made['user_id'],made['id'],lambda *a:True)
            accounting.settle(conn,made['user_id'],made['id'],'failed',None)
        own |= {key: new_id() for key in ("session_id", "page_id", "chart_id", "job_id", "draft_id", *SOCIAL_IDS)}
        version = ok(client.get("/api/social/me"))["profile"]["version"]   # every account has its own from the start
        ok(client.put("/api/social/me", json={"version": version, "name": f"{word} knits", "bio": f"{word} bio", "visibility": "private"}))
        # Something that somebody else shares with this person: what they see of it is theirs to read, and nobody else's.
        if not hasattr(type(self), "giver"):
            ok(self.admin.post("/api/admin/users", json={"username": "giver", "password": PASSWORD}))
            type(self).giver = self.sign_in("/api/auth/login", "giver")
            ok(type(self).giver.put("/api/sharing/name", json={"name": "giver"}))
        giver = type(self).giver
        ok(client.put("/api/sharing/name", json={"name": name}))
        gift = {"type": "tool", "unit": "each", "name": "gift hook", "quantity": "1", "operation_id": new_id(),
                "picture": ok(giver.post("/api/inventory/pictures", files={"file": ("g.png", picture("gray"), "image/png")}))["picture"]}
        offer = {"kind": "item", "id": ok(giver.post("/api/inventory", json=gift))["id"], "recipient": name, "fields": ["picture"]}
        own["share_id"] = ok(giver.post("/api/shares", json={**offer, "operation_id": new_id(), "expect": ok(giver.post("/api/sharing/preview", json=offer))["expect"]}))["share"]["id"]
        person = ok(client.get("/api/auth/me"))["id"]
        own['authoring_id']=new_id()
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:   # as the optional AI would leave them
            def insert(table, **values):
                for _, column, kind, needed, default, _ in conn.execute(f"PRAGMA table_info({table})").fetchall():
                    if needed and default is None and column not in values:
                        values[column] = 0 if "INT" in kind or "REAL" in kind else "2026-12-01T10:00:00" if column.endswith("_at") else ""
                conn.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' * len(values))})", tuple(values.values()))
            insert("recipe_review_sessions", id=own["session_id"], recipe_id=own["recipe_id"], status="in_review")
            insert("recipe_review_pages", id=own["page_id"], session_id=own["session_id"], recipe_id=own["recipe_id"], page_key="p1", reviewed_text=f"{word} page")
            insert("recipe_charts", id=own["chart_id"], recipe_id=own["recipe_id"])
            insert('pattern_authoring_requests',id=own['authoring_id'],owner_id=person,request_sha256='0'*64,
                   recipe_id=own['recipe_id'],run_id=None,source_sha256='0'*64,plan_json='[]')
            insert("ai_text_jobs", id=own["job_id"], recipe_id=own["recipe_id"], recipe_title=f"{word} job", status="interrupted", error=f"{word} error", requester_id=person)
            insert("ai_usage_events", id=new_id(), job_id=own["job_id"], recipe_id=own["recipe_id"], model=f"{word}-model", success=1)
        return own

    def body(self, name: str, method: str, path: str) -> dict:
        """What a route needs to get as far as looking for the thing in its address."""
        step = {"operation_id": new_id(), "quantity": "1"}
        need = {"name": "x", "unit": "g", "quantity": "1"}
        file, files = {"files": {"file": PNG}}, {"files": [("files", PNG)]}
        recipe, project, lot, yarn = "/api/recipes/{recipe_id}", "/api/projects/{project_id}", "/api/inventory/{item_id}", "/api/yarns/{yarn_id}"
        known = {
            ('POST','/api/import-ai/attempts/{attempt_id}/apply'):{'json':{'operation_id':new_id(),'base_version':1,'base_sha256':'0'*64,'selected':['x'],'confirm':True}},
            ('POST',recipe+'/import-ai/preview'):{'json':{'operation_id':new_id(),'extraction_id':self.has[name]['extraction_id'],
                'connection_id':self.has[name]['connection_id'],'craft':'crochet','language':'en','terminology':'us'}},
            ('POST','/api/import-ai/consents/{consent_id}/confirm'):{'json':{'operation_id':new_id(),'consent_sha256':'0'*64,'confirm':True}},
            ('POST','/api/import-ai/usage/{attempt_id}/reconcile'):{'json':{'operation_id':new_id(),'expected':'x','amount':'0','confirm':True}},
            ('PUT', '/api/import-ai/connections/{connection_id}'): {'json': {
                'operation_id': new_id(), 'version': 1, 'config': {}}},
            ('POST', '/api/import-ai/connections/{connection_id}/remove'): {'json': {'operation_id': new_id(), 'version': 1}},
            ("POST", recipe + "/native-import/start"): {"json": {"operation_id": new_id()}},
            ("POST", recipe + "/native-import/choices"): {"json": {"operation_id": new_id(), "run": new_id(), "version": 1,
                                                                      "settings": {"craft": "crochet", "language": "en", "terminology": "us"}}},
            ("POST", recipe + "/native-import/cancel"): {"json": {"operation_id": new_id(), "run": new_id()}},
            ("POST", recipe + "/native-import/finish"): {"json": {"operation_id": new_id(), "run": new_id(), "version": 1, "revision_id": new_id()}},
            ("POST", "/api/publishing/submissions/{submission_id}/resubmit"): {"json": {
                "op_id": new_id(), "version": 1, "expect": "x", "confirm": True, "recipe": "x", "credit": "x", "summary": "x", "craft": "crochet", "language": "en",
                "terms_name": "x", "terms": "x"}},
            ("POST", "/api/publishing/submissions/{submission_id}/withdraw"): {"json": {"version": 1}},
            ("POST", "/api/publishing/entries/withdraw/{entry_id:path}"): {"json": {"confirm": True}},
            ("PUT", "/api/catalog/submissions/{suggestion_id}"): {"json": {
                "op_id": new_id(), "version": 1, "barcode": BARCODE, "barcode_type": "", "fields": {"kind": "yarn", "name": "x"}, "confirm": True}},
            ("POST", "/api/catalog/submissions/{suggestion_id}/withdraw"): {"json": {"op_id": new_id(), "version": 1}},
            ("PUT", "/api/pattern-folders/{folder_id}"): {"json": {"name": "x", "version": 1}},
            ("DELETE", "/api/pattern-folders/{folder_id}"): {"json": {"version": 1}},
            ("PUT", recipe): {"data": {"title": "x"}}, ("POST", f"{recipe}/add-images"): files, ("PUT", f"{recipe}/text-version"): {"json": {"content_markdown": "x"}},
            ("PUT", f"{recipe}/notes"): {"json": {"base_revision": 0, "body": "x"}},
            ("PUT", recipe + "/charts/{chart_id}"): {"json": {"cells": [["x"]]}},
            ("POST", f"{recipe}/feedback"): {"json": {"session_id": "x", "rating_recipe": 5, "rating_difficulty": 5, "rating_result": 5}},
            ("PUT", recipe + "/sessions/{session_id}"): {"json": {"started_at": "2026-01-01T00:00"}}, ("POST", "/api/import/confirm/{recipe_id}"): {"json": {"title": "x"}},
            ("PUT", project): {"json": {"version": 1, "name": "x"}}, ("PUT", f"{project}/notes"): {"json": {"base_revision": 1, "body": "x"}},
            ("POST", f"{project}/counter-events"): {"json": {"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 1}},
            ("POST", f"{project}/counters"): {"json": {"key": f"extra-{new_id()}", "label": "x"}}, ("PUT", f"{project}/position"): {"json": {"base_revision": 0, "page": 1}},
            ("POST", f"{project}/patterns"): {"json": {"recipe_id": self.has[name]["recipe_id"]}},
            ("PUT", project + "/patterns/{pattern_id}/position"): {"json": {"base_revision": 0, "page": 1}},
            ("POST", f"{project}/records"): {"json": {"op_id": new_id(), "kind": "part", "id": new_id(), "base_version": 0, "set": {"name": "x", "position": 1}}},
            ("POST", f"{project}/photos"): {"data": {"photo_id": new_id()}, **file}, ("PUT", project + "/photos/{photo_id}"): {"json": {"op_id": new_id(), "version": 1, "caption": "x", "taken_on": ""}},
            ("PUT", project + "/materials/{item_id}"): {"json": {**step, "expected": "0"}}, ("POST", project + "/materials/{item_id}/use"): {"json": {**step, "beyond_reservation": "1"}},
            ("POST", project + "/materials/{item_id}/return"): {"json": step}, ("POST", f"{project}/needs"): {"json": {**need, "operation_id": new_id()}}, ("PUT", project + "/needs/{need_id}"): {"json": {**need, "version": 1}},
            ("PUT", yarn): {"data": {"name": "x"}}, ("POST", f"{yarn}/image"): file, ("POST", f"{yarn}/colours"): {"json": {"name": "x"}},
            ("PUT", yarn + "/colours/{colour_id}"): {"json": {"name": "x"}}, ("POST", yarn + "/colours/{colour_id}/image"): file,
            ("PUT", lot): {"json": {"location": "x"}}, ("POST", f"{lot}/purchases"): {"json": step}, ("POST", f"{lot}/adjust"): {"json": {"operation_id": new_id(), "change": "1", "reason": "x"}},
            ("POST", f"{lot}/archive"): {"json": {"archived": True}}, ("POST", "/api/inventory/movements/{movement_id}/reverse"): {"json": {"operation_id": new_id()}},
            ("POST", "/api/inventory/pages/{draft_id}/picture"): {"json": {"choice": 0}},
            ("POST", "/api/shares/{share_id}/replace"): {"json": {"operation_id": new_id(), "expect": 1}}, ("POST", "/api/shared/{share_id}/copy"): {"json": {"operation_id": new_id()}},
            ("PUT", "/api/social/posts/{post_id}/audience"): {"json": {"version": 1, "audience": "private"}}, ("PUT", "/api/social/posts/{post_id}/body"): {"json": {"version": 1, "body": "x"}},
            ("PUT", "/api/social/posts/{post_id}/like"): {"json": {"liked": True}}, ("POST", "/api/social/posts/{post_id}/comments"): {"json": {"op_id": new_id(), "body": "x"}},
            ("PUT", "/api/social/comments/{comment_id}"): {"json": {"version": 1, "body": "x"}}, ("PUT", "/api/social/people/{public_id}/follow"): {"json": {"following": True}},
            ("POST", "/api/social/follows/{request_id}"): {"json": {"decision": "approve"}},
            ("POST", "/api/extractions/{extraction_id}/cancel"): {"json": {"operation_id": new_id()}},
            ("POST", "/api/extractions/{extraction_id}/delete"): {"json": {"operation_id": new_id()}},
            ('POST','/api/pattern-authoring/{authoring_id}/retry'):{'json':{'operation_id':new_id()}},
            ("POST", "/api/native-drafts/{native_draft_id}/save"): {"json": {"operation_id": new_id(), "base_version": 1, "base_sha256": "0" * 64, "review": {
                "settings": {"craft": "knitting", "language": "en", "terminology": "us"}, "corrections": [], "classifications": [], "pages": []}}},
            ("POST", "/api/native-drafts/{native_draft_id}/approve"): {"json": {"operation_id": new_id(), "version": 1, "document_sha256": "0" * 64,
                                                                               "source_revision_id": "x", "manifest_sha256": "0" * 64, "source_reviewed": True}},
            ("POST", "/api/native-drafts/{native_draft_id}/cancel"): {"json": {"operation_id": new_id()}},
            ("PUT", "/api/native-drafts/{native_draft_id}/guide"): {"json": {"version":0,"stage":0,"title":"Private guide","details":{},"base":"0"*64}},
            ("POST", "/api/native-drafts/{native_draft_id}/source-readings"): {"json": {"base_version":1,"base_sha256":"0"*64,
                "pages":[1],"image_views":[{"page":1,"crop":[0,0,1,1]}]}},
            ("POST", "/api/native-drafts/{native_draft_id}/delete"): {"json": {"operation_id": new_id()}},
            ("POST", f"{recipe}/chart-drafts"): {"json": {"operation_id": new_id(), "revision_id": self.has[name]["revision_id"], "asset_id": new_id(),
                                                          "selection": {"page": None, "region": [0, 0, 10, 10], "legend_region": None, "kind": "auto"}}},
            ("POST", "/api/chart-drafts/{chart_draft_id}/save"): {"json": {"operation_id": new_id(), "base_version": 1, "base_sha256": "0" * 64,
                                                                           "review": charts_document.empty_review()}},
            ("POST", "/api/chart-drafts/{chart_draft_id}/reselect"): {"json": {"operation_id": new_id(), "base_version": 1, "base_sha256": "0" * 64,
                                                                               "selection": {"page": None, "region": [0, 0, 10, 10], "legend_region": None, "kind": "auto"}}},
            ("POST", "/api/chart-drafts/{chart_draft_id}/approve"): {"json": {"operation_id": new_id(), "version": 1, "document_sha256": "0" * 64,
                                                                              "source_revision_id": "x", "file_sha256": "0" * 64, "source_reviewed": True}},
            ("POST", "/api/chart-drafts/{chart_draft_id}/cancel"): {"json": {"operation_id": new_id()}},
            ("POST", "/api/chart-drafts/{chart_draft_id}/delete"): {"json": {"operation_id": new_id()}},
            ("PUT", "/api/shopping/{entry_id}"): {"json": {**need, "version": 1, "checked": False}}, ("POST", "/api/shopping/{entry_id}/receipts"): {"json": {**step, "item_id": self.has[name]["item_id"]}},
        }
        return known.get((method, path), {} if method in ("GET", "DELETE") else {"json": {}})

    # ── the judge ──
    def routes(self) -> list[tuple[str, APIRoute, list[str]]]:
        """method, route, and the names in its address that stand for somebody's belongings."""
        return [(method, route, [name for name in route.param_convertors if name not in NO_IDS]) for route in app.routes
                if isinstance(route, APIRoute) and not ABOUT_THE_SERVER.match(route.path) for method in sorted(route.methods)]

    def address(self, route, ids: dict) -> str:
        if route.path.startswith("/api/recipes/") and "session_id" in route.param_convertors:
            ids = {**ids, "session_id": ids["project_id"]}
        if route.path.startswith("/api/import/"):
            ids = {**ids, "recipe_id": ids["waiting"]}
        if route.path.startswith(("/api/categories/", "/api/tags/")):
            ids = {**ids, "name": ids["word"] + (" category" if "categories" in route.path else "-tag")}
        return str(route.url_path_for(route.name, **{name: {**ids, **NO_IDS}[self.key(route, name)] for name in route.param_convertors}))

    @staticmethod
    def key(route, name: str) -> str:
        """The belonging an address name stands for: the file of an added pattern is one of that pattern's own (ST-160)."""
        return "pattern_asset_id" if name == "asset_id" and "pattern_id" in route.param_convertors else name

    def told(self, whose="ana", asking=("ben", "admin")) -> list[str]:
        """What somebody else learns about this person's things, or can do to them. An empty list is the only good answer."""
        hers, word, told, self.asked = {**self.has[whose], "word": WORDS[whose]}, WORDS[whose], [], 0
        nobodys = {**{name: new_id() for name in hers}, "word": "never", "filename": "never.png"}
        for name in asking:
            own = {**self.has[name], "word": WORDS[name]}
            client = TestClient(app, raise_server_exceptions=False, cookies=self.people[name].cookies, headers={"X-CSRF-Token": self.people[name].cookies["knitting_csrf"]})
            for method, route, names in self.routes():
                # All of it hers, and, where an address names two things, something of hers inside something of one's own.
                tries = [(hers, nobodys)] if names else []
                if len(names) > 1:
                    inner = "project_id" if route.path.startswith("/api/recipes/") and names[-1] == "session_id" else self.key(route, names[-1])
                    tries.append(({**own, inner: hers[inner]}, {**own, inner: nobodys[inner]}))
                for pair in tries:
                    answers = []
                    for ids in pair:
                        answer = client.request(method, self.address(route, ids), **self.body(name, method, route.path))
                        text = answer.text
                        for value in sorted(ids.values(), key=len, reverse=True):
                            text = text.replace(value, "...")
                        answers.append((answer.status_code, text))
                    self.asked += 1
                    refused = answers[0][0] in (404, 410) or "owner_required" in answers[0][1] or (method, route.path) in ALSO_FINE
                    if answers[0] != answers[1] or not refused:
                        told.append(f"{name}: {method} {route.path} -> {answers[0][0]} {answers[0][1][:90]} instead of {answers[1][0]} {answers[1][1][:90]}")
            for where, answer in self.looks(name, word).items():
                self.asked += 1
                if answer.status_code != 200:
                    told.append(f"{name}: {where} -> {answer.status_code} {answer.text[:90]}")
                elif found := [secret for secret in hers.values() if secret in answer.text]:
                    told.append(f"{name}: {where} names {'it' if word in found else 'an id'}")
            for what, ask in self.requests(client, own).items():
                self.asked += 1
                answers = [(answer.status_code, re.sub("|".join(map(re.escape, sorted(ids.values(), key=len, reverse=True))), "...", answer.text)) for ids in (hers, nobodys) for answer in [ask(ids)]]
                if answers[0] != answers[1] or answers[0][0] < 400:
                    told.append(f"{name}: {what} -> {answers[0][0]} {answers[0][1][:90]} instead of {answers[1][0]} {answers[1][1][:90]}")
            for address in (f"/api/recipes/{hers['recipe_id']}/thumbnail", f"/api/recipes/{hers['recipe_id']}/images/{hers['filename']}", f"/api/yarns/{hers['yarn_id']}/image",
                            f"/api/yarns/{hers['yarn_id']}/colours/{hers['colour_id']}/image"):   # pictures take the sign-in from their address
                if TestClient(app).get(address, params={"token": client.cookies["knitting_session"]}).status_code != 404:
                    told.append(f"{name}: {address} with a token")
        return told

    def looks(self, name: str, word: str) -> dict:
        """Everything that lists, counts, searches or exports."""
        client = self.people[name]
        get = lambda path, **params: client.get(path, params=params)
        needs = {"/api/inventory/barcode": {"barcode": BARCODE}, "/api/yarns/autocomplete": {"field": "name"}}
        seen = {f"GET {route.path}": get(route.path, **needs.get(route.path, {})) for method, route, names in self.routes() if method == "GET" and not names and route.path not in OWN_PICTURES}
        seen |= {f"patterns by {key}": get("/api/recipes", per_page=200, **{key: value}) for key, value in
                 (("search", word), ("category", f"{word} category"), ("tags", f"{word}-tag"), ("favorites", "true"), ("status", "active"))}
        seen |= {"lots that are put away": get("/api/inventory", state="archived"), "all labels": get("/api/tags", all="true", details="true"), "all categories": get("/api/categories", all="true", details="true"),
                 "duplicates": client.post("/api/recipes/check-duplicate", data={"title": f"{word[:3]} pattern"}, files=[("files", PNG), ("files", ("b.png", picture("blue"), "image/png"))]),
                 "duplicates of an import": get(f"/api/import/check-duplicate/{self.has[name]['waiting']}", title=f"{word[:3]}")}
        if name == "admin":
            seen |= {path: get(path, limit=1000, lines=1000) for path in (
                "/api/admin/users", "/api/admin/user-actions", "/api/admin/logs", "/api/admin/recipes", "/api/admin/backups", "/api/admin/community", "/api/admin/2fa/status", "/api/admin/recipes/migrate-to-pdf/status")}
            seen |= {f"log of {source}": get("/api/admin/logs", source=source, lines=1000) for source in ("uvicorn", "auth", "ai", "user_actions")}
            seen |= {"actions of one person": get("/api/admin/user-actions", user="ana", limit=1000)}
        return seen

    def requests(self, client, own: dict) -> dict:
        """An id inside a request about one's own things."""
        step = lambda **more: {"operation_id": new_id(), "quantity": "1", "name": "x", "unit": "g", **more}
        recipe, project, entry = f"/api/recipes/{own['recipe_id']}", f"/api/projects/{own['project_id']}", f"/api/shopping/{own['entry_id']}"
        [[version]], need = self.rows("SELECT version FROM shopping_items WHERE id=?", own["entry_id"]), {"name": "x", "unit": "g", "quantity": "1"}
        lot = {"type": "yarn", "unit": "g", "name": "x"}
        return {
            "a project of her pattern": lambda ids: client.post("/api/projects", json={"recipe_id": ids["recipe_id"]}),
            "a project of her import": lambda ids: client.post("/api/projects", json={"recipe_id": ids["waiting"]}),
            "starting with her yarn": lambda ids: client.post(f"{recipe}/start", json={"yarn_id": ids["yarn_id"]}),
            "starting with her colour": lambda ids: client.post(f"{recipe}/start", json={"yarn_id": own["yarn_id"], "yarn_colour_id": ids["colour_id"]}),
            "her yarn in one's project": lambda ids: client.put(f"{recipe}/sessions/{own['project_id']}", json={"started_at": "2026-01-01T00:00", "yarn_id": ids["yarn_id"]}),
            "finishing her project": lambda ids: client.post(f"{recipe}/finish", json={"session_id": ids["project_id"]}),
            "rating her project": lambda ids: client.post(f"{recipe}/feedback", json={"session_id": ids["project_id"], "rating_recipe": 5, "rating_difficulty": 5, "rating_result": 5}),
            "labels on her pattern": lambda ids: client.put("/api/recipes/bulk-update", json={"ids": [own["recipe_id"], ids["recipe_id"]], "tags": ["x"]}),
            "a lot of her yarn": lambda ids: client.post("/api/inventory", json={**lot, "operation_id": new_id(), "yarn_id": ids["yarn_id"]}),
            "a lot of her colour": lambda ids: client.post("/api/inventory", json={**lot, "operation_id": new_id(), "yarn_id": own["yarn_id"], "yarn_colour_id": ids["colour_id"]}),
            "her yarn for one's lot": lambda ids: client.put(f"/api/inventory/{own['item_id']}", json={"yarn_id": ids["yarn_id"], "yarn_colour_id": None}),
            "a lot with her picture": lambda ids: client.post("/api/inventory", json={**lot, "operation_id": new_id(), "picture": ids["name"]}),
            "buying for her lot": lambda ids: client.post("/api/shopping", json=step(item_id=ids["item_id"])),
            "buying for her project": lambda ids: client.post("/api/shopping", json=step(project_id=ids["project_id"])),
            "one's wish for her lot": lambda ids: client.put(entry, json={**need, "version": version, "checked": False, "item_id": ids["item_id"]}),
            "receiving into her lot": lambda ids: client.post(f"{entry}/receipts", json={"operation_id": new_id(), "quantity": "1", "item_id": ids["item_id"]}),
            "needing her lot": lambda ids: client.post(f"{project}/needs", json=step(item_id=ids["item_id"])),
            "one's need of her lot": lambda ids: client.put(f"{project}/needs/{own['need_id']}", json={**need, "version": 1, "item_id": ids["item_id"]}),
            "a chart of her version": lambda ids: client.post(f"{recipe}/chart-drafts", json={"operation_id": new_id(), "revision_id": ids["revision_id"], "asset_id": new_id(),
                                                                                             "selection": {"page": None, "region": [0, 0, 10, 10], "legend_region": None, "kind": "auto"}}),
            "a draft of her extraction": lambda ids: client.post(f"{recipe}/native-drafts", json={"operation_id": new_id(), "extraction_id": ids["extraction_id"],
                                                                                                   "craft": "knitting", "language": "en", "terminology": "us"}),
        }

    def state(self) -> tuple:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('sessions', 'sqlite_sequence')")]
            rows = {name: sorted(map(repr, conn.execute(f'SELECT * FROM "{name}"'))) for name in names}
        return rows, {path.relative_to(DATA_ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in DATA_ROOT.rglob("*")
                      if path.is_file() and not path.name.startswith("recipes.db") and LOG_DIR not in path.parents}

    # ── the tests ──
    def test_nobody_learns_of_or_changes_what_somebody_else_has(self):
        hers, word = self.has["ana"], WORDS["ana"]
        (LOG_DIR / "uvicorn.log").write_text("\n".join((   # what the running server writes down
            f'INFO: 10.0.0.4:5 - "GET /api/recipes/{hers["recipe_id"]}/images/{hers["filename"]}?token=[REDACTED] HTTP/1.1" 200', f'INFO: 10.0.0.4:5 - "GET /api/recipes?search={word} HTTP/1.1" 200',
            f'INFO: 10.0.0.4:5 - "DELETE /api/tags/{word}-tag HTTP/1.1" 200', f'INFO: 10.0.0.4:5 - "POST /api/import/confirm/{hers["waiting"]} HTTP/1.1" 200',
            f'INFO: 10.0.0.4:5 - "GET /api/projects/{hers["project_id"]}/photos/{hers["photo_id"]}/full HTTP/1.1" 200',
            f'PDF converted: 1 pages → /data/recipes/{hers["recipe_id"]}/pdf-pages', f'INFO: 10.0.0.4:5 - "GET /api/yarns/autocomplete?q={word} HTTP/1.1" 200')), encoding="utf-8")
        self.addCleanup((LOG_DIR / "uvicorn.log").unlink)
        before = self.state()
        self.assertEqual(self.told(), [])
        self.assertGreater(self.asked, 350)
        self.assertEqual(self.told("admin", ("ana", "ben")), [], "an administrator's things are as private as anybody's")
        self.assertEqual(self.state(), before, "asking changed something")
        self.assertIn('"GET /api/recipes/{recipe_id}/images/{filename}?... HTTP/1.1" 200', "\n".join(self.ok(self.admin.get("/api/admin/logs", params={"source": "uvicorn"}))["lines"]))

    def test_nobody_gets_anything_without_signing_in(self):
        before, stranger, hers = self.state(), TestClient(app), {**self.has["ana"], "word": WORDS["ana"]}
        for method, route, _ in self.routes():
            address = self.address(route, hers)
            answer = stranger.request(method, address, **self.body("ana", method, route.path))
            self.assertEqual(answer.status_code, 401, f"{method} {route.path}: {answer.text[:200]}")
            if method == "GET":
                self.assertEqual(stranger.get(address, params={"token": "wrong"}).status_code, 401, route.path)
        self.assertEqual(self.state(), before)

    def test_no_notice_about_old_records_when_there_are_none(self):
        self.assertIs(self.ok(self.admin.get("/api/auth/me"))["records_waiting"], False)
        self.assertNotIn("records_waiting", self.ok(self.ana.get("/api/auth/me")))

    def test_everything_is_there_for_its_owner(self):
        """The same addresses work for the person they belong to. Otherwise a server that refuses everybody would pass."""
        missing = ("/feedback/{session_id}", "/pdf", "/source", "/review-assets/{asset_path:path}", "/pdf-pages/{filename}", "/download", "/files/{asset_id}",
                   "/pages/{number}/picture", "/native", "/native/{number}", "/native/{entry_id:path}", "/chart-sources/{asset_id}/page",
                   "/charts/{position}", "/charts/{position}/preview", "/{chart_draft_id}/document", "/{chart_draft_id}/preview",
                   '/charts/{chart_position}', '/charts/{chart_position}/preview', '/charts/{number}/{chart_position}',
                   '/chart-previews/{number}/{chart_position}', '/charts/{chart_position}/{entry_id:path}',
                   '/chart-previews/{chart_position}/{entry_id:path}')   # these patterns have none (a text
        # extraction has no page pictures, no version has an approved written pattern, so none was passed on or sent; the asset
        # of an address is a page picture, which no chart is read from, and nothing in the pictures is a chart, so their chart
        # drafts have no version and no version has a chart: chart_scenarios.py);
        # shared files: sharing_scenarios.py; passed-on written patterns: native_transfer_scenarios.py
        for name, client in self.people.items():
            own, word = {**self.has[name], "word": WORDS[name]}, WORDS[name]
            for method, route, names in self.routes():
                if method == "GET" and names and not route.path.endswith(missing) and not route.path.startswith(SOCIAL):
                    self.assertEqual(client.get(self.address(route, own)).status_code, 200, f"{name}: {route.path}")
            for path in ("/api/recipes", "/api/projects", "/api/yarns", "/api/inventory", "/api/shopping", "/api/inventory/export.csv", "/api/shopping/export.csv", "/api/import/queue", "/api/work-queue", "/api/reminders"):
                text = client.get(path).text
                self.assertIn(word, text, f"{name}: {path}")
                self.assertEqual([other for other in WORDS.values() if other != word and other in text], [], f"{name}: {path}")
            self.assertEqual([item["id"] for item in self.ok(client.get("/api/inventory/barcode", params={"barcode": BARCODE}))["matches"]], [own["item_id"]])
            numbers = self.ok(client.get("/api/stats"))
            self.assertEqual((numbers["recipes"], numbers["total_projects"], numbers["ai"]["total_jobs"]), (3, 1, 1), name)   # with the one added to the project
            lots, totals = self.ok(client.get("/api/inventory")), {}
            for lot in lots:
                totals[lot["unit"]] = totals.get(lot["unit"], 0) + float(lot["on_hand"])
            self.assertEqual((numbers["inventory_items"], {unit: float(total) for unit, total in numbers["inventory_totals"].items()}), (len(lots), {unit: total for unit, total in totals.items() if total}), name)

    def test_the_judge_notices_a_gap(self):
        """The same question with each part of the rule taken away. Otherwise an empty list would say nothing."""
        hers = self.has["ana"]["recipe_id"]
        gaps = {
            "stash": ("in_stash", lambda alias: f"({alias}.owner_id IS NOT NULL AND ? IS NOT NULL)",
                      ("GET /api/inventory/{item_id} ", "GET /api/inventory names", "GET /api/yarns names", "GET /api/shopping names", "a lot of her yarn", "GET /api/inventory/barcode names")),
            "library": ("in_library", lambda column: f"({column} IS NOT NULL AND ? IS NOT NULL)", ("GET /api/recipes names", "patterns by search", "GET /api/work-queue names")),
            "addresses": ("_state", lambda conn, recipe_id, user_id: "there" if recipe_id == hers else "gone", ("GET /api/recipes/{recipe_id} ", "a project of her pattern")),
        }
        reading = [item for item in self.routes() if item[0] == "GET"]
        modules = [module for module in (visibility, stock, shopping, products, inventory, yarns, materials)]
        for name, (attribute, gap, expected) in gaps.items():
            with self.subTest(name), closing(sqlite3.connect(DB_PATH)) as conn, closing(sqlite3.connect(":memory:")) as copy:
                conn.backup(copy)
                patches = [mock.patch.object(self, "routes", lambda: reading), *(mock.patch.object(module, attribute, gap) for module in modules if hasattr(module, attribute))]
                for patch in patches:
                    patch.start()
                try:
                    told = self.told(asking=("ben",))
                finally:
                    for patch in patches:
                        patch.stop()
                    copy.backup(conn)   # what got through has changed something
                for leak in expected:
                    self.assertTrue(any(leak in item for item in told), (leak, told))
        self.assertEqual(self.told(), [])

    def test_late_requests_of_somebody_else(self):
        """Two people use one browser. What the first one's pages still send after the second signed in is refused, whatever it is about."""
        ana, before = self.ok(self.ana.get("/api/auth/me"))["id"], self.state()
        for method, route, _ in self.routes():
            answer = self.ben.request(method, self.address(route, {**self.has["ana"], "word": WORDS["ana"]}), headers={"X-Stitch-User": ana}, **self.body("ana", method, route.path))
            self.assertEqual((answer.status_code, "different_user" in answer.text), (401, True), f"{method} {route.path}: {answer.text[:200]}")
        self.assertEqual(self.state(), before)

    def test_the_same_operation_of_two_people_is_two_operations(self):
        shared = {"operation_id": "the-same-in-both-1", "type": "yarn", "unit": "g", "name": "Twin", "quantity": "5"}
        lots = {name: self.ok(client.post("/api/inventory", json=shared))["id"] for name, client in self.people.items()}
        self.assertEqual(len(set(lots.values())), 3)
        for name, client in self.people.items():
            self.assertEqual(self.ok(client.post("/api/inventory", json=shared))["id"], lots[name])   # and repeated it is still one
            self.ok(client.post(f"/api/inventory/{lots[name]}/adjust", json={"operation_id": "the-same-in-both-2", "change": "-5", "reason": "x"}))
            self.assertEqual(self.ok(client.get(f"/api/inventory/{lots[name]}"))["on_hand"], "0")

    def test_the_database_refuses_what_the_rule_forbids(self):
        """Below the app: a mistake there is an error, and no row of one person points at another's."""
        ana, ben, me = self.has["ana"], self.has["ben"], self.ok(self.ben.get("/api/auth/me"))["id"]
        before = self.state()
        change = lambda table, row, **values: (f"UPDATE {table} SET {', '.join(f'{name}=?' for name in values)} WHERE id=?", (*values.values(), row))

        def another(table, row, key="id", **values):
            """A new row like this one, except for these values."""
            names = [name for [name] in self.rows("SELECT name FROM pragma_table_info(?)", table) if name != "seq"]
            values = {**({"id": new_id()} if "id" in names else {}), **values}
            return (f"INSERT INTO {table} ({', '.join(names)}) SELECT {', '.join('?' if name in values else name for name in names)} FROM {table} WHERE {key}=? LIMIT 1",
                    (*(values[name] for name in names if name in values), row))

        forbidden = [
            *(change(table, ana[key], owner_id=me) for table, key in (("yarns", "yarn_id"), ("inventory_items", "item_id"), ("shopping_items", "entry_id"))),
            change("inventory_items", ana["item_id"], owner_id=None), change("project_sessions", ana["project_id"], user_id=me),
            ("UPDATE pattern_owners SET user_id=? WHERE recipe_id=?", (me, ana["recipe_id"])),
            another("yarns", ben["yarn_id"], owner_id=None), another("yarns", ben["yarn_id"], owner_id="nobody"), another("inventory_items", ben["item_id"], owner_id=None, yarn_id=None, yarn_colour_id=None),
            another("shopping_items", ben["entry_id"], owner_id=None, item_id=None, project_id=None), another("project_sessions", ben["project_id"], user_id=None, recipe_id="from-before", yarn_id=None, yarn_colour_id=None),
            change("project_sessions", ben["project_id"], recipe_id=ana["recipe_id"]), change("project_sessions", ben["project_id"], yarn_id=ana["yarn_id"]),
            another("project_sessions", ben["project_id"], recipe_id=ana["recipe_id"]), another("project_sessions", ben["project_id"], yarn_id=ana["yarn_id"]),
            change("inventory_items", ben["item_id"], yarn_id=ana["yarn_id"]), another("inventory_items", ben["item_id"], yarn_id=ana["yarn_id"]),
            ("UPDATE stock_reservations SET item_id=? WHERE project_id=?", (ana["item_id"], ben["project_id"])), another("stock_reservations", ben["project_id"], "project_id", item_id=ana["item_id"]),
            another("stock_movements", ana["item_id"], "item_id", actor_id=me), another("stock_movements", ben["item_id"], "item_id", project_id=ana["project_id"], project_owner_id=self.ana_user["id"]),
            change("project_material_needs", ben["need_id"], item_id=ana["item_id"]), another("project_material_needs", ben["need_id"], item_id=ana["item_id"]),
            *(act("shopping_items", ben["entry_id"], **{key: ana[key]}) for act in (change, another) for key in ("item_id", "project_id")),
        ]
        [[movement]] = self.rows("SELECT id FROM stock_movements WHERE item_id=? ORDER BY seq LIMIT 1", ana["item_id"])
        forbidden.append(("INSERT INTO shopping_receipts (shopping_id, movement_id) VALUES (?,?)", (ben["entry_id"], movement)))

        def said(conn, statement, values):
            try:
                conn.execute("SAVEPOINT try")
                return None if conn.execute(statement, values).rowcount else "no such row"
            except sqlite3.IntegrityError as error:
                return str(error)
            finally:
                conn.execute("ROLLBACK TO try")

        with closing(sqlite3.connect(DB_PATH)) as conn, closing(sqlite3.connect(":memory:", isolation_level=None)) as copy:
            conn.backup(copy)
            copy.execute("PRAGMA foreign_keys=ON")
            copy.execute(*another("recipes", ben["recipe_id"], id="from-before"))   # a pattern that nobody is known to own
            answers = [said(copy, *item) for item in forbidden]   # opens the transaction that nobody commits
            for (statement, values), answer in zip(forbidden, answers):
                with self.subTest(statement):
                    self.assertTrue(answer and answer != "no such row", (values, answer))
            # And each rule is needed: without it, something of the above gets further.
            rules = ["project_keeps_its_owner", *re.findall(r"CREATE TRIGGER (\w+)", (Path(upgrade.__file__).parent / "versions/v0008_owners.sql").read_text("utf-8"))]
            self.assertEqual(len(rules), 21)
            for name in rules:
                with self.subTest(name):
                    copy.execute("SAVEPOINT rule")
                    copy.execute(f"DROP TRIGGER {name}")
                    self.assertNotEqual([said(copy, *item) for item in forbidden], answers)
                    copy.execute("ROLLBACK TO rule")
        self.assertEqual(self.state(), before)

    def test_one_person_resets_only_their_own_numbers(self):
        before = self.ok(self.ana.get("/api/stats"))["ai"]
        self.ok(self.admin.post("/api/stats/ai/reset", json={"range": "all"}))
        self.addCleanup(lambda: self.run_sql("DELETE FROM ai_stats_resets"))
        self.assertEqual(self.ok(self.admin.get("/api/stats"))["ai"]["total_jobs"], 0)
        self.assertEqual(self.ok(self.ana.get("/api/stats"))["ai"], before)

    def run_sql(self, statement: str) -> None:
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute(statement)

    def test_old_patterns_that_others_still_make_something_from(self):
        """Before version 8 a project could be of anybody's pattern. It goes on without the pattern, also when that is deleted."""
        pattern = self.pattern(("a.png", picture("olive"), "image/png"), title="Once shared")
        project = self.project(self.pattern(client=self.ben), self.ben)["id"]
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='project_sessions'")]
            kept = [conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0] for name in names]
            for name in names:
                conn.execute(f"DROP TRIGGER {name}")
            theirs = self.project(pattern)   # a revision of hers to pin
            conn.execute("UPDATE project_sessions SET recipe_id=?, revision_id=?, name='Bens thing' WHERE id=?", (pattern, theirs["revision_id"], project))
            for sql in kept:
                conn.execute(sql)
        self.ok(self.ana.delete(f"/api/projects/{theirs['id']}"))
        address = f"/api/projects/{project}"
        seen = self.ok(self.ben.get(address))
        self.assertEqual((seen["pattern_available"], seen["name"]), (False, "Bens thing"))
        asset = seen["revision"]["sources"][0]["pages"][0]["id"]
        self.assertEqual(self.ben.get(f"/api/recipes/{pattern}").status_code, 404)
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{pattern}/project-use")), {"own": 0, "project_ids": [], "attached": 0})   # she is not told that somebody uses it
        self.ok(self.ana.delete(f"/api/recipes/{pattern}"))
        self.assertEqual(self.ana.get(f"/api/recipes/{pattern}").status_code, 404)
        self.assertNotIn("Once shared", self.ana.get("/api/recipes", params={"per_page": 200}).text)
        self.assertEqual(self.rows("SELECT title, description, file_type FROM recipes WHERE id=?", pattern), [("", "", "deleted")])
        for _ in range(2):
            self.assertEqual(self.ben.get(f"{address}/assets/{asset}").content, picture("olive"))
        self.ok(self.count(project, client=self.ben))
        self.assertEqual(self.ok(self.ben.get(address))["revision"]["sources"], seen["revision"]["sources"])
        self.ok(self.ben.delete(address))   # the last project takes the rest with it
        for table, column in (("recipes", "id"), ("pattern_revisions", "recipe_id"), ("pattern_originals", "recipe_id")):
            self.assertEqual(self.rows(f"SELECT 1 FROM {table} WHERE {column}=?", pattern), [], table)
        digest = hashlib.sha256(picture("olive")).hexdigest()
        self.assertFalse((DATA_ROOT / "revisions" / "blobs" / digest[:2] / digest).exists())


if __name__ == "__main__":
    unittest.main()
