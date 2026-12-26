"""Guests, registration, requests and invitations, run by test_admission.py in a fresh process with disposable storage.

forged() is the judge of "no member access": it makes sign-ins that the app itself refuses to make, with the rule of
the database taken away, and they are tried in every way on every private route there is.
"""
import json
import logging
import re
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pyotp
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.access import policy, registration
from app.auth import attempts, service
from app.core.database import database
from app.core.paths import DB_PATH
from app.main import app
from project_scenarios import PASSWORD, Household, new_id
from test_stitch_foundation import PUBLIC

MODES = ("invite_only", "approval_required", "open")
RUG, BALL, UNKNOWN = "stitch-studio/sc-mug-rug", "stitch-studio/amigurumi-ball", "stitch-studio/never-was"
FACTS = {"id", "title", "summary", "craft", "language", "attribution", "terms_name", "tested", "difficulty", "terminology",
         "instructions", "remix_of", "cover", "cover_tag", "shared"}   # ST-179: whether a card has a picture, and the day it was added; ST-193: its mark
DETAILS = {"source_name", "source_url", "designer", "difficulty", "materials", "gauge", "hook_sizes", "dimensions", "terminology"}
OFTEN = {"If-None-Match": "*", "If-Modified-Since": "Fri, 01 Jan 2100 00:00:00 GMT"}


def written(title) -> dict:
    return {"title": title, "summary": "A row of shells.", "content": "Row 1: 5 dc in every sixth st.\n", "format": "plain", "craft": "crochet", "language": "en",
            "tested": True, "details": {"difficulty": "easy", "terminology": "us"}, "attribution": "Nora Example", "permission": "She wrote it and allowed it.",
            "terms_name": "Household use", "terms": "Only for this household. Do not sell it."}


class Admission(Household):
    maxDiff = None

    def setUp(self):
        attempts._attempts.clear()
        self.addCleanup(self.tidy)

    def tidy(self):
        with database(write=True) as conn:
            conn.execute("DELETE FROM invitations")
            for (user,) in conn.execute("SELECT id FROM users WHERE username NOT IN ('admin','ana','ben')").fetchall():
                conn.execute("DELETE FROM sessions WHERE user_id=?", (user,))
                conn.execute("DELETE FROM users WHERE id=?", (user,))
            conn.execute("UPDATE access_policy SET allow_guest_browsing=0, community_visible_to_guests=0, registration_mode='invite_only', revision=1, updated_at=''")
            conn.execute("DELETE FROM user_action_log")

    # ── helpers ──
    def policy(self, **changes) -> dict:
        now = self.ok(self.admin.get("/api/admin/access"))
        return self.ok(self.admin.put("/api/admin/access", json={**{key: now[key] for key in now if key != "effective"}, **changes}))

    def join(self, name="kim", client=None, password=PASSWORD, **more):
        return (client or TestClient(app)).post("/api/access/register", json={"username": name, "password": password, **more})

    def look(self, code):
        return TestClient(app).post("/api/access/invitation", json={"invitation": code})

    def enter(self, name, password=PASSWORD):
        return TestClient(app).post("/api/auth/login", json={"username": name, "password": password})

    def id_of(self, name) -> str:
        return self.rows("SELECT id FROM users WHERE username=?", name)[0][0]

    def decide(self, name, decision, seen="pending", admin=None):
        return (admin or self.admin).put(f"/api/admin/users/{self.id_of(name)}/admission", json={"decision": decision, "seen": seen})

    def invite(self, **more) -> dict:
        return self.ok(self.admin.post("/api/admin/invitations", json={"days": 7, **more}))

    def invitations(self) -> dict:
        return {item["id"]: item for item in self.ok(self.admin.get("/api/admin/invitations"))["invitations"]}

    def applicant(self, name="kim", state="pending"):
        mode = self.ok(self.admin.get("/api/admin/access"))["registration_mode"]
        self.policy(registration_mode="approval_required")
        self.assertEqual(self.join(name).status_code, 202)
        if state == "rejected":
            self.ok(self.decide(name, "rejected"))
        self.policy(registration_mode=mode)

    def turned_off(self, name="off"):
        self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of(name)}", json={"active": False}))

    def logged(self, action) -> list[dict]:
        return [json.loads(row[0]) for row in self.rows("SELECT metadata_json FROM user_action_log WHERE action=? ORDER BY created_at", action)]

    def second_admin(self, name="vera"):
        self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD, "is_admin": True}))
        return self.sign_in("/api/auth/login", name)

    def forged(self, user_id: str, challenge=False) -> str:
        """A sign-in that the app would not give."""
        token = new_id()
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            rule = conn.execute("SELECT sql FROM sqlite_master WHERE name='only_members_sign_in'").fetchone()[0]
            conn.execute("DROP TRIGGER only_members_sign_in")
            conn.execute("INSERT INTO sessions (token, user_id, created_date, expires_at, is_challenge) VALUES (?,?,'2026-01-01','2099-01-01T00:00:00',?)", (token, user_id, int(challenge)))
            conn.execute(rule)
        return token

    # ── every combination ──
    def test_every_combination(self):
        """Both switches, the three ways to become a member, and everybody who may ask."""
        self.applicant("pending")
        self.applicant("rejected", "rejected")
        self.turned_off()
        people = {"anonymous": TestClient(app), "member": self.ana, "admin": self.admin}
        for name in ("pending", "rejected", "off"):
            people[name] = TestClient(app, headers={"X-Session-Token": self.forged(self.id_of(name))})
        members, cases = {"member", "admin"}, 0
        private = ("/api/community", f"/api/community/entries/{RUG}", "/api/auth/me", "/api/recipes", "/api/projects", "/api/yarns", "/api/inventory", "/api/shopping")
        for guests in (False, True):
            for community in (False, True):
                for number, mode in enumerate(MODES):
                    shown = self.policy(allow_guest_browsing=guests, community_visible_to_guests=community, registration_mode=mode)
                    self.assertEqual((shown["allow_guest_browsing"], shown["community_visible_to_guests"], shown["effective"]), (guests, community, {"community": guests and community, "mail": False}))
                    self.assertEqual(self.ok(people["anonymous"].get("/api/access")), {"registration_mode": mode, "community": guests and community, "social": guests, "open_signup": False, "recovery": False})
                    for who, client in people.items():
                        with self.subTest(guests=guests, community=community, mode=mode, who=who):
                            for path in ("/api/public/community", f"/api/public/community/entries/{RUG}"):
                                answer = client.get(path, headers=OFTEN)
                                self.assertEqual((answer.status_code, answer.headers["cache-control"]), (200 if guests and community else 403, "no-store"), answer.text[:200])
                            for path in private:
                                self.assertEqual(client.get(path).status_code, 200 if who in members else 401, path)
                            self.assertEqual(client.post("/api/community/adoptions", json={"operation_id": "x", "entry_id": RUG, "version": 1}).status_code, 400 if who in members else 401)
                            self.assertEqual(client.get("/api/admin/access").status_code, {"admin": 200, "member": 403}.get(who, 401))
                            cases += 1
                    attempts._attempts.clear()
                    for name, code in (("pending", "account_pending"), ("rejected", "account_rejected"), ("off", "account_disabled")):
                        self.refused(self.enter(name), 403, code)
                    name = f"new-{guests}-{community}-{number}"
                    answer = self.join(name)
                    self.assertEqual(answer.status_code, {"invite_only": 403, "approval_required": 202, "open": 409}[mode], answer.text)
                    self.assertEqual(self.rows("SELECT admission, is_admin FROM users WHERE username=?", name),
                                     [("pending", 0)] if mode == "approval_required" else [])   # open begins with a mailbox, see mail_scenarios.py
        self.assertEqual(cases, 4 * 3 * 6)

    # ── the settings ──
    def test_everything_is_closed_until_an_administrator_opens_it(self):
        closed = {"allow_guest_browsing": False, "community_visible_to_guests": False, "registration_mode": "invite_only", "revision": 1}
        self.assertEqual(self.ok(self.admin.get("/api/admin/access")), {**closed, "effective": {"community": False, "mail": False}})
        self.assertEqual(self.ok(TestClient(app).get("/api/access")), {"registration_mode": "invite_only", "community": False, "social": False, "open_signup": False, "recovery": False})
        self.refused(self.join(), 403, "registration_closed")
        self.refused(TestClient(app).get("/api/public/community"), 403, "community_not_public")

    def test_settings_are_changed_by_administrators_only_and_never_over_a_newer_change(self):
        wanted = {"revision": 1, "allow_guest_browsing": True, "community_visible_to_guests": True, "registration_mode": "open"}
        for client, status in ((TestClient(app), 401), (self.ana, 403)):
            self.assertEqual(client.put("/api/admin/access", json=wanted).status_code, status)
            self.assertEqual(client.get("/api/admin/access").status_code, status)
        for wrong in ({"revision": 0}, {"revision": True}, {"registration_mode": "closed"}, {"registration_mode": None}, {"allow_guest_browsing": 1}, {"is_admin": True}):
            self.refused(self.admin.put("/api/admin/access", json={**wanted, **wrong}), 400, "invalid_request")
        for _ in range(2):   # sent again after a lost answer
            self.assertEqual(self.ok(self.admin.put("/api/admin/access", json=wanted))["revision"], 2)
        detail = self.refused(self.admin.put("/api/admin/access", json={**wanted, "registration_mode": "invite_only"}), 409, "policy_stale")
        self.assertEqual((detail["current"]["registration_mode"], detail["current"]["revision"]), ("open", 2))
        done = [item for item in self.logged("policy_changed") if item["outcome"] == "done"]
        self.assertEqual(done, [{"outcome": "done", "changed": {"allow_guest_browsing": {"before": False, "now": True}, "community_visible_to_guests": {"before": False, "now": True},
                                                                "registration_mode": {"before": "invite_only", "now": "open"}}}])
        self.assertIn("policy_changed", self.admin.get("/api/admin/user-actions").text)

    def test_two_administrators_change_the_settings_at_the_same_time(self):
        vera = self.second_admin()

        def ask(number):
            client, mode = ((self.admin, "open"), (vera, "approval_required"))[number]
            return client.put("/api/admin/access", json={"revision": 1, "allow_guest_browsing": False, "community_visible_to_guests": False, "registration_mode": mode}).status_code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(ask, range(2))), [200, 409])
        self.assertEqual(self.rows("SELECT revision FROM access_policy"), [(2,)])

    def test_the_right_to_decide_is_looked_at_again_in_the_transaction(self):
        """The route has let the request in. Before its transaction begins, the administrator loses the right."""
        vera = self.second_admin()
        late = {**self.ok(vera.get("/api/auth/me")), "is_admin": 1}
        self.applicant("kim")
        invitation = self.invite()["id"]
        self.ok(self.admin.put(f"/api/admin/users/{late['id']}", json={"is_admin": False}))
        for work in (lambda: policy.change({"revision": 1, "allow_guest_browsing": True, "community_visible_to_guests": True, "registration_mode": "open"}, late),
                     lambda: registration.invite({"days": 1}, late), lambda: registration.withdraw(invitation, late),
                     lambda: registration.decide(self.id_of("kim"), {"decision": "active", "seen": "pending"}, late)):
            with self.assertRaises(HTTPException) as refused:
                work()
            self.assertEqual(refused.exception.detail["code"], "not_administrator")
        self.assertEqual(self.rows("SELECT admission FROM users WHERE username='kim'"), [("pending",)])
        self.assertEqual(self.rows("SELECT registration_mode FROM access_policy"), [("invite_only",)])
        self.assertEqual(self.rows("SELECT closed_at FROM invitations"), [(None,)])

    def test_changing_the_settings_changes_no_account(self):
        self.applicant("kim")
        self.applicant("lou", "rejected")
        state = lambda: (self.rows("SELECT * FROM users ORDER BY id"), self.rows("SELECT token FROM sessions ORDER BY token"))
        before = state()
        for mode in (*MODES, *reversed(MODES)):
            for guests in (True, False):
                self.policy(allow_guest_browsing=guests, community_visible_to_guests=guests, registration_mode=mode)
                self.ok(self.ana.get("/api/auth/me"))
                self.refused(self.enter("kim"), 403, "account_pending")
                self.refused(self.enter("lou"), 403, "account_rejected")
                self.assertEqual(state(), before)

    # ── guests ──
    def test_guests_read_the_offered_patterns_and_nothing_else_about_them(self):
        self.policy(allow_guest_browsing=True, community_visible_to_guests=True)
        guest, manage = TestClient(app), "/api/admin/community"
        draft = self.ok(self.admin.post(manage, json={"key": new_id(), **written("Hidden draft")}))
        listed = self.ok(guest.get("/api/public/community"))
        self.assertEqual(set(listed), {"entries"})
        self.assertGreater(len(listed["entries"]), 5)
        self.assertEqual([set(item) for item in listed["entries"]], [FACTS] * len(listed["entries"]))
        members = self.ok(self.ana.get("/api/community"))["entries"]
        self.assertEqual(listed["entries"], [{name: value for name, value in item.items() if name in FACTS} for item in members])
        self.assertNotIn("Hidden draft", json.dumps(listed))
        full = self.ok(guest.get(f"/api/public/community/entries/{RUG}"))
        self.assertEqual((set(full), set(full["details"])), (FACTS | {"content", "format", "permission", "terms", "details", "lineage", "files", "allows", "native"}, DETAILS))

        missing = guest.get(f"/api/public/community/entries/{UNKNOWN}")
        self.assertEqual((missing.status_code, missing.json()["detail"]["code"]), (404, "community_not_found"))

        def ordinary(entry):
            answer = guest.get(f"/api/public/community/entries/{entry}")
            self.assertEqual((answer.status_code, answer.content, dict(answer.headers)), (404, missing.content, dict(missing.headers)), entry)

        def current():
            return self.ok(self.admin.get(f"{manage}/entries/{draft['id']}"))["revision"]
        ordinary(draft["id"])
        # Published, changed without publishing, and taken back.
        self.ok(self.admin.put(f"{manage}/state/{draft['id']}", json={"revision": draft["revision"], "action": "publish", "version": 1}))
        now = self.ok(guest.get(f"/api/public/community/entries/{draft['id']}"))
        self.assertEqual(now["title"], "Hidden draft")
        self.assertNotIn("admin", json.dumps(now))   # who wrote it is between the administrators
        self.ok(self.admin.put(f"{manage}/entries/{draft['id']}", json={"revision": current(), **written("Not yet")}))
        self.assertEqual(self.ok(guest.get(f"/api/public/community/entries/{draft['id']}")), now)
        self.ok(self.admin.put(f"{manage}/state/{draft['id']}", json={"revision": current(), "action": "archive"}))
        ordinary(draft["id"])
        self.assertEqual(self.ok(guest.get("/api/public/community")), listed)

    def test_withdrawn_is_gone_with_the_next_request(self):
        self.policy(allow_guest_browsing=True, community_visible_to_guests=True)
        guest = TestClient(app)
        first = guest.get(f"/api/public/community/entries/{RUG}")
        self.assertEqual(first.status_code, 200)
        self.assertFalse({"etag", "last-modified", "expires"} & set(first.headers))
        for guests, community in ((False, True), (True, False), (False, False)):
            self.policy(allow_guest_browsing=guests, community_visible_to_guests=community)
            answers = [guest.get(path, headers=OFTEN) for path in ("/api/public/community", *(f"/api/public/community/entries/{entry}" for entry in (RUG, UNKNOWN)))]
            self.assertEqual({(answer.status_code, answer.content) for answer in answers}, {(403, answers[0].content)})   # nobody learns which ones there are
        self.assertGreater(len(self.ok(self.ana.get("/api/community"))["entries"]), 5)   # members keep the catalog

    def test_a_guest_is_the_same_whoever_is_signed_in(self):
        self.policy(allow_guest_browsing=True, community_visible_to_guests=True)
        recipe = self.ok(self.ana.post("/api/community/adoptions", json={"operation_id": new_id(), "entry_id": BALL, "version": 1}))["recipe_id"]
        self.addCleanup(lambda: self.ana.delete(f"/api/recipes/{recipe}"))
        for path in ("/api/public/community", f"/api/public/community/entries/{BALL}"):
            plain = TestClient(app).get(path)
            self.assertNotIn(recipe, plain.text)
            for client in (self.ana, self.admin, TestClient(app, headers={"X-Session-Token": "nobody"})):
                answer = client.get(path)
                self.assertEqual((answer.status_code, answer.content, "set-cookie" in answer.headers), (200, plain.content, False))
            for method in ("POST", "PUT", "DELETE", "PATCH"):
                self.assertEqual(TestClient(app).request(method, path, json={}).status_code, 405)

    # ── registering ──
    def test_nobody_asks_for_more_than_an_ordinary_account(self):
        self.policy(registration_mode="approval_required")
        for more in ({"is_admin": True}, {"role": "admin"}, {"admission": "active"}, {"owner_id": "x"}, {"id": self.ana_user["id"]}, {"email": "a@example.invalid"}, {"temporary_until": None},
                     {"invitation": ""}, {"invitation": " "}, {"invitation": 5}, {"language": "x" * 11}, {"language": "<b>"}):
            self.refused(self.join(**more), 400, "invalid_request")
        for name in ("", " ", "a" * 81, "a\nb", None):
            self.refused(self.join(name), 400, "username_invalid")
        for password, code in (("elevenchars", "password_too_short"), ("a" * 73, "password_too_long"), (None, "password_too_short")):
            self.refused(self.join(password=password), 400, code)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM users"), [(3,)])
        client, made = TestClient(app), self.invite()
        answer = self.ok(self.join("  kim ", client, language="de", invitation=made["invitation"]))
        self.assertEqual((answer["user"]["username"], answer["user"]["is_admin"], answer["user"]["language"]), ("kim", False, "de"))
        self.assertNotIn("applicants_waiting", answer["user"])
        self.assertEqual(self.ok(client.get("/api/auth/me"))["username"], "kim")
        self.assertEqual(client.get("/api/admin/users").status_code, 403)
        self.assertEqual(self.logged("account_registered"), [{"target_id": self.id_of("kim"), "target": "kim", "outcome": "active", "invitation": made["id"]}])

    def test_a_name_that_looks_taken_is_taken(self):
        self.policy(registration_mode="approval_required")
        for name in ("ana", "ANA", "Ａna", " Admin "):
            self.refused(self.join(name), 400, "username_taken")
        self.refused(self.admin.post("/api/admin/invitations", json={"days": 1, "username": "Ana"}), 400, "username_taken")

    def test_one_name_is_given_once(self):
        self.policy(registration_mode="approval_required")
        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(lambda _: self.join("kim").status_code, range(6)))
        self.assertEqual(sorted(answers), [202] + [400] * 5)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM users WHERE username='kim'"), [(1,)])

    def test_the_way_in_is_looked_at_again_when_the_account_is_made(self):
        """The mode or the invitation changes while the password is being hashed."""
        real = registration.new_password_hash
        self.addCleanup(setattr, registration, "new_password_hash", real)

        def meanwhile(work):
            def slow(password):
                work()
                return real(password)
            registration.new_password_hash = slow
        self.policy(registration_mode="approval_required")
        meanwhile(lambda: self.policy(registration_mode="open"))
        self.refused(self.join("kim"), 409, "email_proof_needed")
        self.policy(registration_mode="approval_required")
        meanwhile(lambda: self.policy(registration_mode="invite_only"))
        self.refused(self.join("lou"), 403, "registration_closed")
        made = self.invite()
        meanwhile(lambda: self.ok(self.admin.delete(f"/api/admin/invitations/{made['id']}")))
        self.refused(self.join("lou", invitation=made["invitation"]), 403, "invitation_invalid")
        self.assertEqual(self.rows("SELECT username, admission FROM users WHERE username IN ('kim', 'lou')"), [])

    def test_accounts_cannot_be_made_by_the_hundred(self):
        self.policy(registration_mode="approval_required")
        self.assertEqual([self.join(f"kim-{number}").status_code for number in range(12)], [202] * 10 + [429] * 2)
        self.ok(self.enter("ana"))   # that did not lock anybody out
        attempts._attempts.clear()
        self.assertEqual([self.look(f"guess {number}").status_code for number in range(12)], [403] * 10 + [429] * 2)
        attempts._attempts.clear()
        for _ in range(15):   # a workshop of people with invitations behind one address
            self.ok(self.look(self.invite()["invitation"]))

    def test_the_list_of_requests_has_an_end(self):
        self.addCleanup(setattr, registration, "MOST_WAITING", registration.MOST_WAITING)
        registration.MOST_WAITING = 2
        self.applicant("kim")
        self.applicant("lou")
        self.policy(registration_mode="approval_required")
        self.refused(self.join("max"), 409, "registration_full")
        self.ok(self.decide("kim", "rejected"))
        self.assertEqual(self.join("max").status_code, 202)

    # ── requests ──
    def test_a_request_is_no_sign_in(self):
        self.policy(registration_mode="approval_required")
        client = TestClient(app)
        answer = self.join("kim", client)
        self.assertEqual((answer.status_code, answer.json(), "set-cookie" in answer.headers, dict(client.cookies)), (202, {"state": "pending"}, False, {}))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions WHERE user_id=?", self.id_of("kim")), [(0,)])
        for name, password in (("kim", "wrong password here"), ("nobody here", PASSWORD)):   # how it stands is told after the right password only
            self.refused(self.enter(name, password), 401, "wrong_sign_in")
        for _ in range(15):   # as often as they like
            self.assertEqual(set(self.refused(self.enter("kim"), 403, "account_pending")), {"code", "message"})
        self.ok(self.decide("kim", "rejected"))
        self.refused(self.enter("kim"), 403, "account_rejected")
        self.ok(self.decide("kim", "active", "rejected"))   # somebody changed their mind
        self.assertEqual(self.ok(self.enter("kim"))["user"]["is_admin"], False)

    def test_no_credential_of_somebody_who_was_not_let_in_works(self):
        self.applicant("kim")
        self.applicant("lou", "rejected")
        self.turned_off()
        self.policy(allow_guest_browsing=True, community_visible_to_guests=True, registration_mode="open")
        secret = pyotp.random_base32()
        private = [(method, re.sub(r"\{[^}]+\}", "x", route.path)) for route in app.routes if isinstance(route, APIRoute) for method in sorted(route.methods)
                   if (method, route.path) not in PUBLIC]
        self.assertGreater(len(private), 120)
        for name, code in (("kim", "account_pending"), ("lou", "account_rejected"), ("off", "account_disabled")):
            user = self.id_of(name)
            token = self.forged(user)
            ways = (TestClient(app, headers={"X-Session-Token": token}), TestClient(app), TestClient(app, cookies={"knitting_session": token, "knitting_csrf": "c"}, headers={"X-CSRF-Token": "c"}))
            for method, path in private:
                for number, client in enumerate(ways):
                    answer = client.request(method, path, params={"token": token} if number == 1 else None)
                    self.assertEqual(answer.status_code, 401, f"{name}: {method} {path} {number}: {answer.text[:200]}")
            # The second step of a sign-in, too.
            with closing(sqlite3.connect(DB_PATH)) as conn, conn:
                conn.execute("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE id=?", (secret, user))
            answer = TestClient(app).post("/api/auth/2fa/challenge", json={"challenge_token": self.forged(user, True), "code": pyotp.TOTP(secret).now()})
            self.refused(answer, 401, "challenge_expired")
            self.refused(self.enter(name), 403, code)
        # The same kind of token works for a member. Otherwise a server that refuses everybody would pass.
        self.ok(TestClient(app, headers={"X-Session-Token": self.forged(self.ana_user["id"])}).get("/api/auth/me"))

    def test_the_password_is_not_changed_for_somebody_who_was_not_let_in(self):
        self.applicant("kim")
        with database() as conn:
            row = dict(conn.execute("SELECT * FROM users WHERE username='kim'").fetchone())
        request = type("Request", (), {"headers": {}, "client": None, "cookies": {}})()
        with self.assertRaises(HTTPException) as refused:
            service.change_password({"old_password": PASSWORD, "new_password": "another-disposable-password"}, request, row)
        self.assertEqual(refused.exception.detail["code"], "session_ended")

    def test_an_account_that_waits_is_decided_about_and_nothing_else(self):
        self.applicant("kim")
        user = f"/api/admin/users/{self.id_of('kim')}"
        for path, body in (("", {"is_admin": True}), ("", {"active": False}), ("", {"active": True}), ("/reset-password", {}), ("/email", {"email": "k@example.invalid"})):
            self.refused(self.admin.put(user + path, json=body), 409, "not_admitted")
        self.refused(self.admin.delete(f"/api/admin/2fa/{self.id_of('kim')}"), 409, "not_admitted")
        self.assertEqual(self.ok(self.admin.get("/api/auth/me"))["applicants_waiting"], 1)
        self.assertEqual({item["username"]: item["admission"] for item in self.ok(self.admin.get("/api/admin/users"))}, {"admin": "active", "ana": "active", "ben": "active", "kim": "pending"})
        self.assertNotIn("applicants_waiting", self.ana.get("/api/auth/me").json())
        self.assertEqual(self.ana.get("/api/admin/users").status_code, 403)
        self.assertEqual(self.ana.put(f"{user}/admission", json={"decision": "active", "seen": "pending"}).status_code, 403)
        for body in ({}, {"decision": "active"}, {"decision": "pending", "seen": "pending"}, {"decision": "active", "seen": "active"}, {"decision": "active", "seen": "pending", "is_admin": True}):
            self.refused(self.admin.put(f"{user}/admission", json=body), 400, "invalid_request")
        self.refused(self.admin.put("/api/admin/users/nobody/admission", json={"decision": "active", "seen": "pending"}), 404, "user_not_found")
        self.ok(self.admin.delete(user))   # a request can be removed without turning it off first
        self.refused(self.enter("kim"), 401, "wrong_sign_in")

    def test_two_administrators_decide_once(self):
        vera = self.second_admin()
        self.applicant("kim")
        self.ok(self.decide("kim", "rejected", admin=vera))
        self.refused(self.decide("kim", "active"), 409, "admission_stale")    # this one has not seen that it was declined
        self.ok(self.decide("kim", "rejected"))                               # and this one thought the same
        self.ok(self.decide("kim", "active", "rejected"))
        self.ok(self.decide("kim", "active"))
        self.refused(self.decide("kim", "rejected"), 409, "already_member")   # a member is turned off instead
        self.assertEqual([[item["outcome"] for item in self.logged(action)] for action in ("account_admitted", "account_declined")], [["refused", "done"], ["done", "refused"]])
        for number in range(4):
            name = f"race-{number}"
            attempts._attempts.clear()
            self.applicant(name)
            with ThreadPoolExecutor(2) as pool:
                answers = list(pool.map(lambda pair: self.decide(name, pair[1], admin=pair[0]).status_code, ((self.admin, "active"), (vera, "rejected"))))
            self.assertEqual(sorted(answers), [200, 409])
            self.assertEqual(self.rows("SELECT admission FROM users WHERE username=?", name), [("active" if answers[0] == 200 else "rejected",)])

    # ── invitations ──
    def test_an_invitation_lets_one_person_in_whatever_the_mode(self):
        for mode in MODES:
            self.policy(registration_mode="invite_only")
            made = self.invite()
            self.policy(registration_mode=mode)   # changing the way in for others does not take back what was promised
            for _ in range(2):   # looking does not use it up
                self.assertEqual(self.ok(self.look(made["invitation"])), {"username": "", "expires_at": made["expires_at"]})
            client, name = TestClient(app), f"by-{mode}"
            self.assertEqual(self.ok(self.join(name, client, invitation=f" {made['invitation']}\n"))["user"]["is_admin"], False)
            self.ok(client.get("/api/auth/me"))
            self.refused(self.join("second", invitation=made["invitation"]), 403, "invitation_invalid")
            self.refused(self.look(made["invitation"]), 403, "invitation_invalid")
            self.ok(self.enter(name))   # whoever did not get the answer signs in
            listed = self.invitations()[made["id"]]
            self.assertEqual((listed["state"], listed["used_by"], listed["created_by"]), ("used", name, "admin"))
            self.refused(self.admin.delete(f"/api/admin/invitations/{made['id']}"), 409, "invitation_used")

    def test_one_invitation_for_many_at_once(self):
        made = self.invite()
        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(lambda number: self.join(f"many-{number}", invitation=made["invitation"]).status_code, range(8)))
        self.assertEqual(sorted(answers), [200] + [403] * 7)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM users WHERE username LIKE 'many-%'"), [(1,)])

    def test_an_invitation_for_one_name(self):
        made = self.invite(username="kim")
        self.assertEqual(self.ok(self.look(made["invitation"]))["username"], "kim")
        for name in ("lou", "Kim"):
            self.refused(self.join(name, invitation=made["invitation"]), 409, "invitation_other_name")
        self.refused(self.join("kim", password="short", invitation=made["invitation"]), 400, "password_too_short")   # none of these used it up
        self.ok(self.join("kim", invitation=made["invitation"]))

    def test_what_ends_an_invitation(self):
        expired, withdrawn, kept = self.invite(), self.invite(), self.invite()
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute("UPDATE invitations SET expires_at='2026-01-01T00:00:00' WHERE id=?", (expired["id"],))
        for _ in range(2):   # and again after a lost answer
            self.assertEqual(self.ok(self.admin.delete(f"/api/admin/invitations/{withdrawn['id']}"))["state"], "withdrawn")
        self.refused(self.admin.delete("/api/admin/invitations/nothing"), 404, "invitation_not_found")
        texts = {self.join("kim", invitation=code).text for code in (expired["invitation"], withdrawn["invitation"], "never made")}
        self.assertEqual(len(texts), 1, texts)   # which of these it was is nobody's business
        self.assertEqual({key: item["state"] for key, item in self.invitations().items()}, {expired["id"]: "expired", withdrawn["id"]: "withdrawn", kept["id"]: "open"})
        for name, change in (("vera", {"is_admin": False}), ("vito", {"active": False})):   # the word of an administrator does not outlast the right to give it
            code = self.ok(self.second_admin(name).post("/api/admin/invitations", json={"days": 1}))["invitation"]
            self.ok(self.admin.put(f"/api/admin/users/{self.id_of(name)}", json=change))
            self.refused(self.join("kim", invitation=code), 403, "invitation_invalid")
        self.ok(self.join("kim", invitation=kept["invitation"]))

    def test_who_makes_invitations_and_how_many(self):
        for client, status in ((TestClient(app), 401), (self.ana, 403)):
            self.assertEqual(client.post("/api/admin/invitations", json={"days": 1}).status_code, status)
            self.assertEqual(client.get("/api/admin/invitations").status_code, status)
        for body in ({}, {"days": 0}, {"days": 31}, {"days": True}, {"days": 1, "is_admin": True}, {"days": 1, "username": 5}):
            self.refused(self.admin.post("/api/admin/invitations", json=body), 400, "invalid_request")
        self.addCleanup(setattr, registration, "MOST_INVITATIONS", registration.MOST_INVITATIONS)
        registration.MOST_INVITATIONS = 2
        first = self.invite()
        self.invite()
        self.refused(self.admin.post("/api/admin/invitations", json={"days": 1}), 409, "invitations_full")
        self.ok(self.admin.delete(f"/api/admin/invitations/{first['id']}"))
        self.invite()

    def test_the_code_is_told_once_and_written_down_nowhere(self):
        heard, handler = [], logging.Handler()
        handler.emit = lambda record: heard.append(record.getMessage())
        loggers = [logging.getLogger(), *(item for item in logging.root.manager.loggerDict.values() if isinstance(item, logging.Logger))]
        for logger in loggers:
            logger.addHandler(handler)
            self.addCleanup(logger.removeHandler, handler)
        made = self.invite(username="kim")
        with closing(sqlite3.connect(DB_PATH)) as conn:   # while it could still be used
            self.assertNotIn(made["invitation"], "\n".join(conn.iterdump()))
        self.refused(self.join("lou", invitation=made["invitation"]), 409, "invitation_other_name")
        self.ok(self.join("kim", invitation=made["invitation"]))
        self.assertTrue(any("AUTH_FAIL" in line and "registration_refused" in line for line in heard), heard)
        for path in ("/api/admin/invitations", "/api/admin/user-actions", "/api/admin/logs", "/api/admin/users"):
            answer = self.admin.get(path)
            self.assertEqual(answer.status_code, 200, path)
            self.assertNotIn(made["invitation"], answer.text, path)
            self.assertNotIn("grant", answer.text, path)
        with closing(sqlite3.connect(DB_PATH)) as conn:
            everything = "\n".join(conn.iterdump())
        for secret in (made["invitation"], PASSWORD):
            self.assertNotIn(secret, everything)
            self.assertNotIn(secret, "\n".join(heard))
        self.assertEqual(self.rows("SELECT grant_sha256 FROM invitations"), [(None,)])

    # ── the database itself ──
    def test_the_rules_hold_without_the_app(self):
        self.applicant("kim")
        kim, ana = self.id_of("kim"), self.ana_user["id"]
        self.invite()
        wrong = (("INSERT INTO sessions (token, user_id, created_date, expires_at) VALUES ('t', ?, '', '2099')", kim), ("UPDATE users SET is_admin=1 WHERE id=?", kim),
                 ("UPDATE users SET admission='pending' WHERE id=?", ana), ("UPDATE users SET admission='rejected' WHERE id=?", ana), ("UPDATE users SET admission='member' WHERE id=?", kim),
                 ("INSERT INTO users (id, username, username_key, password_hash, is_admin, created_date, admission) VALUES (?, 'x', 'x', '', 1, '', 'pending')", "x"),
                 ("INSERT INTO access_policy (id) VALUES (?)", 2), ("UPDATE access_policy SET registration_mode=?", "closed"), ("UPDATE access_policy SET allow_guest_browsing=?", 2),
                 ("UPDATE invitations SET closed_at=?", "2026"), ("UPDATE invitations SET used_by=?", ana))
        for statement, value in wrong:
            with closing(sqlite3.connect(DB_PATH)) as conn, self.assertRaises(sqlite3.IntegrityError, msg=statement):
                conn.execute(statement, (value,))
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            conn.execute("UPDATE invitations SET grant_sha256=NULL, closed_at='2026', closed_as='withdrawn'")
        for statement in ("UPDATE invitations SET grant_sha256='x', closed_at=NULL, closed_as=NULL", "UPDATE invitations SET expires_at='2099'"):
            with closing(sqlite3.connect(DB_PATH)) as conn, self.assertRaisesRegex(sqlite3.IntegrityError, "stays closed"):
                conn.execute(statement)


if __name__ == "__main__":
    unittest.main()
