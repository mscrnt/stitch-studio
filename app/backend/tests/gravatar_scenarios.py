"""ST-172: a member's Gravatar picture until they upload their own, run by test_social.py in a fresh process.

Gravatar is invented here: nothing leaves the process. Ana chooses it, Ben is a member who sees her, a guest has no
account and admin is an administrator. Every address is invented (example.invalid), and so is every picture."""
import hashlib
import io
import json
import unittest
import zipfile

from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from app.core.database import database
from app.core.paths import DATA_ROOT
from app.main import app
from app.projects import revisions
from app.ravelry import pictures as transport
from app.social import gravatar
from project_scenarios import PASSWORD, Household, new_id
from social_scenarios import DEFAULT_PROFILES, TABLES

ADDRESS = "  Ana.Invented@Example.invalid "   # as it was typed: Gravatar's identifier trims it and writes it small
IDENTIFIER = hashlib.sha256(b"ana.invented@example.invalid").hexdigest()
TARGET = f"/avatar/{IDENTIFIER}?s=256&r=g&d=404"


def drawn(colour="teal", size=(300, 300), secret=True) -> bytes:
    """A PNG with words in it that must never come out again."""
    info = PngImagePlugin.PngInfo()
    if secret:
        info.add_text("Comment", "Invented secret words")
    buffer = io.BytesIO()
    Image.new("RGBA", size, colour).save(buffer, "PNG", pnginfo=info)
    return buffer.getvalue()


class Provider:
    """The invented Gravatar: what it was asked, and the answers it gives in turn."""

    def __init__(self):
        self.asked, self.answers, self.during = [], [], None

    def __call__(self, target):
        self.asked.append(target)
        if self.during:
            during, self.during = self.during, None
            during()
        return self.answers.pop(0) if self.answers else (200, drawn())


class Clock:
    def __init__(self):
        self.at = 1_000_000.0

    def __call__(self):
        return self.at


class RandomPicturesTests:
    """ST-183: a member with no picture of their own, and none of their address shown, gets a random one that Gravatar
    draws from a code of their profile's public id, of the kind they chose, or their letter. Part of Gravatar below, which
    gives every profile the letter first: each of these gives them the pattern every profile starts with."""

    def patterns(self):
        with database(write=True) as conn:
            conn.execute("UPDATE social_profiles SET avatar_style='identicon'")

    def target(self, style="identicon", public_id=None):
        code = hashlib.sha256(b"stitch-studio random picture\0" + (public_id or self.ana_id).encode()).hexdigest()
        return f"/avatar/{code}?s=256&r=g&d={style}&f=y"

    def save(self, client=None, **more):
        profile = self.me(client)
        body = {"version": profile["version"], "preferred_name": profile["preferred_name"], "bio": profile["bio"], "visibility": profile["visibility"], **more}
        return (client or self.ana).put("/api/social/me", json=body)

    def test_every_profile_starts_with_a_pattern_drawn_from_a_code_of_its_public_id(self):
        self.patterns()
        profile = self.me()
        self.assertEqual((profile["avatar_style"], profile["own_avatar"], profile["avatar"], profile["gravatar"]["offered"]),
                         ("identicon", False, profile["version"], True))
        self.assertEqual(self.provider.asked, [])   # nothing is asked before a picture is shown
        self.seen_by_others()
        answer = self.picture_for(self.ben)
        self.assertEqual((answer.status_code, answer.headers["content-type"], answer.content[:3]), (200, "image/jpeg", b"\xff\xd8\xff"))
        self.assertEqual(self.provider.asked, [self.target()])
        for secret in (self.ana_user["id"], self.ana_id, "ana"):
            self.assertNotIn(secret, self.provider.asked[0])
        self.nothing_tells(answer.content.decode("latin-1"))   # drawn anew: nothing the file carried comes out
        # Kept: asked once, then shown from memory, to members and to guests who may see her.
        again = self.ben.get(f"/api/social/people/{self.ana_id}/avatar", headers={"If-None-Match": answer.headers["etag"]})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(self.picture_for(self.guest).content, answer.content)
        self.assertEqual(len(self.provider.asked), 1)
        # And her identity says she has a picture wherever she is shown.
        post = self.ok(self.ben.get("/api/social/timeline"))["posts"][0]
        self.assertEqual(post["author"]["avatar"], self.me()["version"])
        # A week later it is asked for again.
        self.clock.at += gravatar.MADE_FRESH
        self.assertEqual(self.picture_for(self.ben).status_code, 200)
        self.assertEqual(self.provider.asked, [self.target()] * 2)

    def test_she_can_choose_another_kind_or_her_letter(self):
        self.patterns()
        self.seen_by_others()
        before = self.me()["version"]
        self.assertEqual(self.ok(self.save(avatar_style="retro"))["profile"]["avatar_style"], "retro")
        self.assertEqual(self.me()["version"], before + 1)   # the picture's address changes with it
        self.assertEqual(self.picture_for(self.ben).status_code, 200)
        self.assertEqual(self.provider.asked, [self.target("retro")])
        # She sees each kind before choosing it; only her own, and only real kinds.
        for style in gravatar.STYLES:
            self.assertEqual(self.ana.get(f"/api/social/me/random-pictures/{style}").status_code, 200)
        self.assertEqual(self.provider.asked, [self.target("retro"), *(self.target(style) for style in gravatar.STYLES if style != "retro")])
        for style in ("letter", "mp", "404", "identicon&f=n"):
            self.assertEqual(self.ana.get(f"/api/social/me/random-pictures/{style}").status_code, 404, style)
        self.assertEqual(self.guest.get("/api/social/me/random-pictures/retro").status_code, 401)
        # An app that does not send a kind keeps hers; one that is not a kind is refused.
        self.ok(self.save(bio="Invented again"))
        self.assertEqual(self.me()["avatar_style"], "retro")
        self.refused(self.save(avatar_style="mp"), 400, "invalid_request")
        # The letter: nothing is asked for, and nobody is shown a picture.
        asked = len(self.provider.asked)
        self.assertEqual(self.ok(self.save(avatar_style="letter"))["profile"]["avatar"], None)
        self.assertEqual(self.picture_for(self.ben).status_code, 404)
        self.assertEqual(self.ok(self.ben.get("/api/social/timeline"))["posts"][0]["author"]["avatar"], None)
        self.assertEqual(len(self.provider.asked), asked)
        data = json.loads(zipfile.ZipFile(io.BytesIO(self.ana.get("/api/social/me/export").content)).read("social.json"))
        self.assertEqual(data["profile"]["avatar_style"], "letter")

    def test_her_own_picture_then_her_address_come_first_and_a_missing_one_falls_back(self):
        self.patterns()
        self.seen_by_others()
        self.verified()
        self.provider.answers = [(200, drawn("purple"))]
        self.ok(self.choose(True))
        self.assertEqual(self.provider.asked, [TARGET])
        address = self.picture_for(self.ben).content
        self.assertEqual(len(self.provider.asked), 1)   # her address's picture, from memory
        # Gravatar has nothing for her address: the random one stands in.
        gravatar.reset()
        self.provider.asked.clear()
        self.provider.answers = [(404, b"")]
        self.assertEqual(self.ok(self.choose(True))["profile"]["gravatar"]["status"], "none")
        random = self.picture_for(self.ben)
        self.assertEqual((random.status_code, self.provider.asked), (200, [TARGET, self.target()]))
        self.assertNotEqual(random.content, address)
        # Her own picture always wins, and nothing more is asked.
        self.ok(self.ana.post("/api/social/me/avatar", files={"file": ("a.png", drawn("navy", secret=False), "image/png")}))
        own = self.picture_for(self.ben)
        self.assertTrue(revisions.blob_path(hashlib.sha256(own.content).hexdigest()).exists())
        self.assertEqual(len(self.provider.asked), 2)

    def test_a_failure_shows_the_letter_and_is_tried_again_a_little_later(self):
        self.patterns()
        self.seen_by_others()
        for answer in ((0, b""), (500, b""), (200, b"not a picture")):
            with self.subTest(answer=answer[0]):
                gravatar.reset()
                self.provider.asked.clear()
                self.provider.answers = [answer]
                self.assertEqual(self.picture_for(self.ben).status_code, 404)
                self.assertEqual(self.picture_for(self.ben).status_code, 404)
                self.assertEqual(len(self.provider.asked), 1)   # not asked again at once
                self.clock.at += gravatar.RETRY
                self.assertEqual(self.picture_for(self.ben).status_code, 200)
                self.assertEqual(len(self.provider.asked), 2)

    def test_only_so_many_are_asked_at_a_time_nobody_waits_long_and_memory_has_bounds(self):
        self.patterns()
        self.seen_by_others()
        real = gravatar.WAIT
        gravatar.WAIT = 0.05
        self.addCleanup(setattr, gravatar, "WAIT", real)
        for _ in range(gravatar.MAKING):
            gravatar._making.acquire()
        try:
            self.assertEqual(self.picture_for(self.ben).status_code, 404)   # all under way: the letter at once, nothing queued
        finally:
            for _ in range(gravatar.MAKING):
                gravatar._making.release()
        self.assertEqual(self.provider.asked, [])
        real_most = gravatar.MOST_MADE
        gravatar.MOST_MADE = 1
        self.addCleanup(setattr, gravatar, "MOST_MADE", real_most)
        self.assertEqual(self.picture_for(self.ben).status_code, 200)
        self.assertEqual(self.ana.get("/api/social/me/random-pictures/retro").status_code, 200)
        self.assertEqual(list(gravatar._made), [(self.target().split("/")[2].split("?")[0], "retro")])
        real_bytes = gravatar.MOST_MADE_BYTES
        gravatar.MOST_MADE = real_most
        gravatar.MOST_MADE_BYTES = len(gravatar._made[next(iter(gravatar._made))][0]) + 1
        self.addCleanup(setattr, gravatar, "MOST_MADE_BYTES", real_bytes)
        self.assertEqual(self.ana.get("/api/social/me/random-pictures/robohash").status_code, 200)
        self.assertEqual([key[1] for key in gravatar._made], ["robohash"])
        self.assertEqual(gravatar._made_bytes, len(gravatar._made[next(iter(gravatar._made))][0]))

    def test_one_picture_is_asked_for_once_however_many_want_it_at_once(self):
        self.patterns()
        self.seen_by_others()
        import threading
        answers, started = [], threading.Event()

        def slow(target):
            started.set()
            threading.Event().wait(0.3)
            return self.provider(target)
        gravatar._fetch = slow
        others = [threading.Thread(target=lambda: answers.append(gravatar.made(self.ana_id, "identicon"))) for _ in range(3)]
        first = threading.Thread(target=lambda: answers.append(gravatar.made(self.ana_id, "identicon")))
        first.start()
        started.wait(2)
        for thread in others:
            thread.start()
        for thread in (first, *others):
            thread.join(5)
        self.assertEqual(len(self.provider.asked), 1)
        self.assertEqual(len(answers), 4)
        self.assertTrue(all(answer and answer[0][:3] == b"\xff\xd8\xff" for answer in answers))

    def test_a_deleted_profile_is_drawn_no_picture(self):
        self.patterns()
        self.seen_by_others()
        left = self.ok(self.ana.post("/api/social/me/delete", json={"id": self.ana_id}))["profile"]
        self.assertEqual((left["avatar"], left["avatar_style"]), (None, "letter"))
        self.assertEqual(self.picture_for(self.ben).status_code, 404)
        self.assertEqual(self.ana.get(f"/api/social/people/{self.ana_id}/avatar").status_code, 404)
        self.assertEqual(self.provider.asked, [])

    def test_a_server_that_says_off_asks_gravatar_for_nothing(self):
        self.patterns()
        import os
        real = os.environ.get("STITCH_GRAVATAR")
        os.environ["STITCH_GRAVATAR"] = "off"
        self.addCleanup(lambda: os.environ.pop("STITCH_GRAVATAR") if real is None else os.environ.__setitem__("STITCH_GRAVATAR", real))
        self.seen_by_others()
        self.verified()
        profile = self.me()
        self.assertEqual((profile["avatar"], profile["gravatar"]["offered"]), (None, False))
        self.ok(self.choose(True))
        self.me()
        self.assertEqual(self.picture_for(self.ben).status_code, 404)
        self.assertEqual(self.ana.get("/api/social/me/random-pictures/identicon").status_code, 404)
        self.assertEqual(self.ok(self.ben.get("/api/social/timeline"))["posts"][0]["author"]["avatar"], None)
        self.assertEqual(self.provider.asked, [])


class Gravatar(RandomPicturesTests, Household):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guest = TestClient(app)
        gravatar.BACKGROUND = False   # a refresh runs before the answer here, so what it did can be seen

    def setUp(self):
        self.provider, self.clock = Provider(), Clock()
        real_fetch, real_now = gravatar._fetch, gravatar._now
        gravatar._fetch, gravatar._now = self.provider, self.clock
        self.addCleanup(setattr, gravatar, "_fetch", real_fetch)
        self.addCleanup(setattr, gravatar, "_now", real_now)
        self.addCleanup(self.tidy)
        gravatar.reset()
        self.guests(False, False)
        self.letters()   # ST-183: these are about the picture of an address, so nobody has a random one in its place
        self.ana_id = self.ok(self.ana.get("/api/social/me"))["profile"]["id"]

    def tidy(self):
        gravatar.reset()
        with database(write=True) as conn:
            for table in (*TABLES, "user_action_log", "mail_identities"):
                conn.execute(f"DELETE FROM {table}")
            conn.execute("UPDATE users SET disabled_at=NULL, admission='active', temporary_until=NULL, email=''")
            conn.execute(DEFAULT_PROFILES)

    # ── helpers ──
    def letters(self):
        with database(write=True) as conn:
            conn.execute("UPDATE social_profiles SET avatar_style='letter'")

    def guests(self, browse, community):
        policy = self.ok(self.admin.get("/api/admin/access"))
        policy.pop("effective")
        self.ok(self.admin.put("/api/admin/access", json={**policy, "allow_guest_browsing": browse, "community_visible_to_guests": community}))

    def verified(self, user_id=None, address=ADDRESS, at="2026-12-20T10:00:00"):
        with database(write=True) as conn:
            conn.execute("INSERT INTO mail_identities VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET address=excluded.address, "
                         "address_key=excluded.address_key, verified_at=excluded.verified_at",
                         (user_id or self.ana_user["id"], address, address.strip().lower(), at))

    def me(self, client=None):
        return self.ok((client or self.ana).get("/api/social/me"))["profile"]

    def choose(self, enabled, client=None):
        profile = self.me(client)
        return (client or self.ana).put("/api/social/me/gravatar", json={"enabled": enabled, "version": profile["version"]})

    def seen_by_others(self):
        """Ana in Public with something to read, so that members and guests may see her name and picture."""
        self.guests(True, False)
        self.ok(self.ana.post("/api/social/posts", json={"op_id": new_id(), "audience": "public", "body": "Invented"}))

    def picture_for(self, client):
        prefix = "/api/public/social" if client is self.guest else "/api/social"
        return client.get(f"{prefix}/people/{self.ana_id}/avatar")

    def nothing_tells(self, *texts):
        for text in texts:
            for secret in (IDENTIFIER, "ana.invented", "Ana.Invented", "gravatar.com", "Invented secret words"):
                self.assertNotIn(secret, text)

    # ── choosing ──
    def test_it_is_off_for_everybody_and_needs_an_address_this_server_verified(self):
        profile = self.me()
        self.assertEqual((profile["own_avatar"], profile["gravatar"], profile["avatar"]),
                         (False, {"enabled": False, "available": False, "offered": True, "status": "needs_address"}, None))
        self.refused(self.choose(True), 409, "verified_email_needed")
        # An address only typed in is not one this server verified.
        with database(write=True) as conn:
            conn.execute("UPDATE users SET email=? WHERE id=?", (ADDRESS.strip(), self.ana_user["id"]))
        self.refused(self.choose(True), 409, "verified_email_needed")
        self.verified()
        self.assertEqual(self.me()["gravatar"], {"enabled": False, "available": True, "offered": True, "status": "off"})
        self.assertEqual(self.provider.asked, [])   # nobody was asked about anybody
        self.refused(self.ana.put("/api/social/me/gravatar", json={"enabled": "yes", "version": 1}), 400, "invalid_request")
        self.refused(self.ana.put("/api/social/me/gravatar", json={"enabled": True, "version": 1, "url": "https://elsewhere.invalid/"}), 400, "invalid_request")
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM social_profiles WHERE gravatar=1").fetchone()[0], 0)

    def test_turning_it_on_asks_once_with_the_fixed_request_and_shows_a_picture_drawn_anew(self):
        self.verified()
        self.seen_by_others()
        before = self.me()["version"]
        self.refused(self.ana.put("/api/social/me/gravatar", json={"enabled": True, "version": before - 1}), 409, "stale")
        profile = self.ok(self.choose(True))["profile"]
        self.assertEqual((profile["gravatar"], profile["own_avatar"], profile["version"]),
                         ({"enabled": True, "available": True, "offered": True, "status": "shown"}, False, before + 1))
        self.assertEqual(profile["avatar"], profile["version"])
        self.assertEqual(self.provider.asked, [TARGET])   # host, size, rating and "no default" are the server's own
        self.assertEqual(self.ok(self.choose(True))["profile"]["version"], before + 1)   # the same again changes nothing
        for client in (self.ana, self.ben, self.admin, self.guest):
            answer = self.picture_for(client)
            self.assertEqual((answer.status_code, answer.headers["content-type"], answer.headers["cache-control"]), (200, "image/jpeg", "private, no-cache"))
            self.assertIn("Cookie", answer.headers["vary"])
            with Image.open(io.BytesIO(answer.content)) as image:
                self.assertEqual((image.format, image.size), ("JPEG", (256, 256)))
            self.assertNotIn(b"Invented secret", answer.content)
            self.assertEqual(client.get(answer.url, headers={"If-None-Match": answer.headers["etag"]}).status_code, 304)
        # Others see that she has a picture, never where it came from.
        post = self.ok(self.ben.get("/api/social/timeline"))["posts"][0]
        self.assertEqual(post["author"]["avatar"], profile["version"])
        self.assertEqual(set(post["author"]), {"id", "username", "name", "avatar"})
        self.assertEqual(self.provider.asked, [TARGET])   # whoever looked, nothing more was asked
        with database() as conn:
            logged = [row["metadata_json"] for row in conn.execute("SELECT metadata_json FROM user_action_log WHERE action LIKE 'social_gravatar_%'")]
            kept = "\n".join(conn.iterdump())
        self.assertEqual(logged, ["{}"])
        self.nothing_tells(json.dumps(self.me()), json.dumps(post), self.ben.get("/api/social/timeline").text, kept.replace(ADDRESS, "").replace(ADDRESS.strip().lower(), ""))
        self.assertFalse(revisions.blob_path(hashlib.sha256(self.picture_for(self.ana).content).hexdigest()).exists())   # kept in memory only
        for path in DATA_ROOT.rglob("*"):
            if path.is_file() and path.stat().st_size < 50_000_000:
                self.assertNotIn(IDENTIFIER.encode(), path.read_bytes(), path.name)

    def test_her_own_picture_always_wins_and_removing_it_brings_her_choice_back(self):
        self.verified()
        self.seen_by_others()
        self.ok(self.choose(True))
        borrowed = self.picture_for(self.ben).content
        own = self.ok(self.ana.post("/api/social/me/avatar", files={"file": ("a.png", drawn("navy", secret=False), "image/png")}))["profile"]
        self.assertEqual((own["own_avatar"], own["gravatar"]["status"]), (True, "own_picture"))
        mine = self.picture_for(self.ben).content
        self.assertNotEqual(mine, borrowed)
        self.assertTrue(revisions.blob_path(hashlib.sha256(mine).hexdigest()).exists())
        self.me()
        self.assertEqual(len(self.provider.asked), 1)   # with her own picture, Gravatar is not asked again
        self.clock.at += 2 * 24 * 3600
        self.me()
        self.assertEqual(len(self.provider.asked), 1)
        back = self.ok(self.ana.delete("/api/social/me/avatar"))["profile"]
        self.assertEqual(len(self.provider.asked), 2)
        self.assertEqual((back["own_avatar"], self.me()["gravatar"]["status"]), (False, "shown"))
        self.assertEqual(self.picture_for(self.ben).status_code, 200)

    def test_no_picture_a_failure_and_time_are_each_answered_as_they_should(self):
        self.verified()
        self.seen_by_others()
        self.provider.answers = [(404, b""), (503, b"")]
        profile = self.ok(self.choose(True))["profile"]
        self.assertEqual((profile["gravatar"]["status"], profile["avatar"]), ("none", None))
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        self.clock.at += 59 * 60
        self.me()
        self.assertEqual(len(self.provider.asked), 1)   # "no picture" holds for an hour
        self.clock.at += 2 * 60
        self.me()   # her own page, after the hour: asked again, and this time Gravatar fails
        self.assertEqual((len(self.provider.asked), self.me()["gravatar"]["status"]), (2, "unavailable"))   # not the old "none"
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        self.clock.at += 10 * 60
        self.me()
        self.assertEqual(len(self.provider.asked), 2)   # a failure waits a quarter of an hour
        self.clock.at += 6 * 60
        self.me()   # and then there is one
        self.assertEqual((len(self.provider.asked), self.me()["gravatar"]["status"]), (3, "shown"))
        first = self.picture_for(self.ben).content
        self.clock.at += 11 * 3600
        self.me()
        self.assertEqual(len(self.provider.asked), 3)   # fresh: not asked again before half a day
        # A failure keeps a picture only until its own day is over, and is tried again after a quarter of an hour.
        self.provider.answers = [(500, b""), (302, b""), (0, b""), (200, b"not a picture"), (500, b"")]
        self.clock.at += 2 * 3600   # 13 hours after it was fetched
        gravatar._told.clear()   # each kind of failure is told once per process: these are told again here
        with self.assertLogs("app.social.gravatar", "WARNING") as told:
            self.me()
            self.assertEqual((len(self.provider.asked), self.me()["gravatar"]["status"]), (4, "shown"))
            self.assertEqual(self.picture_for(self.ben).content, first)
            self.clock.at += 10 * 60
            self.me()
            self.assertEqual(len(self.provider.asked), 4)   # not before the quarter of an hour is over
            for _ in range(3):
                self.clock.at += 15 * 60 + 1
                self.me()
            self.assertEqual(len(self.provider.asked), 7)
        self.nothing_tells(*told.output)
        self.assertEqual(sorted({line.split("(")[1].split(")")[0] for line in told.output}), ["refused", "unavailable", "unreadable"])
        self.assertEqual(self.picture_for(self.ben).content, first)   # still within its day, failures or not
        self.clock.at += 10 * 3600 + 5 * 60   # its day is over: nothing is shown, though nothing new came
        kept = gravatar._entries[self.ana_user["id"]]
        self.assertIsNotNone(kept.data)   # nobody has looked since
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        # Ben's look let go of it at once, before any page of hers, and asked nobody
        self.assertEqual((kept.data, kept.etag, len(self.provider.asked)), (None, None, 7))
        self.assertIsNone(self.ok(self.ben.get(f"/api/social/people/{self.ana_id}"))["person"]["avatar"])
        self.assertEqual(len(self.provider.asked), 7)
        self.assertEqual(self.me()["gravatar"]["status"], "unavailable")
        self.assertEqual(len(self.provider.asked), 8)
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        self.assertIsNone(gravatar._entries[self.ana_user["id"]].data)   # what expired is not kept either
        # Nor does a copy nobody looks at stay past its day: the next answer, for anybody, lets go of it.
        self.clock.at += 15 * 60 + 1
        self.me()
        kept = gravatar._entries[self.ana_user["id"]]
        self.assertEqual((len(self.provider.asked), kept.data is not None), (9, True))
        self.clock.at += 24 * 3600   # nobody looks at her now
        ben = self.ben.get("/api/auth/me").json()["id"]
        self.verified(ben, address="ben.invented@example.invalid")
        self.me(self.ben)
        self.assertIsNotNone(kept.data)   # his own page does not look at hers
        self.ok(self.choose(True, self.ben))   # his own lookup, the tenth question
        self.assertEqual((len(self.provider.asked), kept.data, kept.etag), (10, None, None))
        self.assertIsNotNone(gravatar._entries[ben].data)   # his, fresh, stays

    def test_one_lookup_at_a_time_for_the_whole_server_and_a_busy_one_is_skipped_not_queued(self):
        import threading
        uid, ben = self.ana_user["id"], self.ben.get("/api/auth/me").json()["id"]
        self.verified()
        self.verified(ben, address="ben.invented@example.invalid")
        self.ok(self.choose(True, self.ben))
        gravatar.reset()
        tried = []
        self.provider.during = lambda: tried.extend((gravatar.refresh(uid), gravatar.refresh(uid, wait=True), gravatar.refresh(ben, wait=True)))
        self.ok(self.choose(True))
        self.assertEqual((tried, len(self.provider.asked)), ([False, False, False], 2))   # nothing waited, nothing more was asked
        self.assertEqual(self.me(self.ben)["gravatar"]["status"], "pending")   # his own next visit asks: now there is room
        self.assertEqual(self.me(self.ben)["gravatar"]["status"], "shown")
        # In the background as on a server: one thread at most, however many members come.
        gravatar.reset()
        gravatar.BACKGROUND = True
        self.addCleanup(setattr, gravatar, "BACKGROUND", False)
        hold, begun, answer = threading.Event(), threading.Event(), self.provider

        def slow(target):
            begun.set()
            hold.wait(10)
            return answer(target)
        gravatar._fetch = slow
        lookups = lambda: [thread.name for thread in threading.enumerate() if thread.name == "gravatar"]
        self.assertEqual(lookups(), [])
        self.assertTrue(gravatar.refresh(uid))
        self.assertTrue(begun.wait(5))
        self.assertEqual([gravatar.refresh(uid), gravatar.refresh(ben)] + [self.me(client) is None for client in (self.ana, self.ben)], [False, False, False, False])
        # Only its own lookup threads count: a request may start a worker thread of the web framework's own (ST-192).
        self.assertEqual(lookups(), ["gravatar"], [thread.name for thread in threading.enumerate()])
        hold.set()
        for _ in range(100):
            if gravatar._flight["user"] is None:
                break
            threading.Event().wait(0.05)
        self.assertIsNone(gravatar._flight["user"])
        self.assertEqual(self.me()["gravatar"]["status"], "shown")

    # ── ending it ──
    def test_turning_it_off_losing_or_changing_the_address_ends_it_at_once(self):
        self.verified()
        self.seen_by_others()
        self.ok(self.choose(True))
        off = self.ok(self.choose(False))["profile"]
        self.assertEqual((off["gravatar"], off["avatar"]), ({"enabled": False, "available": True, "offered": True, "status": "off"}, None))
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        self.assertNotIn(self.ana_user["id"], gravatar._entries)
        self.ok(self.choose(True))
        self.assertEqual(len(self.provider.asked), 2)
        # The address taken away: the choice ends with it, in the database itself, and does not come back by itself.
        version = self.me()["version"]
        with database(write=True) as conn:
            conn.execute("DELETE FROM mail_identities WHERE user_id=?", (self.ana_user["id"],))
        gone = self.me()
        self.assertEqual((gone["gravatar"], gone["avatar"], gone["version"]),
                         ({"enabled": False, "available": False, "offered": True, "status": "needs_address"}, None, version + 1))
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        self.verified()
        self.assertEqual(self.me()["gravatar"]["status"], "off")
        # Another address: the same.
        self.ok(self.choose(True))
        self.verified(address="other.invented@example.invalid", at="2026-12-21T10:00:00")
        self.assertEqual((self.me()["gravatar"]["enabled"], self.me()["avatar"]), (False, None))
        self.refused(self.picture_for(self.ben), 404, "social_person_not_found")
        # The same address verified again keeps the choice, but what was fetched before is not shown until it is asked anew.
        self.verified()
        self.ok(self.choose(True))
        asked = len(self.provider.asked)
        self.verified(at="2026-12-22T10:00:00")
        self.assertEqual(self.picture_for(self.ben).status_code, 404)
        self.me()
        self.assertEqual((len(self.provider.asked), self.me()["gravatar"]["status"]), (asked + 1, "shown"))

    def test_an_answer_that_arrives_after_she_changed_her_mind_is_dropped(self):
        self.verified()
        self.seen_by_others()
        uid = self.ana_user["id"]
        for change in (lambda: self.ok(self.choose(False)),
                       lambda: self.verified(address="other.invented@example.invalid", at="2026-12-23T00:00:00"),
                       lambda: self.ok(self.ana.post("/api/social/me/avatar", files={"file": ("a.png", drawn("navy", secret=False), "image/png")})),
                       lambda: self.ok(self.ana.post("/api/social/me/delete", json={"id": self.ana_id}))):
            with self.subTest(change=len(self.provider.asked)):
                self.tidy()
                self.letters()
                self.ana_id = self.me()["id"]
                self.verified()
                self.seen_by_others()
                self.provider.during = change
                self.ok(self.choose(True))
                self.assertNotIn(uid, gravatar._entries)
                answer = self.picture_for(self.ben)
                if answer.status_code == 200:   # only her own upload may be shown
                    self.assertTrue(revisions.blob_path(hashlib.sha256(answer.content).hexdigest()).exists())

    def test_deleting_the_account_forgets_what_was_kept(self):
        name = f"zed-{new_id()[:6]}"
        zed_id = self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))["id"]
        zed = self.sign_in("/api/auth/login", name)
        self.verified(zed_id, address=f"{name}@example.invalid")
        self.assertEqual(self.ok(self.choose(True, zed))["profile"]["gravatar"]["status"], "shown")
        self.assertIn(zed_id, gravatar._entries)
        self.ok(self.admin.put(f"/api/admin/users/{zed_id}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{zed_id}"))
        self.assertNotIn(zed_id, gravatar._entries)
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM mail_identities WHERE user_id=?", (zed_id,)).fetchone()[0], 0)

    # ── who asks ──
    def test_only_her_own_requests_ask_never_a_preview_a_viewer_or_a_guest(self):
        self.verified()
        self.seen_by_others()
        self.ok(self.choose(True))
        gravatar.reset()   # as after a restart: nothing kept, her letter shown, until her own next visit
        self.assertEqual(self.me(self.ben)["gravatar"]["status"], "needs_address")
        for client in (self.ben, self.admin, self.guest):
            self.refused(self.picture_for(client), 404, "social_person_not_found")
        self.ok(self.ben.get("/api/social/timeline"))
        self.ok(self.ben.get(f"/api/social/people/{self.ana_id}"))
        grant = self.ok(self.admin.post(f"/api/admin/users/{self.ana_user['id']}/preview"))
        preview = TestClient(app, headers={"X-Session-Token": grant["token"]})
        self.assertEqual(self.ok(preview.get("/api/social/me"))["profile"]["gravatar"]["status"], "pending")
        self.refused(preview.put("/api/social/me/gravatar", json={"enabled": False, "version": 1}), 403, "preview_read_only")
        self.ok(preview.post("/api/auth/end-preview"))
        self.assertEqual(self.provider.asked, [TARGET])   # only her own choice asked
        self.assertEqual(self.me()["gravatar"]["status"], "pending")   # her own page asks
        self.assertEqual((len(self.provider.asked), self.me()["gravatar"]["status"]), (2, "shown"))

    # ── what is kept ──
    def test_the_memory_has_bounds_and_the_export_holds_only_the_choice(self):
        uid = self.ana_user["id"]
        self.verified()
        self.ok(self.choose(True))
        data = json.loads(zipfile.ZipFile(io.BytesIO(self.ana.get("/api/social/me/export").content)).read("social.json"))
        self.assertEqual((data["profile"]["gravatar"], data["profile"]["avatar"]), (True, None))
        self.nothing_tells(json.dumps(data))
        # At most so many members and so many bytes: the one shown least recently goes first.
        ben = self.ben.get("/api/auth/me").json()["id"]
        self.verified(ben, address="ben.invented@example.invalid")
        self.ok(self.choose(True, self.ben))
        self.assertEqual(list(gravatar._entries), [uid, ben])
        for bound, value in (("MOST_ENTRIES", 1), ("MOST_CACHED", len(gravatar._entries[ben].data))):
            with self.subTest(bound=bound):
                real = getattr(gravatar, bound)
                setattr(gravatar, bound, value)
                try:
                    gravatar.reset()
                    gravatar.refresh(uid, wait=True)
                    gravatar.refresh(ben, wait=True)
                    self.assertEqual(list(gravatar._entries), [ben])
                finally:
                    setattr(gravatar, bound, real)

    def test_the_request_is_one_get_that_never_follows_and_reads_a_little(self):
        sent = []

        class Answer:
            def __init__(self, status, headers, body):
                self.status, self.headers, self.body = status, headers, io.BytesIO(body)

            def getheader(self, name):
                return self.headers.get(name)

            def read(self, size):
                return self.body.read(size)

            def close(self):
                pass

        class Connection:
            answer = None

            def __init__(self, host, deadline):
                self.host, self.wrapped, self.watch = host, None, None

            def request(self, method, target, headers):
                sent.append((self.host, method, target, sorted(headers)))

            def getresponse(self):
                return Connection.answer

            def close(self):
                pass

        real = transport._Connection
        transport._Connection = Connection
        self.addCleanup(setattr, transport, "_Connection", real)
        picture, big = drawn(), gravatar.MOST_BYTES + 1
        for answer, expected in ((Answer(200, {}, picture), (200, picture)),
                                 (Answer(404, {}, b"no"), (404, b"")),
                                 (Answer(302, {"Location": "https://elsewhere.invalid/x.png"}, b""), (302, b"")),
                                 (Answer(200, {"Content-Length": str(big)}, b""), (-1, b"")),
                                 (Answer(200, {"Content-Length": "many"}, b""), (-1, b"")),
                                 (Answer(200, {}, b"x" * big), (-1, b"")),
                                 (Answer(200, {"Content-Encoding": "gzip"}, picture), (-1, b""))):
            with self.subTest(status=answer.status, headers=answer.headers):
                Connection.answer = answer
                self.assertEqual(gravatar._get(TARGET), expected)
        self.assertEqual({entry[:3] for entry in sent}, {("gravatar.com", "GET", TARGET)})
        self.assertEqual(len(sent), 7)   # one request each: a redirect is never followed
        self.assertEqual(sent[0][3], ["Accept", "User-Agent"])   # no cookie, no credentials, no referrer
        self.assertNotIn("gravatar.com", transport.HOSTS)   # Ravelry's photo hosts stay its own


if __name__ == "__main__":
    unittest.main()
