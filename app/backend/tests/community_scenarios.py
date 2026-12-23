"""The Community catalog and personal copies, run by test_community.py in a fresh process with disposable storage.

leaks() is the judge of privacy: it asks every route that takes a pattern, and everything that
lists, counts or finds patterns, and looks for any trace of somebody else's copy in the answers.
"""
import hashlib
import io
import json
import shutil
import sqlite3
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest import mock

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.community import adoption, catalog
from app.core.database import database
from app.core.paths import DATA_DIR, DATA_ROOT, DB_PATH
from app.core import visibility
from app.main import app
from app.projects import revisions
from app.recipes import importing, labels
from project_scenarios import Household, new_id, picture

RUG, BALL, SQUARE = "stitch-studio/sc-mug-rug", "stitch-studio/amigurumi-ball", "stitch-studio/granny-square"
WORD = "zyxomma"   # only ever written into personal copies
VOLATILE = ("sessions", "app_navigation_progress", "sqlite_sequence")


def written(**more) -> dict:
    return {"title": "Shell edging", "summary": "A row of shells.", "content": "Row 1: 5 dc in every sixth st.\n", "format": "plain", "craft": "crochet", "language": "en",
            "tested": True, "details": {"difficulty": "easy", "terminology": "us"}, "attribution": "Nora Example", "permission": "She wrote it and allowed it.",
            "terms_name": "Household use", "terms": "Only for this household. Do not sell it.", **more}


class Community(Household):
    maxDiff = None

    def setUp(self):
        self.addCleanup(self.tidy)

    def tidy(self):
        """Every test begins without personal copies, and with the catalog as it was shipped."""
        for client in (self.ana, self.ben, self.admin):
            for project in self.ok(client.get("/api/projects"))["projects"]:
                client.delete(f"/api/recipes/{project['recipe_id']}/sessions/{project['id']}")
            for item in self.ok(client.get("/api/recipes", params={"per_page": 200}))["recipes"]:
                self.ok(client.delete(f"/api/recipes/{item['id']}"))
            for item in self.ok(client.get("/api/import/queue"))["items"]:
                self.ok(client.post(f"/api/import/discard/{item['recipe_id']}"))
        self.ok(self.admin.get("/api/work-queue"))   # closes the records of imports that were deleted as patterns
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            for table in ("ai_text_jobs", "community_requests", "community_adoptions", "label_owners", "categories", "tags", "user_action_log"):
                conn.execute(f"DELETE FROM {table}")
            for trigger in ("community_versions_are_kept", "community_entries_are_kept"):
                conn.execute(f"DROP TRIGGER {trigger}")
            conn.execute("DELETE FROM community_versions")
            conn.execute("DELETE FROM community_entries")
            for table, name in (("community_versions", "community_versions_are_kept"), ("community_entries", "community_entries_are_kept")):
                conn.execute(f"CREATE TRIGGER {name} BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT, 'kept'); END")
        catalog.reconcile()

    # ── helpers ──
    def entries(self, client=None) -> dict:
        return {item["id"]: item for item in self.ok((client or self.ana).get("/api/community"))["entries"]}

    def ask(self, entry=RUG, client=None, operation=None, version=1):
        return (client or self.ana).post("/api/community/adoptions", json={"operation_id": operation or new_id(), "entry_id": entry, "version": version})

    def add(self, entry=RUG, client=None, **more) -> str:
        return self.ok(self.ask(entry, client, **more))["recipe_id"]

    def library(self, client=None, **params) -> set[str]:
        return {item["id"] for item in self.ok((client or self.ana).get("/api/recipes", params={"per_page": 200, **params}))["recipes"]}

    def logged(self, action: str) -> list:
        return [(name, json.loads(facts)) for name, facts in self.rows("SELECT username, metadata_json FROM user_action_log WHERE action=?", action)]

    def state(self) -> tuple:
        """Every record and every file. Asking has to leave all of it alone."""
        with closing(sqlite3.connect(DB_PATH)) as conn:
            names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'") if row[0] not in VOLATILE]
            rows = {name: sorted(map(repr, conn.execute(f'SELECT * FROM "{name}"'))) for name in names}
        files = {path.relative_to(DATA_ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                 for folder in (DATA_DIR, revisions.REVISION_DIR) for path in folder.rglob("*") if path.is_file()}
        return rows, files

    def secret_copy(self) -> dict:
        """Ana's copy with everything that could give it away."""
        recipe = self.add(BALL)
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": f"Present {WORD} title", "description": f"{WORD} note", "categories": f"{WORD} category,Toys", "tags": f"{WORD}-tag"}))
        text = self.ok(self.ana.get(f"/api/recipes/{recipe}/text-version"))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": f"{text['content_markdown']}\n{WORD} line\n", "base_updated_at": text["updated_at"]}))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/favorite"))
        project = self.project(recipe, name=f"{WORD} project")["id"]
        made = {"recipe": recipe, "project": project, "session": new_id(), "page": new_id(), "job": new_id(), "chart": new_id(), "job_id": ""}
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:   # as the optional AI would leave them
            stamp = revisions.now()
            def insert(table, **values):
                known = {row[1]: (row[2], row[3], row[4]) for row in conn.execute(f"PRAGMA table_info({table})")}
                for name, (kind, needed, default) in known.items():
                    if needed and default is None and name not in values:
                        values[name] = 0 if "INT" in kind or "REAL" in kind else stamp if name.endswith("_at") else ""
                conn.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' * len(values))})", tuple(values.values()))
            insert("recipe_review_sessions", id=made["session"], recipe_id=recipe, status="in_review")
            insert("recipe_review_pages", id=made["page"], session_id=made["session"], recipe_id=recipe, page_key="p1", reviewed_text=f"{WORD} page")
            insert("recipe_charts", id=made["chart"], recipe_id=recipe)
            insert("ai_text_jobs", id=made["job"], recipe_id=recipe, recipe_title=f"{WORD} job", status="failed", finished_at=stamp, created_at=stamp, dismissed=0)
        return made

    def routes(self, made: dict) -> list[tuple[str, str, str]]:
        """Every route about one pattern, review or job, found in the app itself so that a new one cannot be forgotten:
        method, address, and the same address for something that never existed."""
        ids = {"recipe_id": made["recipe"], "session_id": made["session"], "page_id": made["page"], "chart_id": made["chart"], "job_id": made["job"],
               "filename": "a.png", "page_key": "p1", "asset_path": "a/b.png", "revision_id": self.rows("SELECT id FROM pattern_revisions WHERE recipe_id=?", made["recipe"])[0][0]}
        ids['asset_id'] = self.rows('SELECT id FROM pattern_revision_assets WHERE revision_id=? LIMIT 1', ids['revision_id'])[0][0]
        ids['chart_position'] = '0'
        ids['position'] = '0'
        found = []
        for route in app.routes:
            if not isinstance(route, APIRoute) or not {"recipe_id", "session_id", "job_id"} & set(route.param_convertors) or route.path.startswith("/api/import/"):
                continue
            values = {name: ids[name] for name in route.param_convertors}
            for method in route.methods:
                found.append((method, route.url_path_for(route.name, **values), route.url_path_for(route.name, **{**values, **{
                    name: "never-there" for name in ("recipe_id", "session_id", "job_id") if name in values}})))
        self.assertGreater(len(found), 55)
        return found

    def leaks(self, made: dict, clients: dict) -> list[str]:
        """What somebody else learns about a copy. An empty list is the only good answer."""
        told = []
        for name, client in clients.items():
            for method, address, nowhere in self.routes(made):
                body = {'operation_id': new_id(), 'extraction_id': new_id(), 'connection_id': new_id(), 'craft': 'crochet', 'language': 'en', 'terminology': 'us'} if address.endswith('/import-ai/preview') else {}
                hidden, missing = client.request(method, address, json=body), client.request(method, nowhere, json=body)
                refusal = hidden.status_code == 404 or "owner_required" in hidden.text or (address.startswith('/api/admin/') and hidden.status_code == 403)
                compared = []
                for answer, asked in ((hidden, address), (missing, nowhere)):
                    try:
                        value = answer.json()
                    except ValueError:
                        value = answer.text
                    # This refusal echoes the identifier from the request. It
                    # must echo exactly that identifier and reveal nothing else.
                    detail = value.get('detail') if isinstance(value, dict) else None
                    if address.endswith('/import-ai/preview') and isinstance(detail, dict) and detail.get('recipe_ids') == [str(asked).split('/')[3]]:
                        detail['recipe_ids'] = ['the-requested-pattern']
                    compared.append((answer.status_code, value))
                if not refusal or compared[0] != compared[1]:
                    told.append(f"{name}: {method} {address} -> {hidden.status_code} {hidden.text[:80]} instead of {missing.status_code} {missing.text[:80]}")
            token = client.cookies["knitting_session"]
            for path in ("thumbnail", "pdf", "download", "images/a.png", "pdf-pages/a.png", "review-assets/a/b.png"):
                answer = TestClient(app).get(f"/api/recipes/{made['recipe']}/{path}", params={"token": token})
                if answer.status_code != 404 or "pattern_not_found" not in answer.text:
                    told.append(f"{name}: {path} with a token -> {answer.status_code}")
            for path in ("", "/export", "/text-version"):
                if TestClient(app).get(f"/api/recipes/{made['recipe']}{path}").status_code != 401:
                    told.append(f"nobody: {path}")
            copy_text = "stuffing must not show"
            for label, answer in {
                "library": client.get("/api/recipes", params={"per_page": 200}), "found by title": client.get("/api/recipes", params={"search": WORD}),
                "found by text": client.get("/api/recipes", params={"search": copy_text}), "category": client.get("/api/recipes", params={"category": f"{WORD} category"}),
                "tag": client.get("/api/recipes", params={"tags": f"{WORD}-tag"}), "favorites": client.get("/api/recipes", params={"favorites": True}),
                "categories": client.get("/api/categories", params={"all": True, "details": True}), "assigned categories": client.get("/api/categories"),
                "tags": client.get("/api/tags", params={"all": True, "details": True}), "assigned tags": client.get("/api/tags"),
                "duplicates": client.post("/api/recipes/check-duplicate", data={"title": f"Present {WORD} title"}, files=[("files", ("x.md", self.original(made), "text/markdown"))]),
                "work": client.get("/api/work-queue"), "imports": client.get("/api/import/queue"), "projects": client.get("/api/projects"),
                "community": client.get("/api/community"),
                **({"activity": client.get("/api/admin/user-actions", params={"limit": 1000}), "log": client.get("/api/admin/logs", params={"source": "user_actions", "lines": 1000}),
                    "AI log": client.get("/api/admin/logs", params={"source": "ai", "lines": 1000}), "curation": client.get("/api/admin/community"),
                    "accounts": client.get("/api/admin/users")} if name == "administrator" else {})}.items():
                if answer.status_code != 200:
                    told.append(f"{name}: {label} -> {answer.status_code} {answer.text[:100]}")
                elif WORD in answer.text or made["recipe"] in answer.text or made["job"] in answer.text:
                    told.append(f"{name}: {label}")
        return told

    def original(self, made: dict) -> bytes:
        return catalog.version_of(*self.version(BALL))["content"].encode()

    def version(self, entry: str, number: int = 1):
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        return conn, entry, number

    # ── the catalog ──
    def test_the_catalog_is_for_people_who_are_signed_in(self):
        entries = self.entries()
        self.assertEqual(len(entries), 6)
        self.assertTrue(all(item["mine"] is None and item["tested"] is False and item["language"] == "en" and item["terminology"] == "us" and item["version"] == 1 for item in entries.values()))
        self.assertEqual(self.library(), set(), "nobody's library is filled for them")
        before = self.state()
        guest = TestClient(app)
        for method, path in (("GET", "/api/community"), ("GET", f"/api/community/entries/{RUG}"), ("POST", "/api/community/adoptions"), ("GET", "/api/admin/community"),
                             ("GET", f"/api/admin/community/entries/{RUG}"), ("POST", "/api/admin/community"), ("PUT", f"/api/admin/community/entries/{RUG}"), ("PUT", f"/api/admin/community/state/{RUG}")):
            answer = guest.request(method, path, json={})
            self.assertEqual(answer.status_code, 401, f"{method} {path}")
            self.assertNotIn("Mug Rug", answer.text)
            if "/admin/" in path:
                self.assertEqual(self.ana.request(method, path, json={}).status_code, 403, f"{method} {path}")
        shown = self.ok(self.ben.get(f"/api/community/entries/{RUG}"))
        self.assertIn("Not physically tested", shown["content"])
        self.assertIn("MIT License", shown["terms_name"])
        self.assertIn("Permission is hereby granted", shown["terms"])
        self.refused(self.ben.get("/api/community/entries/stitch-studio/none"), 404, "community_not_found")
        self.assertEqual(self.state(), before)

    def test_st167_the_catalog_a_page_at_a_time(self):
        """ST-167: POST /api/community/page and its guest twin: the offered catalog in its own order, a keyset cursor
        that holds while entries come and go, filters and folded words applied by the server, facets of what is
        offered only. GET /api/community is unchanged."""
        page = lambda client=None, **body: (client or self.ana).post("/api/community/page", json=body)
        publish = lambda entry: self.ok(self.admin.put(f"/api/admin/community/state/{entry['id']}",
                                                       json={"action": "publish", "revision": entry["revision"], "version": 1}))
        made = {}
        for key, title, more in (("echarpe-one", "Écharpe", {}), ("echarpe-two", "écharpe", {"language": "fr"}),
                                 ("zebra-knit", "Zebra knit", {"craft": "knitting", "details": {"difficulty": "advanced", "terminology": "uk"}}),
                                 ("omega-cowl", "Ωmega", {}), ("tie-mug-rug", "Mug rug", {})):
            made[key] = publish(self.ok(self.admin.post("/api/admin/community", json={"key": key, **written(title=title, **more)})))
        self.ok(self.admin.post("/api/admin/community", json={"key": "secret-draft", **written(title="Hidden draft", summary="queued words")}))
        whole = self.ok(self.ana.get("/api/community"))["entries"]
        order = [entry["id"] for entry in whole]
        self.assertNotIn("local/secret-draft", order)

        def read_all(limit, **choice):
            seen, after = [], None
            while True:
                answer = self.ok(page(limit=limit, **choice, **({"after": after} if after else {})))
                seen += [entry["id"] for entry in answer["entries"]]
                after = answer["next"]
                if not after:
                    return seen, answer
        for limit in (1, 3, 48):
            with self.subTest(limit=limit):
                seen, last = read_all(limit)
                self.assertEqual(seen, order, "the GET's own order, nothing twice and nothing missed")
                self.assertEqual(last["total"], len(order))
        self.assertEqual(self.ok(page(limit=48))["entries"], whole, "the same fields as the whole list")
        facets = self.ok(page(limit=1))["facets"]
        self.assertEqual(set(facets), {"craft", "difficulty", "language", "terminology"})
        self.assertEqual((facets["craft"], "advanced" in facets["difficulty"], facets["terminology"]), (["crochet", "knitting"], True, ["uk", "us"]))
        self.assertNotIn("Hidden", json.dumps(self.ok(page(limit=48, words="queued"))), "a draft is in no page, facet or total")
        self.assertEqual(self.ok(page(limit=48, words="queued"))["total"], 0)
        # Words folded as the browser folds them, filters as exact values, together.
        self.assertEqual(sorted(read_all(2, words="ECHARPE")[0]), ["local/echarpe-one", "local/echarpe-two"])
        self.assertEqual(read_all(2, words="echarpe", language="fr")[0], ["local/echarpe-two"])
        self.assertEqual(read_all(2, craft="knitting")[0], ["local/zebra-knit"])
        self.assertEqual(read_all(2, difficulty="advanced", terminology="uk")[0], ["local/zebra-knit"])
        self.assertEqual(self.ok(page(limit=5, craft="knitting", words="nothing-like-this")), {"entries": [], "total": 0, "next": None, "facets": facets})
        # Entries published or withdrawn between two pages neither repeat nor push others out.
        first = self.ok(page(limit=3))
        shown = [entry["id"] for entry in first["entries"]]
        self.ok(self.admin.put(f"/api/admin/community/state/{shown[0]}", json={"action": "archive", "revision": self.ok(
            self.admin.get(f"/api/admin/community/entries/{shown[0]}"))["revision"]}))
        publish(self.ok(self.admin.post("/api/admin/community", json={"key": "aardvark", **written(title="Aardvark cowl")})))
        rest, after = [], first["next"]
        while after:
            answer = self.ok(page(limit=3, after=after))
            rest += [entry["id"] for entry in answer["entries"]]
            after = answer["next"]
        now = [entry["id"] for entry in self.ok(self.ana.get("/api/community"))["entries"]]
        self.assertEqual(rest, [one for one in now if one not in shown and now.index(one) > now.index(shown[-1])])
        self.assertFalse(set(rest) & set(shown))
        self.assertIn("local/aardvark", now)
        self.assertNotIn("local/aardvark", rest, "published before the cursor: it comes with the next fresh reading")
        for body in ({"limit": 0}, {"limit": 49}, {"limit": "3"}, {"limit": True}, {"after": "!!"}, {"after": "e30"}, {"after": "x" * 3000},
                     {"after": 5}, {"more": 1}, {"words": 5}, {"words": "w" * 201}, {"craft": "c" * 41}, {"craft": None}):
            with self.subTest(body=body):
                self.refused(page(**{"limit": 3, **body}), 400, "invalid_request")
        # Guests: refused until an administrator opens Community to them, then the guest fields only.
        guest = TestClient(app)
        self.assertEqual(guest.post("/api/community/page", json={"limit": 3}).status_code, 401)
        self.refused(guest.post("/api/public/community/page", json={"limit": 3}), 403, "community_not_public")
        current = self.ok(self.admin.get("/api/admin/access"))
        opened = {"revision": current["revision"], "registration_mode": current["registration_mode"],
                  "allow_guest_browsing": True, "community_visible_to_guests": True}
        changed = self.ok(self.admin.put("/api/admin/access", json=opened))
        self.addCleanup(lambda: self.admin.put("/api/admin/access", json={**opened, "revision": self.ok(self.admin.get("/api/admin/access"))["revision"],
                                                                            "allow_guest_browsing": False, "community_visible_to_guests": False}))
        self.assertTrue(changed["community_visible_to_guests"])
        looked = self.ok(guest.post("/api/public/community/page", json={"limit": 48}))
        listed = self.ok(guest.get("/api/public/community"))["entries"]
        self.assertEqual(looked["entries"], listed, "the guest page lists exactly what the guest list lists")
        self.assertTrue(all("mine" not in entry and "version" not in entry for entry in looked["entries"]))
        self.assertEqual(guest.post("/api/public/community/page", json={"limit": 2}).headers["cache-control"], "no-store")

    # ── one's own copy ──
    def test_a_copy_is_an_ordinary_pattern_of_one_person(self):
        earlier = self.pattern(title="Single Crochet Mug Rug")
        self.assertRegex(earlier, "^single-crochet-mug-rug-[0-9a-f]{10}$")
        answer = self.ok(self.ask())
        recipe = answer["recipe_id"]
        self.assertEqual((answer["created"], answer["version"]), (True, 1))
        self.assertFalse((DATA_DIR / recipe / importing.NOTE).exists())
        entry = self.ok(self.ana.get(f"/api/community/entries/{RUG}"))
        self.assertEqual(entry["mine"], {"recipe_id": recipe, "version": 1})
        self.assertIsNone(self.entries(self.ben)[RUG]["mine"])
        shown = self.ok(self.ana.get(f"/api/recipes/{recipe}"))
        self.assertEqual((shown["title"], shown["file_type"], shown["text_state"], shown["details"]["difficulty"], shown["details"]["terminology"]),
                         ("Single Crochet Mug Rug", "text", "original", "beginner", "us"))
        self.assertEqual((shown["community"]["attribution"], shown["community"]["terms_name"], shown["community"]["version"], shown["community"]["tested"]),
                         ("Stitch Studio starter collection", "MIT License", 1, False))
        self.assertEqual(self.library(), {earlier, recipe})
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{recipe}/text-version"))["content_markdown"], entry["content"])
        [original] = self.ok(self.ana.get(f"/api/recipes/{recipe}/originals"))["originals"]
        self.assertEqual((original["origin"], original["filename"], original["sha256"]), ("community", "Single Crochet Mug Rug.md", hashlib.sha256(entry["content"].encode()).hexdigest()))
        # Edited, its history, a favorite, and a project that keeps the version it began with.
        project = self.project(recipe)
        text = self.ok(self.ana.get(f"/api/recipes/{recipe}/text-version"))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": "Mine now", "base_updated_at": text["updated_at"]}))
        self.refused(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": "Late", "base_updated_at": text["updated_at"]}), 409, "stale")
        history = self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))["revisions"]
        self.assertEqual(len(history), 2)
        self.ok(self.count(project["id"], "row", 4))
        pinned = self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "markdown"})
        self.assertEqual(pinned.text, entry["content"])
        self.ok(self.ana.put(f"/api/recipes/{recipe}/favorite"))
        self.assertEqual(self.library(favorites=True), {recipe})
        self.assertEqual(self.library(search="counted rows"), {recipe})
        # It cannot go while the project is there.
        self.assertEqual(self.refused(self.ana.delete(f"/api/recipes/{recipe}"), 409, "pattern_in_use")["projects"], {"own": 1, "project_ids": [project['id']], "attached": 0})
        # Somebody else's copy of the same entry has nothing to do with it.
        bens = self.add(client=self.ben)
        self.assertNotEqual(bens, recipe)
        self.assertEqual((self.library(self.ben), self.library(self.ana), self.library(self.admin)), ({bens}, {earlier, recipe}, set()))
        self.assertEqual(self.ok(self.ben.get(f"/api/recipes/{bens}/text-version"))["content_markdown"], entry["content"])

    def test_terms_go_along_with_every_export(self):
        self.ok(self.admin.post("/api/admin/community", json={"key": "edging-1", **written()}))
        self.ok(self.admin.put("/api/admin/community/state/local/edging-1", json={"revision": 1, "action": "publish", "version": 1}))
        for entry, terms in ((RUG, "Permission is hereby granted"), ("local/edging-1", "Only for this household. Do not sell it.")):
            recipe = self.add(entry)
            self.ok(self.ana.put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": "All of it rewritten"}))
            project = self.project(recipe)["id"]
            for base in (f"/api/recipes/{recipe}/export", f"/api/projects/{project}/export"):
                export = lambda kind: self.ana.get(base, params={"format": kind})
                for kind in ("text", "markdown"):
                    self.assertIn(terms, export(kind).text.replace("\\", ""), (entry, kind))
                manifest = json.loads(export("json").content)
                self.assertEqual((manifest["pattern"]["community"]["entry_id"], manifest["pattern"]["community"]["version"]), (entry, 1))
                self.assertIn(terms, manifest["pattern"]["community"]["terms"])
                self.assertTrue(export("textpdf").content.startswith(b"%PDF"))
                with zipfile.ZipFile(io.BytesIO(export("zip").content)) as archive:
                    self.assertIn(terms, archive.read("terms.txt").decode())
                    for item in json.loads(archive.read("manifest.json"))["files"]:
                        self.assertEqual(hashlib.sha256(archive.read(item["path"])).hexdigest(), item["sha256"])
                original = export("original").content
                if original.startswith(b"PK"):
                    with zipfile.ZipFile(io.BytesIO(original)) as archive:
                        original = b"".join(archive.read(name) for name in archive.namelist())
                self.assertIn(terms.encode(), original)
        ordinary = json.loads(self.ana.get(f"/api/recipes/{self.pattern()}/export", params={"format": "json"}).content)
        self.assertIsNone(ordinary["pattern"]["community"])

    # ── one request, one copy ──
    def test_a_repeated_request_makes_one_copy(self):
        operation = new_id()
        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(lambda _: self.ok(self.ask(operation=operation)), range(8)))
        self.assertEqual((len({item["recipe_id"] for item in answers}), sum(item["created"] for item in answers)), (1, 1))
        recipe = answers[0]["recipe_id"]
        with ThreadPoolExecutor(8) as pool:   # two windows, each with a request of its own
            others = list(pool.map(lambda _: self.ok(self.ask()), range(8)))
        self.assertEqual({(item["recipe_id"], item["created"]) for item in others}, {(recipe, False)})
        self.assertEqual(self.library(), {recipe})
        self.refused(self.ask(BALL, operation=operation), 409, "operation_reused")
        self.assertEqual(self.add(operation=operation, client=self.ben) == recipe, False, "the same number from somebody else is another request")
        for wrong in ({"operation_id": "x y"}, {"version": "1"}, {"version": True}, {"entry_id": ""}, {"more": 1}):
            self.assertEqual(self.ana.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": SQUARE, "version": 1, **wrong}).status_code, 400, wrong)
        self.refused(self.ask("stitch-studio/none"), 404, "community_not_found")
        self.refused(self.ask(SQUARE, version=2), 409, "community_changed")

    def test_a_deleted_copy_does_not_come_back_by_itself(self):
        first, second = new_id(), new_id()
        recipe = self.add(operation=first)
        self.assertEqual(self.add(operation=second), recipe)   # answered with the copy of the first
        kept = self.state()[1]
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))
        self.assertFalse((DATA_DIR / recipe).exists())
        self.assertEqual([path for path in self.state()[1] if path in kept], [], "nothing of it stays in storage")
        before = self.state()
        for operation in (first, second):
            self.refused(self.ask(operation=operation), 409, "community_copy_deleted")
        self.assertEqual(self.state(), before)
        self.assertIsNone(self.entries()[RUG]["mine"])
        again = self.ok(self.ask())
        self.assertTrue(again["created"] and again["recipe_id"] != recipe)
        for operation in (first, second):
            self.refused(self.ask(operation=operation), 409, "community_copy_deleted")
        self.assertEqual(self.library(), {again["recipe_id"]})

    def test_a_failure_or_a_stopped_server_leaves_nothing(self):
        class Stopped(BaseException):
            pass
        before = self.state()
        operation = new_id()
        for step in ("search.update", "revisions.record", "originals.add"):
            module, name = step.split(".")
            with mock.patch.object(getattr(adoption, module), name, side_effect=OSError("disk full")), self.assertRaises(OSError):
                self.ask(operation=operation)
            self.assertEqual(self.state(), before, step)
            with mock.patch.object(getattr(adoption, module), name, side_effect=Stopped), mock.patch.object(importing, "_forget_folder"), self.assertRaises(Stopped):
                adoption.add({"operation_id": operation, "entry_id": RUG, "version": 1}, self.ana_user)
            self.assertNotEqual(self.state(), before, step)
            importing.recover()
            self.assertEqual(self.state(), before, step)
        recipe = self.add(operation=operation)   # the request that never got an answer
        importing._write_note(DATA_DIR / recipe, recipe, [])   # stopped after everything was saved
        importing.recover()
        self.assertEqual(sorted(path.name for path in (DATA_DIR / recipe).iterdir()), [])
        self.assertEqual(self.library(), {recipe})

    # ── nobody else ──
    def test_nobody_else_learns_of_a_copy_or_changes_it(self):
        counted = ("recipes", "categories", "tags", "recipes_with_categories", "recipes_with_tags", "uncategorized_recipes", "untagged_recipes", "category_coverage", "tag_coverage")
        others = {"member": self.ben, "administrator": self.admin}
        for client in others.values():
            self.ok(client.post("/api/categories", json={"name": "Toys"}))   # they happen to use the same word
        numbers = {name: [self.ok(client.get("/api/stats"))[key] for key in counted] for name, client in others.items()}
        made = self.secret_copy()
        before = self.state()
        self.assertEqual(self.leaks(made, others), [])
        for name, client in others.items():
            self.assertEqual([self.ok(client.get("/api/stats"))[key] for key in counted], numbers[name])
            [toys] = self.ok(client.get("/api/categories", params={"all": True, "details": True}))
            self.assertEqual(toys, {"name": "Toys", "usage_count": 0})
            self.refused(client.post("/api/projects", json={"recipe_id": made["recipe"]}), 404, "pattern_not_found")
            self.refused(client.get(f"/api/projects/{made['project']}"), 404, "project_not_found")
            for action in ("cancel", "dismiss", "approve", "retry"):
                self.assertEqual(client.post(f"/api/work-queue/ai/{made['job']}/{action}", json={}).status_code, 404 if action in ("cancel", "dismiss") else 403)
        self.assertEqual(self.state(), before, "asking changed something")
        # Its owner sees all of it.
        self.assertEqual(self.library(search=WORD), {made["recipe"]})
        self.assertEqual(self.library(category=f"{WORD} category"), {made["recipe"]})
        self.assertEqual({item["name"]: item["usage_count"] for item in self.ok(self.ana.get("/api/categories", params={"all": True, "details": True}))}, {"Toys": 1, f"{WORD} category": 1})
        self.assertIn(made["job"], self.ana.get("/api/work-queue").text)
        self.assertEqual(self.ok(self.ana.get("/api/stats"))["recipes"], 1)

    def test_the_judge_of_privacy_notices_a_gap(self):
        """The same question with each part of the rule taken away. Otherwise an empty list would say nothing."""
        made, others = self.secret_copy(), {"member": self.ben, "administrator": self.admin}
        everything = lambda column: f"({column} IS NOT NULL AND ? IS NOT NULL)"
        gaps = {
            "lists": (mock.patch.object(visibility, "in_library", everything), mock.patch.object(labels, "in_library", everything), mock.patch.object(importing, "in_library", everything)),
            "addresses": (mock.patch.object(visibility, "_state", lambda conn, recipe_id, user_id: "there" if recipe_id == made["recipe"] else "gone"),),
            "labels": (mock.patch.object(labels, "_KNOWN", "('{kind}'<>'' AND ? IS NOT NULL)"),),
        }
        expected = {"lists": ("member: library", "member: found by text", "member: duplicates", "member: work", "administrator: AI log"),
                    "addresses": (f"member: GET /api/recipes/{made['recipe']} ", f"administrator: DELETE /api/recipes/{made['recipe']}/annotations/p1 ",
                                  f"member: POST /api/review-sessions/{made['session']}/pause ", "administrator: download with a token"),
                    "labels": ("member: categories", "administrator: tags")}
        self.assertEqual(self.leaks(made, others), [])
        for name, patches in gaps.items():
            routes = [item for item in self.routes(made) if item[0] == "GET" or item[1].endswith(("/annotations/p1", "/pause"))]
            with self.subTest(name), mock.patch.object(self, "routes", lambda made: routes):
                for patch in patches:
                    patch.start()
                try:
                    told = self.leaks(made, others)
                finally:
                    for patch in patches:
                        patch.stop()
                for leak in expected[name]:
                    self.assertTrue(any(item.startswith(leak.rstrip()) for item in told), (leak, told))

    def test_changing_many_patterns_never_reaches_a_hidden_one(self):
        other, mine, bens = self.pattern(title="Another bear"), self.add(BALL), self.add(BALL, self.ben)
        before = self.state()
        change = lambda client, *ids: client.put("/api/recipes/bulk-update", json={"ids": list(ids), "tags": ["bulk"], "categories": ["Bulk"]})
        for client, own, hidden in ((self.ben, bens, mine), (self.ben, bens, other), (self.ana, mine, bens)):
            for ids in ((hidden,), (own, hidden), (hidden, own)):
                self.assertEqual(self.refused(change(client, *ids), 404, "pattern_not_found")["recipe_ids"], [hidden])
        self.assertEqual(self.refused(change(self.admin, mine, "never-there", bens), 404, "pattern_not_found")["recipe_ids"], [mine, "never-there", bens])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.ok(change(self.ana, other, mine))["updated"], 2)
        self.assertEqual({item["name"]: item["usage_count"] for item in self.ok(self.ana.get("/api/tags", params={"details": True}))}, {"bulk": 2})
        self.assertEqual({item["name"]: item["usage_count"] for item in self.ok(self.ben.get("/api/tags", params={"details": True}))}, {})
        self.assertEqual(self.logged("recipes_labelled"), [("ana", {"patterns": 2, "tags": 1, "categories": 1})])
        self.assertEqual(self.ok(self.admin.get("/api/admin/user-actions", params={"action": "recipes_labelled"}))["items"], [])

    def test_labels_are_each_persons_own(self):
        names = lambda client: {item["name"]: item["usage_count"] for item in self.ok(client.get("/api/tags", params={"all": True, "details": True}))}
        put = lambda client, recipe, tags: self.ok(client.put(f"/api/recipes/{recipe}", data={"title": "x", "tags": tags}))
        mine, bens = self.add(BALL), self.add(BALL, self.ben)
        self.ok(self.ana.post("/api/tags", json={"name": "surprise"}))
        self.assertEqual((names(self.ana), names(self.ben), names(self.admin)), ({"surprise": 0}, {}, {}))
        put(self.ana, mine, "surprise,toys")
        put(self.ben, bens, "toys")
        self.assertEqual((names(self.ana), names(self.ben), names(self.admin)), ({"surprise": 1, "toys": 1}, {"toys": 1}, {}))
        # Guessing the name of one is like guessing any other name.
        before = self.state()
        self.assertEqual(self.admin.delete("/api/tags/surprise").json(), self.admin.delete("/api/tags/never-there").json())
        self.assertEqual(self.state(), before)
        self.assertEqual(self.ok(self.ana.delete("/api/tags/toys"))["usage_count"], 1)
        self.assertEqual((names(self.ana), names(self.ben)), ({"surprise": 1}, {"toys": 1}))
        self.assertEqual((self.library(tags="toys"), self.library(self.ben, tags="toys"), self.library(self.ben, search="toys")), (set(), {bens}, {bens}))
        # Somebody else comes up with the same word. The answer says nothing about hers.
        known, new = (self.admin.post("/api/tags", json={"name": name}) for name in ("surprise", "never-used"))
        self.assertEqual((known.status_code, known.text), (new.status_code, new.text.replace("never-used", "surprise")))
        self.assertEqual((names(self.admin)["surprise"], names(self.ana)["surprise"]), (0, 1))
        self.assertNotIn("surprise", self.admin.get("/api/admin/user-actions", params={"limit": 1000}).text)

    # ── labels, where imports wait as well ──
    def waits(self, client, title, **labels) -> str:
        """An import that its owner has not confirmed yet, with labels on it."""
        recipe = self.ok(client.post("/api/import/text", json={"text": f"{title}: ch 12, sc across", "title": title, "format": "plain"}))["recipe_id"]
        self.ok(client.put(f"/api/recipes/{recipe}", data={"title": title, **labels}))
        return recipe

    def known(self, client) -> dict:
        """The labels that somebody hears of, with the number of patterns."""
        return {item["name"]: item["usage_count"] for kind in ("categories", "tags") for item in self.ok(client.get(f"/api/{kind}", params={"all": True, "details": True}))}

    def belongings(self, recipe: str) -> tuple:
        """Every record that names this pattern, what it can be found by, its labels in words, and its files."""
        with closing(sqlite3.connect(DB_PATH)) as conn:
            records = {}
            for [name] in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{name}")') if row[1] in ("recipe_id", "id")]
                if columns and (found := conn.execute(f"""SELECT * FROM "{name}" WHERE {' OR '.join(f'{column}=?' for column in columns)}""", [recipe] * len(columns)).fetchall()):
                    records[name] = sorted(map(repr, found))
            words = [sorted(conn.execute(f"SELECT x.id, x.name FROM {table} x JOIN {links} l ON l.{column}=x.id WHERE l.recipe_id=?", (recipe,))) for table, links, column in labels.KINDS.values()]
        return records, words, {path.name: path.read_bytes() for path in (DATA_DIR / recipe).rglob("*") if path.is_file()}

    def lost(self, who: str) -> list[str]:
        """What of other people's is different after this person removed both labels. An empty list is the only good answer.

        Everybody has one category and one tag of the same names on a copy, and on an import that waits."""
        self.tidy()
        on = {"categories": "Gifts", "tags": "winter"}
        people = {"ana": self.ana, "ben": self.ben, "admin": self.admin}
        self.made = {}
        for name, client in people.items():
            self.made[name] = self.add(BALL, client)
            self.ok(client.put(f"/api/recipes/{self.made[name]}", data={"title": name, **on}))
            self.made[f"{name}'s import"] = self.waits(client, f"Import of {name}", **on)
        protected = [name for name in self.made if not name.startswith(who)]
        before = {name: self.belongings(self.made[name]) for name in protected}
        self.told = [self.ok(people[who].delete(address)) for address in ("/api/categories/Gifts", "/api/tags/winter")]
        return [name for name in protected if self.belongings(self.made[name]) != before[name]]

    def test_removing_a_label_leaves_everybody_elses_alone(self):
        for who, client in (("ana", self.ana), ("admin", self.admin)):
            with self.subTest(who):
                self.assertEqual(self.lost(who), [])
                self.assertEqual([answer["usage_count"] for answer in self.told], [1, 1])   # an import that waits is not counted
                for action in ("category_deleted", "tag_deleted"):
                    self.assertEqual(self.logged(action), [(who, {"patterns": 1})])
                    self.assertEqual(len(self.ok(self.admin.get("/api/admin/user-actions", params={"action": action}))["items"]), who == "admin")
                self.assertEqual({name for name, recipe in self.made.items() if self.belongings(recipe)[1] == [[], []]}, {who, f"{who}'s import"})
                self.assertEqual((self.known(client), self.known(self.ben)), ({}, {"Gifts": 1, "winter": 1}))
                before = self.state()   # and for this person the labels are now like any that never were
                for kind, name in (("categories", "Gifts"), ("tags", "winter")):
                    again, never = client.delete(f"/api/{kind}/{name}"), client.delete(f"/api/{kind}/never-there")
                    self.assertEqual((again.status_code, again.text), (never.status_code, never.text))
                self.assertEqual(self.state(), before)

    def test_the_judge_of_removed_labels_notices_a_gap(self):
        real = labels.delete

        def careless(conn, kind, name, user):
            _, links, column = labels.KINDS[kind]
            conn.execute(f"DELETE FROM {links} WHERE {column}=(SELECT id FROM {labels.KINDS[kind][0]} WHERE name=?) AND recipe_id NOT IN (SELECT recipe_id FROM pattern_owners WHERE user_id=?)", (name, user["id"]))
            return real(conn, kind, name, user)
        with mock.patch.object(labels, "delete", careless):
            self.assertEqual(self.lost("ana"), ["ben", "ben's import", "admin", "admin's import"])

    def test_labels_of_an_import_that_waits(self):
        owners = lambda: self.rows("SELECT kind, name FROM label_owners ORDER BY kind")
        words = lambda: (self.rows("SELECT name FROM categories"), self.rows("SELECT name FROM tags"), owners())
        waiting = self.waits(self.ben, "Only here", categories="Gifts", tags="winter")
        self.assertEqual((self.known(self.ben), self.known(self.ana), self.known(self.admin)), ({"Gifts": 0, "winter": 0}, {}, {}))
        self.ok(self.ben.delete("/api/tags/winter"))
        self.assertEqual(self.belongings(waiting)[1][1], [])
        done = self.ok(self.ben.post(f"/api/import/confirm/{waiting}", json={"title": "Only here", "categories": "Gifts", "tags": "winter"}))["recipe_id"]
        self.assertEqual((self.known(self.ben), self.known(self.ana), self.known(self.admin)), ({"Gifts": 1, "winter": 1}, {}, {}))
        self.ok(self.ben.delete(f"/api/recipes/{done}"))
        self.ok(self.ben.post(f"/api/import/discard/{self.waits(self.ben, 'Given up', categories='Gifts')}"))
        self.assertEqual(self.known(self.ben), {"Gifts": 0, "winter": 0})   # he still knows them, and can remove them
        self.ok(self.ben.delete("/api/categories/Gifts"))
        self.assertEqual(words(), ([], [("winter",)], [("tag", "winter")]))
        # The account goes, and with it the import and the words that nobody else knows.
        eve = self.ok(self.admin.post("/api/admin/users", json={"username": f"eve-{new_id()[:6]}", "password": "a-disposable-password"}))
        self.waits(self.sign_in("/api/auth/login", eve["username"]), "Hers", categories="Gifts", tags="winter")
        self.ok(self.admin.put(f"/api/admin/users/{eve['id']}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{eve['id']}"))
        self.assertEqual(words(), ([], [("winter",)], [("tag", "winter")]))

    def test_a_pattern_from_before_keeps_its_labels_and_nobody_hears_of_them(self):
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute("INSERT INTO recipes (id, title, file_type, created_date) VALUES ('from-before', 'From before', 'text', '2026-01-01')")
            conn.execute("INSERT INTO tags (name) VALUES ('winter')")
            conn.execute("INSERT INTO recipe_tags SELECT 'from-before', id FROM tags")
        before = self.belongings("from-before")
        self.assertEqual([self.known(client) for client in (self.ana, self.ben, self.admin)], [{}, {}, {}])
        self.ok(self.ana.post("/api/tags", json={"name": "winter"}))
        self.assertEqual(self.ok(self.ana.delete("/api/tags/winter"))["usage_count"], 0)
        self.assertEqual((self.belongings("from-before"), self.rows("SELECT * FROM label_owners")), (before, []))
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            for table, column in (("recipe_tags", "recipe_id"), ("recipes", "id")):
                conn.execute(f"DELETE FROM {table} WHERE {column}='from-before'")

    def test_giving_up_an_import_tells_nobody_its_name(self):
        for give_up in (lambda recipe: self.ben.delete(f"/api/recipes/{recipe}"), lambda recipe: self.ben.post(f"/api/import/discard/{recipe}")):
            self.ok(give_up(self.waits(self.ben, f"{WORD} present", tags=f"{WORD}-tag")))
            for path in ("/api/admin/user-actions?limit=1000", "/api/admin/logs?source=user_actions&lines=1000", "/api/tags?all=true"):
                self.assertNotIn(WORD, self.admin.get(path).text, path)

    def test_a_deleted_copy_tells_nothing_afterwards(self):
        made = self.secret_copy()
        self.ok(self.ana.delete(f"/api/recipes/{made['recipe']}/sessions/{made['project']}"))
        self.ok(self.ana.delete(f"/api/recipes/{made['recipe']}"))
        for path in ("/api/admin/user-actions?limit=1000", "/api/admin/logs?source=user_actions&lines=1000", "/api/admin/logs?source=ai&lines=1000", "/api/work-queue", "/api/recipes",
                     "/api/categories?all=true", "/api/tags?all=true"):
            answer = self.admin.get(path)
            self.assertEqual(answer.status_code, 200)
            self.assertNotIn(WORD, answer.text, path)
            self.assertNotIn(made["recipe"], answer.text, path)

    def test_turning_pictures_into_pdfs_is_about_ones_own(self):
        from app.admin import service as admin

        own, hers = (self.pattern(("a.png", picture(colour), "image/png"), client=client) for client, colour in ((self.admin, "red"), (self.ana, "blue")))
        person = self.ok(self.admin.get("/api/auth/me"))
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute("INSERT INTO recipe_pdf_migration_jobs (id, status, started_by, started_at, user_id) VALUES (?, 'running', 'admin', '2026-01-01', ?)", (job := new_id(), person["id"]))
        with mock.patch.object(admin, "convert_images_to_pdf") as converted:
            admin._run_pdf_migration_job(job, person)
        self.assertEqual([call.args[0] for call in converted.call_args_list], [own])

    # ── accounts ──
    def test_an_account_stays_while_patterns_are_its_own(self):
        eve = self.ok(self.admin.post("/api/admin/users", json={"username": f"eve-{new_id()[:6]}", "password": "a-disposable-password"}))
        client = self.sign_in("/api/auth/login", eve["username"])
        recipe = self.add(client=client)
        self.ok(client.put(f"/api/recipes/{recipe}", data={"title": "Mine", "tags": "only-eve,both"}))
        self.ok(self.ana.put(f"/api/recipes/{self.add()}", data={"title": "x", "tags": "both"}))
        self.ok(self.admin.put(f"/api/admin/users/{eve['id']}", json={"active": False}))
        before = self.rows("SELECT * FROM pattern_owners"), self.rows("SELECT * FROM recipes")
        self.refused(self.admin.delete(f"/api/admin/users/{eve['id']}"), 409, "has_history")
        self.assertEqual((self.rows("SELECT * FROM pattern_owners"), self.rows("SELECT * FROM recipes")), before)
        self.ok(self.admin.put(f"/api/admin/users/{eve['id']}", json={"active": True}))
        client = self.sign_in("/api/auth/login", eve["username"])
        self.ok(client.delete(f"/api/recipes/{recipe}"))
        self.ok(self.admin.put(f"/api/admin/users/{eve['id']}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{eve['id']}"))
        self.assertEqual(self.rows("SELECT name FROM tags"), [("both",)])   # a word that nobody knows any more is gone with her
        for table in ("community_adoptions", "community_requests", "label_owners", "pattern_owners"):
            self.assertEqual(self.rows(f"SELECT 1 FROM {table} WHERE user_id=?", eve["id"]), [], table)

    def test_a_request_of_somebody_who_left_does_nothing(self):
        before = self.state()
        other = self.ok(self.ben.get("/api/auth/me"))["id"]
        body = {"operation_id": new_id(), "entry_id": RUG, "version": 1}
        self.refused(self.ana.post("/api/community/adoptions", json=body, headers={"X-Stitch-User": other}), 401, "different_user")
        self.assertEqual(TestClient(app).post("/api/community/adoptions", json=body, headers={"X-Session-Token": "over"}).status_code, 401)
        self.assertEqual(self.ana.post("/api/community/adoptions", json=body, headers={"X-CSRF-Token": "wrong"}).status_code, 403)
        self.assertEqual(self.state(), before)

    # ── looking after the catalog ──
    def test_only_complete_entries_come_in_and_every_change_is_a_new_version(self):
        create = lambda **more: self.admin.post("/api/admin/community", json={"key": "edging-2", **written(**more)})
        for field in catalog.LONGEST:
            for empty in ("", "  \n", None):
                self.assertEqual(self.refused(create(**{field: empty}), 400, "community_incomplete")["fields"], [field])
        for wrong in ({"craft": "cooking"}, {"language": "xx"}, {"format": "html"}, {"tested": 1}, {"more": 1}, {"title": "x" * 301}, {"details": {"designer": 5}}, {"content": "a\x00b"}):
            self.assertEqual(create(**wrong).status_code, 400, wrong)
        draft = self.ok(create())
        self.assertEqual((draft["id"], draft["state"], draft["revision"], draft["version"], draft["tested"]), ("local/edging-2", "draft", 1, 1, True))
        self.assertEqual(self.ok(create()), draft)   # sent again after a lost answer
        self.refused(create(title="Another"), 409, "operation_reused")
        self.assertNotIn("local/edging-2", self.entries())
        self.refused(self.ana.get("/api/community/entries/local/edging-2"), 404, "community_not_found")
        self.refused(self.ask("local/edging-2"), 404, "community_not_found")

        state = lambda action, revision, **more: self.admin.put("/api/admin/community/state/local/edging-2", json={"action": action, "revision": revision, **more})
        edit = lambda revision, **more: self.admin.put("/api/admin/community/entries/local/edging-2", json={"revision": revision, **written(**more)})
        published = self.ok(state("publish", 1, version=1))
        self.assertEqual((published["state"], published["revision"]), ("published", 2))
        mine = self.add("local/edging-2")
        self.ok(self.ana.put(f"/api/recipes/{mine}/text-version", json={"content_markdown": "My own words"}))
        project = self.project(mine)
        kept = lambda: (self.ok(self.ana.get(f"/api/recipes/{mine}")), self.ok(self.ana.get(f"/api/recipes/{mine}/text-version")), self.read(project["id"]),
                        self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "markdown"}).content)
        before = kept()

        second = self.ok(edit(2, content="Row 1: changed\n"))
        self.assertEqual((second["revision"], second["version"], second["published_version"], second["state"]), (3, 2, 1, "published"))
        self.assertEqual(self.ok(edit(2, content="Row 1: changed\n")), second)   # sent again
        self.assertEqual(self.refused(edit(2, content="Late"), 409, "community_stale")["current"]["version"], 2)
        self.refused(state("archive", 2), 409, "community_stale")
        self.refused(state("publish", 3, version=1) if second["published_version"] != 1 else state("publish", 2, version=2), 409, "community_stale")
        self.assertEqual(self.ok(self.ben.get("/api/community/entries/local/edging-2"))["content"], written()["content"], "an unpublished change is not shown")
        self.ok(state("publish", 3, version=2))
        seen = self.ok(self.ana.get("/api/community/entries/local/edging-2"))
        self.assertEqual((seen["content"], seen["version"], seen["mine"]["version"]), ("Row 1: changed\n", 2, 1))
        self.refused(self.ask("local/edging-2", self.ben, version=1), 409, "community_changed")
        self.assertEqual(kept(), before)

        archived = self.ok(state("archive", 4))
        self.assertEqual(self.ok(state("archive", 4)), archived)
        self.assertNotIn("local/edging-2", self.entries())
        self.refused(self.ask("local/edging-2", self.ben, version=2), 404, "community_not_found")
        self.assertEqual(self.ok(self.ask("local/edging-2", version=2))["recipe_id"], mine, "who has a copy is shown it")
        catalog.reconcile()
        self.assertEqual(self.ok(self.admin.get("/api/admin/community/entries/local/edging-2")), archived)
        self.assertEqual(kept(), before)
        self.assertEqual([item["number"] for item in archived["versions"]], [2, 1])
        self.assertEqual({item["created_by"] for item in archived["versions"]}, {"admin"})
        self.assertEqual(self.ok(state("restore", 5))["state"], "published")
        for statement in ("UPDATE community_versions SET title='x'", "DELETE FROM community_versions", "DELETE FROM community_entries", "UPDATE pattern_owners SET user_id='x'"):
            with closing(sqlite3.connect(DB_PATH)) as conn, self.assertRaises(sqlite3.IntegrityError):
                conn.execute(statement)

    def test_two_administrators_do_not_undo_each_other(self):
        edits = [written(title=f"Version of {number}") for number in range(6)]
        revision = self.ok(self.admin.get(f"/api/admin/community/entries/{SQUARE}"))["revision"]
        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(lambda content: self.admin.put(f"/api/admin/community/entries/{SQUARE}", json={"revision": revision, **content}).status_code, edits))
        self.assertEqual(sorted(answers), [200] + [409] * 5)

    def test_what_came_with_the_app_never_replaces_what_somebody_decided(self):
        first = self.ok(self.admin.get("/api/admin/community"))
        for _ in range(3):
            catalog.reconcile()
        self.assertEqual(self.ok(self.admin.get("/api/admin/community")), first)
        mine = self.add(SQUARE)
        read = lambda entry: self.ok(self.admin.get(f"/api/admin/community/entries/{entry}"))
        self.ok(self.admin.put(f"/api/admin/community/entries/{RUG}", json={"revision": 1, **written(title="Our mug rug")}))
        self.ok(self.admin.put(f"/api/admin/community/state/{RUG}", json={"revision": 2, "action": "publish", "version": 2}))
        self.ok(self.admin.put(f"/api/admin/community/state/{BALL}", json={"revision": 1, "action": "archive"}))
        decided = {entry: read(entry) for entry in (RUG, BALL)}
        catalog.reconcile()
        self.assertEqual({entry: read(entry) for entry in (RUG, BALL)}, decided)
        # A later version of the app brings new texts.
        later = [{**seed, "seed_version": 2, "content": seed["content"] + "\nImproved.\n"} for seed in catalog.seeds()]
        copies = self.rows("SELECT * FROM recipe_text_versions"), self.rows("SELECT * FROM community_adoptions")
        with mock.patch.object(catalog, "seeds", lambda: later):
            catalog.reconcile()
            catalog.reconcile()
        self.assertEqual((read(RUG)["published_version"], read(RUG)["version"], self.entries()[RUG]["title"]), (2, 3, "Our mug rug"))
        self.assertEqual((read(BALL)["state"], read(BALL)["published_version"], read(BALL)["version"]), ("archived", 1, 2))
        self.assertNotIn(BALL, self.entries())
        self.assertEqual((read(SQUARE)["published_version"], read(SQUARE)["revision"], len(read(SQUARE)["versions"])), (2, 2, 2))
        self.assertEqual(self.entries()[SQUARE]["mine"], {"recipe_id": mine, "version": 1})
        self.assertEqual((self.rows("SELECT * FROM recipe_text_versions"), self.rows("SELECT * FROM community_adoptions")), copies)
        catalog.reconcile()   # the older app again, with version 1 in its files
        self.assertEqual(len(read(SQUARE)["versions"]), 2)

    def test_the_shipped_entries_can_be_stored(self):
        for seed in catalog.seeds():
            with self.subTest(seed["id"]):
                self.assertEqual(catalog._checked({**{key: seed[key] for key in catalog.LONGEST}, "format": "markdown", "craft": seed["craft"], "language": seed["language"],
                                                   "tested": False, "details": json.loads(seed["details_json"])})["content"], seed["content"])


if __name__ == "__main__":
    unittest.main()
