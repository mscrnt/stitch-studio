"""Profiles, posts, follows, likes and comments, run by test_social.py in a fresh process.

Ana posts. Ben follows her, Cara asked to and waits, Dan is somebody Ana chooses, Eve is a member Ana has nothing to do
with, admin is an administrator and a guest has no account. Everybody and every picture is invented."""
import hashlib
import io
import os
import json
import unittest
import zipfile

from fastapi.testclient import TestClient
from PIL import Image

from app.core.database import database
from app.main import app
from app.projects import revisions
from project_scenarios import PASSWORD, Household, new_id, picture

# Each account's own profile as schema 38 makes it: members can see it, it is on, and it has no name but the username.
DEFAULT_PROFILES = ("INSERT INTO social_profiles (user_id, public_id, display_name, bio, visibility, state, created_at, updated_at) "
                    "SELECT id, lower(hex(randomblob(11))), NULL, '', 'members', 'on', '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00' FROM users")
TABLES = ("social_comments", "social_likes", "social_follows", "social_post_people", "social_media", "social_posts", "social_uploads", "social_profiles")


def photo_with_secrets() -> bytes:
    """A JPEG that says where it was taken and carries a comment."""
    image, exif = Image.new("RGB", (64, 48), "teal"), Image.Exif()
    exif[0x8825] = {1: "N", 2: (59.0, 54.0, 50.0), 3: "E", 4: (10.0, 45.0, 0.0)}   # GPS
    exif[0x010E] = "Invented secret description"
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif.tobytes(), comment=b"Invented secret comment")
    return buffer.getvalue()


class Social(Household):
    maxDiff = None

    def test_post_patterns_bind_the_preview_and_follow_the_current_audience_before_files_or_304(self):
        self.world()
        self.guests(True,False)
        from test_stitch_foundation import tiny_pdf
        recipe=self.pattern(('gift.pdf',tiny_pdf('Cast on 4 sts.'),'application/pdf'),client=self.ana)
        second=self.pattern(('second.pdf',tiny_pdf('A second invented pattern.'),'application/pdf'),client=self.ana)
        hidden=self.pattern(('private.pdf',tiny_pdf('Private unselected pattern.'),'application/pdf'),client=self.ana)
        folder=self.ok(self.ana.post('/api/pattern-folders',json={'id':new_id(),'name':'Private surprise folder'}))
        self.ok(self.ana.post('/api/pattern-folders/move',json={'folder_id':folder['id'],'recipe_ids':[recipe,hidden]}))
        choices=[{'recipe_id':recipe,'basis':'own_work'},{'recipe_id':second,'basis':'own_work'}]
        asked={'patterns':choices,'audience':'followers'}
        preview=self.ok(self.ana.post('/api/social/pattern-preview',json=asked))
        # A source change invalidates the preview and creates nothing.
        text=self.ok(self.ana.get(f'/api/recipes/{recipe}/text-version'))
        self.ok(self.ana.put(f'/api/recipes/{recipe}/text-version',json={'content_markdown':'Cast on 6 sts.','base_updated_at':text.get('updated_at') or ''}))
        body={**asked,'op_id':new_id(),'body':'A little gift','pattern_preview':preview['preview']}
        self.assertEqual(self.ana.post('/api/social/posts',json=body).status_code,409)
        preview=self.ok(self.ana.post('/api/social/pattern-preview',json=asked));body['pattern_preview']=preview['preview']
        post=self.ok(self.ana.post('/api/social/posts',json=body))
        self.assertEqual(self.ok(self.ana.post('/api/social/posts',json=body))['id'],post['id'])
        attachment=post['patterns'][0];file=next(item for item in attachment['files'] if item['media_type']=='application/pdf')
        route=f"/api/social/posts/{post['id']}/patterns/{attachment['id']}/files/{file['id']}"
        seen=self.ok(self.ben.get('/api/social/posts/'+post['id']))
        projected=json.dumps(seen)
        for secret in (recipe,second,hidden,folder['id'],folder['name']):self.assertNotIn(secret,projected)
        self.assertEqual(self.ben.get(route).status_code,200)
        tag=self.ben.get(route).headers['etag'];self.assertEqual(self.ben.get(route,headers={'If-None-Match':tag}).status_code,304)
        for client in (self.admin,self.cara,self.eve):self.assertEqual(client.get(route,headers={'If-None-Match':tag}).status_code,404)
        self.assertEqual(self.guest.get(route.replace('/api/','/api/public/',1)).status_code,404)
        report=self.ok(self.ben.post('/api/reports',json={'op_id':new_id(),'kind':'post','subject':post['id'],'reason':'Invented evidence check'}))
        narrowed=self.ok(self.ana.put(f"/api/social/posts/{post['id']}/audience",json={'version':post['version'],'audience':'private'}))
        self.assertEqual(self.ben.get(route,headers={'If-None-Match':tag}).status_code,404)
        self.assertEqual(self.ana.get(route).status_code,200)
        # Report files stay independently retained when the original pattern and post disappear.
        project=self.project(recipe,client=self.ana,creation_key=new_id())
        original=self.ana.get(f"/api/projects/{project['id']}/export?format=original")
        self.assertEqual(original.status_code,200)
        self.ok(self.ana.request('DELETE',f'/api/recipes/{recipe}',json={'keep_projects':True}))
        remaining=self.ok(self.ana.get('/api/social/posts/'+post['id']))['patterns']
        self.assertEqual(len(remaining),1,'keeping a project must not keep its deleted source shared in a post')
        self.assertEqual(self.ana.get(route,headers={'If-None-Match':tag}).status_code,404)
        self.assertEqual(self.ana.get(f"/api/projects/{project['id']}/export?format=original").content,original.content)
        self.ok(self.ana.request('DELETE',f'/api/recipes/{second}'))
        self.assertNotIn('patterns',self.ok(self.ana.get('/api/social/posts/'+post['id'])))
        self.ok(self.ana.request('DELETE','/api/social/posts/'+post['id']))
        with database() as conn:
            saved=conn.execute("SELECT sha256,size FROM report_media WHERE report_id=? AND role='pattern_file'",(report['report']['id'],)).fetchone()
        self.assertIsNotNone(saved)
        bundle=zipfile.ZipFile(io.BytesIO(revisions.read_asset(dict(saved))))
        self.assertIn('pattern.json',bundle.namelist())
        self.assertTrue(any(bundle.read(name).startswith(b'%PDF') for name in bundle.namelist() if name.endswith('.pdf')))
        with database(write=True) as conn:
            conn.execute('DELETE FROM reports WHERE id=?',(report['report']['id'],))

    def test_public_post_patterns_need_permission_and_guest_files_stop_when_the_profile_is_off(self):
        self.profile(self.ana,'Pattern author','public');self.guests(True,False)
        from test_stitch_foundation import tiny_pdf
        recipe=self.pattern(('my-pattern.pdf',tiny_pdf('Cast on 4 sts.'),'application/pdf'),client=self.ana)
        self.assertEqual(self.ana.post('/api/social/pattern-preview',json={'audience':'public','patterns':[None]}).status_code,400)
        self.assertEqual(self.ana.post('/api/social/pattern-preview',json={'audience':'public','patterns':[{'recipe_id':recipe}]}).status_code,409)
        asked={'audience':'public','patterns':[{'recipe_id':recipe,'basis':'own_work'}]}
        preview=self.ok(self.ana.post('/api/social/pattern-preview',json=asked))
        post=self.ok(self.ana.post('/api/social/posts',json={**asked,'op_id':new_id(),'pattern_preview':preview['preview']}))
        attachment=post['patterns'][0];file=attachment['files'][0]
        route=f"/api/public/social/posts/{post['id']}/patterns/{attachment['id']}/files/{file['id']}"
        answer=self.guest.get(route);self.assertEqual(answer.status_code,200)
        self.profile(self.ben,'Pattern reader')
        self.ok(self.ana.put('/api/sharing/name',json={'name':'ana'}));self.ok(self.ben.put('/api/sharing/name',json={'name':'ben'}))
        share_choice={'kind':'pattern','id':recipe,'recipient':'ben','basis':'own_work','rights':{'copy':True,'derive':False,'republish':False,'publish':False}}
        looked=self.ok(self.ana.post('/api/sharing/preview',json=share_choice))
        shared=self.ok(self.ana.post('/api/shares',json={**share_choice,'operation_id':new_id(),'expect':looked['expect']}))['share']
        copied=self.ok(self.ben.post(f"/api/shared/{shared['id']}/copy",json={'operation_id':new_id()}))
        forbidden=self.ben.post('/api/social/pattern-preview',json={'audience':'public','patterns':[{'recipe_id':copied['recipe_id'],'basis':'own_work'}]})
        self.assertEqual((forbidden.status_code,forbidden.json()['detail']['code']),(409,'share_not_permitted'))
        self.ok(self.ana.put('/api/social/me/state',json={'state':'off'}))
        self.assertEqual(self.guest.get(route,headers={'If-None-Match':answer.headers['etag']}).status_code,404)

    def test_discarding_unused_media_succeeds_while_an_unrelated_writer_saves(self):
        import tempfile,threading
        from pathlib import Path
        from unittest import mock
        from app.core import assets
        from app.native import stored
        from app.social import media
        key='cleanup-probe-'+new_id();ready=threading.Event();attempted=threading.Event();done=threading.Event();errors=[]
        with database(write=True) as conn:conn.execute('INSERT INTO app_settings (key,value) VALUES (?,?)',(key,'before'))
        def writer():
            try:
                if not ready.wait(3):return
                attempted.set()
                with database(write=True) as conn:conn.execute('UPDATE app_settings SET value=? WHERE key=?',('after',key))
            except Exception as error:errors.append(error)
            finally:done.set()
        thread=threading.Thread(target=writer);thread.start()
        try:
            with tempfile.TemporaryDirectory() as folder,assets.LIBRARY:
                path=Path(folder)/'invented-media';path.write_bytes(key.encode());sha,_size=revisions.store(path)
                real=stored.in_use
                def pause(conn,value):
                    used=real(conn,value)
                    if value==sha:
                        ready.set();self.assertTrue(attempted.wait(3));done.wait(.5)
                    return used
                with mock.patch.object(stored,'in_use',side_effect=pause):media.discard([sha])
                self.assertFalse(revisions.blob_path(sha).exists())
            thread.join(3);self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
            with database() as conn:self.assertEqual(conn.execute('SELECT value FROM app_settings WHERE key=?',(key,)).fetchone()[0],'after')
        finally:
            ready.set();thread.join(3)
            with database(write=True) as conn:conn.execute('DELETE FROM app_settings WHERE key=?',(key,))

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # ST-183: these never reach a real Gravatar. Its random pictures are tried with an invented one (gravatar_scenarios.py).
        before = os.environ.get("STITCH_GRAVATAR")
        os.environ["STITCH_GRAVATAR"] = "off"
        cls.addClassCleanup(lambda: os.environ.pop("STITCH_GRAVATAR", None) if before is None else os.environ.__setitem__("STITCH_GRAVATAR", before))
        for name in ("cara", "dan", "eve"):
            assert cls.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}).status_code == 200
        cls.cara, cls.dan, cls.eve = (cls.sign_in("/api/auth/login", name) for name in ("cara", "dan", "eve"))
        cls.guest = TestClient(app)

    def setUp(self):
        self.addCleanup(self.tidy)
        self.guests(False, False)

    def tidy(self):
        with database(write=True) as conn:
            for table in (*TABLES, "user_action_log"):
                conn.execute(f"DELETE FROM {table}")
            conn.execute("UPDATE users SET disabled_at=NULL, admission='active', temporary_until=NULL")
            conn.execute(DEFAULT_PROFILES)   # as every account has from the moment it is made

    # ── helpers ──
    def guests(self, browse, community):
        policy = self.ok(self.admin.get("/api/admin/access"))
        policy.pop("effective")
        self.ok(self.admin.put("/api/admin/access", json={**policy, "allow_guest_browsing": browse, "community_visible_to_guests": community}))

    def profile(self, client, name, visibility="members"):
        version = self.ok(client.get("/api/social/me"))["profile"]["version"]
        return self.ok(client.put("/api/social/me", json={"version": version, "preferred_name": name, "bio": f"{name} knits", "visibility": visibility}))["profile"]

    def post(self, audience, client=None, body="Invented post", **more):
        return self.ok((client or self.ana).post("/api/social/posts", json={"op_id": new_id(), "audience": audience, "body": body, **more}))

    def upload(self, data=None, client=None):
        return self.ok((client or self.ana).post("/api/social/uploads", data={"op_id": new_id()}, files={"file": ("p.png", data or picture("red"), "image/png")}))

    def follow(self, follower, approve=True):
        self.assertEqual(self.ok(follower.put(f"/api/social/people/{self.ana_id}/follow", json={"following": True}))["following"], "pending")
        request = self.ok(self.ana.get("/api/social/follows"))["requests"][0]["request"]
        if approve:
            self.ok(self.ana.post(f"/api/social/follows/{request}", json={"decision": "approve"}))
        return request

    def world(self):
        """Ana with four posts, one for each audience, and everybody else in place."""
        self.ana_id = self.profile(self.ana, "Ana Invented")["id"]
        for client, name in ((self.ben, "Ben"), (self.cara, "Cara"), (self.dan, "Dan")):
            self.profile(client, name)
        self.follow(self.ben)
        self.follow(self.cara, approve=False)
        dan_id = self.ok(self.dan.get("/api/social/me"))["profile"]["id"]
        self.ok(self.dan.put(f"/api/social/people/{self.ana_id}/follow", json={"following": True}))   # so that Ana knows Dan
        return {audience: self.post(audience, body=f"For {audience}", pictures=[{"upload": self.upload()["id"], "alt": "a swatch"}],
                                    **({"people": [dan_id]} if audience == "selected" else {}))["id"]
                for audience in ("private", "selected", "followers", "public")}

    def sees(self, client, posts):
        """Which of Ana's posts this person finds: in the timeline, one by one, and their pictures."""
        listed = {post["id"] for post in self.ok(client.get("/api/social/timeline" if client is not self.guest else "/api/public/social/timeline"))["posts"]}
        found = set()
        for audience, post_id in posts.items():
            prefix = "/api/public/social" if client is self.guest else "/api/social"
            answer = client.get(f"{prefix}/posts/{post_id}")
            if answer.status_code == 200:
                media = answer.json()["media"][0]["id"]
                self.assertEqual(client.get(f"{prefix}/media/{media}/small").status_code, 200)
                found.add(audience)
            else:
                self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (404, "social_post_not_found"))
        self.assertEqual({audience for audience, post_id in posts.items() if post_id in listed}, found)
        return found

    # ── taking part ──
    def test_an_account_takes_part_as_itself_with_nothing_to_set_up(self):
        me = self.ok(self.ana.get("/api/social/me"))
        self.assertEqual({key: value for key, value in me["profile"].items() if key != "id"},
                         {"username": "ana", "name": "ana", "preferred_name": None, "bio": "", "visibility": "members", "state": "on", "avatar": None,
                          "version": 1, "own_avatar": False, "avatar_style": "identicon",   # ST-183: Gravatar's pattern, here on a server that says off
                          "gravatar": {"enabled": False, "available": False, "offered": False, "status": "needs_address"}})   # ST-172: off, and no address yet
        self.assertEqual((len(me["profile"]["id"]), me["counts"]["posts"], me["held"]), (22, 0, False))   # nothing is posted for her
        self.assertEqual(self.ok(self.ben.get("/api/social/timeline"))["posts"], [])
        # She posts straight away, under her username: the same name she shares under.
        upload = self.ok(self.ana.post("/api/social/uploads", data={"op_id": new_id()}, files={"file": ("p.png", picture("red"), "image/png")}))
        first = self.post("public", pictures=[{"upload": upload["id"]}])
        seen = self.ok(self.ben.get(f"/api/social/posts/{first['id']}"))["author"]
        self.assertEqual(seen, {"id": me["profile"]["id"], "username": "ana", "name": "ana", "avatar": None})
        # An app opened before schema 38 draws the first letter of every name it is given: a name is always text.
        self.ok(self.ben.post(f"/api/social/posts/{first['id']}/comments", json={"op_id": new_id(), "body": "Invented reply"}))
        thread = self.ok(self.ana.get(f"/api/social/posts/{first['id']}"))
        everybody = [post["author"] for post in self.ok(self.ben.get("/api/social/timeline"))["posts"]] + [thread["author"]]
        everybody += [comment["author"] for comment in thread["thread"]]
        everybody.append(self.ok(self.ben.get(f"/api/social/people/{me['profile']['id']}"))["person"])
        self.assertEqual({who["username"] for who in everybody}, {"ana", "ben"})
        for who in everybody:
            self.assertEqual(who["name"], who["username"])
        for wrong in ({"version": 1, "preferred_name": "Ana", "bio": ""}, {"version": 1, "preferred_name": "Ana", "visibility": "everybody"},
                      {"version": 1, "preferred_name": "x" * 61, "visibility": "public"}, {"version": 1, "bio": "x" * 501, "visibility": "public"},
                      {"version": 1, "preferred_name": "Ana", "name": "Ana", "bio": "", "visibility": "members"},
                      *({"version": 1, key: value, "bio": "", "visibility": "members"} for key in ("preferred_name", "name") for value in (7, False, 0, [], {}))):
            self.refused(self.ana.put("/api/social/me", json=wrong), 400, "invalid_request")
        for blank in ({"preferred_name": " "}, {"preferred_name": ""}, {"preferred_name": None}, {}, {"name": "ana"}, {"name": ""}):
            self.assertEqual(self.ok(self.ana.put("/api/social/me", json={"version": 1, **blank, "bio": "", "visibility": "members"}))["profile"],
                             me["profile"], blank)   # no preferred name, or the username an earlier app showed: nothing changed
        # An 80-character username in any script stays whole, and an earlier app sending it back as the name changes nothing.
        long = ("Åsa-" + new_id()[:6] + "-").ljust(80, "ø")
        self.ok(self.admin.post("/api/admin/users", json={"username": long, "password": PASSWORD}))
        asa = self.sign_in("/api/auth/login", long)
        own = self.ok(asa.get("/api/social/me"))["profile"]
        self.assertEqual((own["username"], own["name"], own["preferred_name"], len(own["name"])), (long, long, None, 80))
        kept = self.ok(asa.put("/api/social/me", json={"version": 1, "name": long, "bio": "", "visibility": "members"}))["profile"]
        self.assertEqual((kept["name"], kept["preferred_name"], kept["version"]), (long, None, 1))
        self.assertEqual(self.post("followers", client=asa)["author"]["name"], long)
        made = self.profile(self.ana, "Invented Name", "private")
        self.assertEqual((made["id"], made["username"], made["name"], made["preferred_name"], made["version"]),
                         (me["profile"]["id"], "ana", "Invented Name", "Invented Name", 2))
        self.assertNotIn(self.ana_user["id"], json.dumps(made))
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM social_profiles").fetchone()[0], conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        # A preferred name can be taken away again; the username stays.
        plain = self.ok(self.ana.put("/api/social/me", json={"version": 2, "preferred_name": None, "bio": "Invented Name knits", "visibility": "private"}))["profile"]
        self.assertEqual((plain["username"], plain["name"], plain["preferred_name"], plain["version"]), ("ana", "ana", None, 3))
        # Retrying the same change is fine; an old version is not.
        again = {"version": 2, "preferred_name": None, "bio": "Invented Name knits", "visibility": "private"}
        self.assertEqual(self.ok(self.ana.put("/api/social/me", json=again))["profile"]["version"], 3)
        self.refused(self.ana.put("/api/social/me", json={**again, "bio": "other"}), 409, "stale")
        # An account that somehow has no profile row is not given one by reading; turning it on is asking for the default one.
        with database(write=True) as conn:
            conn.execute("DELETE FROM social_profiles WHERE user_id=(SELECT id FROM users WHERE username='eve')")
        self.assertIsNone(self.ok(self.eve.get("/api/social/me"))["profile"])
        self.refused(self.eve.post("/api/social/posts", json={"op_id": new_id(), "audience": "public", "body": "x"}), 409, "social_profile_needed")
        self.assertIsNone(self.ok(self.eve.put("/api/social/me/state", json={"state": "off"}))["profile"])
        turned = self.ok(self.eve.put("/api/social/me/state", json={"state": "on"}))["profile"]
        self.assertEqual((turned["username"], turned["name"], turned["preferred_name"], turned["visibility"], turned["state"]), ("eve", "eve", None, "members", "on"))
        self.post("followers", client=self.eve)
        # Guests, and anybody without an account, cannot take part.
        self.assertEqual(self.guest.put("/api/social/me", json=again).status_code, 401)

    def test_a_post_shows_only_its_chosen_identity(self):
        self.ana_id = self.profile(self.ana, "Invented Author", "private")["id"]
        self.profile(self.ben, "Ben")
        post = self.post("public", pictures=[{"upload": self.upload()["id"]}])
        seen = self.ok(self.ben.get(f"/api/social/posts/{post['id']}"))
        self.assertEqual(set(seen), {"id", "author", "body", "audience", "created_at", "edited_at", "media", "likes", "comments", "mine", "liked", "thread"})
        self.assertEqual(seen["author"], {"id": self.ana_id, "username": "ana", "name": "Invented Author", "avatar": None})
        text = json.dumps(seen)
        for private in (self.ana_user["id"], "Invented Author knits", "members", "private"):
            self.assertNotIn(private, text)
        # Her page is private, but the name she posts under is not: whoever sees the post sees that, and her posts.
        person = self.ok(self.ben.get(f"/api/social/people/{self.ana_id}"))
        self.assertEqual((person["open"], "bio" in person, [item["id"] for item in person["posts"]]), (False, False, [post["id"]]))
        self.refused(self.eve.get("/api/social/people/" + "x" * 22), 404, "social_person_not_found")

    # ── who sees what ──
    def test_each_audience_reaches_exactly_its_people(self):
        posts = self.world()
        self.assertEqual(self.sees(self.ana, posts), {"private", "selected", "followers", "public"})
        self.assertEqual(self.sees(self.ben, posts), {"followers", "public"})   # approved follower
        self.assertEqual(self.sees(self.cara, posts), {"public"})               # still waiting
        self.assertEqual(self.sees(self.dan, posts), {"selected", "public"})    # chosen, waiting as a follower
        self.assertEqual(self.sees(self.eve, posts), {"public"})                # nothing to do with her, and no profile
        self.assertEqual(self.sees(self.admin, posts), {"public"})              # no more than any member
        # Guests: only while guests may browse. Community's own setting changes nothing here.
        for browse, community in ((False, False), (False, True), (True, False), (True, True)):
            self.guests(browse, community)
            if browse:
                self.assertEqual(self.sees(self.guest, posts), {"public"})
            else:
                self.refused(self.guest.get("/api/public/social/timeline"), 403, "social_not_public")
                self.refused(self.guest.get(f"/api/public/social/posts/{posts['public']}"), 403, "social_not_public")
            self.assertEqual(self.ok(self.guest.get("/api/access"))["social"], browse)
        # Ben turns his profile off: posts for followers or chosen people are not his to see then. Public ones are.
        self.ok(self.ben.put("/api/social/me/state", json={"state": "off"}))
        self.assertEqual(self.sees(self.ben, posts), {"public"})
        # A follower who cannot sign in any more, or must replace a password first, sees nothing.
        self.ok(self.ben.put("/api/social/me/state", json={"state": "on"}))
        with database(write=True) as conn:
            conn.execute("UPDATE users SET temporary_until='2999-01-01' WHERE username='ben'")
        self.assertEqual(self.ben.get(f"/api/social/posts/{posts['public']}").status_code, 403)

    def test_a_page_is_counted_after_what_cannot_be_seen(self):
        self.ana_id = self.profile(self.ana, "Ana")
        made = [self.post("public" if number % 2 else "private", body=f"post {number}")["id"] for number in range(10)]
        public = [post_id for number, post_id in enumerate(made) if number % 2][::-1]
        found, before = [], None
        while True:
            page = self.ok(self.ben.get("/api/social/timeline", params={"limit": 2, **({"before": before} if before else {})}))
            found += [post["id"] for post in page["posts"]]
            self.assertTrue(len(page["posts"]) == 2 or not page["next"])
            if not (before := page["next"]):
                break
        self.assertEqual(found, public)
        self.refused(self.ben.get("/api/social/timeline", params={"before": "nonsense!"}), 400, "invalid_request")
        self.refused(self.ben.get("/api/social/timeline", params={"limit": 51}), 400, "invalid_request")

    # ── ST-164: views, orders and Trending ──
    def unblock_all(self):
        with database(write=True) as conn:
            conn.execute("DELETE FROM blocks")

    def asks_to_follow(self, follower, author, author_id, approve=True):
        self.ok(follower.put(f"/api/social/people/{author_id}/follow", json={"following": True}))
        if approve:
            request = next(item["request"] for item in self.ok(author.get("/api/social/follows"))["requests"])
            self.ok(author.post(f"/api/social/follows/{request}", json={"decision": "approve"}))

    def like(self, post_id, *clients):
        for client in clients:
            self.ok(client.put(f"/api/social/posts/{post_id}/like", json={"liked": True}))

    def read_all(self, client, path="/api/social/timeline", limit=2, **params):
        """Every post of a list, a page at a time, and the places given on the way."""
        found, before, places = [], None, []
        while True:
            page = self.ok(client.get(path, params={"limit": limit, **params, **({"before": before} if before else {})}))
            found += [post["id"] for post in page["posts"]]
            self.assertTrue(len(page["posts"]) == limit or not page["next"])
            if not (before := page["next"]):
                return found, places
            places.append(before)

    def test_each_view_holds_its_own_posts_and_each_order_pages_through_all_of_them(self):
        self.addCleanup(self.unblock_all)
        ids = {name: self.profile(client, name.title())["id"] for name, client in
               (("ana", self.ana), ("ben", self.ben), ("cara", self.cara), ("dan", self.dan), ("eve", self.eve))}
        self.asks_to_follow(self.ben, self.ana, ids["ana"])
        self.asks_to_follow(self.ben, self.dan, ids["dan"], approve=False)   # asked, not let in: not followed
        made = {}
        for name, client, count in (("ana", self.ana, 3), ("dan", self.dan, 2), ("cara", self.cara, 1), ("ben", self.ben, 2), ("eve", self.eve, 1)):
            made[name] = [self.post("public", client=client, body=f"{name} {number}")["id"] for number in range(count)]
        ana_followers = self.post("followers", body="ana for followers")["id"]
        ana_private = self.post("private", body="ana alone")["id"]
        self.like(made["ana"][0], self.ben, self.cara, self.dan)
        self.like(made["dan"][1], self.ben, self.eve)
        self.like(made["cara"][0], self.ana, self.dan)
        self.like(made["ben"][0], self.ana)
        everything = [post_id for name in ("ana", "dan", "cara", "ben", "eve") for post_id in made[name]] + [ana_followers]
        newest = self.ok(self.ben.get("/api/social/timeline", params={"limit": 50}))["posts"]
        self.assertEqual({post["id"] for post in newest}, set(everything), "Ana's private post is hers alone")
        self.assertNotIn(ana_private, [post["id"] for post in newest])
        likes = {post["id"]: post["likes"] for post in newest}
        at = {post["id"]: post["created_at"] for post in newest}
        by_newest = sorted(everything, key=lambda post_id: (at[post_id], post_id), reverse=True)
        by_liked = sorted(everything, key=lambda post_id: (likes[post_id], at[post_id], post_id), reverse=True)
        self.assertEqual(self.read_all(self.ben)[0], by_newest)
        self.assertEqual(self.read_all(self.ben, sort="newest")[0], by_newest)
        self.assertEqual(self.read_all(self.ben, sort="oldest")[0], by_newest[::-1])
        self.assertEqual(self.read_all(self.ben, sort="liked")[0], by_liked)
        self.assertEqual(by_liked[:3], [made["ana"][0], made["cara"][0], made["dan"][1]], "two likes each: the newer post first")
        # Following: only the people Ben follows, approved. Not Ben's own, not Dan, who has not let him in yet.
        following = sorted(made["ana"] + [ana_followers], key=lambda post_id: (at[post_id], post_id), reverse=True)
        self.assertEqual(self.read_all(self.ben, view="following")[0], following)
        self.assertEqual(self.read_all(self.ben, view="following", sort="oldest")[0], following[::-1])
        # My Posts: what Ben wrote, nobody else's, in each order.
        self.assertEqual(set(self.read_all(self.ben, view="mine")[0]), set(made["ben"]))
        self.assertEqual(self.read_all(self.ben, view="mine", sort="liked")[0], [made["ben"][0], made["ben"][1]])
        self.assertEqual(set(self.read_all(self.ana, view="mine", limit=50)[0]), {*made["ana"], ana_followers, ana_private})
        self.assertEqual(self.read_all(self.eve, view="following")[0], [], "Eve follows nobody")
        # A place belongs to its order; the two-part place of the newest first stays good, as apps before ST-164 hold it.
        places = {sort: self.read_all(self.ben, sort=sort)[1][0] for sort in ("newest", "oldest", "liked")}
        for sort, place in places.items():
            self.ok(self.ben.get("/api/social/timeline", params={"sort": sort, "before": place, "limit": 2}))
            for other in {"newest", "oldest", "liked"} - {sort}:
                self.refused(self.ben.get("/api/social/timeline", params={"sort": other, "before": place}), 400, "invalid_request")
        self.ok(self.ben.get("/api/social/timeline", params={"before": places["newest"], "limit": 2}))
        for wrong in ({"view": "people"}, {"view": "shared"}, {"sort": "following"}, {"sort": "random"}):
            self.refused(self.ben.get("/api/social/timeline", params=wrong), 400, "invalid_request")
        # A block, either way, takes the other's posts out of every view and order, and their likes out of the counts.
        self.ok(self.cara.post("/api/social/blocks", json={"target": {"person": ids["ben"]}}))
        for sort in ("newest", "oldest", "liked"):
            found = self.read_all(self.ben, sort=sort)[0]
            self.assertNotIn(made["cara"][0], found)
            self.assertEqual(len(found), len(everything) - 1)
        counted = {post["id"]: post["likes"] for post in self.ok(self.ben.get("/api/social/timeline", params={"limit": 50}))["posts"]}
        self.assertEqual(counted[made["ana"][0]], 2, "Cara's like does not count for Ben")
        # Guests, while they may browse: the Public posts in each order; no views of their own.
        self.guests(True, False)
        public = [post_id for post_id in by_newest if post_id != ana_followers]
        self.assertEqual(self.read_all(self.guest, "/api/public/social/timeline", sort="oldest")[0], public[::-1])
        self.refused(self.guest.get("/api/public/social/timeline", params={"sort": "random"}), 400, "invalid_request")

    def test_trending_is_what_people_liked_or_answered_lately_as_each_may_see_it(self):
        self.addCleanup(self.unblock_all)
        posts = self.world()   # Ben follows Ana, Cara waits, Dan is chosen
        self.profile(self.eve, "Eve")
        quiet = self.post("public", body="nobody reacted")["id"]
        old = self.post("public", body="liked long ago")["id"]
        gone = self.post("public", body="withdrawn")["id"]
        self.like(posts["followers"], self.ben)
        for client in (self.dan, self.eve):   # they cannot see it, so they cannot like it either
            self.refused(client.put(f"/api/social/posts/{posts['followers']}/like", json={"liked": True}), 404, "social_post_not_found")
        self.like(posts["public"], self.ben, self.cara)
        self.like(old, self.ben, self.cara, self.dan, self.eve)
        self.like(gone, self.ben, self.cara, self.dan)
        self.ok(self.ben.post(f"/api/social/posts/{posts['public']}/comments", json={"op_id": new_id(), "body": "Lovely"}))
        with database(write=True) as conn:
            conn.execute("UPDATE social_posts SET created_at='2020-01-01T00:00:00+00:00' WHERE id=?", (old,))
        self.ok(self.ana.post(f"/api/social/posts/{gone}/withdraw"))
        trending = lambda client, path="/api/social/trending": [post["id"] for post in self.ok(client.get(path))["posts"]]
        self.assertEqual(trending(self.ben), [posts["public"], posts["followers"]], "most liked, then most answered")
        self.assertEqual(trending(self.eve), [posts["public"]], "only what Eve may see")
        self.assertEqual(trending(self.cara), [posts["public"]], "Cara still waits to be let in")
        self.assertEqual(self.ok(self.ben.get("/api/social/trending"))["days"], 7)
        for client in (self.ben, self.ana):
            self.assertNotIn(quiet, trending(client))
            self.assertNotIn(old, trending(client))
            self.assertNotIn(gone, trending(client), "withdrawn: not trending, also for its author")
        self.refused(self.guest.get("/api/public/social/trending"), 403, "social_not_public")
        self.guests(True, False)
        self.assertEqual(trending(self.guest, "/api/public/social/trending"), [posts["public"]])
        self.ok(self.ben.post("/api/social/blocks", json={"target": {"person": self.ana_id}}))
        self.assertEqual(trending(self.ben), [], "a block hides Ana's posts from Ben here too")

    # ── pictures ──
    def test_a_picture_is_drawn_anew_without_what_the_file_said(self):
        self.profile(self.ana, "Ana")
        secret = photo_with_secrets()
        self.assertIn(b"Invented secret comment", secret)
        waiting = self.upload(secret)
        self.refused(self.ben.get(f"/api/social/uploads/{waiting['id']}/full"), 404, "social_upload_not_found")   # only hers, until it is a post
        self.profile(self.ben, "Ben")
        stored = self.ana.get(f"/api/social/uploads/{waiting['id']}/full").content
        for secret_part in (b"Invented secret", b"Exif", b"GPS"):
            self.assertNotIn(secret_part, stored)
        post = self.post("public", pictures=[{"upload": waiting["id"]}])
        self.assertEqual(self.ben.get(f"/api/social/media/{post['media'][0]['id']}/full").content, stored)
        # The waiting picture became the post's. Using it again is refused.
        self.refused(self.ana.post("/api/social/posts", json={"op_id": new_id(), "audience": "public", "pictures": [{"upload": waiting["id"]}]}), 410, "social_upload_not_found")

    def test_a_profile_picture_is_drawn_anew_and_shown_only_with_the_name(self):
        avatar = {"file": ("a.jpg", photo_with_secrets(), "image/jpeg")}
        self.assertIsNone(self.ok(self.ana.get("/api/social/me"))["profile"]["avatar"])   # none until she chooses one
        self.ana_id = self.profile(self.ana, "Ana", "private")["id"]
        self.profile(self.ben, "Ben")
        self.assertEqual(self.ok(self.ana.post("/api/social/me/avatar", files=avatar))["profile"]["avatar"] is not None, True)
        stored = self.ana.get(f"/api/social/people/{self.ana_id}/avatar")
        self.assertEqual(stored.status_code, 200)
        for secret_part in (b"Invented secret", b"Exif", b"GPS"):
            self.assertNotIn(secret_part, stored.content)
        self.guests(True, False)
        # A private profile with nothing to read: nobody else gets the picture.
        self.refused(self.ben.get(f"/api/social/people/{self.ana_id}/avatar"), 404, "social_person_not_found")
        self.refused(self.guest.get(f"/api/public/social/people/{self.ana_id}/avatar"), 404, "social_person_not_found")
        self.post("public")
        self.assertEqual(self.ben.get(f"/api/social/people/{self.ana_id}/avatar").content, stored.content)
        self.assertEqual(self.guest.get(f"/api/public/social/people/{self.ana_id}/avatar").content, stored.content)
        blob = revisions.blob_path(hashlib.sha256(stored.content).hexdigest())
        self.assertTrue(blob.exists())
        self.assertIsNone(self.ok(self.ana.delete("/api/social/me/avatar"))["profile"]["avatar"])
        self.refused(self.ben.get(f"/api/social/people/{self.ana_id}/avatar"), 404, "social_person_not_found")
        self.assertFalse(blob.exists(), "the picture is kept after it was removed")

    def test_the_photo_chooser_never_names_somebody_elses_pattern_as_it_is_now(self):
        """Before version 8 a project could be of anybody's pattern. Its owner sees the version it is pinned to, never what that pattern is called now."""
        self.profile(self.ana, "Ana")
        self.profile(self.ben, "Ben")
        pattern = self.pattern(title="Invented pinned title")
        theirs = self.project(pattern)   # a version of hers to pin
        project = self.project(self.pattern(client=self.ben), self.ben)["id"]
        with database(write=True) as conn:
            names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='project_sessions'")]
            kept = [conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0] for name in names]
            for name in names:
                conn.execute(f"DROP TRIGGER {name}")
            conn.execute("UPDATE project_sessions SET recipe_id=?, revision_id=?, name='' WHERE id=?", (pattern, theirs["revision_id"], project))
            for sql in kept:
                conn.execute(sql)
        self.ok(self.ben.post(f"/api/projects/{project}/photos", data={"photo_id": "photo-0001"}, files={"file": ("p.png", picture("olive"), "image/png")}))
        secret = "Invented secret current title"
        self.ok(self.ana.put(f"/api/recipes/{pattern}", data={"title": secret, "description": "", "categories": "", "tags": ""}))
        self.guests(True, False)

        def nowhere():
            offered = self.ok(self.ben.get("/api/social/project-photos"))["photos"]
            self.assertEqual([(item["project_id"], item["project"]) for item in offered], [(project, "Invented pinned title")])
            exported = zipfile.ZipFile(io.BytesIO(self.ben.get("/api/social/me/export").content)).read("social.json").decode()
            for text in (json.dumps(offered), exported, *(client.get(address).text for client, address in (
                    (self.ben, "/api/social/timeline"), (self.ana, "/api/social/timeline"), (self.guest, "/api/public/social/timeline")))):
                self.assertNotIn(secret, text)
        post = self.post("public", client=self.ben, pictures=[{"project_photo": [project, "photo-0001"]}])
        nowhere()
        for client, address in ((self.ben, f"/api/social/posts/{post['id']}"), (self.ana, f"/api/social/posts/{post['id']}"), (self.guest, f"/api/public/social/posts/{post['id']}")):
            self.assertNotIn(secret, self.ok(client.get(address)).__repr__())
        # Also once she has deleted her project and the pattern itself.
        self.ok(self.ana.delete(f"/api/projects/{theirs['id']}"))
        self.ok(self.ana.delete(f"/api/recipes/{pattern}"))
        nowhere()

    def test_a_project_photo_is_published_as_a_copy_of_its_own(self):
        self.profile(self.ana, "Ana")
        self.profile(self.ben, "Ben")
        project = self.project(self.pattern())
        self.ok(self.ana.post(f"/api/projects/{project['id']}/photos", data={"photo_id": "photo-0001", "caption": "Invented private caption"},
                              files={"file": ("p.png", picture("blue", size=(90, 60)), "image/png")}))
        offered = self.ok(self.ana.get("/api/social/project-photos"))["photos"]
        self.assertEqual([(item["project_id"], item["photo_id"]) for item in offered], [(project["id"], "photo-0001")])
        self.assertEqual(self.ok(self.ben.get("/api/social/project-photos"))["photos"], [])
        self.refused(self.ben.post("/api/social/posts", json={"op_id": new_id(), "audience": "public", "pictures": [{"project_photo": [project["id"], "photo-0001"]}]}),
                     404, "photo_not_found")
        post = self.post("public", pictures=[{"project_photo": [project["id"], "photo-0001"], "alt": "Chosen words"}])
        text = json.dumps(self.ok(self.ben.get(f"/api/social/posts/{post['id']}")))
        for private in (project["id"], "photo-0001", "Invented private caption", "Tiny ball"):
            self.assertNotIn(private, text)
        media = post["media"][0]["id"]
        original = self.ana.get(f"/api/projects/{project['id']}/photos/photo-0001/full").content
        self.assertEqual(self.ben.get(f"/api/projects/{project['id']}/photos/photo-0001/full").status_code, 404)   # the project stays hers
        # The photo and then the whole project go. The post keeps its picture.
        self.ok(self.ana.delete(f"/api/projects/{project['id']}/photos/photo-0001"))
        self.assertEqual(self.ben.get(f"/api/social/media/{media}/full").content, original)
        self.ok(self.ana.delete(f"/api/projects/{project['id']}"))
        self.assertEqual(self.ben.get(f"/api/social/media/{media}/full").content, original)

    def test_withdrawn_means_gone_for_every_read_also_one_from_a_cache(self):
        posts = self.world()
        media = self.ok(self.ben.get(f"/api/social/posts/{posts['followers']}"))["media"][0]["id"]
        first = self.ben.get(f"/api/social/media/{media}/small")
        self.assertEqual(first.headers["cache-control"], "private, no-cache")
        tag = {"If-None-Match": first.headers["etag"]}
        self.assertEqual(self.ben.get(f"/api/social/media/{media}/small", headers=tag).status_code, 304)
        self.ok(self.ana.post(f"/api/social/posts/{posts['followers']}/withdraw"))
        self.ok(self.ana.post(f"/api/social/posts/{posts['followers']}/withdraw"))   # again: done already
        self.assertEqual(self.ben.get(f"/api/social/media/{media}/small", headers=tag).status_code, 404)
        self.refused(self.ben.get(f"/api/social/posts/{posts['followers']}"), 404, "social_post_not_found")
        self.assertNotIn(posts["followers"], [post["id"] for post in self.ok(self.ben.get("/api/social/timeline"))["posts"]])
        self.assertEqual(self.ok(self.ana.get(f"/api/social/posts/{posts['followers']}"))["state"], "withdrawn")
        # Ben's follow ends, too: the next read of the same kind is refused.
        public_media = self.ok(self.ben.get(f"/api/social/posts/{posts['public']}"))["media"][0]["id"]
        self.ok(self.ana.put(f"/api/social/posts/{posts['public']}/audience", json={"version": 1, "audience": "private"}))
        self.assertEqual(self.ben.get(f"/api/social/media/{public_media}/full").status_code, 404)

    # ── likes and comments ──
    def test_likes_and_comments_survive_retries_and_lost_answers(self):
        posts = self.world()
        public = posts["public"]
        for _ in range(2):
            self.assertEqual(self.ok(self.ben.put(f"/api/social/posts/{public}/like", json={"liked": True}))["likes"], 1)
        self.assertEqual(self.ok(self.cara.put(f"/api/social/posts/{public}/like", json={"liked": True}))["likes"], 2)
        self.assertEqual(self.ok(self.ben.put(f"/api/social/posts/{public}/like", json={"liked": False}))["likes"], 1)
        self.refused(self.cara.put(f"/api/social/posts/{posts['followers']}/like", json={"liked": True}), 404, "social_post_not_found")   # waiting
        self.ok(self.eve.put("/api/social/me/state", json={"state": "off"}))
        self.refused(self.eve.put(f"/api/social/posts/{public}/like", json={"liked": True}), 409, "social_profile_needed")   # hers is off
        self.ok(self.eve.put("/api/social/me/state", json={"state": "on"}))
        self.assertEqual(self.guest.put(f"/api/social/posts/{public}/like", json={"liked": True}).status_code, 401)
        # One comment, sent twice; the same id for other words is refused.
        op = new_id()
        for _ in range(2):
            thread = self.ok(self.ben.post(f"/api/social/posts/{public}/comments", json={"op_id": op, "body": "Lovely"}))["thread"]
        self.assertEqual([item["body"] for item in thread], ["Lovely"])
        self.refused(self.ben.post(f"/api/social/posts/{public}/comments", json={"op_id": op, "body": "Other"}), 409, "operation_reused")
        comment = thread[0]
        self.assertEqual(comment["author"]["name"], "Ben")
        self.ok(self.ben.put(f"/api/social/comments/{comment['id']}", json={"version": 1, "body": "Lovely!"}))
        self.ok(self.ben.put(f"/api/social/comments/{comment['id']}", json={"version": 1, "body": "Lovely!"}))   # the same again
        self.refused(self.ben.put(f"/api/social/comments/{comment['id']}", json={"version": 1, "body": "Changed again"}), 409, "stale")
        self.refused(self.cara.put(f"/api/social/comments/{comment['id']}", json={"version": 2, "body": "Not hers"}), 404, "social_comment_not_found")
        self.ok(self.cara.delete(f"/api/social/comments/{comment['id']}"))   # somebody else's: nothing happens
        self.assertEqual(len(self.ok(self.ana.get(f"/api/social/posts/{public}"))["thread"]), 1)
        # Ana makes the post private. Ben cannot change his comment or read the post, but can still take his words back.
        self.ok(self.ana.put(f"/api/social/posts/{public}/audience", json={"version": 1, "audience": "private"}))
        self.refused(self.ben.put(f"/api/social/comments/{comment['id']}", json={"version": 2, "body": "x"}), 404, "social_post_not_found")
        self.assertEqual(self.ok(self.ben.delete(f"/api/social/comments/{comment['id']}")), {"removed": comment["id"]})
        self.assertEqual(self.ok(self.ana.get(f"/api/social/posts/{public}"))["thread"], [])

    def test_a_wider_audience_is_a_new_post_without_the_old_conversation(self):
        posts = self.world()
        public = self.ok(self.ana.get(f"/api/social/posts/{posts['followers']}"))
        self.ok(self.ben.post(f"/api/social/posts/{posts['followers']}/comments", json={"op_id": new_id(), "body": "For followers only"}))
        self.ok(self.ben.put(f"/api/social/posts/{posts['followers']}/like", json={"liked": True}))
        self.refused(self.ana.put(f"/api/social/posts/{posts['followers']}/audience", json={"version": 1, "audience": "public"}), 409, "audience_broader")
        widened = self.post("public", body=public["body"], broadened_from=posts["followers"], pictures=[{"post_media": public["media"][0]["id"]}])
        self.assertEqual((widened["likes"], widened["comments"], widened["thread"], widened["broadened_from"]), (0, 0, [], posts["followers"]))
        self.assertEqual(self.ok(self.eve.get(f"/api/social/posts/{widened['id']}"))["thread"], [])
        self.refused(self.eve.get(f"/api/social/posts/{posts['followers']}"), 404, "social_post_not_found")
        # Narrower in place: followers to one of them; then nobody may be added back.
        ben_id = self.ok(self.ben.get("/api/social/me"))["profile"]["id"]
        dan_id = self.ok(self.dan.get("/api/social/me"))["profile"]["id"]
        self.refused(self.ana.put(f"/api/social/posts/{posts['followers']}/audience", json={"version": 1, "audience": "selected", "people": [dan_id]}),
                     409, "audience_broader")   # Dan does not follow her yet
        narrowed = self.ok(self.ana.put(f"/api/social/posts/{posts['followers']}/audience", json={"version": 1, "audience": "selected", "people": [ben_id]}))
        self.assertEqual(narrowed["thread"][0]["body"], "For followers only")
        self.refused(self.ana.put(f"/api/social/posts/{posts['followers']}/audience", json={"version": 2, "audience": "selected", "people": [ben_id, dan_id]}),
                     409, "audience_broader")
        self.refused(self.ana.put(f"/api/social/posts/{posts['followers']}/audience", json={"version": 1, "audience": "private"}), 409, "stale")
        # Somebody she has no connection with cannot be chosen at all.
        self.profile(self.eve, "Eve", "private")
        eve_id = self.ok(self.eve.get("/api/social/me"))["profile"]["id"]
        self.refused(self.ana.post("/api/social/posts", json={"op_id": new_id(), "audience": "selected", "people": [eve_id], "body": "x"}), 404, "social_person_not_found")

    def test_its_author_can_change_the_words_and_nothing_else(self):
        posts = self.world()
        post_id = posts["followers"]
        self.ok(self.ben.post(f"/api/social/posts/{post_id}/comments", json={"op_id": new_id(), "body": "A comment that stays"}))
        self.ok(self.ben.put(f"/api/social/posts/{post_id}/like", json={"liked": True}))
        before = self.ok(self.ana.get(f"/api/social/posts/{post_id}"))
        self.assertIsNone(before["edited_at"])
        edit = {"version": before["version"], "body": "  Better words  "}
        after = self.ok(self.ana.put(f"/api/social/posts/{post_id}/body", json=edit))
        self.assertEqual((after["body"], after["version"]), ("Better words", before["version"] + 1))
        self.assertIsNotNone(after["edited_at"])
        for key in ("audience", "people", "media", "likes", "thread", "created_at", "state", "broadened_from"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(self.ok(self.ana.put(f"/api/social/posts/{post_id}/body", json=edit)), after)   # sent again after a lost answer
        seen = self.ok(self.ben.get(f"/api/social/posts/{post_id}"))
        self.assertEqual((seen["body"], seen["edited_at"]), ("Better words", after["edited_at"]))
        stale = self.refused(self.ana.put(f"/api/social/posts/{post_id}/body", json={"version": before["version"], "body": "Words from an old window"}), 409, "stale")
        self.assertEqual(stale["current"]["body"], "Better words")
        # Nobody else: not a follower, not an administrator with a profile, not a guest, not a visit that has ended.
        self.profile(self.admin, "Admin")
        self.guests(True, True)
        for client in (self.ben, self.admin):
            self.refused(client.put(f"/api/social/posts/{post_id}/body", json={"version": after["version"], "body": "Not theirs"}), 404, "social_post_not_found")
        self.assertEqual(self.guest.put(f"/api/social/posts/{post_id}/body", json={"version": after["version"], "body": "Not theirs"}).status_code, 401)
        visit = self.sign_in("/api/auth/login", "ana")
        ended = TestClient(app, cookies=dict(visit.cookies))
        ended.headers["X-CSRF-Token"] = visit.headers["X-CSRF-Token"]
        self.ok(visit.post("/api/auth/logout", json={}))
        self.assertEqual(ended.put(f"/api/social/posts/{post_id}/body", json={"version": after["version"], "body": "From an ended visit"}).status_code, 401)
        self.assertEqual(self.ok(self.ana.get(f"/api/social/posts/{post_id}"))["body"], "Better words")
        # Words may go only where a picture stays; too many are refused; a withdrawn post keeps its words.
        self.assertEqual(self.ok(self.ana.put(f"/api/social/posts/{post_id}/body", json={"version": after["version"], "body": ""}))["body"], "")
        words_only = self.post("public", body="Only words")
        self.refused(self.ana.put(f"/api/social/posts/{words_only['id']}/body", json={"version": 1, "body": " "}), 400, "invalid_request")
        self.refused(self.ana.put(f"/api/social/posts/{words_only['id']}/body", json={"version": 1, "body": "x" * 5001}), 400, "invalid_request")
        self.ok(self.ana.post(f"/api/social/posts/{words_only['id']}/withdraw"))
        self.refused(self.ana.put(f"/api/social/posts/{words_only['id']}/body", json={"version": 2, "body": "Later"}), 409, "social_post_withdrawn")

    def test_a_chosen_post_can_be_made_anew_for_more_chosen_people(self):
        posts = self.world()
        ben_id, cara_id, dan_id = (self.ok(client.get("/api/social/me"))["profile"]["id"] for client in (self.ben, self.cara, self.dan))
        self.ok(self.dan.post(f"/api/social/posts/{posts['selected']}/comments", json={"op_id": new_id(), "body": "Dan was here"}))
        self.ok(self.dan.put(f"/api/social/posts/{posts['selected']}/like", json={"liked": True}))
        self.refused(self.ana.put(f"/api/social/posts/{posts['selected']}/audience", json={"version": 1, "audience": "selected", "people": [dan_id, ben_id]}),
                     409, "audience_broader")   # never in place
        old = self.ok(self.ana.get(f"/api/social/posts/{posts['selected']}"))
        again = self.post("selected", body=old["body"], people=[dan_id, ben_id], broadened_from=posts["selected"], pictures=[{"post_media": old["media"][0]["id"]}])
        self.assertEqual((again["audience"], sorted(person["id"] for person in again["people"]), again["likes"], again["thread"]), ("selected", sorted([dan_id, ben_id]), 0, []))
        self.assertEqual(self.ok(self.ben.get(f"/api/social/posts/{again['id']}"))["thread"], [])
        self.refused(self.ben.get(f"/api/social/posts/{posts['selected']}"), 404, "social_post_not_found")
        for client in (self.cara, self.eve, self.admin):
            self.assertNotEqual(client.get(f"/api/social/posts/{again['id']}").status_code, 200)
        unchanged = self.ok(self.ana.get(f"/api/social/posts/{posts['selected']}"))
        self.assertEqual(([person["id"] for person in unchanged["people"]], unchanged["likes"], len(unchanged["thread"])), ([dan_id], 1, 1))
        self.assertNotIn(cara_id, json.dumps(again))

    # ── following ──
    def test_following_is_asked_for_and_only_counts_once_let_in(self):
        posts = self.world()
        waiting = lambda name: next(item for item in self.ok(self.ana.get("/api/social/follows"))["requests"] if item["person"]["name"] == name)
        cara_request = waiting("Cara")
        self.assertEqual(cara_request["person"]["name"], "Cara")
        self.assertEqual(self.sees(self.cara, posts), {"public"})
        # Cara takes it back; Ana's late approval of that request finds nothing, also after Cara asks again.
        self.assertEqual(self.ok(self.cara.put(f"/api/social/people/{self.ana_id}/follow", json={"following": False})), {"following": "none"})
        self.assertEqual(self.ok(self.cara.put(f"/api/social/people/{self.ana_id}/follow", json={"following": True})), {"following": "pending"})
        self.refused(self.ana.post(f"/api/social/follows/{cara_request['request']}", json={"decision": "approve"}), 404, "social_follow_not_found")
        self.assertEqual(self.sees(self.cara, posts), {"public"})
        # Declined, removed and unfollowed: done once, and the same again changes nothing.
        new_request = waiting("Cara")["request"]
        for _ in range(2):
            self.ok(self.ana.post(f"/api/social/follows/{new_request}", json={"decision": "decline"}))
        ben_request = self.ok(self.ana.get("/api/social/follows"))["followers"][0]["request"]
        for _ in range(2):
            self.ok(self.ana.post(f"/api/social/follows/{ben_request}", json={"decision": "remove"}))
        self.assertEqual(self.sees(self.ben, posts), {"public"})
        for _ in range(2):
            self.assertEqual(self.ok(self.dan.put(f"/api/social/people/{self.ana_id}/follow", json={"following": False})), {"following": "none"})
        self.assertEqual(self.ok(self.ana.get("/api/social/follows")), {"requests": [], "followers": [], "following": []})
        # Nobody can ask to follow somebody they see nothing of.
        self.profile(self.eve, "Eve", "private")
        eve_id = self.ok(self.eve.get("/api/social/me"))["profile"]["id"]
        self.refused(self.ben.put(f"/api/social/people/{eve_id}/follow", json={"following": True}), 404, "social_person_not_found")
        self.refused(self.ben.get(f"/api/social/people/{eve_id}"), 404, "social_person_not_found")
        # Following opens nothing private: not her patterns, not her projects.
        recipe = self.pattern()
        self.assertEqual(self.ben.get(f"/api/recipes/{recipe}").status_code, 404)

    # ── leaving ──
    def test_a_profile_that_is_off_hides_everything_and_deleting_it_removes_it(self):
        posts = self.world()
        self.ok(self.ben.post(f"/api/social/posts/{posts['public']}/comments", json={"op_id": new_id(), "body": "Hi"}))
        self.ok(self.ben.put(f"/api/social/posts/{posts['public']}/like", json={"liked": True}))
        counts = self.ok(self.ana.get("/api/social/me"))["counts"]
        self.assertEqual({key: counts[key] for key in ("posts", "published", "pictures", "followers", "requests")},
                         {"posts": 4, "published": 4, "pictures": 4, "followers": 1, "requests": 2})
        # Ben off: his comment and like are not shown or counted. On again: back.
        self.ok(self.ben.put("/api/social/me/state", json={"state": "off"}))
        seen = self.ok(self.eve.get(f"/api/social/posts/{posts['public']}"))
        self.assertEqual((seen["likes"], seen["comments"], seen["thread"]), (0, 0, []))
        self.ok(self.ben.put("/api/social/me/state", json={"state": "on"}))
        self.assertEqual(self.ok(self.eve.get(f"/api/social/posts/{posts['public']}"))["likes"], 1)
        # Ana off: all of hers is hidden, also her name and picture, and nothing is deleted.
        media = self.ok(self.eve.get(f"/api/social/posts/{posts['public']}"))["media"][0]["id"]
        self.ok(self.ana.put("/api/social/me/state", json={"state": "off"}))
        self.assertEqual(self.sees(self.eve, posts), set())
        self.refused(self.eve.get(f"/api/social/people/{self.ana_id}"), 404, "social_person_not_found")
        self.assertEqual(self.sees(self.ana, posts), {"private", "selected", "followers", "public"})   # hers to see
        self.ok(self.ana.put("/api/social/me/state", json={"state": "on"}))
        self.assertEqual(self.sees(self.eve, posts), {"public"})
        # Deleting: everything social of hers goes, and the files with it. Her pattern stays.
        recipe = self.pattern()
        with database() as conn:
            files = [sha for row in conn.execute("SELECT sha256, thumb_sha256 FROM social_media") for sha in row]
        self.refused(self.ana.post("/api/social/me/delete", json={"id": "x" * 22}), 409, "stale")
        closed = {"id": self.ana_id, "username": "ana", "name": "ana", "preferred_name": None, "bio": "", "visibility": "private", "state": "off", "avatar": None,
                  "own_avatar": False, "avatar_style": "letter", "gravatar": {"enabled": False, "available": False, "offered": False, "status": "needs_address"}}
        left = self.ok(self.ana.post("/api/social/me/delete", json={"id": self.ana_id}))["profile"]
        self.assertEqual({key: value for key, value in left.items() if key != "version"}, closed)
        self.assertEqual(self.ok(self.ana.post("/api/social/me/delete", json={"id": self.ana_id}))["profile"], left)   # the same answer again
        # Leaving is never undone by itself: not by posting, and not by anything else she does.
        self.refused(self.ana.post("/api/social/posts", json={"op_id": new_id(), "audience": "public", "body": "x"}), 409, "social_profile_needed")
        self.refused(self.eve.get(f"/api/social/people/{self.ana_id}"), 404, "social_person_not_found")
        self.assertEqual(self.ok(self.ana.get("/api/social/me"))["profile"], left)
        with database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM social_posts").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM social_follows WHERE author_id=?", (self.ana_user["id"],)).fetchone()[0], 0)
        self.assertFalse(any(revisions.blob_path(sha).exists() for sha in files))
        self.assertEqual(self.ben.get(f"/api/social/media/{media}/full").status_code, 404)
        self.ok(self.ana.get(f"/api/recipes/{recipe}"))
        # Only she brings it back, on purpose: empty, and still private until she says otherwise.
        back = self.ok(self.ana.put("/api/social/me/state", json={"state": "on"}))["profile"]
        self.assertEqual((back["id"], back["state"], back["visibility"], back["name"], back["preferred_name"]), (self.ana_id, "on", "private", "ana", None))
        self.refused(self.eve.get(f"/api/social/people/{self.ana_id}"), 404, "social_person_not_found")   # private, and nothing posted

    def test_an_account_that_is_turned_off_or_deleted_takes_its_posts_along(self):
        posts = self.world()
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at='2026-12-01' WHERE username='ana'")
        self.assertEqual(self.sees(self.eve, posts), set())
        with database(write=True) as conn:
            conn.execute("UPDATE users SET disabled_at=NULL WHERE username='ana'")
        self.assertEqual(self.sees(self.eve, posts), {"public"})
        # Zed comments, likes and posts with a picture, and then his account is deleted: all of it goes, and the file.
        name = f"zed-{new_id()[:6]}"
        zed_id = self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))["id"]
        zed = self.sign_in("/api/auth/login", name)   # and takes part with nothing to set up
        self.ok(zed.post(f"/api/social/posts/{posts['public']}/comments", json={"op_id": new_id(), "body": "Bye"}))
        self.ok(zed.put(f"/api/social/posts/{posts['public']}/like", json={"liked": True}))
        own = self.post("public", client=zed, pictures=[{"upload": self.upload(picture("navy", size=(70, 70)), client=zed)["id"]}])
        with database() as conn:
            files = [sha for row in conn.execute("SELECT sha256, thumb_sha256 FROM social_media WHERE post_id=?", (own["id"],)) for sha in row]
        self.ok(self.admin.put(f"/api/admin/users/{zed_id}", json={"active": False}))
        seen = self.ok(self.eve.get(f"/api/social/posts/{posts['public']}"))
        self.assertEqual((seen["thread"], seen["likes"]), ([], 0))
        self.refused(self.eve.get(f"/api/social/posts/{own['id']}"), 404, "social_post_not_found")
        self.ok(self.admin.delete(f"/api/admin/users/{zed_id}"))
        with database() as conn:
            for table, column in (("social_comments", "author_id"), ("social_likes", "user_id"), ("social_posts", "author_id"), ("social_profiles", "user_id")):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column}=?", (zed_id,)).fetchone()[0], 0, table)
        self.assertFalse(any(revisions.blob_path(sha).exists() for sha in files))

    def test_a_personal_export_has_only_ones_own(self):
        posts = self.world()
        self.ok(self.ben.post(f"/api/social/posts/{posts['public']}/comments", json={"op_id": new_id(), "body": "Ben's private words"}))
        self.ok(self.ana.post(f"/api/social/posts/{posts['public']}/comments", json={"op_id": new_id(), "body": "Ana answers"}))
        self.ok(self.ana.put(f"/api/social/posts/{posts['public']}/like", json={"liked": True}))
        answer = self.ana.get("/api/social/me/export")
        self.assertEqual((answer.status_code, answer.headers["cache-control"]), (200, "no-store"))
        archive = zipfile.ZipFile(io.BytesIO(answer.content))
        data = json.loads(archive.read("social.json"))
        self.assertEqual((data["format"], data["profile"]["name"], len(data["posts"]), data["followers"]), ("stitch-social/1", "Ana Invented", 4, 1))
        self.assertEqual([item["body"] for item in data["comments"]], ["Ana answers"])
        self.assertEqual(data["likes"], [posts["public"]])
        selected = next(post for post in data["posts"] if post["audience"] == "selected")
        self.assertEqual(selected["chosen_people"], 1)
        text = archive.read("social.json").decode()
        self.assertEqual(data["profile"]["username"], self.ana_user["username"])   # her own
        for other in ("Ben's private words", "Dan", "Cara", '"ben"', '"cara"', '"dan"', self.ana_user["id"]):
            self.assertNotIn(other, text)
        self.assertEqual(sorted(name for name in archive.namelist() if name.startswith("media/")), sorted(post["pictures"][0]["file"] for post in data["posts"]))
        eve = json.loads(zipfile.ZipFile(io.BytesIO(self.eve.get("/api/social/me/export").content)).read("social.json"))
        self.assertEqual((eve["profile"]["username"], eve["profile"]["name"], eve["profile"]["preferred_name"], eve["posts"], eve["comments"], eve["likes"]),
                         ("eve", "eve", None, [], [], []))


if __name__ == "__main__":
    unittest.main()
