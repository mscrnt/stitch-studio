"""Sharing a stock item or one version of a pattern with one person, run by test_sharing.py in a fresh process.

Ana shares, Ben receives, Cara is another member and admin is an administrator. Every answer is read through the API."""
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.database import database
from app.main import app
from app.recipes import texts
from app.sharing import names
from project_scenarios import PASSWORD, Household, new_id
from test_stitch_foundation import tiny_pdf

COMMUNITY_BALL = "stitch-studio/amigurumi-ball"


class Sharing(Household):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ben_user = cls.ben.get('/api/auth/me').json()
        assert cls.admin.post("/api/admin/users", json={"username": "cara", "password": PASSWORD}).status_code == 200
        cls.cara = cls.sign_in("/api/auth/login", "cara")

    def setUp(self):
        self.addCleanup(self.tidy)
        for client, name in ((self.ana, "ana"), (self.ben, "ben"), (self.cara, "cara")):
            self.ok(client.put("/api/sharing/name", json={"name": name}))

    def tidy(self):
        with database(write=True) as conn:
            for table in ("share_requests", "shares", "share_names", "user_action_log"):
                conn.execute(f"DELETE FROM {table}")
            conn.execute("UPDATE users SET disabled_at=NULL, admission='active', temporary_until=NULL")
        names._tried.clear()   # each scenario starts with the whole budget of lookups

    # ── helpers ──
    def item(self, **more):
        body = {"type": "yarn", "unit": "g", "name": "Sea wool", "quantity": "50", "operation_id": new_id(), "brand": "Fjord",
                "colour": "Sea", "purchase_price": "120 kr", "purchase_note": "private", "notes": "for Ben's present", "location": "box 3",
                "barcode": "", **more}
        return self.ok(self.ana.post("/api/inventory", json=body))

    def offer(self, kind, resource, client=None, to="ben", **more):
        body = {"kind": kind, "id": resource, "recipient": to, **more}
        preview = self.ok((client or self.ana).post("/api/sharing/preview", json=body))
        made = self.ok((client or self.ana).post("/api/shares", json={**body, "operation_id": new_id(), "expect": preview["expect"]}))
        return preview, made["share"]

    def seen(self, share_id, client=None):
        return self.ok((client or self.ben).get(f"/api/shared/{share_id}"))

    def hidden(self, share_id, *clients):
        for client in clients or (self.cara, self.admin, self.ana):
            self.refused(client.get(f"/api/shared/{share_id}"), 404, "share_not_found")

    # ── the name ──
    def test_account_usernames_are_available_without_a_second_identity(self):
        with database(write=True) as conn:
            conn.execute('DELETE FROM share_names')
            conn.execute("INSERT INTO share_names(user_id,name,made_at) SELECT id,'ben','legacy' FROM users WHERE username='cara'")
        self.assertEqual(self.ok(self.ben.get('/api/sharing/me'))['name'],'ben')
        self.assertEqual(self.ok(self.ana.post('/api/sharing/find',json={'name':'@ben'})),{'name':'ben'})
        self.assertEqual(self.ok(self.ana.post('/api/sharing/find',json={'name':'BEN'})),{'name':'ben'})
        self.refused(self.ben.put('/api/sharing/name',json={'name':'another-name'}),409,'share_account_username')
        self.refused(self.ben.delete('/api/sharing/name'),409,'share_account_username')
        self.refused(self.ana.post('/api/sharing/find',json={'name':'ana'}),409,'share_self')
        for wrong in ('',' ', 'x'*81, '\x00', 7):
            self.refused(self.ana.post('/api/sharing/find',json={'name':wrong}),400,'share_name_invalid')
        long_name='B'+('long user name '*5)+'é'
        with database(write=True) as conn:
            from app.auth.identity import username_key   # no route renames anybody; this test does, as v0046 requires
            conn.execute('UPDATE users SET username=?, username_key=? WHERE id=?',(long_name,username_key(long_name),self.ben_user['id']))
        try:
            self.assertEqual(self.ok(self.ana.post('/api/sharing/find',json={'name':long_name})),{'name':long_name})
        finally:
            with database(write=True) as conn:conn.execute("UPDATE users SET username='ben', username_key='ben' WHERE id=?",(self.ben_user['id'],))
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-12-01' WHERE username='cara'")
        self.refused(self.ana.post('/api/sharing/find',json={'name':'cara'}),404,'share_name_unknown')
        self.assertEqual(TestClient(app).post('/api/sharing/find',json={'name':'ben'}).status_code,401)

    def test_sharing_does_not_require_a_separate_name(self):
        with database(write=True) as conn:conn.execute('DELETE FROM share_names')
        preview=self.ok(self.ana.post('/api/sharing/preview',json={'kind':'item','id':self.item()['id'],'recipient':'ben'}))
        self.assertEqual(preview['recipient'],'ben')

    # ── items ──
    def test_an_item_shows_only_the_chosen_fields_now_and_later(self):
        lot = self.item()
        preview, share = self.offer("item", lot["id"], fields=["brand", "quantity"])
        self.assertEqual(preview["shown"]["item"], {"type": "yarn", "name": "Sea wool", "brand": "Fjord", "on_hand": "50", "unit": "g"})
        self.assertEqual(preview["recipient"], "ben")
        seen = self.seen(share["id"])
        self.assertEqual({key: seen[key] for key in ("kind", "from", "item")}, {"kind": "item", "from": "ana", "item": preview["shown"]["item"]})
        text = json.dumps(seen)
        for private in ("120", "private", "Ben's present", "box 3", "Sea\"", lot["id"]):
            self.assertNotIn(private, text)
        # Edited afterwards: the new value of a chosen field shows, a field that was not chosen does not.
        self.ok(self.ana.put(f"/api/inventory/{lot['id']}", json={"brand": "Hav", "fibre": "Alpaca", "notes": "changed", "version": lot["version"]}))
        self.assertEqual(self.seen(share["id"])["item"], {"type": "yarn", "name": "Sea wool", "brand": "Hav", "on_hand": "50", "unit": "g"})
        self.assertEqual([row["id"] for row in self.ok(self.ben.get("/api/shared"))["shared"]], [share["id"]])
        # Nobody else sees it, and the private routes stay the owner's alone.
        self.hidden(share["id"])
        self.assertEqual(self.ok(self.cara.get("/api/shared"))["shared"], [])
        self.assertEqual(TestClient(app).get(f"/api/shared/{share['id']}").status_code, 401)
        self.refused(self.ben.get(f"/api/inventory/{lot['id']}"), 404, "item_not_found")
        self.refused(self.ben.put(f"/api/inventory/{lot['id']}", json={"brand": "x"}), 404, "item_not_found")
        self.refused(self.ben.get(f"/api/shared/{share['id']}/picture"), 404, "picture_not_found")   # not chosen

    def test_an_archived_or_deleted_item_is_not_shown(self):
        lot = self.item(quantity="0")
        _, share = self.offer("item", lot["id"])
        with database(write=True) as conn:
            conn.execute("UPDATE inventory_items SET archived_at='2026-12-01' WHERE id=?", (lot["id"],))
        self.refused(self.ben.get(f"/api/shared/{share['id']}"), 404, "share_not_found")
        self.assertEqual(self.ok(self.ben.get("/api/shared"))["shared"], [])

    # ── patterns ──
    def test_a_pattern_is_shown_as_the_version_that_was_shared(self):
        recipe = self.pattern(("ball.pdf", tiny_pdf("Shared round 1"), "application/pdf"), title="Shared ball")
        preview, share = self.offer("pattern", recipe)
        shown = self.seen(share["id"])
        self.assertEqual((shown["pattern"]["title"], shown["pattern"]["version"]), ("Shared ball", 1))
        self.assertEqual(shown["rights"], {"view": True, "copy": False, "derive": False, "republish": False, "publish": False})
        self.assertEqual(shown["pattern"], preview["shown"]["pattern"])
        self.assertTrue({item["role"] for item in shown["pattern"]["files"]} <= {"text", "pdf", "image", "page", "thumbnail"})
        pdf = next(item for item in shown["pattern"]["files"] if item["role"] == "pdf")
        answer = self.ben.get(f"/api/shared/{share['id']}/files/{pdf['id']}")
        self.assertEqual((answer.status_code, answer.headers["cache-control"]), (200, "private, no-cache"))
        tag = answer.headers["etag"]
        self.assertEqual(self.ben.get(f"/api/shared/{share['id']}/files/{pdf['id']}", headers={"If-None-Match": tag}).status_code, 304)
        self.assertEqual(self.ben.get(f"/api/shared/{share['id']}/files/{pdf['id']}", headers={"If-None-Match": '"another"'}).status_code, 200)   # only the same file is "not modified"
        # The owner edits the pattern; what was shared stays as it was.
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "Changed ball", "description": "", "categories": "", "tags": ""}))
        self.assertEqual(self.seen(share["id"])["pattern"]["title"], "Shared ball")
        self.hidden(share["id"])
        for client in (self.cara, self.admin):
            self.refused(client.get(f"/api/shared/{share['id']}/files/{pdf['id']}"), 404, "share_not_found")
        self.refused(self.ben.get(f"/api/recipes/{recipe}"), 404, "pattern_not_found")
        # Ended: nothing, also not for the file the browser has, and no copy.
        ended = self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.assertEqual((ended["state"], ended["ended_by"]), ("ended", "owner"))
        self.refused(self.ben.get(f"/api/shared/{share['id']}/files/{pdf['id']}", headers={"If-None-Match": tag}), 404, "share_not_found")
        self.refused(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}), 404, "share_not_found")
        self.assertEqual(self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))["state"], "ended")

    def test_a_shared_pattern_can_be_filed_in_ones_own_folder(self):
        """ST-187: among one's own patterns, with its picture, in a folder of one's own; only by the person it is shared with."""
        recipe = self.pattern(title="Filed ball")
        _, share = self.offer("pattern", recipe)
        mine = lambda: {row["id"]: row for row in self.ok(self.ben.get("/api/shared"))["shared"]}
        listed = mine()[share["id"]]
        self.assertIsNone(listed["folder_id"])
        self.assertEqual(listed["file_type"], "pdf")   # shown as one of his own patterns: its kind of file
        cover = self.ben.get(f"/api/shared/{share['id']}/files/{listed['cover']}")   # the picture it is shown with
        self.assertEqual((cover.status_code, cover.headers["content-type"]), (200, "image/jpeg"))
        # ST-193: a picture of the shared version is kept by his browser for a day without asking again (a version never
        # changes); the PDF itself is still asked for every time (above).
        self.assertEqual(cover.headers["cache-control"], "private, max-age=86400")
        self.assertEqual(self.ben.get(f"/api/shared/{share['id']}/files/{listed['cover']}", headers={"If-None-Match": cover.headers["etag"]}).headers["cache-control"],
                         "private, max-age=86400")
        # The owner's own thumbnail: kept for a day when asked for under its current version, else asked again every time.
        version = self.ok(self.ana.get(f"/api/recipes/{recipe}"))["thumbnail_version"]
        thumbnail = lambda **params: self.ana.get(f"/api/recipes/{recipe}/thumbnail", params=params).headers["cache-control"]
        self.assertEqual((thumbnail(v=str(version)), thumbnail(v=str(version + 1)), thumbnail(v="x"), thumbnail()),
                         ("private, max-age=86400", "private, no-cache", "private, no-cache", "private, no-cache"))
        folder = self.ok(self.ben.post("/api/pattern-folders", json={"id": new_id(), "name": f"Gifts {new_id()[:6]}"}))
        theirs = self.ok(self.ana.post("/api/pattern-folders", json={"id": new_id(), "name": f"Ana {new_id()[:6]}"}))
        counted = lambda client=self.ben: {row["id"]: row["count"] for row in self.ok(client.get("/api/pattern-folders"))["folders"]}
        self.assertEqual(self.ok(self.ben.post("/api/pattern-folders/move", json={"share_ids": [share["id"]], "folder_id": folder["id"]})),
                         {"moved": 1, "folder_id": folder["id"]})
        self.assertEqual((mine()[share["id"]]["folder_id"], counted()[folder["id"]]), (folder["id"], 1))
        # Only Ben files it, and only in a folder of his: everybody else gets what a share that never was gets.
        for client in (self.ana, self.cara, self.admin):
            self.refused(client.post("/api/pattern-folders/move", json={"share_ids": [share["id"]], "folder_id": None}), 404, "share_not_found")
        self.refused(self.ben.post("/api/pattern-folders/move", json={"share_ids": [share["id"]], "folder_id": theirs["id"]}), 404, "folder_not_found")
        self.refused(self.ben.post("/api/pattern-folders/move", json={"share_ids": [share["id"]], "recipe_ids": [recipe], "folder_id": None}), 400, "invalid_request")
        self.assertEqual(counted(self.ana)[theirs["id"]], 0, "Ana's folders never count what she shares")
        # Changed by Ana, it is the same pattern for Ben, where he put it.
        seen = self.ok(self.ana.post("/api/sharing/preview", json={"kind": "pattern", "id": recipe, "recipient": "ben"}))
        replaced = self.ok(self.ana.post(f"/api/shares/{share['id']}/replace", json={"operation_id": new_id(), "expect": seen["expect"]}))["share"]
        self.assertEqual((mine()[replaced["id"]]["folder_id"], counted()[folder["id"]]), (folder["id"], 1))
        self.ok(self.ben.post("/api/pattern-folders/move", json={"share_ids": [replaced["id"]], "folder_id": None}))
        self.assertEqual((mine()[replaced["id"]]["folder_id"], counted()[folder["id"]]), (None, 0))
        self.ok(self.ben.post("/api/pattern-folders/move", json={"share_ids": [replaced["id"]], "folder_id": folder["id"]}))
        # Ended, it is in no folder and counts nowhere; a deleted folder takes its filing along.
        self.ok(self.ana.post(f"/api/shares/{replaced['id']}/end"))
        self.assertEqual(counted()[folder["id"]], 0)
        self.refused(self.ben.post("/api/pattern-folders/move", json={"share_ids": [replaced["id"]], "folder_id": None}), 404, "share_not_found")
        _, again = self.offer("pattern", recipe)
        self.ok(self.ben.post("/api/pattern-folders/move", json={"share_ids": [again["id"]], "folder_id": folder["id"]}))
        self.ok(self.ben.request("DELETE", f"/api/pattern-folders/{folder['id']}", json={"version": folder["version"]}))
        self.assertIsNone(mine()[again["id"]]["folder_id"])
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM share_folder_members WHERE folder_id=?", (folder["id"],)).fetchone()[0], 0)

    def test_only_the_files_of_the_shared_version(self):
        recipe = self.pattern(title="Files")
        _, share = self.offer("pattern", recipe)
        with database() as conn:
            source = conn.execute("SELECT a.id FROM pattern_revision_assets a JOIN pattern_revisions r ON r.id=a.revision_id WHERE r.recipe_id=? AND a.role='source'",
                                  (recipe,)).fetchone()
            other = self.pattern(title="Other")
            conn2 = conn.execute("SELECT a.id FROM pattern_revision_assets a JOIN pattern_revisions r ON r.id=a.revision_id WHERE r.recipe_id=?", (other,)).fetchone()
        for asset in (source, conn2):
            if asset:
                self.refused(self.ben.get(f"/api/shared/{share['id']}/files/{asset['id']}"), 404, "asset_not_found")

    def test_rights_never_reach_further_than_where_a_pattern_comes_from(self):
        recipe = self.pattern(title="Rights")
        body = {"kind": "pattern", "id": recipe, "recipient": "ben"}
        self.refused(self.ana.post("/api/sharing/preview", json={**body, "rights": {"copy": True}}), 409, "rights_not_allowed")
        self.refused(self.ana.post("/api/sharing/preview", json={**body, "basis": "permitted", "rights": {"copy": True}}), 400, "share_statement_needed")
        allowed = self.ok(self.ana.post("/api/sharing/preview", json={**body, "basis": "permitted", "statement": "The designer said yes", "rights": {"copy": True}}))
        self.assertEqual(allowed["shown"]["rights"], {"view": True, "copy": True, "derive": False, "republish": False, "publish": False})
        self.refused(self.ana.post("/api/sharing/preview", json={**body, "rights": {"everything": True}}), 400, "invalid_request")
        adopted = self.ok(self.ana.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": COMMUNITY_BALL, "version": 1}))["recipe_id"]
        community = {"kind": "pattern", "id": adopted, "recipient": "ben"}
        self.refused(self.ana.post("/api/sharing/preview", json={**community, "basis": "own_work"}), 409, "share_basis_fixed")
        self.refused(self.ana.post("/api/sharing/preview", json={**community, "rights": {"derive": True}}), 409, "rights_not_allowed")
        self.assertEqual(self.ok(self.ana.post("/api/sharing/preview", json={**community, "rights": {"copy": True}}))["shown"]["basis"], "community")

    def test_a_permitted_copy_is_made_once_and_stays(self):
        recipe = self.pattern(("ball.pdf", tiny_pdf("Copy round 1"), "application/pdf"), title="Copied ball")
        _, share = self.offer("pattern", recipe, basis="own_work", statement="I made it", rights={"copy": True})
        operation = new_id()
        made = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": operation}))
        self.assertTrue(made["created"])
        again = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": operation}))
        self.assertEqual((again["recipe_id"], again["created"]), (made["recipe_id"], False))
        other = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))
        self.assertEqual((other["recipe_id"], other["created"]), (made["recipe_id"], False))   # another window: the same copy
        copy = self.ok(self.ben.get(f"/api/recipes/{made['recipe_id']}"))
        self.assertEqual(copy["title"], "Copied ball")
        provenance = copy["shared_copy"]
        self.assertEqual((provenance["source_version"], provenance["basis"], provenance["statement"], provenance["credit"]["shared_by"]),
                         (1, "own_work", "I made it", "ana"))
        self.assertEqual(provenance["rights"], {"copy": True, "derive": False, "republish": False, "publish": False})
        self.assertNotIn(recipe, json.dumps(provenance))
        self.assertEqual(self.seen(share["id"])["copy"], made["recipe_id"])
        # The copy is Ben's own: Ana does not see it, and it stays when the share ends and the source goes.
        self.refused(self.ana.get(f"/api/recipes/{made['recipe_id']}"), 404, "pattern_not_found")
        self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.ok(self.ben.get(f"/api/recipes/{made['recipe_id']}"))["shared_copy"]["title"], "Copied ball")
        exported = self.ben.get(f"/api/recipes/{made['recipe_id']}/export?format=json")
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertEqual(json.loads(exported.content)["pattern"]["shared_copy"]["credit"]["shared_by"], "ana")
        # The same request is not for another share; a deleted copy is said to be deleted.
        _, second = self.offer("pattern", self.pattern(title="Second"), basis="own_work", rights={"copy": True})
        self.refused(self.ben.post(f"/api/shared/{second['id']}/copy", json={"operation_id": operation}), 409, "operation_reused")
        copied = self.ok(self.ben.post(f"/api/shared/{second['id']}/copy", json={"operation_id": (deleted := new_id())}))
        self.ok(self.ben.delete(f"/api/recipes/{copied['recipe_id']}"))
        self.refused(self.ben.post(f"/api/shared/{second['id']}/copy", json={"operation_id": deleted}), 409, "share_copy_deleted")

    def test_looking_is_not_copying(self):
        _, share = self.offer("pattern", self.pattern(title="Look only"))
        self.refused(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}), 409, "share_copy_not_allowed")
        _, item = self.offer("item", self.item()["id"])
        self.refused(self.ben.post(f"/api/shared/{item['id']}/copy", json={"operation_id": new_id()}), 409, "share_copy_not_allowed")

    def test_a_copy_passes_on_only_what_it_was_given(self):
        _, share = self.offer("pattern", self.pattern(title="Passed on"), basis="own_work", rights={"copy": True})
        copy = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        self.refused(self.ben.post("/api/sharing/preview", json={"kind": "pattern", "id": copy, "recipient": "cara"}), 409, "share_not_permitted")
        _, open_share = self.offer("pattern", self.pattern(title="Passed on freely"), basis="own_work", rights={"copy": True, "republish": True})
        free = self.ok(self.ben.post(f"/api/shared/{open_share['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        self.refused(self.ben.post("/api/sharing/preview", json={"kind": "pattern", "id": free, "recipient": "cara", "rights": {"derive": True}}), 409, "rights_not_allowed")
        _, onward = self.offer("pattern", free, client=self.ben, to="cara", rights={"copy": True, "republish": True})
        made = self.ok(self.cara.post(f"/api/shared/{onward['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        held = self.ok(self.cara.get(f"/api/recipes/{made}"))["shared_copy"]
        self.assertEqual((held["credit"]["shared_by"], held["earlier"]["shared_by"]), ("ben", "ana"))

    def test_every_later_copy_keeps_the_whole_history_and_its_terms(self):
        original = tiny_pdf("History round 1")
        recipe = self.pattern(("history.pdf", original, "application/pdf"), title="History")
        said = "Invented permission: the designer allows copies passed on to friends"
        _, first = self.offer("pattern", recipe, basis="permitted", statement=said, rights={"copy": True, "republish": True})
        middle = self.ok(self.ben.post(f"/api/shared/{first['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        preview, onward = self.offer("pattern", middle, client=self.ben, to="cara", rights={"copy": True})
        # Cara sees, before she decides anything, who shared it first and on which terms.
        for shown in (preview["shown"], self.seen(onward["id"], self.cara)):
            earlier = shown["inherited"]["earlier"]
            self.assertEqual((shown["basis"], earlier["shared_by"], earlier["basis"], earlier["statement"], earlier["title"], earlier["version"]),
                             ("shared_copy", "ana", "permitted", said, "History", 1))
            self.assertEqual(earlier["rights"], {"copy": True, "derive": False, "republish": True, "publish": False})
            for private in (recipe, middle, first["id"], "share_id", "copied_at"):
                self.assertNotIn(private, json.dumps(shown))
        last = self.ok(self.cara.post(f"/api/shared/{onward['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        # The first pattern changes, its share ends and it is deleted. Every later copy keeps what it was given.
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "History, changed", "description": "", "categories": "", "tags": ""}))
        self.ok(self.ana.post(f"/api/shares/{first['id']}/end"))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        held = self.ok(self.cara.get(f"/api/recipes/{last}"))["shared_copy"]
        self.assertEqual((held["credit"]["shared_by"], held["basis"], held["rights"]), ("ben", "shared_copy", {"copy": True, "derive": False, "republish": False, "publish": False}))
        self.assertEqual((held["earlier"]["shared_by"], held["earlier"]["statement"], held["earlier"]["title"]), ("ana", said, "History"))
        self.assertIsNone(held["earlier"]["earlier"])
        # Every export that carries words carries the history; the original file goes along unchanged, with the history beside it.
        for kind in ("text", "markdown", "textpdf", "json", "zip", "original"):
            answer = self.cara.get(f"/api/recipes/{last}/export?format={kind}")
            self.assertEqual(answer.status_code, 200, f"{kind}: {answer.text[:300]}")
            if kind in ("zip", "original"):
                archive = zipfile.ZipFile(io.BytesIO(answer.content))
                content = archive.read("shared.txt").decode("utf-8")
                self.assertIn(original, [archive.read(name) for name in archive.namelist() if name.endswith(".pdf")], kind)
            elif kind == "textpdf":
                with tempfile.TemporaryDirectory() as folder:
                    (Path(folder) / "a.pdf").write_bytes(answer.content)
                    content = " ".join(texts.read_pdf(Path(folder) / "a.pdf")["content"].split())
            else:
                content = answer.content.decode("utf-8").replace("\\", "")
            for words in ("ana", "ben", said if kind != "textpdf" else said[:40]):
                self.assertIn(words, content, kind)

    def test_community_terms_are_shown_before_a_copy_and_stay_with_it(self):
        adopted = self.ok(self.ana.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": COMMUNITY_BALL, "version": 1}))["recipe_id"]
        preview, share = self.offer("pattern", adopted, rights={"copy": True})
        for shown in (preview["shown"], self.seen(share["id"])):
            community = shown["inherited"]["community"]
            self.assertTrue(community["attribution"] and community["terms_name"] and community["terms"].strip())
            self.assertFalse({"entry_id", "adopted_at"} & set(community))
        made = self.ok(self.ben.post(f"/api/shared/{share['id']}/copy", json={"operation_id": new_id()}))["recipe_id"]
        self.ok(self.ana.post(f"/api/shares/{share['id']}/end"))
        self.ok(self.ana.delete(f"/api/recipes/{adopted}"))
        held = self.ok(self.ben.get(f"/api/recipes/{made}"))["shared_copy"]
        self.assertEqual(held["community"], community)
        for kind in ("text", "markdown"):
            content = self.ben.get(f"/api/recipes/{made}/export?format={kind}").content.decode("utf-8").replace("\\", "")
            for words in (community["terms"].strip().splitlines()[0], "ana"):
                self.assertIn(words.replace("\\", ""), content, kind)

    # ── what belongs to whom ──
    def test_only_ones_own_things_and_only_to_somebody_else(self):
        lot, recipe = self.item()["id"], self.pattern(title="Ana's")
        self.refused(self.ben.post("/api/sharing/preview", json={"kind": "item", "id": lot, "recipient": "cara"}), 404, "item_not_found")
        self.refused(self.ben.post("/api/sharing/preview", json={"kind": "pattern", "id": recipe, "recipient": "cara"}), 404, "pattern_not_found")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "item", "id": lot, "recipient": "ana"}), 409, "share_self")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "project", "id": lot, "recipient": "ben"}), 400, "invalid_request")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "item", "id": lot, "recipient": "ben", "fields": ["purchase_price"]}), 400, "invalid_request")
        self.refused(self.ana.post("/api/sharing/preview", json={"kind": "item", "id": lot, "recipient": "ben", "fields": ["notes"]}), 400, "invalid_request")
        _, share = self.offer("item", lot)
        for client in (self.ben, self.cara):   # nobody else ends, changes or lists it
            self.refused(client.post(f"/api/shares/{share['id']}/end"), 404, "share_not_found")
            self.refused(client.post(f"/api/shares/{share['id']}/replace", json={"operation_id": new_id(), "expect": 1}), 404, "share_not_found")
            self.assertEqual(self.ok(client.get("/api/shares"))["shares"], [])

    def test_one_request_makes_one_share_and_a_change_is_a_new_one(self):
        lot = self.item()
        preview = self.ok(self.ana.post("/api/sharing/preview", json={"kind": "item", "id": lot["id"], "recipient": "ben"}))
        body = {"kind": "item", "id": lot["id"], "recipient": "ben", "operation_id": new_id(), "expect": preview["expect"]}
        first = self.ok(self.ana.post("/api/shares", json=body))
        again = self.ok(self.ana.post("/api/shares", json=body))
        self.assertEqual((first["created"], again["created"], again["share"]["id"]), (True, False, first["share"]["id"]))
        self.refused(self.ana.post("/api/shares", json={**body, "fields": ["brand"]}), 409, "operation_reused")
        self.refused(self.ana.post("/api/shares", json={**body, "operation_id": new_id()}), 409, "share_exists")
        self.refused(self.ana.post("/api/shares", json={**body, "recipient": "cara", "operation_id": new_id(), "expect": preview["expect"] + 1}), 409, "share_changed")
        replaced = self.ok(self.ana.post(f"/api/shares/{first['share']['id']}/replace",
                                         json={"operation_id": new_id(), "expect": preview["expect"], "fields": ["brand"]}))["share"]
        self.assertEqual((replaced["replaces"], replaced["fields"]), (first["share"]["id"], ["brand"]))
        self.refused(self.ana.post(f"/api/shares/{first['share']['id']}/replace", json={"operation_id": new_id(), "expect": preview["expect"]}), 409, "share_ended")
        self.refused(self.ben.get(f"/api/shared/{first['share']['id']}"), 404, "share_not_found")
        self.assertEqual(self.seen(replaced["id"])["item"]["brand"], "Fjord")
        states = {row["id"]: (row["state"], row["ended_by"]) for row in self.ok(self.ana.get("/api/shares"))["shares"]}
        self.assertEqual(states, {first["share"]["id"]: ("ended", "replaced"), replaced["id"]: ("active", "")})

    def test_a_request_is_everything_that_was_asked_for(self):
        recipe = self.pattern(title="Asked")
        body = {"kind": "pattern", "id": recipe, "recipient": "ben", "basis": "permitted", "statement": "The designer said yes", "rights": {"copy": True}}
        preview = self.ok(self.ana.post("/api/sharing/preview", json=body))
        sent = {**body, "operation_id": new_id(), "expect": preview["expect"]}
        first = self.ok(self.ana.post("/api/shares", json=sent))["share"]
        count = lambda: len(self.ok(self.ana.get("/api/shares"))["shares"])
        # The same operation with other terms, another version or another purpose is refused before anything is written.
        for changed in ({"statement": "Another permission"}, {"basis": "own_work"}, {"expect": "another-version"}, {"rights": {"copy": True, "republish": True}},
                        {"recipient": "cara"}, {"id": self.pattern(title="Other")}):
            self.refused(self.ana.post("/api/shares", json={**sent, **changed}), 409, "operation_reused")
        self.refused(self.ana.post(f"/api/shares/{first['id']}/replace", json={key: sent[key] for key in ("operation_id", "expect", "basis", "statement", "rights")}),
                     409, "operation_reused")
        self.assertEqual(count(), 1)
        # Ben chooses another name: the answer that got lost is still the answer to the same request.
        with database(write=True) as conn:conn.execute("UPDATE users SET username='ben.two', username_key='ben.two' WHERE id=?",(self.ben_user['id'],))
        def restore_username():
            with database(write=True) as conn:conn.execute("UPDATE users SET username='ben', username_key='ben' WHERE id=?",(self.ben_user['id'],))
        self.addCleanup(restore_username)
        again = self.ok(self.ana.post("/api/shares", json=sent))
        self.assertEqual((again["created"], again["share"]["id"], again["share"]["to"]), (False, first["id"], "ben.two"))
        # A change has its own request: the same one again is answered, another one with it is refused.
        change = {"operation_id": new_id(), "expect": preview["expect"], "basis": "permitted", "statement": "The designer said yes", "rights": {"copy": False}}
        replaced = self.ok(self.ana.post(f"/api/shares/{first['id']}/replace", json=change))
        self.assertEqual((replaced["created"], replaced["share"]["rights"]["copy"]), (True, False))
        self.assertEqual(self.ok(self.ana.post(f"/api/shares/{first['id']}/replace", json=change))["share"]["id"], replaced["share"]["id"])
        self.refused(self.ana.post(f"/api/shares/{first['id']}/replace", json={**change, "statement": "Changed"}), 409, "operation_reused")
        self.refused(self.ana.post(f"/api/shares/{replaced['share']['id']}/replace", json=change), 409, "operation_reused")   # another target
        self.refused(self.ana.post("/api/shares", json={**sent, "operation_id": change["operation_id"]}), 409, "operation_reused")   # another purpose
        self.assertEqual(count(), 2)

    def test_a_changed_pattern_needs_a_new_look(self):
        recipe = self.pattern(title="Moving")
        body = {"kind": "pattern", "id": recipe, "recipient": "ben"}
        preview = self.ok(self.ana.post("/api/sharing/preview", json=body))
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "Moved", "description": "", "categories": "", "tags": ""}))
        self.refused(self.ana.post("/api/shares", json={**body, "operation_id": new_id(), "expect": preview["expect"]}), 409, "share_changed")

    # ── people and their accounts ──
    def test_accounts_and_names_decide_on_every_read(self):
        _, share = self.offer("item", self.item()["id"])
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-12-01' WHERE username='ana'")
        self.refused(self.ben.get(f"/api/shared/{share['id']}"), 404, "share_not_found")
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at=NULL WHERE username='ana'")
        self.seen(share["id"])
        self.assertNotIn("live", json.dumps(self.ok(self.ana.get("/api/shares"))))   # the owner learns nothing about Ben's account
        self.ok(self.ben.post(f"/api/shared/{share['id']}/remove"))
        self.assertEqual(self.ok(self.ana.get("/api/shares"))["shares"][0]["ended_by"], "recipient")
        _, second = self.offer("item", self.item(name="Second")["id"])
        _, third = self.offer("pattern", self.pattern(title="Third", client=self.ben), client=self.ben, to="ana")
        self.refused(self.ana.delete("/api/sharing/name"),409,"share_account_username")
        self.seen(second["id"])
        self.seen(third["id"],self.ana)
        # Old opt-out endings remain ended after moving to account usernames.
        with database(write=True) as conn:
            conn.execute("UPDATE shares SET state='ended',ended_by='name_off',ended_at='2026-12-01' WHERE id=?",(second["id"],))
        self.hidden(second["id"],self.ben)
        self.ok(self.ben.post(f"/api/shares/{third['id']}/end"))
        self.refused(self.ana.get(f"/api/shared/{third['id']}"),404,"share_not_found")

    def test_a_temporary_password_counts_as_not_there_yet(self):
        unknown = self.ana.post("/api/sharing/preview", json={"kind": "item", "id": self.item()["id"], "recipient": "nobody"})
        _, share = self.offer("item", self.item(name="Lent")["id"])
        _, to_cara = self.offer("item", self.item(name="For Cara")["id"], to="cara")
        with database(write=True) as conn:
            conn.execute("UPDATE users SET temporary_until='2999-01-01' WHERE username='cara'")
        answer = self.ana.post("/api/sharing/preview", json={"kind": "item", "id": self.item(name="Third")["id"], "recipient": "cara"})
        self.assertEqual((answer.status_code, answer.json()), (unknown.status_code, unknown.json()))   # like a name that nobody has
        self.refused(self.ana.post(f"/api/shares/{to_cara['id']}/replace", json={"operation_id": new_id(), "expect": 1}), 404, "share_name_unknown")
        with database() as conn:
            from app.sharing import access
            self.assertFalse(access.is_live(conn, to_cara["id"]))
        # An owner with a temporary password shares nothing until it is replaced.
        with database(write=True) as conn:
            conn.execute("UPDATE users SET temporary_until='2999-01-01' WHERE username='ana'")
        self.refused(self.ben.get(f"/api/shared/{share['id']}"), 404, "share_not_found")
        self.assertEqual(self.ok(self.ben.get("/api/shared"))["shared"], [])
        with database(write=True) as conn:
            conn.execute("UPDATE users SET temporary_until=NULL")
        self.seen(share["id"])

    def test_every_lookup_by_name_counts_and_a_replay_looks_up_nothing(self):
        lot = self.ok(self.cara.post("/api/inventory", json={"type": "tool", "unit": "each", "name": "Hook", "quantity": "1", "operation_id": new_id()}))
        body = {"kind": "item", "id": lot["id"], "recipient": "ben"}
        sent = {**body, "operation_id": new_id(), "expect": self.ok(self.cara.post("/api/sharing/preview", json=body))["expect"]}
        made = self.ok(self.cara.post("/api/shares", json=sent))["share"]   # two lookups so far
        for number in range(names.LOOKUPS - 3):
            self.refused(self.cara.post("/api/sharing/find", json={"name": f"nobody-{number}"}), 404, "share_name_unknown")
        self.refused(self.cara.post("/api/sharing/preview", json={**body, "recipient": "nobody"}), 404, "share_name_unknown")   # the last one
        for path, asked in (("/api/sharing/preview", body), ("/api/sharing/find", {"name": "ben"}), ("/api/shares", {**sent, "operation_id": new_id()})):
            self.refused(self.cara.post(path, json=asked), 429, "share_lookups")
        self.assertEqual(self.ok(self.cara.post("/api/shares", json=sent))["share"]["id"], made["id"])   # the lost answer, without a lookup
        self.ok(self.ana.post("/api/sharing/find", json={"name": "ben"}))   # one person's budget is theirs

    def test_a_deleted_account_takes_what_was_shared_with_it(self):
        self.ok(self.admin.post("/api/admin/users", json={"username": "dora", "password": PASSWORD}))
        dora = self.sign_in("/api/auth/login", "dora")
        self.ok(dora.put("/api/sharing/name", json={"name": "dora"}))
        _, share = self.offer("item", self.item()["id"], to="dora")
        user = next(row for row in self.ok(self.admin.get("/api/admin/users")) if row["username"] == "dora")
        self.ok(self.admin.put(f"/api/admin/users/{user['id']}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{user['id']}"))
        self.assertEqual(self.ok(self.ana.get("/api/shares"))["shares"], [])
        with database() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM shares WHERE id=?", (share["id"],)).fetchone())


class CommunityCreditInExports(unittest.TestCase):
    """The whole attribution of a Community pattern goes along with an export unless all of it is there already: whose it is, the name
    of its terms and the terms. Invented values; the export helpers are called directly."""
    TERMS = {"attribution": "Invented original author", "terms_name": "Invented licence name", "terms": "Invented licence body"}
    HISTORY = {"title": "Invented", "source_version": 2, "credit": {"shared_by": "first.maker"}, "basis": "community", "statement": "",
               "rights": {"copy": True, "derive": False, "republish": False, "publish": False}, "community": TERMS, "earlier": None}

    def subject(self, content, kind="plain", direct=True, originals=()):
        return {"title": "Invented", "community": self.TERMS if direct else None, "shared_copy": None if direct else self.HISTORY,
                "text": {"format": kind, "content": content}, "originals": list(originals)}

    @staticmethod
    def exported(subject):
        from app.recipes import exporting
        return exporting._with_terms(subject)["text"]["content"].replace("\\", "")

    def test_the_licence_body_alone_does_not_count_as_the_attribution(self):
        for kind in ("plain", "markdown"):
            for direct in (True, False):
                content = self.exported(self.subject("Round 1\nInvented licence body", kind, direct))
                for part in self.TERMS.values():
                    self.assertIn(part, content, (kind, direct))
                if not direct:
                    self.assertIn("first.maker", content, kind)   # the sharing history stays

    def test_a_complete_attribution_is_not_added_twice_and_nothing_is_added_without_one(self):
        whole = "Round 1\n" + "\n".join(self.TERMS.values())
        self.assertEqual(self.exported(self.subject(whole)), whole)
        self.assertEqual(self.exported({**self.subject("Round 1"), "community": None}), "Round 1")

    def test_originals_stay_as_they_are_with_the_whole_attribution_beside_them(self):
        import asyncio
        from app.recipes import exporting

        def collect(answer):
            async def read():
                return b"".join([chunk async for chunk in answer.body_iterator])
            return asyncio.run(read()) if hasattr(answer, "body_iterator") else answer.body

        with tempfile.TemporaryDirectory() as folder:
            def original(data):
                path = Path(folder) / f"{len(data)}.txt"
                path.write_bytes(data)
                return {"path": path, "filename": "pattern.txt", "media_type": "text/plain", "kind": "text", "sha256": "", "size": len(data)}
            partial, whole = b"Round 1\nInvented licence body\n", ("Round 1\n" + "\n".join(self.TERMS.values())).encode()
            for direct in (True, False):
                archive = zipfile.ZipFile(io.BytesIO(collect(exporting.originals_answer(self.subject("", direct=direct, originals=[original(partial)])))))
                self.assertEqual(archive.read(next(name for name in archive.namelist() if name.endswith("pattern.txt"))), partial)
                for part in self.TERMS.values():
                    self.assertIn(part, archive.read("terms.txt").decode())
                self.assertEqual("shared.txt" in archive.namelist(), not direct)
            self.assertEqual(collect(exporting.originals_answer(self.subject("", originals=[original(whole)]))), whole)   # all there: the file alone


if __name__ == "__main__":
    unittest.main()
