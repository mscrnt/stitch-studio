"""Importing, reading, finding, editing and exporting patterns, run by test_library.py in a fresh process with
disposable storage. Web addresses are answered by the Shop of product_scenarios: no test uses the network."""
import hashlib
import io
import json
import re
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from PIL import Image

from app.core.paths import DATA_DIR, DATA_ROOT, DB_PATH
from app.main import app
from app.projects import revisions
from app.recipes import files, importing
from product_scenarios import HTML, Shop
from project_scenarios import Household, new_id, picture, sha
from test_stitch_foundation import tiny_pdf

PLAIN = "Tiny whale *US terms*\nHook size: 3,5 mm\nYarn: cotton, 50 g\n\nRnd 1: 6 sc in MR [6]\n   *sc 1, inc* × 6 – blå 🧶\n"
MARKDOWN = "# Strømpe\n\n**Gauge:** 20 m\n\n1. Ch 4\n2. *Turn*\n\n| Rnd | Sts |\n|---|---|\n| 1 | 6 |\n"
ARTICLE = "".join(f"<p>Rnd {number}: sc in each st around, then *inc, sc* twice. (12)</p>" for number in range(1, 12))
WEBPAGE = f"""<!doctype html><html><head><title>Whale</title><meta property="og:site_name" content="Little Hooks">
<meta name="author" content="Ida Berg"><script>window.stolen=1</script></head><body><nav>Menu Shop Cart</nav>
<article><h1 onclick="steal()">Little whale</h1><p>Hook size: 3 mm</p><img src="http://10.0.0.5/secret.png"><h2>Instructions</h2>{ARTICLE}
<h2>About this practice</h2><p>Background outside the instructions.</p>
<script>alert('run me')</script><!-- editor remark --><a href="javascript:steal()">Next</a><div style="display:none">hidden words</div></article>
<aside>Newsletter</aside></body></html>""".encode()


def zipped(answer):
    return zipfile.ZipFile(io.BytesIO(answer.content))


def pdf_words(data):
    return subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"], input=data, capture_output=True, check=True).stdout.decode()


def font_pdf(*lines):
    """lines: (font name, bytes). The fonts are named and not contained, as many older patterns do."""
    names = sorted({name for name, _ in lines})
    stream = b"".join(b"BT /F%d 28 Tf 40 %d Td <%s> Tj ET\n" % (names.index(name), 340 - 40 * at, data.hex().encode())
                      for at, (name, data) in enumerate(lines))
    fonts = b" ".join(b"/F%d << /Type /Font /Subtype /Type1 /BaseFont /%s >>" % (at, name.encode()) for at, name in enumerate(names))
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Contents 4 0 R /Resources << /Font << %s >> >> >>" % fonts,
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)]
    body, offsets = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        offsets.append(len(body))
        body += b"%d 0 obj\n%s\nendobj\n" % (number, content)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"xref\n0 5\n0000000000 65535 f \n" + table + b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(body)


def image(width, height, top, bottom, kind="PNG"):
    drawn = Image.new("RGB", (width, height), top)
    drawn.paste(bottom, (0, height // 2, width, height))
    buffer = io.BytesIO()
    drawn.save(buffer, kind)
    return buffer.getvalue()


class LibraryScenarios(Household):
    def test_private_folders_move_a_selection_atomically_and_deleting_a_folder_keeps_patterns(self):
        folder = self.ok(self.ana.post('/api/pattern-folders', json={'id': new_id(), 'name': 'Winter gifts'}))
        replay = self.ok(self.ana.post('/api/pattern-folders', json={'id': folder['id'], 'name': folder['name']}))
        self.assertEqual(replay['id'], folder['id'])
        duplicate = self.ana.post('/api/pattern-folders', json={'id': new_id(), 'name': 'WINTER GIFTS'})
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(self.ok(self.ben.get('/api/pattern-folders'))['folders'], [])
        self.assertEqual(self.ben.get('/api/recipes', params={'folder': folder['id']}).status_code, 404)
        self.assertIn(TestClient(app).get('/api/pattern-folders').status_code, (401, 403))
        first = self.pattern(('first.pdf', tiny_pdf('Cast on 4 sts.'), 'application/pdf'), client=self.ana)
        second = self.pattern(('second.pdf', tiny_pdf('Cast on 6 sts.'), 'application/pdf'), client=self.ana)
        other = self.pattern(('other.pdf', tiny_pdf('Cast on 8 sts.'), 'application/pdf'), client=self.ben)
        selected=self.ok(self.ana.post('/api/pattern-folders/selected',json={'recipe_ids':[first,second]}))
        self.assertEqual([row['id'] for row in selected['patterns']],[first,second])
        self.assertEqual(self.ana.post('/api/pattern-folders/selected',json={'recipe_ids':[first,other]}).status_code,404)
        project = self.ok(self.ana.post('/api/projects', json={'recipe_id': first, 'creation_key': new_id()}))
        move = {'recipe_ids': [first, second], 'folder_id': folder['id']}
        self.ok(self.ana.post('/api/pattern-folders/move', json=move))
        self.ok(self.ana.post('/api/pattern-folders/move', json=move))
        self.assertEqual({row['id'] for row in self.ok(self.ana.get('/api/recipes', params={'folder': folder['id']}))['recipes']}, {first, second})
        self.assertNotIn(first, {row['id'] for row in self.ok(self.ana.get('/api/recipes', params={'folder': '@unfiled'}))['recipes']})
        self.assertEqual(self.ana.post('/api/pattern-folders/move', json={'recipe_ids': [first, other], 'folder_id': None}).status_code, 404)
        self.assertEqual(self.ok(self.ana.get('/api/pattern-folders'))['folders'][0]['count'], 2)
        renamed = self.ok(self.ana.put('/api/pattern-folders/'+folder['id'], json={'version': folder['version'], 'name': 'Handmade presents'}))
        self.assertEqual(self.ana.put('/api/pattern-folders/'+folder['id'], json={'version': folder['version'], 'name': 'Stale window'}).status_code, 409)
        self.ok(self.ana.request('DELETE', '/api/pattern-folders/'+folder['id'], json={'version': renamed['version']}))
        self.assertEqual(self.ok(self.ana.get('/api/recipes/'+first))['id'], first)
        self.assertEqual(self.ok(self.ana.get('/api/projects/'+project['id']))['revision_id'], project['revision_id'])
        self.assertTrue({first, second}.issubset({row['id'] for row in self.ok(self.ana.get('/api/recipes', params={'folder': '@unfiled'}))['recipes']}))

    def setUp(self):
        importing._asked.clear()
        self.shop = Shop(self)

    # ── helpers ──
    def stage(self, *items, name="Pattern", client=None):
        return (client or self.ana).post("/api/import/upload-group", data={"group_name": name},
                                         files=[("files", (filename, data, "application/octet-stream")) for filename, data in items])

    def paste(self, text, title="", format="plain", client=None):
        return (client or self.ana).post("/api/import/text", json={"text": text, "title": title, "format": format})

    def confirm(self, waiting, title, client=None, **more):
        return (client or self.ana).post(f"/api/import/confirm/{waiting['recipe_id']}", json={"title": title, **more})

    def text_pattern(self, text=PLAIN, title=None, format="plain", client=None, **more):
        title = title or f"Text {new_id()}"
        return self.ok(self.confirm(self.ok(self.paste(text, title, format, client)), title, client, **more))["recipe_id"]

    def staged_pattern(self, *items, title=None, client=None):
        return self.ok(self.confirm(self.ok(self.stage(*items, client=client)), title or f"Files {new_id()}", client))["recipe_id"]

    def found(self, words, client=None, **more):
        listed = self.ok((client or self.ana).get("/api/recipes", params={"search": words, "per_page": 100, **more}))["recipes"]
        return {item["id"]: item for item in listed}

    def export(self, recipe, format, client=None, **more):
        return (client or self.ana).get(f"/api/recipes/{recipe}/export", params={"format": format, **more})

    def text(self, recipe):
        return self.ok(self.ana.get(f"/api/recipes/{recipe}/text-version"))

    def save_text(self, recipe, content, client=None, **more):
        return (client or self.ana).put(f"/api/recipes/{recipe}/text-version", json={"content_markdown": content, **more})

    def asset(self, project, item):
        answer = self.ana.get(f"/api/projects/{project['id']}/assets/{item['id']}")
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.content

    def history(self, recipe):
        return self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions"))["revisions"]

    def traces(self):
        """Everything an import could leave behind."""
        tables = ("recipes", "pattern_originals", "pattern_details", "pattern_revisions", "pattern_revision_assets", "pattern_search",
                  "pdf_facts", "recipe_text_versions")
        return ({table: self.rows(f"SELECT COUNT(*) FROM {table}")[0][0] for table in tables}, sorted(path.name for path in DATA_DIR.iterdir()),
                sorted(str(path.relative_to(DATA_ROOT)) for path in (DATA_ROOT / "revisions").rglob("*") if path.is_file()))

    # ── importing files ──
    def test_every_kind_keeps_its_exact_bytes_names_and_order(self):
        pictures = [("Side.PNG", picture("red")), ("side.png", picture("green")), ("å/../Side.png", picture("blue")),
                    ("thumbnail.jpg", image(60, 80, "white", "navy", "JPEG")), ("p.webp", image(60, 80, "gold", "white", "WEBP"))]
        pdf, windows = tiny_pdf("Round 1: exact", "Round 2"), "﻿Rad 1\r\nRad 2: hæl\r\n".encode()
        for items, kind in (([("Ball pattern.pdf", pdf)], "pdf"), (pictures, "images"), ([("Notes.txt", windows)], "text"),
                            ([("Sock.markdown", MARKDOWN.encode())], "text")):
            with self.subTest(items[0][0]):
                waiting = self.ok(self.stage(*items))
                self.assertEqual(waiting["recipe"]["file_type"], kind)
                recipe = self.ok(self.confirm(waiting, f"Kept {items[0][0]}"))["recipe_id"]
                kept = self.ok(self.ana.get(f"/api/recipes/{recipe}/originals"))["originals"]
                self.assertEqual([(item["filename"], item["sha256"], item["size"], item["origin"]) for item in kept],
                                 [(name.rsplit("/", 1)[-1], sha(data), len(data), "upload") for name, data in items])
                answer = self.export(recipe, "original")
                self.assertEqual(answer.status_code, 200)
                if len(items) == 1:
                    self.assertEqual(answer.content, items[0][1])
                else:
                    with zipped(answer) as archive:
                        self.assertEqual([archive.read(name) for name in archive.namelist()], [data for _, data in items])
                        self.assertEqual(archive.namelist(), ["01-Side.PNG", "02-side.png", "03-Side.png", "04-thumbnail.jpg", "05-p.webp"])
                    shown = self.ok(self.ana.get(f"/api/recipes/{recipe}"))["images"]
                    self.assertEqual(len(set(shown)), 5, "two files of one name must not overwrite each other")
                    for name, (_, data) in zip(shown, items, strict=True):
                        self.assertEqual(self.ana.get(f"/api/recipes/{recipe}/images/{name}").content, data)

    def test_unusable_files_are_refused_and_leave_nothing(self):
        before = self.traces()
        encrypted = tiny_pdf().replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt << /Filter /Standard /V 1 /R 2 /O <00> /U <00> /P -1 >>")
        for items, status, code in (
            ([("a.pdf", b"no pdf")], 400, "unreadable_file"), ([("a.pdf", b"%PDF-1.4\nbroken")], 400, "unreadable_file"),
            ([("a.pdf", encrypted)], 400, "unreadable_file"),
            ([("a.png", picture("red")[:60])], 400, "unreadable_file"), ([("a.jpg", picture("red"))], 400, "unreadable_file"),
            ([("a.txt", "å".encode("latin-1"))], 400, "unreadable_text"), ([("a.txt", b"  \n")], 400, "unreadable_text"),
            ([("a.txt", b"MZ\x00\x01")], 400, "unreadable_text"), ([("a.txt", b"a" * (1024 * 1024 + 1))], 413, "file_too_large"),
            ([("a.docx", b"PK")], 400, "unsupported_file"), ([("a.html", WEBPAGE)], 400, "unsupported_file"),
            ([("a.pdf", tiny_pdf()), ("b.pdf", tiny_pdf())], 400, "one_pattern"), ([("a.pdf", tiny_pdf()), ("b.png", picture("red"))], 400, "one_pattern"),
            ([("a.txt", b"one"), ("b.txt", b"two")], 400, "one_pattern"),
        ):
            with self.subTest(files=[name for name, _ in items], code=code):
                self.refused(self.stage(*items), status, code)
                self.refused(self.ana.post("/api/recipes", data={"title": "x"}, files=[("files", (name, data, "x/y")) for name, data in items]), status, code)
        with mock.patch.object(files, "MAX_ADD_IMAGE_FILES", 2):
            self.refused(self.stage(*[(f"{n}.png", picture("red")) for n in range(3)]), 413, "too_many_files")
        self.refused(self.paste("   "), 400, "invalid_request")
        self.refused(self.paste("x", format="html"), 400, "invalid_request")
        self.assertEqual(self.traces(), before)

    def test_a_waiting_import_belongs_to_one_person_and_disappears_when_given_up(self):
        before = self.traces()
        waiting = self.ok(self.stage(("secret.txt", b"Surprise for ben: zyxomma stitch")))
        recipe = waiting["recipe_id"]
        self.assertIn(recipe, [item["recipe_id"] for item in self.ok(self.ana.get("/api/import/queue"))["items"]])
        for client in (self.ben, self.admin):
            self.assertEqual(self.ok(client.get("/api/import/queue"))["items"], [])
            self.refused(client.post(f"/api/import/confirm/{recipe}", json={"title": "Mine"}), 404, "import_not_found")
            self.refused(client.post(f"/api/import/discard/{recipe}"), 404, "import_not_found")
            self.refused(client.get(f"/api/import/check-duplicate/{recipe}"), 404, "import_not_found")
        for client in (self.ana, self.ben, self.admin):
            self.assertEqual(self.found("zyxomma", client), {})
            self.refused(client.post("/api/projects", json={"recipe_id": recipe}), *((409, "pattern_not_ready") if client is self.ana else (404, "pattern_not_found")))
        self.refused(self.export(recipe, "original"), 409, "pattern_not_ready")
        for client in (self.ben, self.admin):
            for path in ("", "/text-version", "/originals", "/revisions", "/thumbnail", "/download", "/export", "/images/secret.txt"):
                answer = client.get(f"/api/recipes/{recipe}{path}")
                self.assertEqual(answer.status_code, 404, f"{path}: {answer.text}")
        self.ok(self.ana.post(f"/api/import/discard/{recipe}"))
        self.assertEqual(self.traces(), before)
        self.refused(self.ana.post(f"/api/import/discard/{recipe}"), 404, "import_not_found")

    def test_changing_many_patterns_changes_all_of_them_or_none(self):
        first, second = self.text_pattern("Dibbler one"), self.text_pattern("Dibbler two")
        waiting = self.ok(self.stage(("secret.txt", b"Surprise: zyxomma stitch"), name="Secret gift"))["recipe_id"]
        tables = ("recipes", "categories", "tags", "recipe_categories", "recipe_tags", "pattern_search", "pattern_details", "pattern_originals",
                  "pattern_revisions", "recipe_text_versions", "import_queue", "user_action_log")
        state = lambda: {table: sorted(map(tuple, self.rows(f"SELECT * FROM {table}"))) for table in tables}
        change = lambda client, *ids: client.put("/api/recipes/bulk-update", json={"ids": list(ids), "tags": ["new-tag"], "categories": ["New category"]})
        own = {client: self.text_pattern(client=client) for client in (self.ben, self.admin)}
        before = state()
        for name, client, mine, answer in (("owner", self.ana, (first, second), (409, "pattern_not_ready")), ("member", self.ben, (own[self.ben],), (404, "pattern_not_found")),
                                           ("administrator", self.admin, (own[self.admin],), (404, "pattern_not_found"))):
            for ids in ((waiting,), (mine[0], waiting, *mine[1:]), (*mine, waiting)):
                with self.subTest(name, ids=len(ids)):
                    self.assertEqual(self.refused(change(client, *ids), *answer)["recipe_ids"], [waiting])
                    self.assertEqual(state(), before)
        # A pattern that does not exist has the same answer as somebody else's, so nobody learns that one is there or waiting.
        answers = [change(self.ben, own[self.ben], recipe).json()["detail"] for recipe in ("gone-away", first, waiting)]
        self.assertEqual([answer.pop("recipe_ids") for answer in answers], [["gone-away"], [first], [waiting]])
        self.assertEqual(answers, [answers[0]] * 3)
        for wrong in ({"ids": first, "tags": ["x"]}, {"ids": [1], "tags": ["x"]}, {"ids": [first], "tags": [None]}):
            self.refused(self.ana.put("/api/recipes/bulk-update", json=wrong), 400, "invalid_request")
        self.assertEqual(state(), before)
        self.assertEqual(self.ok(change(self.ana, first, second, first))["updated"], 2)
        self.assertEqual(self.rows("SELECT username, metadata_json FROM user_action_log WHERE action='recipes_labelled'"),
                         [("ana", '{"categories": 1, "patterns": 2, "tags": 1}')])
        confirmed = self.ok(self.ana.post(f"/api/import/confirm/{waiting}", json={"title": "Secret gift"}))["recipe_id"]
        self.ok(change(self.ana, confirmed))
        self.assertEqual(set(self.found("new-tag new category")), {first, second, confirmed})
        # Taking a label from all of them is written down too.
        self.ok(self.ana.delete("/api/tags/new-tag"))
        self.ok(self.ana.delete("/api/categories/New category"))
        self.assertEqual(self.rows("SELECT action, username, metadata_json FROM user_action_log WHERE action IN ('tag_deleted', 'category_deleted') ORDER BY action"),
                         [("category_deleted", "ana", '{"patterns": 3}'), ("tag_deleted", "ana", '{"patterns": 3}')])

    def test_converting_all_pictures_leaves_waiting_imports_alone(self):
        from app.admin import service as admin

        person = self.ok(self.admin.get("/api/auth/me"))
        shown = self.staged_pattern(("a.png", picture("red")), title="Shown pictures", client=self.admin)
        hers = self.staged_pattern(("c.png", picture("green")))
        waiting = self.ok(self.stage(("b.png", picture("blue")), name="Not yet", client=self.admin))["recipe_id"]
        self.addCleanup(lambda: self.ok(self.admin.post(f"/api/import/discard/{waiting}")))
        with mock.patch.object(admin, "convert_images_to_pdf", side_effect=lambda recipe_id, user: asked.append(recipe_id)):
            asked = []
            with closing(sqlite3.connect(DB_PATH)) as conn, conn:
                conn.execute("INSERT INTO recipe_pdf_migration_jobs (id, status, started_by, started_at, user_id) VALUES ('job', 'running', 'admin', '2026-01-01', ?)", (person["id"],))
            admin._run_pdf_migration_job("job", person)
        self.assertEqual(asked, [shown])
        self.assertTrue(hers)
        self.assertEqual(self.rows("SELECT status, processed, total FROM recipe_pdf_migration_jobs WHERE id='job'"), [("finished", len(asked), len(asked))])

    def test_a_deleted_member_leaves_no_waiting_import(self):
        before = self.traces()
        eve = self.ok(self.admin.post("/api/admin/users", json={"username": "eve", "password": "a-disposable-password"}))["id"]
        client = self.sign_in("/api/auth/login", "eve")
        self.ok(self.stage(("a.txt", b"waiting"), client=client))
        self.assertEqual(self.admin.delete(f"/api/admin/users/{eve}").json()["detail"]["code"], "still_active")
        self.ok(self.admin.put(f"/api/admin/users/{eve}", json={"active": False}))
        self.assertNotEqual(self.traces(), before, "turning an account off removes nothing")
        self.ok(self.admin.delete(f"/api/admin/users/{eve}"))
        self.assertEqual(self.traces(), before)

    def test_a_server_stopped_in_the_middle_leaves_whole_patterns_or_nothing(self):
        kept = self.ok(self.stage(("kept.pdf", tiny_pdf("kept"))))["recipe_id"]
        before = self.traces()

        class Stopped(BaseException):
            pass

        # While the files are written: nobody is left to clean up, as after a power cut.
        for step in (mock.patch.object(importing.originals, "add", side_effect=Stopped), mock.patch.object(importing.search, "update", side_effect=Stopped)):
            with step, mock.patch.object(importing, "_forget_folder"), self.assertRaises(Stopped):
                importing.stage(self.ana_user, *importing.check([("a.pdf", tiny_pdf("half"))]), "Half")
            self.assertNotEqual(self.traces(), before)
            importing.recover()
            self.assertEqual(self.traces(), before)
        # While it gets its name in the library: the folder was renamed and the database does not know.
        importing._write_note(DATA_DIR / kept, kept, [])
        (DATA_DIR / kept).rename(DATA_DIR / "half-named")
        importing.recover()
        self.assertEqual(self.traces(), before)
        # Renamed, committed, and stopped before the note was taken away.
        recipe = self.ok(self.ana.post(f"/api/import/confirm/{kept}", json={"title": "Survived"}))["recipe_id"]
        importing._write_note(DATA_DIR / recipe, kept, [])
        importing.recover()
        self.assertFalse((DATA_DIR / recipe / importing.NOTE).exists())
        self.assertEqual(self.export(recipe, "original").content, tiny_pdf("kept"))

    def test_a_failure_while_confirming_puts_everything_back(self):
        waiting = self.ok(self.stage(("a.pdf", tiny_pdf("retry"))))
        before = self.traces()
        with mock.patch.object(importing.revisions, "record", side_effect=OSError("disk full")), self.assertRaises(OSError):
            importing.confirm(waiting["recipe_id"], {"title": "Retry me"}, self.ana_user)
        self.assertEqual(self.traces(), before)
        self.assertEqual(self.ok(self.confirm(waiting, "Retry me"))["recipe_id"][:-10], "retry-me-")

    def test_two_confirmations_at_once_make_one_pattern_and_equal_names_make_two(self):
        waiting = self.ok(self.paste("Round 1", "Twice"))
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda _: self.confirm(waiting, "Twice"), range(2)))
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 404])
        [first] = [answer.json()["recipe_id"] for answer in answers if answer.status_code == 200]
        other = self.text_pattern("Round 2", "Twice")
        self.assertEqual([self.text(recipe)["content_markdown"] for recipe in (first, other)], ["Round 1", "Round 2"])
        self.ok(self.ana.delete(f"/api/recipes/{first}"))
        self.assertEqual(self.text(self.text_pattern("Round 3", "Twice"))["content_markdown"], "Round 3")

    def test_duplicates_are_shown_and_never_decided(self):
        first = self.staged_pattern(("a.png", picture("teal")), ("b.png", picture("pink")), title="Same Bear")
        again = self.ok(self.stage(("z.png", picture("pink")), ("y.png", picture("teal"))))
        answer = self.ok(self.ana.get(f"/api/import/check-duplicate/{again['recipe_id']}", params={"title": "same bear "}))
        self.assertEqual([[item["id"] for item in answer[key]] for key in ("content_duplicates", "title_duplicates", "source_duplicates")],
                         [[first], [first], []])
        # Files can be compared before anything is uploaded for good; somebody's waiting import is not mentioned.
        self.ok(self.paste("Waiting text", "Waiting title"))
        answer = self.ok(self.ben.post("/api/recipes/check-duplicate", data={"title": "Waiting title"}, files=[("files", ("a.txt", b"Waiting text", "text/plain"))]))
        self.assertEqual((answer["content_duplicates"], answer["title_duplicates"]), ([], []))
        self.assertNotEqual(self.ok(self.confirm(again, "Same Bear"))["recipe_id"], first)

    def test_details_are_proposed_from_the_text_and_unknown_stays_unknown(self):
        waiting = self.ok(self.paste("Whale\nHook size: 3,5 mm\nGauge: 5 sc = 2 cm\nDifficulty: Very easy\nUS terms\nMaterials: 50 g cotton\nRnd 1", "Details"))
        self.assertEqual(waiting["proposed"], {"source_name": "", "source_url": "", "designer": "", "difficulty": "", "materials": "50 g cotton",
                                               "gauge": "5 sc = 2 cm", "hook_sizes": "3,5 mm", "dimensions": "", "terminology": "us"})
        for wrong in ({"difficulty": "very easy"}, {"terminology": "de"}, {"source_url": "javascript:alert(1)"}, {"owner": "x"}, {"gauge": 5}, ["x"]):
            self.refused(self.confirm(waiting, "Details", details=wrong), 400, "invalid_details")
        recipe = self.ok(self.confirm(waiting, "Details", details={"hook_sizes": "3.5 mm", "designer": "Ida"}))["recipe_id"]
        shown = self.ok(self.ana.get(f"/api/recipes/{recipe}"))["details"]
        self.assertEqual({key: value for key, value in shown.items() if value}, {"hook_sizes": "3.5 mm", "designer": "Ida"})
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "Details", "details": json.dumps({"difficulty": "easy"})}))
        self.assertEqual(self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "Details 2"}))["details"]["difficulty"], "easy")

    # ── web addresses ──
    def read_link(self, body, url="https://shop.test/whale", status=200, client=None, **headers):
        self.shop.asked.clear()
        address = url.split("://", 1)[1]
        self.shop.routes[address if "/" in address else address + "/"] = (
            status, {**HTML, **{key.replace("_", "-"): value for key, value in headers.items()}}, body)
        return (client or self.ana).post("/api/import/link", json={"url": url})

    def test_a_web_page_becomes_a_pattern_only_after_it_was_looked_through(self):
        answer = self.ok(self.read_link(WEBPAGE))
        self.assertEqual(answer['outcome'],'staged')
        self.assertEqual(set(answer['page']),{'pictures','crochet','sections'})
        self.assertEqual({key:answer['page'][key] for key in ('pictures','crochet')},{'pictures':1,'crochet':True})
        self.assertEqual(self.ok(self.ana.get("/api/import/queue"))["items"][-1]["page"], answer["page"])   # also after an interruption
        self.assertEqual(len(self.shop.asked), 1, "nothing but the page itself may be fetched")
        self.assertNotIn("cookie", {key.lower() for key in self.shop.asked[0].headers})
        content = answer["text"]["content"]
        self.assertTrue(content.startswith("# Little whale\n\nHook size: 3 mm\n\n## Instructions\n\nRnd 1: sc in each st around, then *inc, sc* twice. (12)\n"), content[:200])
        section=next(s for s in answer['page']['sections'] if s['title']=='Instructions')
        chosen=content[section['start']:section['end']]
        self.assertTrue(chosen.startswith('## Instructions\n'))
        self.assertIn('Rnd 11:',chosen)
        self.assertNotIn('Background outside',chosen)
        for unwanted in ("alert", "steal", "hidden words", "remark", "Newsletter", "Menu", "<", "stolen"):
            self.assertNotIn(unwanted, content)
        self.assertEqual({key: value for key, value in answer["proposed"].items() if value},
                         {"source_name": "Little Hooks", "designer": "Ida Berg", "source_url": "https://shop.test/whale", "hook_sizes": "3 mm"})
        self.assertNotIn(answer["recipe_id"], self.found(""))
        edited = content.replace("Rnd 11:", "Last round:")
        recipe = self.ok(self.confirm(answer, "Little whale", text=edited, details=answer["proposed"]))["recipe_id"]
        self.assertEqual((self.text(recipe)["content_markdown"], self.text(recipe)["text_state"]), (edited, "edited"))
        # The page as it was sent stays apart, and no browser gets to open it as a page of this server.
        original = self.export(recipe, "original")
        self.assertEqual((original.content, original.headers["content-type"]), (WEBPAGE, "application/octet-stream"))
        self.assertIn("attachment", original.headers["content-disposition"])
        [kept] = self.ok(self.ana.get(f"/api/recipes/{recipe}/originals"))["originals"]
        self.assertEqual((kept["kind"], kept["origin"], kept["source_url"]), ("page", "website", "https://shop.test/whale"))
        newest, first = self.history(recipe)
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{recipe}/revisions/{first['id']}/text"))["text"]["content"], content)
        again = self.ok(self.read_link(WEBPAGE.replace(b"Whale", b"Wale")))
        answer = self.ok(self.ana.get(f"/api/import/check-duplicate/{again['recipe_id']}", params={"title": "x"}))
        self.assertEqual([item["id"] for item in answer["source_duplicates"]], [recipe])

    def test_addresses_of_files_are_imported_like_uploads(self):
        for url, body, kind, filename, file_type in (
                ("https://shop.test/files/B%C3%A6r.pdf?x=1", tiny_pdf("from the web"), "application/pdf", "Bær.pdf", "pdf"),
                ("https://shop.test/get?id=7", picture("red"), "image/png", "get.png", "images"),
                ("https://shop.test/whale.md", MARKDOWN.encode(), "text/plain; charset=utf-8", "whale.md", "text"),
                ("https://shop.test/a.txt", PLAIN.encode(), "text/plain", "a.txt", "text")):
            with self.subTest(url):
                answer = self.ok(self.read_link(body, url, content_type=kind))
                self.assertEqual((answer["outcome"], answer["recipe"]["file_type"]), ("staged", file_type))
                self.assertEqual([(item["filename"], item["sha256"], item["origin"]) for item in answer["originals"]], [(filename, sha(body), "website")])
                self.assertEqual((answer["proposed"]["source_name"], answer["proposed"]["source_url"]), ("shop.test", url))
                self.ok(self.ana.post(f"/api/import/discard/{answer['recipe_id']}"))

    def test_pages_that_give_nothing_are_never_called_a_pattern(self):
        before, login = self.traces(), b"<html><body><form><input type=password></form>Sign in to see this</body></html>"
        paid = WEBPAGE.replace(b"</head>", b'<script type="application/ld+json">{"@type":"Article","isAccessibleForFree":false}</script></head>')
        for body, status, kind, outcome in (
                (b"<html><body><div id=root></div><script>render()</script></body></html>", 200, "text/html", "no_text"),
                (login, 200, "text/html", "login"), (paid, 200, "text/html", "login"),
                (b"<html><title>Just a moment...</title><body>Checking your browser</body></html>", 200, "text/html", "blocked"),
                (WEBPAGE, 403, "text/html", "blocked"), (WEBPAGE, 404, "text/html", "missing"), (WEBPAGE, 500, "text/html", "unavailable"),
                (b"PK", 200, "application/zip", "unsupported"), (b"not a pdf", 200, "application/pdf", "unsupported"),
                ("å".encode("latin-1"), 200, "text/plain; charset=latin-1", "unsupported"), (b"a" * (1024 * 1024 + 1), 200, "text/plain", "too_large")):
            with self.subTest(outcome=outcome, kind=kind, status=status):
                importing._asked.clear()
                self.assertEqual(self.ok(self.read_link(body, status=status, content_type=kind)), {"outcome": outcome})
        self.assertEqual(self.traces(), before)

    def test_private_addresses_are_refused_also_behind_a_redirect(self):
        for url in ("http://127.0.0.1/a", "http://[::1]/a", "http://192.168.1.4/a.pdf", "http://169.254.169.254/latest", "https://inside.test/a"):
            host = url.split("/")[2].strip("[]")
            self.shop.hosts[host] = ["10.0.0.5" if host.endswith(".test") else host]
            self.refused(self.read_link(WEBPAGE, url), 400, "not_allowed")
            self.assertEqual(self.shop.asked, [], url)
        for url in ("file:///etc/passwd", "ftp://shop.test/a", "https://ana:pw@shop.test/a", "whale"):
            self.assertEqual(self.ana.post("/api/import/link", json={"url": url}).status_code, 400, url)
        importing._asked.clear()
        self.assertEqual(self.read_link(b"", status=302, location="https://inside.test/admin").status_code, 400)
        self.assertEqual(len(self.shop.asked), 1)
        importing._asked.clear()
        answers = [self.read_link(b"", status=404).status_code for _ in range(importing.PER_MINUTE + 1)]
        self.assertEqual(answers, [200] * importing.PER_MINUTE + [429])

    # ── reading and finding ──
    def test_extracted_text_is_told_apart_from_saved_text_and_from_none(self):
        pdf = self.pattern(("a.pdf", tiny_pdf("Round 1: quokka"), "application/pdf"), title="Has text")
        scan = self.pattern(("a.png", picture("red"), "image/png"), title="Scan")
        shown = self.text(pdf)
        self.assertEqual((shown["content_markdown"].strip(), shown["text_state"], shown["exists"], shown["format_version"]),
                         ("Round 1: quokka", "extracted", False, "plain"))
        scanned = self.pattern(("b.pdf", image(60, 80, "red", "white", "PDF"), "application/pdf"), title="Scanned to PDF")
        for recipe in (scan, scanned):
            shown = self.text(recipe)
            self.assertEqual((shown["content_markdown"], shown["text_state"], shown["exists"]), ("", "none", False))
        for format in ("text", "markdown", "textpdf"):
            self.assertEqual(self.refused(self.export(scan, format), 409, "text_unavailable")["text_state"], "none")
        self.ok(self.save_text(scan, "I typed this: numbat"))
        self.assertEqual((self.text(scan)["text_state"], list(self.found("numbat"))), ("edited", [scan]))
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{pdf}"))["text_state"], "extracted")

    def test_search_reads_text_and_labels_and_no_private_words(self):
        recipe = self.text_pattern("Rad 1: Blåbær på Ærø\nRad 2: STRASSE", "Wombat cosy", details={"designer": "Åse Lindqvist"}, tags="gåve", categories="Dyr")
        for words in ("wombat", "blabaer", "BLÅBÆR ærø", "aerø", "åse", "ase lindqvist", "gave", "dyr wombat", "straße", "ombat"):
            self.assertIn(recipe, self.found(words), words)
        for words in ("wombat missing", "%", "_", "\\"):
            self.assertNotIn(recipe, self.found(words), words)
        entry = self.found("blabaer")[recipe]
        self.assertEqual((entry["found_in_text"], entry["text_state"]), ("Rad 1: Blåbær på Ærø", "original"))
        self.assertEqual(self.found("wombat")[recipe]["found_in_text"], "")
        project = self.project(recipe, name="Thylacine gift")
        self.ok(self.ana.put(f"/api/projects/{project['id']}/notes", json={"base_revision": 0, "body": "bandicoot"}))
        for words in ("thylacine", "bandicoot"):
            for client in (self.ana, self.ben, self.admin):
                self.assertEqual(self.found(words, client), {})
        self.ok(self.save_text(recipe, "Now about a bilby"))
        self.assertEqual((list(self.found("bilby")), self.found("blabaer")), ([recipe], {}))
        self.ok(self.ana.put(f"/api/recipes/{recipe}", data={"title": "Dunnart cosy", "tags": "woollen"}))
        self.assertEqual((list(self.found("dunnart woollen")), self.found("wombat")), ([recipe], {}))
        gone = self.text_pattern("A potoroo")
        self.ok(self.ana.delete(f"/api/recipes/{gone}"))
        self.assertEqual(self.found("potoroo"), {})

    def test_favorites_are_each_persons_own(self):
        recipe = self.text_pattern()
        self.ok(self.ana.put(f"/api/recipes/{recipe}/favorite"))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/favorite"))
        self.assertIn(recipe, self.found("", favorites="true"))
        self.assertNotIn(recipe, self.found("", self.ben, favorites="true"))
        self.assertIs(self.ok(self.ana.get(f"/api/recipes/{recipe}"))["favorite"], True)
        self.refused(self.ben.put(f"/api/recipes/{recipe}/favorite"), 404, "pattern_not_found")
        self.ok(self.ana.delete(f"/api/recipes/{recipe}/favorite"))
        self.assertNotIn(recipe, self.found("", favorites="true"))

    # ── revisions ──
    def test_saving_text_makes_revisions_and_a_project_stays_on_its_own(self):
        recipe = self.text_pattern(MARKDOWN, format="markdown")
        project = self.project(recipe)
        [source] = project["revision"]["sources"]
        self.assertEqual((source["source"], source["format"], source["origin"], source["pages"]), ("text", "gfm-v1", "original", []))
        self.assertEqual(self.asset(project, source["original"]).decode(), MARKDOWN)
        self.ok(self.ana.put(f"/api/projects/{project['id']}/position", json={"base_revision": 0, "source": "text", "page_offset": 0.5}))
        base = self.text(recipe)["updated_at"]
        self.ok(self.save_text(recipe, "Second", base_updated_at=base))
        stale = self.refused(self.save_text(recipe, "Third", base_updated_at=base), 409, "stale")
        self.assertEqual(stale["current"]["content_markdown"], "Second")
        self.refused(self.save_text(recipe, " \n"), 400, "text_empty")
        self.refused(self.save_text(recipe, "x" * (1024 * 1024 + 1)), 413, "text_too_large")
        self.assertEqual([item["number"] for item in self.history(recipe)], [2, 1])
        after = self.read(project["id"])
        self.assertEqual((after["revision"]["id"], after["revision"]["sources"], after["position"]["source"], after["position"]["page_offset"]),
                         (project["revision_id"], project["revision"]["sources"], "text", 0.5))
        self.assertEqual(self.asset(project, source["original"]).decode(), MARKDOWN)
        fresh = self.project(recipe)
        self.assertNotEqual(fresh["revision_id"], project["revision_id"])
        self.assertEqual(self.asset(fresh, fresh["revision"]["sources"][0]["original"]), b"Second")
        self.assertEqual(self.export(recipe, "original").content.decode(), MARKDOWN)
        self.assertEqual(self.export(recipe, "markdown", revision_id=project["revision_id"]).content.decode(), MARKDOWN)
        taken = self.ok(self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "json"}))
        self.assertEqual((taken["revision"]["id"], taken["text"]["content"]), (project["revision_id"], MARKDOWN))
        self.assertEqual(self.ana.get(f"/api/projects/{project['id']}/export", params={"format": "markdown"}).content.decode(), MARKDOWN)
        self.ok(self.save_text(recipe, MARKDOWN))   # going back is the first revision again, not a third
        self.assertEqual(len(self.history(recipe)), 2)

    def test_originals_outlive_every_change_to_the_pages(self):
        first, second, third = (image(60, 80, colour, "white") for colour in ("red", "green", "blue"))
        recipe = self.staged_pattern(("one.png", first), ("two.png", second))
        names = self.ok(self.ana.get(f"/api/recipes/{recipe}"))["images"]
        project = self.project(recipe)
        self.ok(self.ana.post(f"/api/recipes/{recipe}/rotate-image", json={"filename": names[0]}))
        self.ok(self.ana.post(f"/api/recipes/{recipe}/images/{names[1]}/crop", json={"points": [[0, 0], [30, 0], [30, 40], [0, 40]]}))
        self.ok(self.ana.post(f"/api/recipes/{recipe}/add-images", files=[("files", ("one.png", third, "image/png"))]))
        self.ok(self.ana.delete(f"/api/recipes/{recipe}/images/{names[1]}"))
        with zipped(self.export(recipe, "original")) as archive:
            self.assertEqual([archive.read(name) for name in archive.namelist()], [first, second, third])
        manifest = json.loads(zipped(self.export(recipe, "zip")).read("manifest.json"))
        self.assertEqual([item["role"] for item in manifest["files"]], ["original"] * 3 + ["edited_image"] * 2)
        pages = self.read(project["id"])["revision"]["sources"][0]["pages"]
        self.assertEqual([sha(self.asset(project, page)) for page in pages], [sha(first), sha(second)])
        with closing(sqlite3.connect(DB_PATH)) as conn, self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            conn.execute("UPDATE pattern_originals SET sha256=? WHERE recipe_id=?", ("0" * 64, recipe))

    def test_a_picture_is_deleted_only_after_its_original_is_safe(self):
        one, two = image(60, 80, "red", "white"), image(60, 80, "green", "white")
        recipe = self.staged_pattern(("one.png", one), ("two.png", two))
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:   # as in a library from before originals were recorded
            conn.execute("DELETE FROM pattern_originals WHERE recipe_id=?", (recipe,))
            conn.execute("DELETE FROM pattern_revisions WHERE recipe_id=?", (recipe,))
        for data in (one, two):
            revisions.blob_path(sha(data)).unlink()
        folder = DATA_DIR / recipe
        state = lambda: ({path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()},
                         self.rows("SELECT * FROM recipes WHERE id=?", recipe), self.rows("SELECT * FROM pattern_originals WHERE recipe_id=?", recipe))
        before, store = state(), revisions.store

        def full(source):
            if getattr(source, "name", "") == "two.png":
                raise OSError("disk full")
            return store(source)
        with mock.patch.object(revisions, "store", side_effect=full), self.assertRaises(OSError):
            files.delete_recipe_image(recipe, "one.png", self.ana_user)
        self.assertEqual(state(), before)
        self.ok(self.ana.delete(f"/api/recipes/{recipe}/images/one.png"))   # nothing is still locked
        self.assertFalse((folder / "one.png").exists())
        listed = self.ok(self.ana.get(f"/api/recipes/{recipe}/originals"))["originals"]
        self.assertEqual([(item["filename"], item["sha256"], item["origin"]) for item in listed], [("one.png", sha(one), "found"), ("two.png", sha(two), "found")])

    # ── exports ──
    def test_the_package_holds_what_its_manifest_says(self):
        recipe = self.text_pattern(PLAIN, "Whale / small: \"one\"", details={"designer": "Ida"}, tags="sea")
        project = self.project(recipe, name="Mine")
        self.ok(self.count(project["id"], "row", 7))
        self.ok(self.ana.put(f"/api/projects/{project['id']}/notes", json={"base_revision": 0, "body": "my private note"}))
        for answer, own in ((self.export(recipe, "zip"), False), (self.ana.get(f"/api/projects/{project['id']}/export"), True)):
            self.assertEqual(answer.status_code, 200)
            self.assertIn("Whale%20_%20small_%20_one_.zip", answer.headers["content-disposition"])
            with zipped(answer) as archive:
                self.assertIsNone(archive.testzip())
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual((manifest["schema"], manifest["version"], manifest["text"]["content"]), ("stitch-studio/export", 1, PLAIN))
                self.assertEqual(archive.namelist(), ["manifest.json", *(item["path"] for item in manifest["files"])])
                for item in manifest["files"]:
                    data = archive.read(item["path"])
                    self.assertEqual((sha(data), len(data)), (item["sha256"], item["size"]))
                whole = b"".join(archive.read(name) for name in archive.namelist()).decode()
            self.assertEqual(manifest["pattern"]["details"]["designer"], "Ida")
            self.assertIsNone(manifest["pattern"]["details"]["gauge"], "unknown is null, not a guess")
            self.assertEqual("my private note" in whole, own)
            if own:
                self.assertEqual({item["key"]: item["value"] for item in manifest["project"]["counters"]}["row"], 7)
            else:
                self.assertIsNone(manifest["project"])
            for private in (str(DATA_ROOT), self.ana_user["id"], '"ana"', "password", "knitting_session"):
                self.assertNotIn(private, whole)
        self.assertNotIn("my private note", self.export(recipe, "json").text)
        self.assertNotIn("path", json.loads(self.export(recipe, "json").content)["files"][0])

    def test_text_exports_keep_every_character(self):
        from markdown_it import MarkdownIt

        recipe = self.text_pattern(PLAIN)
        self.assertEqual(self.export(recipe, "text").content.decode(), PLAIN)
        shown = MarkdownIt("commonmark").render(self.export(recipe, "markdown").content.decode())
        self.assertNotIn("<em>", shown)
        self.assertIn("*sc 1, inc* × 6 – blå 🧶", shown)
        recipe = self.text_pattern(MARKDOWN, format="markdown")
        self.assertEqual(self.export(recipe, "markdown").content.decode(), MARKDOWN)
        self.assertEqual(self.export(recipe, "text").content.decode(), "Strømpe\n\nGauge: 20 m\n\n1. Ch 4\n2. Turn\n\nRnd | Sts\n1 | 6\n")

    def test_the_printable_pdf_has_the_words_and_says_who_made_it(self):
        content = PLAIN + "".join(f"\nRunde {number}: økning ×{number} – Ő ű ß ç\n" for number in range(1, 120)) + "\n" + "x" * 400 + "\n"
        answer = self.export(self.text_pattern(content, "Hvalen", details={"designer": "Ida Ø"}), "pdf")
        self.assertEqual((answer.status_code, answer.headers["content-type"]), (200, "application/pdf"))
        words = pdf_words(answer.content)
        for part in ("Hvalen", "Designer: Ida Ø", "Runde 119: økning ×119 – Ő ű ß ç", "blå [U+1F9F6]", "*sc 1, inc* × 6",
                     "Made by Stitch Studio from the pattern's text. This is not the original document."):
            self.assertIn(part, words)
        pages = words.count("\f")
        self.assertGreater(pages, 2)
        self.assertEqual([f"Page {number} of {pages}" in words for number in range(1, pages + 1)], [True] * pages)
        self.assertEqual(sum(map(len, re.findall("x{9,}", words))), 400, "a long row without spaces must not be cut off")
        self.refused(self.export(self.text_pattern("編み図 一段目 細編み六目"), "pdf"), 422, "pdf_letters")
        self.refused(self.export(self.text_pattern("שורה ראשונה שש עיניים"), "pdf"), 422, "pdf_letters")
        hostile = self.text_pattern("<b>x</b> <img src=http://10.0.0.5/x> ![p](http://10.0.0.5/y.png) [go](javascript:alert(1)) <para>&amp;", format="markdown")
        self.assertIn("<b>x</b>", pdf_words(self.export(hostile, "pdf").content))
        self.assertNotIn(b"/URI", self.export(hostile, "pdf").content)
        original = tiny_pdf("the original")
        self.assertEqual(self.export(self.pattern(("o.pdf", original, "application/pdf")), "pdf").content, original)
        made = self.export(self.staged_pattern(("1.png", picture("red")), ("2.png", picture("blue"))), "pdf")
        self.assertEqual(pdf_words(made.content).count("\f"), 2)

    def test_exports_belong_to_who_may_read_and_change_nothing(self):
        recipe = self.text_pattern()
        project, revision = self.project(recipe), self.history(recipe)[0]["id"]
        other = self.text_pattern("another")
        anonymous = TestClient(app)

        def stored():
            with closing(sqlite3.connect(DB_PATH)) as conn:
                return self.traces(), hashlib.sha256("".join(line for line in conn.iterdump() if not line.startswith('INSERT INTO "sessions"')).encode()).hexdigest()
        before = stored()
        for format in ("original", "text", "markdown", "pdf", "textpdf", "json", "zip"):
            self.assertEqual(self.export(recipe, format).status_code, 200, format)
            for client, status in ((self.ben, 404), (self.admin, 404), (anonymous, 401)):
                self.assertEqual(client.get(f"/api/projects/{project['id']}/export", params={"format": format}).status_code, status, format)
                self.assertEqual(self.export(recipe, format, client).status_code, status, format)
            self.assertEqual(self.export(other, format, revision_id=revision).status_code, 404, format)
        self.refused(self.export(recipe, "exe"), 400, "invalid_request")
        self.assertEqual(stored(), before)

    def test_a_damaged_original_is_an_error_and_not_a_download(self):
        data = tiny_pdf(new_id())
        recipe = self.pattern(("a.pdf", data, "application/pdf"))
        path = revisions.blob_path(sha(data))
        path.chmod(0o600)
        path.write_bytes(b"x" * len(data))
        self.addCleanup(path.write_bytes, data)
        for format in ("original", "zip", "pdf"):
            self.refused(self.export(recipe, format), 409, "asset_changed")

    # ── symbols ──
    def test_standard_symbols_are_drawn_and_other_missing_fonts_are_named(self):
        def ink(*lines):
            """Dark points on each line of the drawn page."""
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / "recipe.pdf").write_bytes(font_pdf(*lines))
                [drawn] = files._convert_pdf_to_pages(Path(folder))
                page = Image.open(drawn).convert("L")
            scale = page.height / 400
            return [sum(page.crop((0, int((30 + 40 * at) * scale), page.width, int((68 + 40 * at) * scale))).histogram()[:128]) for at in range(len(lines))]
        symbols, dingbats = ("Symbol", b"\xb4\xb1\xd5"), ("ZapfDingbats", b"\x21\x33\x38\x48\xac")
        self.assertTrue(all(amount > 200 for amount in ink(symbols, dingbats)), ink(symbols, dingbats))
        self.assertEqual(ink(("Symbol", b"   "), ("ZapfDingbats", b"   ")), [0, 0])
        waiting = self.ok(self.stage(("a.pdf", font_pdf(symbols, dingbats))))
        self.assertEqual((waiting["missing_fonts"], waiting["text"]["content"].split()), ([], ["×±∏", "✁✓✘★①"]))
        waiting = self.ok(self.stage(("a.pdf", font_pdf(("CrochetChartSymbols", b"abc")))))
        self.assertEqual(waiting["missing_fonts"], ["CrochetChartSymbols"])
        recipe = self.ok(self.confirm(waiting, "Chart"))["recipe_id"]
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{recipe}"))["missing_fonts"], ["CrochetChartSymbols"])

    # ── private notes on a pattern (ST-157) ──
    def test_private_pattern_notes_need_no_project_and_belong_to_one_person(self):
        recipe, note = self.pattern(title="Noted ball"), "Errata: round 7 is 12 sc. Technique: https://example.invalid/puff"
        address = f"/api/recipes/{recipe}/notes"
        self.assertEqual(self.ok(self.ana.get(address)), {"recipe_id": recipe, "body": "", "revision": 0, "updated_at": ""})
        first = self.ok(self.ana.put(address, json={"base_revision": 0, "body": note}))
        self.assertEqual((first["body"], first["revision"], bool(first["updated_at"])), (note, 1, True))
        self.assertEqual(self.ok(self.ana.put(address, json={"base_revision": 0, "body": note})), first)   # a lost answer, sent again
        self.assertEqual(self.ok(self.ana.get(address)), first)
        # Nothing was started on the pattern, and the pattern's own description is still the pattern's.
        self.assertEqual(self.rows("SELECT 1 FROM project_sessions WHERE recipe_id=?", recipe), [])
        self.assertEqual(self.ok(self.ana.get(f"/api/recipes/{recipe}"))["description"], "")
        stale = self.refused(self.ana.put(address, json={"base_revision": 0, "body": "Written in another window"}), 409, "stale")
        self.assertEqual(stale["current"], first)
        both = self.ok(self.ana.put(address, json={"base_revision": 1, "body": f"{note}\n\nWritten in another window"}))
        self.assertEqual((both["revision"], both["body"].count(note)), (2, 1))
        for client in (self.ben, self.admin):   # nobody else, administrators included
            self.assertEqual(client.get(address).status_code, 404)
            self.assertEqual(client.put(address, json={"base_revision": 2, "body": "Not yours"}).status_code, 404)
        self.assertEqual(self.ok(self.ana.get(address))["body"], both["body"])
        for sent in ({"base_revision": 2, "body": 5}, {"base_revision": 2, "body": "x", "whose": "ana"}, {"base_revision": -1, "body": "x"}):
            self.refused(self.ana.put(address, json=sent), 400, "invalid_request")
        self.assertEqual(self.ok(self.ana.get(address))["revision"], 2)

    def test_pattern_notes_leave_with_the_pattern_and_are_in_no_export_of_it(self):
        recipe, note = self.text_pattern(title="Noted whale"), "Private: I used a 4 mm hook and skipped round 9."
        project = self.project(recipe)
        self.ok(self.ana.put(f"/api/projects/{project['id']}/notes", json={"base_revision": 0, "body": "project words"}))
        self.ok(self.ana.put(f"/api/recipes/{recipe}/notes", json={"base_revision": 0, "body": note}))
        manifest = json.loads(zipped(self.export(recipe, "zip")).read("manifest.json"))
        self.assertIn("private_pattern_notes", manifest["excluded"])
        for format in ("json", "zip", "text", "markdown"):
            self.assertNotIn(note, self.export(recipe, format).content.decode("utf-8", "replace"), format)
            self.assertNotIn(note, self.ana.get(f"/api/projects/{project['id']}/export", params={"format": format}).content.decode("utf-8", "replace"), format)
        # Their own download has them; nobody else's does, and the project notes are untouched.
        mine = lambda: [item for item in json.loads(zipped(self.ana.get("/api/social/me/export")).read("social.json"))["pattern_notes"]
                        if item["pattern"] == "Noted whale"]
        self.assertEqual([(item["body"], bool(item["updated_at"])) for item in mine()], [(note, True)])
        self.assertNotIn(note, zipped(self.ben.get("/api/social/me/export")).read("social.json").decode())
        self.assertEqual(self.ok(self.ana.get(f"/api/projects/{project['id']}"))["notes"]["body"], "project words")
        self.ok(self.ana.request("DELETE", f"/api/recipes/{recipe}", json={"project_ids": [project["id"]]}))
        self.assertEqual(self.rows("SELECT 1 FROM pattern_notes WHERE recipe_id=?", recipe), [])
        self.assertEqual(mine(), [])


if __name__ == "__main__":
    unittest.main()
