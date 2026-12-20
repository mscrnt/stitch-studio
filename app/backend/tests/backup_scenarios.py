"""Backups of a running library, run by test_backups.py in a fresh process with disposable storage.

assert_whole() is the judge: it opens the archive with nothing but zipfile and sqlite3 and
looks for every file that the records in it name, so it does not share the app's opinion.
"""
import argparse
import contextlib
import errno
import functools
import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
import unittest
import zipfile
from collections import namedtuple
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from app.backups import archive, capture, restore, service
from app.core import assets, webdata
from app.core.database import database
from app.core.paths import DATA_DIR, DATA_ROOT, DB_PATH, YARN_DIR
from app.db import upgrade
from project_scenarios import Household, new_id, picture, sha
from test_stitch_foundation import tiny_pdf

MAIL_PASSWORD, AI_KEY = "mail-secret-7f1c", "ai-secret-93ab"


def build(household) -> dict:
    """One of everything that a backup has to bring back."""
    case, ok = household, household.ok
    made = {"pdf": case.pattern(), "images": case.pattern(("one.png", picture("red"), "image/png"), ("two.png", picture("blue"), "image/png"))}
    made["project"] = case.project(made["pdf"])["id"]
    ok(case.count(made["project"], "row", 8))
    yarn = ok(case.ana.post("/api/yarns", data={"name": "Wool"}, files={"image": ("wool.png", picture("green"), "image/png")}))["id"]
    colour = ok(case.ana.post(f"/api/yarns/{yarn}/colours", json={"name": "Sea"}))["id"]
    ok(case.ana.post(f"/api/yarns/{yarn}/colours/{colour}/image", files={"file": ("sea.png", picture("teal"), "image/png")}))
    made |= {"yarn": yarn, "colour": colour}
    draft = ok(case.ana.post("/api/inventory/pictures", files={"file": ("lot.png", picture("pink"), "image/png")}))
    made["operation"] = {"type": "yarn", "unit": "g", "name": "Lot", "quantity": "50", "operation_id": new_id(), "picture": draft["picture"]}
    made["lot"] = ok(case.ana.post("/api/inventory", json=made["operation"]))["id"]
    ok(case.ana.post(f"/api/projects/{made['project']}/photos", data={"photo_id": new_id()}, files={"file": ("work.jpg", picture("coral", "JPEG", (900, 600)), "image/jpeg")}))
    ok(case.admin.post("/api/admin/branding/icon", files={"icon": ("icon.png", picture("gold", size=(64, 64)), "image/png")}))
    with database(write=True) as conn:
        for key, value in (("mail_password", MAIL_PASSWORD), ("ai_api_key", AI_KEY), ("mail_host", "mail.invalid")):
            conn.execute("INSERT OR REPLACE INTO app_settings VALUES (?,?)", (key, value))
    return made


def contents(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as source:
        return {name: source.read(name) for name in source.namelist()}


def write(path: Path, entries) -> Path:
    """entries: (name or ZipInfo, bytes) pairs, so that a name can be there twice."""
    with zipfile.ZipFile(path, "w") as target:
        for name, data in entries:
            target.writestr(name, data)
    return path


class Backups(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.case = cls("runTest")
        cls.made = build(cls.case)

    def runTest(self):
        pass

    def setUp(self):
        self.reset()
        self.addCleanup(self.reset)

    def reset(self):
        self.assertFalse(service._one.locked())
        shutil.rmtree(service.FOLDER, ignore_errors=True)
        with database(write=True) as conn:
            conn.execute("DELETE FROM backup_runs")
            conn.execute("DELETE FROM app_settings WHERE key LIKE 'backup%'")

    # ── helpers ──
    def back_up(self, expected="succeeded") -> Path:
        run = service._begin("manual", None)
        self.assertEqual(service._run(run), expected, self.runs()[0]["problem"])
        return service.FOLDER / run["file_name"]

    def runs(self):
        return self.ok(self.admin.get("/api/admin/backups"))["runs"]

    def folder(self):
        return sorted(path.name for path in service.FOLDER.iterdir()) if service.FOLDER.is_dir() else []

    def assert_whole(self, path: Path) -> dict[str, bytes]:
        entries = contents(path)
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "copy.db"
            copy.write_bytes(entries["database/recipes.db"])
            with closing(sqlite3.connect(copy)) as conn:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                for [digest] in conn.execute("SELECT sha256 FROM pattern_revision_assets UNION SELECT sha256 FROM pattern_originals UNION "
                                             "SELECT sha256 FROM project_photos UNION SELECT thumb_sha256 FROM project_photos").fetchall():
                    self.assertEqual(sha(entries[f"files/revisions/blobs/{digest[:2]}/{digest}"]), digest)
                for [name] in conn.execute("SELECT picture FROM inventory_items WHERE picture<>''"):
                    self.assertEqual(sha(entries[f"files/stock/{name}"]) + ".jpg", name)
                for recipe, kind, order in conn.execute("SELECT id, file_type, image_order FROM recipes"):
                    if kind == "pdf":
                        [original] = conn.execute("SELECT sha256 FROM pattern_originals WHERE recipe_id=? AND kind='pdf'", (recipe,)).fetchone()
                        self.assertEqual(sha(entries[f"files/recipes/{recipe}/recipe.pdf"]), original)
                    for name in json.loads(order or "[]"):
                        self.assertIn(f"files/recipes/{recipe}/{name}", entries)
                for [name] in conn.execute("SELECT image_path FROM yarns WHERE image_path<>'' UNION SELECT image_path FROM yarn_colours WHERE image_path<>''"):
                    self.assertIn(f"files/yarns/{name}", entries)
                known = {row[0] for row in conn.execute("SELECT id FROM recipes")}
        self.assertEqual({name.split("/")[2] for name in entries if name.startswith("files/recipes/")} - known, set())
        return entries

    # ── what is in it ──
    def test_a_backup_is_complete_and_without_what_must_stay_behind(self):
        token = self.ana.cookies["knitting_session"]
        self.ok(self.admin.post("/api/admin/users", json={"username": f"new-{new_id()[:6]}"}))   # has a temporary password
        (DATA_DIR / ".chatgpt").mkdir(exist_ok=True)
        (DATA_DIR / ".chatgpt" / "auth.json").write_text("connection-secret")
        (DATA_DIR / self.made["pdf"] / "left.pdf.tmp").write_text("half")
        models = DATA_ROOT / 'models' / 'ocr'
        models.mkdir(parents=True, exist_ok=True)
        (models / 'invented.traineddata').write_bytes(b'invented OCR weights outside the backup')
        path = self.back_up()
        entries = self.assert_whole(path)
        self.assertFalse(any('models/' in name or 'traineddata' in name for name in entries))
        manifest = json.loads(entries["manifest.json"])
        listed = {"database/recipes.db": manifest["database"], **{"files/" + item["path"]: item for item in manifest["files"]}}
        self.assertEqual(listed.keys(), entries.keys() - {"manifest.json"})
        for name, item in listed.items():
            self.assertEqual((item["size"], item["sha256"]), (len(entries[name]), sha(entries[name])), name)
        for name, data in entries.items():
            if name.startswith("files/"):
                self.assertEqual((DATA_ROOT / name[6:]).read_bytes(), data, name)
        # Everything that the library has, apart from what is left out on purpose.
        there = {path.relative_to(DATA_ROOT).as_posix() for root in ("recipes", "yarns", "stock", "branding", "revisions/blobs")
                 for path in (DATA_ROOT / root).rglob("*") if path.is_file()}
        self.assertEqual({name for name in there if f"files/{name}" not in entries},
                         {"recipes/.chatgpt/auth.json", f"recipes/{self.made['pdf']}/left.pdf.tmp"})
        everything = path.read_bytes()
        for secret in (MAIL_PASSWORD, AI_KEY, token, "connection-secret", self.admin.cookies["knitting_session"]):
            self.assertNotIn(secret.encode(), everything)
        self.assertNotIn(hashlib.sha256(token.encode()).hexdigest().encode(), everything)
        look = path.with_name("look.db")
        look.write_bytes(entries["database/recipes.db"])
        with closing(sqlite3.connect(look)) as conn:
            def one(sql):
                return conn.execute(sql).fetchone()[0]
            self.assertEqual([one(f"SELECT COUNT(*) FROM {table}") for table in ("sessions", "product_drafts", "backup_runs")], [0, 0, 0])
            self.assertEqual(one("SELECT value FROM app_settings WHERE key='mail_host'"), "mail.invalid")
            self.assertEqual(one("SELECT COUNT(*) FROM users WHERE temporary_until > '2001'"), 0)
            self.assertEqual(one("SELECT COUNT(*) FROM users WHERE temporary_until IS NOT NULL"), 1)
            self.assertEqual(one("SELECT value FROM project_counters WHERE key='row' AND value=8"), 8)
        look.unlink()
        shutil.rmtree(DATA_DIR / ".chatgpt")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.ok(self.ana.get("/api/auth/me"))   # the running library lost nothing of this

    def test_only_administrators(self):
        path = self.back_up()
        [run] = self.runs()
        calls = [("GET", "/api/admin/backups", {}), ("POST", "/api/admin/backups", {}), ("PUT", "/api/admin/backups/settings", {"json": {"schedule": "daily"}}),
                 ("POST", "/api/admin/backups/validate", {"content": path.read_bytes()}), ("POST", f"/api/admin/backups/{run['id']}/validate", {}),
                 ("GET", f"/api/admin/backups/{run['id']}/download", {})]
        for method, url, extra in calls:
            self.assertEqual(self.ana.request(method, url, **extra).status_code, 403, url)
        self.assertEqual(len(self.runs()), 1)
        answer = self.admin.get(calls[-1][1])
        self.assertEqual((sha(answer.content), answer.headers["cache-control"]), (run["sha256"], "no-store"))
        self.assertEqual(run["sha256"], sha(path.read_bytes()))
        self.assertEqual(self.admin.get("/api/admin/backups/../../recipes.db/download").status_code, 404)
        self.assertEqual(self.admin.get("/api/admin/backups/nothing/download").status_code, 404)

    # ── while the library is used ──
    def test_records_and_files_are_from_one_moment(self):
        gone, kept = self.pattern(title="Gone"), self.pattern(("a.png", picture("red"), "image/png"), title="Kept")
        real_first, real_second, added, outcome = capture._first_pass, capture._second_pass, [], {}

        def then_change(copies):
            real_first(copies)
            self.ok(self.ana.delete(f"/api/recipes/{gone}"))
            added.append(self.pattern(("new.pdf", tiny_pdf("added meanwhile"), "application/pdf"), title="Added"))
            self.ok(self.ana.post(f"/api/recipes/{kept}/add-images", files=[("files", ("b.png", picture("blue"), "image/png"))]))
            self.ok(self.ana.put(f"/api/yarns/{self.made['yarn']}", data={"name": "Wool"}, files={"image": ("w.png", picture("black"), "image/png")}))

        def nobody_else(conn, copies):
            def delete():
                outcome["status"] = self.ana.delete(f"/api/recipes/{kept}").status_code
            outcome["thread"] = threading.Thread(target=delete)
            outcome["thread"].start()
            time.sleep(0.4)
            self.assertNotIn("status", outcome, "a pattern was deleted while its files were copied")
            real_second(conn, copies)

        with mock.patch.object(capture, "_first_pass", then_change), mock.patch.object(capture, "_second_pass", nobody_else):
            path = self.back_up()
        outcome["thread"].join()
        self.assertEqual(outcome["status"], 200)
        self.assertFalse((DATA_DIR / kept).exists())
        entries = self.assert_whole(path)
        names = {name.split("/")[2] for name in entries if name.startswith("files/recipes/")}
        self.assertTrue({kept, *added} <= names)
        self.assertNotIn(gone, names)
        self.assertEqual(len([name for name in entries if name.startswith(f"files/recipes/{kept}/") and name.endswith((".png", ".jpg")) and "thumbnail" not in name and name.count("/") == 3]), 2)
        self.assertEqual(entries[f"files/yarns/{self.made['yarn']}/yarn.png"], picture("black"))

    def test_backups_during_constant_work(self):
        stop, errors, rounds = threading.Event(), [], [0]

        def work(number, act):
            try:
                while not stop.is_set():
                    act(f"{number}-{rounds[0]}")
                    rounds[0] += 1
            except BaseException as exc:
                errors.append(exc)

        def patterns(name):
            recipe = self.pattern((f"{name}.pdf", tiny_pdf(name), "application/pdf"), title=name)
            self.ok(self.ana.delete(f"/api/recipes/{recipe}"))

        def photos(name):
            self.ok(self.ana.put(f"/api/yarns/{self.made['yarn']}", data={"name": "Wool"},
                                   files={"image": (f"w.{'webp' if rounds[0] % 2 else 'png'}", picture((rounds[0] % 255, 1, 2), "WEBP" if rounds[0] % 2 else "PNG"), "image/png")}))
            self.ok(self.admin.post("/api/admin/branding/icon", files={"icon": ("icon.png", picture("gold", size=(64, 64)), "image/png")}))
            draft = self.ok(self.ana.post("/api/inventory/pictures", files={"file": ("p.png", picture((rounds[0] % 255, 7, 9)), "image/png")}))
            self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": name, "quantity": "1", "operation_id": new_id(), "picture": draft["picture"]}))

        workers = [threading.Thread(target=work, args=item) for item in enumerate((patterns, photos, patterns))]
        for worker in workers:
            worker.start()
        try:
            for _ in range(4):
                path = self.back_up()
                self.assert_whole(path)
        finally:
            stop.set()
            for worker in workers:
                worker.join()
        self.assertEqual(errors, [])
        self.assertGreater(rounds[0], 4)

    def test_one_at_a_time(self):
        inside, leave = threading.Event(), threading.Event()
        real = capture._first_pass

        def wait(copies):
            inside.set()
            leave.wait(20)
            real(copies)
        with mock.patch.object(capture, "_first_pass", wait):
            answer = self.admin.post("/api/admin/backups")
            self.assertEqual(answer.status_code, 202)
            first = answer.json()["id"]
            self.assertTrue(inside.wait(20))
            self.ok(self.admin.put("/api/admin/backups/settings", json={"schedule": "daily"}))
            self.assertEqual(self.admin.post("/api/admin/backups").json()["detail"]["code"], "backup_running")
            self.assertIsNone(service.tick())
            seen = self.ok(self.admin.get("/api/admin/backups"))
            self.assertEqual((seen["running"], [run["status"] for run in seen["runs"]]), (True, ["running"]))
            with self.assertRaises(sqlite3.IntegrityError), database(write=True) as conn:   # also if two servers used one database
                conn.execute("INSERT INTO backup_runs (id, kind, status, started_at) VALUES ('x', 'manual', 'running', '2026')")
            leave.set()
            for _ in range(200):
                if not service._one.locked():
                    break
                time.sleep(0.05)
        [run] = self.runs()
        self.assertEqual((run["id"], run["status"], run["available"]), (first, "succeeded", True))

    # ── when it goes wrong ──
    def test_a_failed_backup_leaves_nothing_and_takes_nothing_away(self):
        good = self.back_up()
        before = good.read_bytes()
        Usage = namedtuple("Usage", "total used free")
        real_copy = shutil.copyfile
        copied = [0]

        def full(source, target, **more):
            copied[0] += 1
            if copied[0] > 3:
                Path(target).write_bytes(b"half")
                raise OSError(errno.ENOSPC, "No space left on device")
            return real_copy(source, target, **more)

        class Broken(sqlite3.Connection):
            def backup(self, *_, **__):
                raise sqlite3.OperationalError("disk I/O error")
        real_connect = sqlite3.connect
        for code, patch in (
                ("no_space", mock.patch.object(capture.shutil, "disk_usage", lambda _: Usage(10, 9, 1))),
                ("no_space", mock.patch.object(capture.shutil, "copyfile", full)),
                ("storage_error", mock.patch.object(capture.sqlite3, "connect", lambda *a, **k: real_connect(*a, **{**k, "factory": Broken}))),
                ("storage_error", mock.patch.object(capture.os, "replace", mock.Mock(side_effect=OSError(errno.EIO, "I/O error")))),
                ("damaged", mock.patch.object(capture.archive, "read", mock.Mock(side_effect=archive.Invalid("damaged", "changed on the way"))))):
            with patch:
                run = service._begin("manual", None)
                self.assertEqual(service._run(run), "failed")
            newest = self.runs()[0]
            self.assertEqual((newest["status"], newest["problem"], newest["available"]), ("failed", code, False))
            self.assertEqual(self.folder(), [good.name])
            self.assertEqual(good.read_bytes(), before)
            self.assertFalse(service._one.locked())
        seen = self.ok(self.admin.get("/api/admin/backups"))
        self.assertEqual(seen["last_success"]["file_name"], good.name)
        self.back_up()

    def test_what_the_library_had_already_lost_is_said(self):
        recipe = self.pattern(("lost.pdf", tiny_pdf("to be lost"), "application/pdf"))
        working = DATA_DIR / recipe / "recipe.pdf"
        blob = DATA_ROOT / "revisions" / "blobs" / sha(tiny_pdf("to be lost"))[:2] / sha(tiny_pdf("to be lost"))
        working.unlink()
        blob.chmod(0o600)
        blob.write_bytes(b"not what it was")
        odd = DATA_DIR / recipe / "a\\b.png"
        odd.write_bytes(b"x")
        path = self.back_up("incomplete")
        [run] = self.runs()
        checked = restore.check(path)
        found = checked["manifest"]["problems"]
        self.assertEqual({(item["path"].rsplit("/", 1)[-1], item["problem"]) for item in found}, {("recipe.pdf", "missing"), (blob.name, "damaged"), ("a\\\\b.png", "unusable_name")})
        # Names of files can be somebody's. The app says how many of which folder, also where an earlier version wrote down more, and the command on the server says which.
        folders = [{"path": "recipes/…", "problem": "missing", "count": 1}, {"path": "recipes/…", "problem": "unusable_name", "count": 1}, {"path": "revisions/…", "problem": "damaged", "count": 1}]
        self.assertEqual((run["problems"], self.ok(self.admin.post(f"/api/admin/backups/{run['id']}/validate"))["problems"]), (folders, folders))
        with database(write=True) as conn:
            conn.execute("UPDATE backup_runs SET summary_json=? WHERE id=?", (json.dumps({"problems": found, "problem_count": 3}), run["id"]))
        self.assertEqual(self.runs()[0]["problems"], folders)
        self.assertIn(recipe, restore.describe(checked))
        self.assertEqual((run["available"], self.ok(self.admin.get("/api/admin/backups"))["last_success"]), (True, None))
        self.assertEqual(self.ok(self.admin.post(f"/api/admin/backups/{run['id']}/validate"))["problem_count"], 3)
        with tempfile.TemporaryDirectory() as folder:   # the rest can still be restored
            restore.restore(path, Path(folder) / "new")
        odd.unlink()
        blob.write_bytes(tiny_pdf("to be lost"))
        working.write_bytes(tiny_pdf("to be lost"))
        self.back_up()
        self.ok(self.ana.delete(f"/api/recipes/{recipe}"))

    # ── schedule and retention ──
    def set(self, **values):
        return self.ok(self.admin.put("/api/admin/backups/settings", json=values))

    def test_the_schedule(self):
        first = self.ok(self.admin.get("/api/admin/backups"))
        self.assertEqual((first["schedule"], first["keep_days"], first["next_at"]), ("off", 30, None))
        now = datetime.now(timezone.utc)
        self.assertIsNone(service.tick(now + timedelta(days=100)))
        begun = datetime.fromisoformat(self.set(schedule="daily")["next_at"])
        at = begun + timedelta(minutes=1)
        self.assertEqual(service.tick(at), "succeeded")
        self.assertIsNone(service.tick(at))
        self.assertIsNone(service.tick(begun + timedelta(hours=23)))
        self.assertEqual(self.ok(self.admin.get("/api/admin/backups"))["next_at"], (begun + timedelta(days=1)).isoformat())
        with mock.patch.object(capture, "take", side_effect=OSError(errno.ENOSPC, "full")):
            later = begun + timedelta(days=1, minutes=1)
            self.assertEqual(service.tick(later), "failed")
            self.assertIsNone(service.tick(later + timedelta(minutes=59)))
        self.assertEqual(service.tick(later + timedelta(hours=1)), "succeeded")
        missed = begun + timedelta(days=9)   # the server was off for a week: one backup, not seven
        self.assertEqual(service.tick(missed), "succeeded")
        self.assertIsNone(service.tick(missed + timedelta(minutes=1)))
        self.assertEqual([(run["kind"], run["status"]) for run in self.runs()][::-1],
                         [("scheduled", "succeeded"), ("scheduled", "failed"), ("scheduled", "succeeded"), ("scheduled", "succeeded")])
        self.assertIsNone(self.set(schedule="off")["next_at"])
        self.assertIsNone(service.tick(missed + timedelta(days=30)))
        for wrong in ({}, {"schedule": "hourly"}, {"keep_days": 0}, {"keep_days": True}, {"keep_days": "30"}, {"folder": "/"}):
            self.assertEqual(self.admin.put("/api/admin/backups/settings", json=wrong).status_code, 400, wrong)

    def age(self, path, days):
        with database(write=True) as conn:
            conn.execute("UPDATE backup_runs SET started_at=? WHERE file_name=?", ((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(), path.name))

    def test_retention_never_takes_the_last_good_one_or_anything_else(self):
        others = [service.FOLDER / "my-own-copy.zip", service.FOLDER / "stitch-studio-20200101T000000Z-aaaaaaaa.zip", service.FOLDER.parent / "before-v0001-old.db"]
        old, newer = self.back_up(), self.back_up()
        for path in others:
            path.write_bytes(b"mine")
            os.utime(path, (1, 1))
        self.age(old, 50)
        self.age(newer, 40)
        with mock.patch.object(capture, "take", side_effect=OSError(errno.EIO, "broken")):
            service._run(service._begin("manual", None))
        self.assertTrue(old.exists() and newer.exists())   # a failure removes nothing
        service._expire()
        self.assertEqual((old.exists(), newer.exists()), (False, True))   # the newest good one, although it is too old
        recipe = self.pattern(("l.pdf", tiny_pdf("lost again"), "application/pdf"))
        (DATA_DIR / recipe / "recipe.pdf").unlink()
        incomplete = self.back_up("incomplete")
        self.assertTrue(newer.exists() and incomplete.exists())   # an incomplete one does not replace it
        (DATA_DIR / recipe / "recipe.pdf").write_bytes(tiny_pdf("lost again"))
        self.age(incomplete, 31)
        last = self.back_up()
        self.assertEqual([path.exists() for path in (newer, incomplete, last, *others)], [False, False, True, True, True, True])
        self.set(keep_days=100)
        self.age(last, 60)
        self.back_up()
        self.assertTrue(last.exists())
        removed = [run for run in self.runs() if run["removed"]]
        self.assertEqual((len(removed), {run["available"] for run in removed}), (3, {False}))
        others[-1].unlink()

    # ── checking ──
    def test_an_altered_or_foreign_archive_is_refused(self):
        good = self.back_up()
        entries = contents(good)
        manifest = json.loads(entries["manifest.json"])
        some = next(name for name in entries if name.startswith("files/recipes/"))
        blob = next(name for name in entries if name.startswith("files/revisions/"))
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)

        def changed(edit=None, replace=(), drop=(), extra=()):
            """The same archive with another manifest, other entries or more of them."""
            copy = json.loads(entries["manifest.json"])
            if edit:
                edit(copy)
            parts = {**{name: data for name, data in entries.items() if name not in drop}, **dict(replace)}
            parts["manifest.json"] = json.dumps(copy).encode()
            return write(folder / f"{new_id()}.zip", [*parts.items(), *extra])

        def admitted(path, data):
            """An edit that lists this content, so that the hashes agree."""
            def edit(copy):
                target = copy["database"] if path == "database/recipes.db" else next((item for item in copy["files"] if "files/" + item["path"] == path), None)
                if target is None:
                    copy["files"].append(target := {"path": path.removeprefix("files/")})
                target.update(size=len(data), sha256=sha(data))
            return edit

        def other_database(sql):
            path = folder / "other.db"
            path.write_bytes(entries["database/recipes.db"])
            with closing(sqlite3.connect(path)) as conn:
                conn.executescript(sql)
            data = path.read_bytes()
            return changed(admitted("database/recipes.db", data), {"database/recipes.db": data})

        def info(name, kind=None, how=zipfile.ZIP_STORED):
            made = zipfile.ZipInfo(name)
            made.compress_type = how
            if kind:
                made.external_attr = (kind | 0o777) << 16
            return made

        raw = good.read_bytes()
        at = raw.index(entries[blob]) + 5
        broken_db = bytearray(entries["database/recipes.db"])
        for page in range(4096, min(len(broken_db), 4096 * 60), 4096):
            broken_db[page:page + 60] = b"\xff" * 60
        broken_db = bytes(broken_db)

        def named(name):
            return changed(admitted(name, b"x"), extra=[(info(name), b"x")])

        def raw_file(data):
            path = folder / f"{new_id()}.zip"
            path.write_bytes(data)
            return path

        def without(path):
            return changed(lambda copy: copy.update(files=[item for item in copy["files"] if "files/" + item["path"] != path]), drop=[path])
        wrong = {
            "empty": ("not_a_backup", raw_file(b"")),
            "not a zip": ("not_a_backup", raw_file(b"hello" * 100)),
            "cut off": ("not_a_backup", raw_file(raw[:-200])),
            "half": ("not_a_backup", raw_file(raw[:len(raw) // 2])),
            "a changed byte": ("damaged", raw_file(raw[:at] + bytes([raw[at] ^ 1]) + raw[at + 1:])),
            "another zip": ("not_a_backup", write(folder / "a.zip", [("files/recipes/a/b.txt", b"x")])),
            "a pattern package": ("not_a_backup", write(folder / "b.zip", [("manifest.json", b'{"format": "stitch-studio-pattern"}')])),
            "no json": ("not_a_backup", write(folder / "c.zip", [("manifest.json", b'{"format": ')])),
            "lists in lists": ("not_a_backup", changed(lambda copy: copy.update(extra=functools.reduce(lambda inner, _: [inner], range(150), [])))),
            "a control character": ("not_a_backup", write(folder / "d.zip", [("manifest.json", entries["manifest.json"].replace(b'"manual"', b'"man\nual"'))])),
            "a later format": ("newer", changed(lambda copy: copy.update(format_version=2))),
            "a manifest without hashes": ("damaged", changed(lambda copy: copy["files"][0].pop("sha256"))),
            "other content": ("damaged", changed(replace={some: entries[some][:-1] + b"?"})),
            "another size": ("damaged", changed(lambda copy: copy["files"][0].update(size=copy["files"][0]["size"] + 1))),
            "a file less": ("damaged", changed(drop=[some])),
            "a file more": ("damaged", changed(extra=[("files/recipes/x/y.png", b"x")])),
            "a file twice": ("unsafe", changed(extra=[(some, b"other")])),
            "listed twice": ("unsafe", changed(lambda copy: copy["files"].append(copy["files"][0]))),
            "a file as a folder": ("unsafe", changed(admitted(some + "/inside", b"x"), extra=[(some + "/inside", b"x")])),
            "a link": ("unsafe", changed(admitted("files/recipes/x/y", b"/etc/passwd"), extra=[(info("files/recipes/x/y", stat.S_IFLNK), b"/etc/passwd")])),
            "a folder": ("unsafe", changed(extra=[(info("files/recipes/x/", stat.S_IFDIR), b"")])),
            "compressed": ("unsafe", changed(admitted("files/recipes/x/y", b"0" * 9999), extra=[(info("files/recipes/x/y", how=zipfile.ZIP_DEFLATED), b"0" * 9999)])),
            "a missing record": ("inconsistent", without(blob)),
            "a missing working file": ("inconsistent", without(f"files/recipes/{self.made['pdf']}/recipe.pdf")),
            "a problem that is not one": ("inconsistent", changed(lambda copy: copy["problems"].append({"path": "recipes/a/b", "problem": "missing"}))),
            "a damaged database": ("damaged", changed(admitted("database/recipes.db", broken_db), {"database/recipes.db": broken_db})),
            "no database": ("damaged", changed(admitted("database/recipes.db", b"x" * 5000), {"database/recipes.db": b"x" * 5000})),
            "a newer database": ("newer", other_database("INSERT INTO schema_migrations VALUES (99, 'v0099', 'x', 'x', '', '{}')")),
            "another upgrade": ("not_a_backup", other_database("UPDATE schema_migrations SET checksum='x' WHERE version=3")),
            "a gap": ("not_a_backup", other_database("DELETE FROM schema_migrations WHERE version=2")),
            "records without their owner": ("inconsistent", other_database("PRAGMA foreign_keys=OFF; DELETE FROM pattern_revisions")),
            "sign-ins": ("inconsistent", other_database("INSERT INTO sessions (token, user_id, created_date, expires_at) SELECT 'x', id, '2026', '2099' FROM users LIMIT 1")),
            **{f"the name {name!r}": ("unsafe", named(name)) for name in (
                "../evil", "/etc/evil", "files/../../evil", "files/recipes/../../evil", "files/recipes/x/../../../evil", "files/recipes/x/./y", "files//etc/evil",
                "files/recipes/x\\..\\evil", "files/recipes/x/a\nb", "files/logs/x", "files/backups/full/x.zip", "files/recipes.db", "files/.env",
                "files/stock/evil.jpg", "files/revisions/blobs/aa/evil", "files/branding/other.png", "C:/evil", "files/recipes/" + "x" * 300 + "/y")},
        }
        before = self.everything()
        for what, (code, path) in wrong.items():
            with self.subTest(what):
                with self.assertRaises(archive.Invalid) as caught:
                    restore.check(path)
                self.assertEqual(caught.exception.code, code, caught.exception)
                for part in ("recipes", "evil", self.made["pdf"], ".pdf"):   # what the screen gets
                    self.assertNotIn(part, caught.exception.reason)
                target = folder / "target"
                with self.assertRaises(archive.Invalid):
                    restore.restore(path, target)
                self.assertFalse(target.exists())
        with mock.patch.object(archive, "MAX_ENTRIES", 5), self.assertRaises(archive.Invalid) as caught:
            restore.check(good)
        self.assertEqual(caught.exception.code, "too_large")
        self.assertFalse(list(folder.glob("**/evil*")))
        self.assertEqual(self.everything(), before)
        # The control: the same archive put together again by the same helpers is fine.
        self.assertEqual(restore.check(changed())["manifest"]["files"], manifest["files"])
        self.assertEqual(restore.check(other_database("SELECT 1"))["facts"], restore.check(good)["facts"])
        self.assertTrue(restore.check(changed(lambda copy: copy.update(extra=[[['a "[[[" in a text']]]))))

    def everything(self):
        return {path.relative_to(DATA_ROOT).as_posix(): sha(path.read_bytes()) for root in (DATA_DIR, YARN_DIR, DATA_ROOT / "revisions", service.FOLDER)
                for path in root.rglob("*") if path.is_file()}

    def test_nesting_is_refused_before_the_reader_starts(self):
        """The reader of Python is replaced here by one that only notes that it was asked."""
        good = self.back_up()
        deep = [b"[" * 101, b'{"a":' * 101, b'{"a": "' + b'\\"' * 9 + b'", "b": ' + b"[" * 100, b'["]]]]",' * 101]
        for inside in deep:
            with self.subTest(inside[:20]), mock.patch.object(webdata, "json") as reader:
                with self.assertRaises(ValueError):
                    webdata.load_json(inside)
                path = write(Path(tempfile.mkdtemp()) / "deep.zip", [("manifest.json", inside)])
                self.addCleanup(shutil.rmtree, path.parent)
                asked = []
                real = webdata.load_json
                with mock.patch.object(archive, "load_json", lambda *a, **k: (asked.append(threading.current_thread() is threading.main_thread()), real(*a, **k))[1]):
                    with self.assertRaises(archive.Invalid) as caught:
                        restore.check(path)
                    answer = self.admin.post("/api/admin/backups/validate", content=path.read_bytes())
                self.assertEqual(asked, [True, False])   # the preview reads in a worker, which has a small stack
                self.assertEqual((caught.exception.code, answer.status_code, answer.json()["detail"]["code"]), ("not_a_backup", 422, "backup_not_a_backup"))
                reader.loads.assert_not_called()
        self.assertEqual(webdata.load_json(b"[" * 100 + b"]" * 100), functools.reduce(lambda inner, _: [inner], range(99), []))
        started = time.perf_counter()
        for text in ('\\"' * 2_000_000, '"' + '\\"' * 2_000_000, '"[[[' * 500_000):   # strings that do not end are looked at once
            with self.assertRaises(ValueError):
                webdata.load_json(text)
        self.assertLess(time.perf_counter() - started, 10)
        seen = self.ok(self.admin.post("/api/admin/backups/validate", content=good.read_bytes()))
        self.assertTrue(seen["can_restore"])

    def test_the_preview_of_an_uploaded_archive(self):
        good = self.back_up()
        data, before = good.read_bytes(), self.everything()
        seen = self.ok(self.admin.post("/api/admin/backups/validate", content=data))
        manifest = json.loads(contents(good)["manifest.json"])
        self.assertEqual((seen["captured_at"], seen["size"], seen["files"], seen["schema_version"], seen["can_restore"]),
                         (manifest["captured_at"], len(data), len(manifest["files"]), len(upgrade.available()), True))
        with database() as conn:
            for key, table in (("accounts", "users"), ("patterns", "recipes"), ("projects", "project_sessions"), ("stock_movements", "stock_movements")):
                self.assertEqual(seen[key], conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for text in ("ana", "Teddy", "Merino"):   # nothing about whose it is or what it is called
            self.assertNotIn(f'"{text}"', json.dumps(seen))
        answer = self.admin.post("/api/admin/backups/validate", content=data[:-9])
        self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (422, "backup_not_a_backup"))
        self.assertEqual(self.admin.post("/api/admin/backups/validate", content=b"").status_code, 400)
        with service._checking:
            self.assertEqual(self.admin.post("/api/admin/backups/validate", content=data).json()["detail"]["code"], "check_running")
        Usage = namedtuple("Usage", "total used free")
        with mock.patch.object(service.shutil, "disk_usage", lambda _: Usage(10, 9, 1)):
            self.assertEqual(self.admin.post("/api/admin/backups/validate", content=data).status_code, 507)
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.folder(), [good.name])

    def test_restoring_never_touches_what_is_there(self):
        good = self.back_up()
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            for label, fill in (("a file", lambda target: (target / "x").write_text("mine")), ("a hidden file", lambda target: (target / ".x").write_text("mine")),
                                ("an empty folder", lambda target: (target / "recipes").mkdir()), ("an unfinished restore", lambda target: (target / ".restore-incomplete").touch())):
                target = folder / label
                target.mkdir()
                fill(target)
                before = sorted(target.rglob("*"))
                with self.assertRaises(restore.Refused, msg=label):
                    restore.restore(good, target)
                self.assertEqual(sorted(target.rglob("*")), before)
            before = DB_PATH.read_bytes()
            with self.assertRaises(restore.Refused):
                restore.restore(good, DATA_ROOT)   # the running installation
            self.assertEqual(DB_PATH.read_bytes(), before)
            with self.assertRaises(restore.Refused):
                restore.restore(folder / "nothing.zip", folder / "other")

            # Out of space or broken at any step: an empty target, so that the same one can be used again.
            target = folder / "new volume"
            target.mkdir()
            (target / "lost+found").mkdir()
            real = Path.rename
            moved = []

            def fail_later(source, destination):
                if len(moved) == 2:
                    raise OSError(errno.ENOSPC, "No space left on device")
                moved.append(destination)
                return real(source, destination)
            real_entry = archive._read_entry
            for patch in (mock.patch.object(Path, "rename", fail_later), mock.patch.object(restore, "_prepare", side_effect=sqlite3.OperationalError("database or disk is full")),
                          mock.patch.object(archive, "_read_entry", lambda a, info, item, to: (_ for _ in ()).throw(KeyboardInterrupt()) if "yarns" in item["path"] else real_entry(a, info, item, to))):
                with patch, self.assertRaises((OSError, sqlite3.Error, KeyboardInterrupt)):
                    restore.restore(good, target)
                self.assertEqual([path.name for path in target.iterdir()], ["lost+found"])
            self.assertEqual(len(moved), 2)
            restore.restore(good, target)
            self.assertTrue((target / "recipes.db").is_file())
            self.assertFalse((target / ".restore-incomplete").exists())
            self.assertFalse((target / ".restore").exists())

    @contextmanager
    def disk(self, target, fail=lambda number, path: False):
        """What reaches the disk and what changes names, in this order. `fail`: which of the requests to write fails."""
        steps, real = [], (os.fsync, Path.rename, Path.unlink, archive._read_entry)

        def shown(path):
            return Path(path).relative_to(target.parent).as_posix()

        def fsync(handle):
            path = shown(os.readlink(f"/proc/self/fd/{handle}"))
            number = sum(step[0] == "sync" for step in steps)
            steps.append(("sync", path))
            if fail(number, path):
                raise OSError(errno.EIO, "Input/output error")
            real[0](handle)

        def noted(name, work):
            def run(path, *rest, **options):
                if name != "read" and Path(path).is_relative_to(target):
                    steps.append((name, shown(path)))
                elif name == "read":
                    steps.append((name, rest[1]["path"]))
                return work(path, *rest, **options)
            return run
        with (mock.patch.object(os, "fsync", fsync), mock.patch.object(Path, "rename", noted("move", real[1])),
              mock.patch.object(Path, "unlink", noted("remove", real[2])), mock.patch.object(archive, "_read_entry", noted("read", real[3]))):
            yield steps

    def test_every_step_of_a_restore_is_on_the_disk_before_the_next(self):
        good = self.back_up()
        with tempfile.TemporaryDirectory() as name:
            target, marker = Path(name) / "new", "new/.restore-incomplete"
            with self.disk(target) as steps:
                restore.restore(good, target)
            first = [step[0] for step in steps].index("read")
            self.assertEqual(steps[:first], [("sync", marker), ("sync", "new"), ("sync", ".")])
            moves = [index for index, step in enumerate(steps) if step[0] == "move"]
            durable = {path for kind, path in steps[first:moves[0]] if kind == "sync"}
            work = target.parent / "new/.restore"
            restored = [path.relative_to(target) for path in target.rglob("*") if path.name != "recipes.db"]
            self.assertGreater(len(restored), 20)
            self.assertEqual(durable, {work.relative_to(target.parent).as_posix(), "new/.restore/files", "new/.restore/recipes.db",
                                       *(f"new/.restore/files/{path.as_posix()}" for path in restored)})
            self.assertEqual(steps[moves[-1]], ("move", "new/.restore/recipes.db"))
            self.assertEqual(steps[moves[-1] + 1:], [("sync", "new"), ("remove", marker), ("sync", "new")])
            total = sum(step[0] == "sync" for step in steps)

            # An error at any of these moments: no success, and what is left is nothing or says that it is unfinished.
            for at in (0, 1, 2, 3, total // 2, total - 3, total - 2, total - 1):
                for lasting in (False, True):
                    with self.subTest(at=at, lasting=lasting):
                        target = Path(name) / f"broken {at} {lasting}"
                        with self.disk(target, lambda number, _: number >= at if lasting else number == at), self.assertRaises(OSError):
                            restore.restore(good, target)
                        self.assertEqual(target.exists(), lasting)
                        if lasting:
                            self.assertTrue((target / ".restore-incomplete").exists())
                            with mock.patch.object(upgrade, "UNFINISHED_RESTORE", target / ".restore-incomplete"), self.assertRaisesRegex(Exception, "did not finish"):
                                upgrade.start(None)
                            with contextlib.redirect_stderr(io.StringIO()) as said, self.disk(target.with_name("other"), lambda *_: True):
                                self.assertEqual(restore.command(argparse.Namespace(command="restore-backup", archive=good, into=target.with_name("other"))), 1)
                            self.assertIn("Do not use", said.getvalue())
                            shutil.rmtree(target.with_name("other"))
            self.assertTrue(zipfile.is_zipfile(good))


if __name__ == "__main__":
    unittest.main()
