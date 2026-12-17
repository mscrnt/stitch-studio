"""Parts, reminders, working time and progress photos, run by test_records.py in a fresh process with disposable storage."""
import io
import json
import os
import re
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest import mock

from fastapi.routing import APIRoute
from PIL import Image

from app.core.database import database
from app.core.paths import DATA_ROOT
from app.main import app
from app.projects import photos, records, revisions
from project_scenarios import Household, new_id, picture, sha

NOON = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
HERS = ("project_parts", "project_reminders", "project_work", "project_photos", "project_record_ops")


def at(minutes=0, seconds=0, day=0):
    return (NOON + timedelta(days=day, minutes=minutes, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def photo_with_place(size=(3000, 2000)):
    """What a phone makes: turned on its side, with the place it was taken in the file."""
    image, buffer = Image.new("RGB", size, "teal"), io.BytesIO()
    facts = Image.Exif()
    facts[0x0112], facts[0x010F] = 6, "Secret Camera"
    facts[0x8825] = {1: "N", 2: (59.0, 54.0, 30.0), 3: "E", 4: (10.0, 45.0, 8.0)}
    image.save(buffer, "JPEG", exif=facts, comment=b"secret comment")
    return buffer.getvalue()


def blobs():
    return {path.name for path in (DATA_ROOT / "revisions" / "blobs").rglob("*") if path.is_file()}


class Records(Household):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.recipe = cls("runTest").pattern()

    def runTest(self):
        pass

    def setUp(self):
        self.id = self.project(self.recipe)["id"]

    # ── helpers ──
    def send(self, kind, record, base, op=None, client=None, project=None, **values):
        return (client or self.ana).post(f"/api/projects/{project or self.id}/records", json={
            "op_id": op or new_id(), "kind": kind, "id": record, "base_version": base, "set": values})

    def make(self, kind, **values):
        record = new_id()
        return self.ok(self.send(kind, record, 0, **values))["record"]

    def work(self, start, end, **more):
        return self.make("work", started_at=at(start), ended_at=at(end), source="timer", **more)

    def photo(self, data=None, photo_id=None, client=None, project=None, **fields):
        return (client or self.ana).post(f"/api/projects/{project or self.id}/photos", data={"photo_id": photo_id or new_id(), **fields},
                                         files={"file": ("IMG_1.jpg", data or picture("red", "JPEG"), "image/jpeg")})

    def rows(self, query, *values):
        with database() as conn:
            return [tuple(row) for row in conn.execute(query, values)]

    def everything(self, project=None):
        return {table: self.rows(f"SELECT * FROM {table} WHERE project_id=?", project or self.id) for table in HERS}

    def state(self, client=None):
        return self.ok((client or self.ana).get(f"/api/projects/{self.id}/records"))

    # ── one change, once ──
    def test_repeating_a_request_changes_nothing(self):
        part, op = new_id(), new_id()
        values = {"name": " Left sleeve ", "position": 1, "done": True}
        first = self.ok(self.send("part", part, 0, op, **values))
        self.assertEqual((first["replayed"], first["applied_version"], first["record"]["name"]), (False, 1, "Left sleeve"))
        before = self.everything()
        again = self.ok(self.send("part", part, 0, op, **values))
        self.assertEqual((again["replayed"], again["applied_version"], again["records"]), (True, 1, first["records"]))
        self.assertEqual(self.everything(), before)
        self.refused(self.send("part", part, 0, op, name="Right sleeve", position=1), 409, "op_id_reused")
        self.refused(self.send("part", new_id(), 0, op, **values), 409, "op_id_reused")
        self.assertEqual(self.everything(), before)
        # Undone later on another device, then the first request arrives once more: it stays undone.
        self.ok(self.send("part", part, 1, done=False))
        self.assertFalse(self.ok(self.send("part", part, 0, op, **values))["record"]["done"])

    def test_many_at_once_count_once(self):
        part, op = new_id(), new_id()
        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(lambda _: self.ok(self.send("part", part, 0, op, name="Body", position=1)), range(16)))
        self.assertEqual(sum(not answer["replayed"] for answer in answers), 1)
        self.assertEqual([len(self.everything()[table]) for table in ("project_parts", "project_record_ops")], [1, 1])

    def test_done_means_done_and_not_the_other_way_round(self):
        part = self.make("part", name="Body", position=1)
        self.assertEqual((part["done"], part["done_at"]), (False, None))
        for _ in range(2):   # two devices tick it off, each on the version they saw
            answer = self.ok(self.send("part", part["id"], 1, done=True))
        self.assertEqual((answer["record"]["done"], answer["record"]["version"]), (True, 2))
        self.assertIsNotNone(answer["record"]["done_at"])
        reminder = self.make("reminder", note="Buy buttons", due_at=at())
        self.assertEqual(reminder["state"], "open")
        self.ok(self.send("reminder", reminder["id"], 1, state="dismissed"))
        refusal = self.refused(self.send("reminder", reminder["id"], 1, state="done"), 409, "stale")
        self.assertEqual((refusal["current"]["state"], refusal["current"]["version"]), ("dismissed", 2))

    def test_a_change_made_elsewhere_is_never_overwritten_unseen(self):
        part = self.make("part", name="Body", position=1)
        self.ok(self.send("part", part["id"], 1, name="Body, blue"))
        before = self.everything()
        current = self.refused(self.send("part", part["id"], 1, name="Torso"), 409, "stale")["current"]
        self.assertEqual((current["name"], current["version"]), ("Body, blue", 2))
        self.refused(self.send("part", part["id"], None, name="Torso"), 409, "stale")   # from before a restore
        self.assertEqual(self.everything(), before)
        self.ok(self.send("part", part["id"], None, name="Body, blue"))   # nothing to lose
        self.assertEqual(self.state()["parts"][0]["version"], 2)
        self.refused(self.send("part", new_id(), 3, name="Torso"), 409, "record_missing")
        self.refused(self.send("part", new_id(), None, name="Torso", position=1), 409, "record_missing")

    def test_what_was_removed_can_come_back(self):
        part = self.make("part", name="Body", position=1, done=True)
        self.ok(self.send("part", part["id"], 1, removed=True))
        self.assertEqual(self.state()["parts"], [])
        self.assertEqual(self.read(self.id)["parts"], {"done": 0, "total": 0})
        self.ok(self.send("part", part["id"], 2, removed=False))
        self.assertEqual([(item["name"], item["done"]) for item in self.state()["parts"]], [("Body", True)])

    def test_input_is_checked(self):
        before = self.everything()
        for kind, values in (
                ("part", {"name": "", "position": 1}), ("part", {"name": "x" * 121, "position": 1}), ("part", {"name": "a"}), ("part", {"name": "a", "position": "1"}),
                ("part", {"name": "a", "position": 1e13}), ("part", {"name": "a", "position": 1, "done": 1}), ("part", {"name": "a", "position": 1, "owner": "ben"}),
                ("reminder", {"note": "x"}), ("reminder", {"note": "x", "due_at": "2026-12-01"}), ("reminder", {"note": "x", "due_at": "2026-02-31T10:00:00.000Z"}),
                ("reminder", {"note": "x", "due_at": "2026-12-01T10:00:00.000+01:00"}), ("reminder", {"note": " ", "due_at": at()}), ("reminder", {"note": "x", "due_at": at(), "state": "gone"}),
                ("work", {"started_at": at(), "ended_at": at(5)}), ("work", {"started_at": at(), "ended_at": at(5), "source": "guess"}), ("part", {}), ("photo", {"name": "a"}), (["part"], {"name": "a"})):
            with self.subTest(kind=kind, values=values):
                self.refused(self.send(kind, new_id(), 0, **values), 400, "invalid_request")
        for bad in ("short", "x" * 65, "../../etc", None, 5):
            self.refused(self.send("part", bad, 0, name="a", position=1), 400, "invalid_request")
            self.refused(self.send("part", new_id(), 0, bad or "", name="a", position=1) if bad else self.ana.post(f"/api/projects/{self.id}/records", json={}), 400, "invalid_request")
        for base in (-1, True, "1", 1.5):
            self.refused(self.send("part", new_id(), base, name="a", position=1), 400, "invalid_request")
        self.assertEqual(self.everything(), before)

    def test_limits_hold_also_for_removed_ones(self):
        with mock.patch.dict(records.MOST, part=2):
            made = [self.make("part", name=str(number), position=number) for number in range(2)]
            self.refused(self.send("part", new_id(), 0, name="3", position=3), 409, "too_many_records")
            self.ok(self.send("part", made[0]["id"], 1, removed=True))
            self.make("part", name="3", position=3)
            self.refused(self.send("part", made[0]["id"], 2, removed=False), 409, "too_many_records")
            for _ in range(20):   # removing again and again does not make room for ever
                item = self.state()["parts"][0]
                self.ok(self.send("part", item["id"], item["version"], removed=True))
                if self.send("part", new_id(), 0, name="x", position=1).status_code == 409:
                    break
            self.assertEqual(len(self.everything()["project_parts"]), 2 * records.MOST_EVER)

    # ── time ──
    def test_overlapping_time_counts_once(self):
        self.work(0, 60)
        self.work(30, 90)    # the phone and the laptop at once
        self.work(40, 50)    # entirely inside
        self.work(90, 100)   # right behind
        self.work(120, 130)
        state = self.state()
        self.assertEqual((state["worked_seconds"], state["overlap_seconds"]), (110 * 60, 40 * 60))
        other = self.project(self.recipe)["id"]
        self.ok(self.send("work", new_id(), 0, project=other, started_at=at(0), ended_at=at(60), source="timer"))   # another project is another matter
        self.assertEqual(self.state()["worked_seconds"], 110 * 60)

    def test_every_way_of_adding_up_gives_the_same_total(self):
        import random
        chance = random.Random(9)
        for _ in range(50):
            stretches = sorted((start, start + chance.randint(1, 40)) for start in (chance.randint(0, 200) for _ in range(chance.randint(1, 12))))
            minutes = {minute for start, end in stretches for minute in range(start, end)}
            total, twice = records.covered_seconds((at(start), at(end)) for start, end in stretches)
            self.assertEqual((total, total + twice), (60 * len(minutes), 60 * sum(end - start for start, end in stretches)))

    def test_time_has_to_be_possible(self):
        before = self.everything()
        send = lambda start, end: self.send("work", new_id(), 0, started_at=start, ended_at=end, source="timer")
        self.refused(send(at(10), at(10)), 422, "work_backwards")
        self.refused(send(at(10), at(5)), 422, "work_backwards")
        self.refused(send(at(), at(24 * 60, 1)), 422, "work_too_long")
        ahead = lambda minutes: (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.refused(send(ahead(5), ahead(30)), 422, "work_in_future")
        self.assertEqual(self.everything(), before)
        self.ok(send(ahead(-5), ahead(5)))   # a clock that is a little ahead
        self.ok(send(at(), at(24 * 60)))

    def test_a_correction_keeps_what_was_there(self):
        work = self.work(0, 60, note="sleeve")
        self.ok(self.send("work", work["id"], 1, ended_at=at(45)))
        self.refused(self.send("work", work["id"], 2, ended_at=at(-5)), 422, "work_backwards")
        self.refused(self.send("work", work["id"], 2, source="typed"), 400, "invalid_request")
        self.ok(self.send("work", work["id"], 2, removed=True))
        state = self.state()
        self.assertEqual((state["worked_seconds"], [item["removed"] for item in state["work"]]), (0, [True]))
        history = self.ok(self.ana.get(f"/api/projects/{self.id}/work/{work['id']}/history"))["history"]
        self.assertEqual([(item["ended_at"], item["removed"]) for item in history], [(at(45), True), (at(45), False), (at(60), False)])
        self.ok(self.send("work", work["id"], 3, removed=False, ended_at=at(60)))
        self.assertEqual(self.state()["worked_seconds"], 3600)

    def test_work_of_an_ended_project_still_arrives(self):
        self.ok(self.ana.put(f"/api/projects/{self.id}", json={"version": 1, "status": "completed"}))
        self.work(0, 30)   # it waited on a phone
        self.assertEqual(self.read(self.id)["records"]["worked_seconds"], 1800)

    def test_older_work_comes_in_pages(self):
        with mock.patch.object(records, "LATEST_WORK", 3):
            for number in range(7):
                self.work(number * 10, number * 10 + 5)
            state = self.state()
            self.assertEqual((len(state["work"]), state["work_count"], state["worked_seconds"]), (3, 7, 7 * 300))
            pages = [self.ok(self.ana.get(f"/api/projects/{self.id}/work?offset={offset}"))["work"] for offset in (0, 3, 6, 9)]
            self.assertEqual([len(page) for page in pages], [3, 3, 1, 0])
            self.assertEqual(len({item["id"] for page in pages for item in page}), 7)
            package = json.loads(self.ana.get(f"/api/projects/{self.id}/export?format=json").content)
            self.assertEqual(len(package["project"]["work"]), 7)

    # ── photos ──
    def test_a_photo_is_drawn_again_without_its_records(self):
        source = photo_with_place()
        shown = self.ok(self.photo(source, caption=" First sleeve ", taken_on="2026-12-01"))["photos"]
        [item] = shown
        self.assertEqual((item["caption"], item["taken_on"], item["width"], item["height"]), ("First sleeve", "2026-12-01", 1365, 2048))   # upright
        for side, key, longest in (("full", "sha256", 2048), ("small", "thumb_sha256", 480)):
            answer = self.ana.get(f"/api/projects/{self.id}/photos/{item['id']}/{side}")
            self.assertEqual((answer.status_code, answer.headers["content-type"], answer.headers["cache-control"]), (200, "image/jpeg", "private, no-cache"))
            self.assertEqual(sha(answer.content), item[key])
            with Image.open(io.BytesIO(answer.content)) as image:
                self.assertEqual((max(image.size), dict(image.getexif()), image.info.get("comment")), (longest, {}, None))
            for secret in (b"Secret Camera", b"secret comment", b"Exif", b"GPS"):
                self.assertNotIn(secret, answer.content)
            self.assertEqual(self.ana.get(f"/api/projects/{self.id}/photos/{item['id']}/{side}", headers={"If-None-Match": f'"{item[key]}"'}).status_code, 304)
        self.assertNotIn(sha(source), blobs())
        self.assertEqual(self.ana.get(f"/api/projects/{self.id}/photos/{item['id']}/original").status_code, 404)

    def test_a_photo_sent_twice_is_one_photo(self):
        photo_id, data = new_id(), picture("olive", "JPEG", (400, 300))
        first = self.ok(self.photo(data, photo_id, caption="a"))
        before, files = self.everything(), blobs()
        self.assertEqual(self.ok(self.photo(data, photo_id, caption="a")), first)
        with ThreadPoolExecutor(4) as pool:
            for answer in pool.map(lambda _: self.photo(data, photo_id, caption="a"), range(6)):
                self.assertEqual(self.ok(answer), first)
        self.refused(self.photo(picture("navy", "JPEG"), photo_id, caption="a"), 409, "op_id_reused")
        self.refused(self.photo(data, photo_id, caption="b"), 409, "op_id_reused")
        self.assertEqual((self.everything(), blobs()), (before, files))
        self.ok(self.ana.delete(f"/api/projects/{self.id}/photos/{photo_id}"))
        self.assertEqual(self.ok(self.photo(data, photo_id, caption="a"))["photos"], [])   # it arrives late, after it was removed
        self.assertEqual(blobs() & {first["photos"][0]["sha256"], first["photos"][0]["thumb_sha256"]}, set())

    def test_what_is_no_photo_is_refused_and_leaves_nothing(self):
        before, files = self.everything(), blobs()
        for data in (b"not a picture", b"%PDF-1.4", picture("red", "GIF"), picture("red", size=(4, 4))):
            self.refused(self.photo(data), 400, "unreadable_photo")
        with mock.patch("app.inventory.pictures.MAX_PIXELS", 100):
            self.refused(self.photo(picture("red")), 400, "unreadable_photo")
        with mock.patch("app.inventory.pictures.MAX_BYTES", 50):
            self.refused(self.photo(picture("red")), 413, "photo_too_large")
        self.assertEqual(self.photo(os.urandom(22 * 1024 * 1024)).status_code, 413)
        for taken in ("yesterday", "2026-13-01", "2026-1-1"):
            self.refused(self.photo(taken_on=taken), 400, "invalid_request")
        with mock.patch.object(photos, "MOST", 0):
            self.refused(self.photo(picture("maroon", "JPEG")), 409, "too_many_photos")
        self.assertEqual((self.everything(), blobs()), (before, files))

    def test_a_failed_write_leaves_neither_a_record_nor_a_file(self):
        self.ok(self.photo(picture("gray", "JPEG")))
        before, files = self.everything(), blobs()
        real = revisions.store
        for target, failure in ((records, "write_down"), (revisions, "store")):
            calls = []

            def broken(*arguments):
                calls.append(arguments)
                if failure == "store" and len(calls) == 1:
                    return real(*arguments)   # the large one is there, then the disk is full
                raise OSError(28, "No space left on device")
            with mock.patch.object(target, failure, broken), self.assertRaises(OSError):
                self.photo(picture("purple", "JPEG", (90, 70)))
            self.assertEqual((self.everything(), blobs()), (before, files), failure)
        with mock.patch.object(records, "write_down", side_effect=OSError(28, "No space left on device")):
            for send in (lambda: self.send("part", new_id(), 0, name="a", position=1), lambda: self.ana.delete(f"/api/projects/{self.id}/photos/{before['project_photos'][0][1]}")):
                with self.assertRaises(OSError):
                    send()
        self.assertEqual((self.everything(), blobs()), (before, files))

    def test_the_same_picture_stays_while_anything_needs_it(self):
        data = picture("khaki", "JPEG", (300, 200))
        one = self.ok(self.photo(data))["photos"][0]
        other = self.project(self.recipe)["id"]
        two = self.ok(self.photo(data, project=other))["photos"][0]
        self.assertEqual(one["sha256"], two["sha256"])
        self.ok(self.ana.delete(f"/api/projects/{self.id}/photos/{one['id']}"))
        self.assertEqual(sha(self.ana.get(f"/api/projects/{other}/photos/{two['id']}/full").content), two["sha256"])
        self.ok(self.ana.delete(f"/api/projects/{other}/photos/{two['id']}"))
        self.assertNotIn(two["sha256"], blobs())
        self.refused(self.ana.get(f"/api/projects/{other}/photos/{two['id']}/full"), 404, "photo_not_found")
        self.ok(self.ana.delete(f"/api/projects/{other}/photos/{two['id']}"))   # once more
        self.refused(self.ana.delete(f"/api/projects/{other}/photos/{new_id()}"), 404, "photo_not_found")

    def test_a_caption_changes_on_the_version_that_was_seen(self):
        photo = self.ok(self.photo(caption="a"))["photos"][0]
        address = f"/api/projects/{self.id}/photos/{photo['id']}"
        body = {"op_id": new_id(), "version": 1, "caption": "b", "taken_on": ""}
        first = self.ok(self.ana.put(address, json=body))
        self.assertEqual(self.ok(self.ana.put(address, json=body)), first)
        refusal = self.refused(self.ana.put(address, json={**body, "op_id": new_id(), "caption": "c"}), 409, "stale")
        self.assertEqual((refusal["current"]["caption"], refusal["current"]["sha256"]), ("b", photo["sha256"]))
        self.ok(self.ana.delete(address))
        self.assertNotIn('"b"', json.dumps(self.rows("SELECT values_json FROM project_record_ops WHERE project_id=?", self.id)))

    # ── nobody else ──
    def test_everything_here_is_the_owners_alone(self):
        part, reminder, work = self.make("part", name="Secret part", position=1), self.make("reminder", note="Secret reminder", due_at=at()), self.work(0, 30, note="Secret work")
        photo = self.ok(self.photo(photo_with_place((600, 400)), caption="Secret photo"))["photos"][0]
        theirs = self.project(self.pattern(client=self.ben), self.ben)["id"]
        before, files = self.everything(), blobs()
        mine = f"/api/projects/{self.id}"
        asked = set()
        for client in (self.ben, self.admin):
            for method, path, body in (
                    ("GET", "/records", {}), ("GET", "/work", {}), ("GET", f"/work/{work['id']}/history", {}), ("GET", f"/photos/{photo['id']}/full", {}), ("GET", f"/photos/{photo['id']}/small", {}),
                    ("POST", "/records", {"json": {"op_id": new_id(), "kind": "part", "id": part["id"], "base_version": 1, "set": {"done": True}}}),
                    ("POST", "/photos", {"data": {"photo_id": new_id()}, "files": {"file": ("a.png", picture("red"), "image/png")}}),
                    ("PUT", f"/photos/{photo['id']}", {"json": {"op_id": new_id(), "version": 1, "caption": "x", "taken_on": ""}}), ("DELETE", f"/photos/{photo['id']}", {})):
                unknown = client.request(method, f"/api/projects/{new_id()}{path}", **body)
                answer = client.request(method, mine + path, **body)
                self.assertEqual((answer.status_code, answer.json()), (404, unknown.json()), path)
                asked.add((method, path))
            # A record or photo that exists, but in somebody else's project, named through one's own.
            for path in (f"/photos/{photo['id']}/full", f"/work/{work['id']}/history"):
                self.assertEqual(self.ben.get(f"/api/projects/{theirs}{path}").status_code, 404)
            self.assertEqual(self.ok(client.get("/api/reminders"))["reminders"], [])
            for path in ("/api/projects", "/api/stats", "/api/recipes", f"/api/recipes/{self.recipe}", "/api/admin/user-actions", "/api/admin/backups"):
                text = client.get(path).text
                for secret in ("Secret part", "Secret reminder", "Secret work", "Secret photo", self.id, photo["sha256"]):
                    self.assertNotIn(secret, text, path)
        routes = {(method, re.sub(r"\{\w+\}", "x", route.path.removeprefix("/api/projects/{project_id}"))) for route in app.routes if isinstance(route, APIRoute)
                  and re.match(r"/api/projects/\{project_id\}/(records|work|photos)", route.path) for method in route.methods}
        tried = {(method, re.sub(r"[0-9a-f-]{36}", "x", path).replace("/full", "/x").replace("/small", "/x")) for method, path in asked}
        self.assertEqual(routes, tried, "a new route needs to be tried here too")
        self.assertEqual((self.everything(), blobs()), (before, files))
        self.assertEqual(self.ok(self.ana.get("/api/reminders"))["reminders"][0]["note"], reminder["note"])
        log = json.dumps(self.rows("SELECT * FROM user_action_log"))
        self.assertNotIn("Secret", log)

    def test_the_headers_of_another_person_or_library_are_refused(self):
        photo = self.ok(self.photo())["photos"][0]
        before = self.everything()
        for headers, status, code in (({"X-Stitch-User": "somebody-else"}, 401, "different_user"), ({"X-Stitch-Library": "0" * 32}, 409, "library_restored")):
            for method, path, body in (("GET", "records", {}), ("GET", f"photos/{photo['id']}/full", {}), ("DELETE", f"photos/{photo['id']}", {}),
                                       ("POST", "records", {"json": {"op_id": new_id(), "kind": "part", "id": new_id(), "base_version": 0, "set": {"name": "a", "position": 1}}})):
                self.refused(self.ana.request(method, f"/api/projects/{self.id}/{path}", headers=headers, **body), status, code)
            self.refused(self.ana.get("/api/reminders", headers=headers), status, code)
        self.assertEqual(self.everything(), before)

    def test_upcoming_is_by_time_and_open_only(self):
        for client_project in (self.id, self.project(self.recipe)["id"]):
            for minutes in (30, 10, 20):
                self.ok(self.send("reminder", new_id(), 0, project=client_project, note=f"{minutes}", due_at=at(minutes)))
        mine = [item for item in self.ok(self.ana.get("/api/reminders"))["reminders"]]
        due = [item["due_at"] for item in mine]
        self.assertEqual(due, sorted(due))
        self.ok(self.send("reminder", mine[0]["id"], 1, project=mine[0]["project_id"], state="done"))
        self.assertNotIn(mine[0]["id"], [item["id"] for item in self.ok(self.ana.get("/api/reminders"))["reminders"]])

    # ── deleting and taking along ──
    def test_deleting_a_project_takes_its_records_and_files_along(self):
        for all_at_once in (False, True):
            recipe = self.pattern(title=f"Gone {all_at_once}")
            gone = self.project(recipe)["id"]
            self.ok(self.send("part", new_id(), 0, project=gone, name="a", position=1))
            photo = self.ok(self.photo(picture("crimson", "JPEG", (200 + all_at_once, 100)), project=gone))["photos"][0]
            kept = self.everything()
            self.assertLessEqual({photo["sha256"], photo["thumb_sha256"]}, blobs())
            self.ok(self.ana.delete(f"/api/recipes/{recipe}/sessions" + ("" if all_at_once else f"/{gone}")))
            self.assertEqual(self.everything(gone), {table: [] for table in HERS})
            self.assertFalse({photo["sha256"], photo["thumb_sha256"]} & blobs())
            self.assertEqual(self.everything(), kept)

    def test_a_delete_that_fails_keeps_the_files(self):
        recipe = self.pattern(title="Kept")
        project = self.project(recipe)["id"]
        photo = self.ok(self.photo(picture("salmon", "JPEG"), project=project))["photos"][0]
        before = self.everything(project)
        for address in (f"/api/recipes/{recipe}/sessions/{project}", f"/api/recipes/{recipe}/sessions"):
            with mock.patch("app.recipes.repository._log_user_action", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
                self.ana.delete(address)
            self.assertEqual(self.everything(project), before)
            self.assertLessEqual({photo["sha256"], photo["thumb_sha256"]}, blobs())

    def test_an_upload_and_a_delete_of_its_project_do_not_cross(self):
        recipe = self.pattern(title="Race")
        project = self.project(recipe)["id"]
        files, drawn, go = blobs(), threading.Event(), threading.Event()
        real = revisions.store

        def slowly(data):
            drawn.set()
            go.wait(5)
            return real(data)
        with mock.patch.object(revisions, "store", slowly), ThreadPoolExecutor(2) as pool:
            upload = pool.submit(self.photo, picture("orchid", "JPEG", (222, 111)), None, None, project)
            self.assertTrue(drawn.wait(5))
            delete = pool.submit(self.ana.delete, f"/api/recipes/{recipe}/sessions/{project}")
            go.set()
            self.assertEqual((upload.result().status_code, delete.result().status_code), (200, 200))
        self.assertEqual((self.everything(project), blobs()), ({table: [] for table in HERS}, files))

    def test_an_account_with_records_cannot_be_deleted(self):
        user = self.ok(self.admin.post("/api/admin/users", json={"username": "cleo", "password": "a-disposable-password"}))["id"]
        cleo = self.sign_in("/api/auth/login", "cleo")
        project = self.project(self.pattern(client=cleo), cleo)["id"]
        photo = self.ok(self.photo(client=cleo, project=project))["photos"][0]
        self.ok(self.admin.put(f"/api/admin/users/{user}", json={"active": False}))
        self.refused(self.admin.delete(f"/api/admin/users/{user}"), 409, "has_history")
        self.assertIn(photo["sha256"], blobs())
        self.assertEqual(len(self.everything(project)["project_photos"]), 1)

    def test_only_the_projects_own_package_has_them(self):
        self.make("part", name="Own part", position=1, done=True)
        self.make("reminder", note="Own reminder", due_at=at())
        self.work(0, 30)
        removed = self.work(40, 50)
        self.ok(self.send("work", removed["id"], 1, removed=True))
        photo = self.ok(self.photo(photo_with_place((600, 400)), caption="Own photo", taken_on="2026-12-02"))["photos"][0]
        answer = self.ana.get(f"/api/projects/{self.id}/export?format=zip")
        with zipfile.ZipFile(io.BytesIO(answer.content)) as package:
            manifest = json.loads(package.read("manifest.json"))
            [item] = [item for item in manifest["files"] if item["role"] == "progress_photo"]
            self.assertEqual((item["path"], item["caption"], sha(package.read(item["path"]))), ("photos/001-2026-12-02.jpg", "Own photo", photo["sha256"]))
        own = manifest["project"]
        self.assertEqual(([part["name"] for part in own["parts"]], own["reminders"][0]["note"], len(own["work"]), own["worked_seconds"]), (["Own part"], "Own reminder", 1, 1800))
        described = json.loads(self.ana.get(f"/api/projects/{self.id}/export?format=json").content)
        self.assertEqual([("path" in item, item["sha256"]) for item in described["files"] if item["role"] == "progress_photo"], [(False, photo["sha256"])])
        for address in (f"/api/recipes/{self.recipe}/export?format=zip", f"/api/recipes/{self.recipe}/export?format=json"):
            content = self.ana.get(address).content
            if content[:2] == b"PK":
                with zipfile.ZipFile(io.BytesIO(content)) as package:
                    self.assertFalse([name for name in package.namelist() if name.startswith("photos/")])
                    content = package.read("manifest.json")
            self.assertIsNone(json.loads(content)["project"])
            for word in (b"Own part", b"Own reminder", b"Own photo", photo["sha256"].encode()):
                self.assertNotIn(word, content)


if __name__ == "__main__":
    unittest.main()
