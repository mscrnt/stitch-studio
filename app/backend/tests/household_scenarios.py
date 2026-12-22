"""Accounts, sign-ins and limits, run by test_household.py in a fresh process with disposable storage."""
import io
import ipaddress
import json
import os
import re
import threading
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest import mock

import bcrypt
import pyotp
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.auth import attempts, passwords, service as auth
from app.core import assets, foundation, limits
from app.core.database import database
from app.core.paths import DATA_DIR, DATA_ROOT, DB_PATH, LOG_DIR, YARN_DIR
from app.inventory import pictures
from app.main import app
from project_scenarios import PASSWORD, Household, new_id, picture
from test_stitch_foundation import tiny_pdf

NEW = "another-long-password"


class HouseholdScenarios(Household):
    def setUp(self):
        attempts._attempts.clear()

    # ── helpers ──
    def member(self, name=None, **more):
        """A new account and, unless it has a temporary password, a signed-in client."""
        name = name or f"member-{new_id()[:8]}"
        made = self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD, **more}))
        return made, self.enter(name)

    def enter(self, name, password=PASSWORD):
        client = TestClient(app)
        self.ok(client.post("/api/auth/login", json={"username": name, "password": password}))
        client.headers["X-CSRF-Token"] = client.cookies["knitting_csrf"]
        return client

    def login(self, name, password):
        return TestClient(app).post("/api/auth/login", json={"username": name, "password": password})

    def change(self, sql, *params):
        with database(write=True) as conn:
            return conn.execute(sql, params).rowcount

    def audit(self, target, action=None):
        rows = [(row[0], row[1], json.loads(row[2])) for row in self.rows("SELECT username, action, metadata_json FROM user_action_log ORDER BY rowid")]
        return [(who, what, data["outcome"], data.get("reason", "")) for who, what, data in rows if data.get("target_id") == target and (not action or what == action)]

    # ── the rule for new passwords ──
    WRONG = {"password_too_short": ["", "elevenchars", "é" * 11, None, 123456789012, ["a" * 20]], "password_too_long": ["a" * 73, "🧶" * 19, "é" * 37],
             "password_invalid": ["twelve\nletters", "twelve\0letters"]}

    def test_one_rule_for_every_new_password(self):
        _, client = self.member()
        for code, values in self.WRONG.items():
            for value in values:
                if value is not None:   # without a password the server makes a temporary one
                    self.refused(self.admin.post("/api/admin/users", json={"username": "never", "password": value}), 400, code)
                attempts._attempts.clear()
                self.refused(client.put("/api/auth/change-password", json={"old_password": PASSWORD, "new_password": value}), 400, code)
        self.assertEqual(self.rows("SELECT 1 FROM users WHERE username='never'"), [])
        for value in ("a" * 12, "a" * 72, "🧶" * 18, "käse und wolle 12"):
            made = self.ok(self.admin.post("/api/admin/users", json={"username": f"ok-{new_id()[:8]}", "password": value}))
            self.assertEqual(self.login(made["username"], value).status_code, 200)
            self.assertEqual(self.login(made["username"], value[:-1]).status_code, 401)
        for name in ("", " ", "a" * 81, "a\nb", 7, None):
            self.assertEqual(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}).status_code, 400, name)
        self.refused(self.admin.post("/api/admin/users", json={"username": "ana", "password": PASSWORD}), 400, "username_taken")

    def test_a_password_from_before_the_rule_works_until_it_is_changed(self):
        for old in ("old1", "x" * 90):
            made, _ = self.member()
            self.change("UPDATE users SET password_hash=? WHERE id=?", bcrypt.hashpw(old.encode()[:72], bcrypt.gensalt(4)).decode(), made["id"])
            client = self.enter(made["username"], old)
            self.assertFalse(self.ok(client.get("/api/auth/me"))["must_change_password"])
            self.refused(client.put("/api/auth/change-password", json={"old_password": old, "new_password": "old2"}), 400, "password_too_short")
            self.ok(client.put("/api/auth/change-password", json={"old_password": old, "new_password": NEW}))

    # ── temporary passwords ──
    def test_a_temporary_password_opens_nothing_but_the_change(self):
        ready = self.pattern(("p.png", picture("red"), "image/png"))
        made = self.ok(self.admin.post("/api/admin/users", json={"username": f"temp-{new_id()[:8]}"}))
        temporary = made["temporary_password"]
        self.assertGreaterEqual(len(temporary), 16)
        self.assertNotIn("temporary_password", json.dumps(self.ok(self.admin.get("/api/admin/users"))))
        client = self.enter(made["username"], temporary)
        token = client.cookies["knitting_session"]
        self.assertTrue(self.ok(client.get("/api/auth/me"))["must_change_password"])

        # Every route there is, also the ones for pictures that take the sign-in from the address.
        open_to_all = {re.sub(r"\{[^}]+\}", "x", route.path) for route in app.routes if isinstance(route, APIRoute) and (
            TestClient(app).request(sorted(route.methods)[0], re.sub(r"\{[^}]+\}", "x", route.path)).status_code != 401)}
        checked = 0
        for route in app.routes:
            path = re.sub(r"\{[^}]+\}", "x", getattr(route, "path", ""))
            if isinstance(route, APIRoute) and path not in open_to_all | auth.WHILE_PASSWORD_IS_TEMPORARY:
                for method in route.methods:
                    answer = client.request(method, path)
                    self.assertEqual((answer.status_code, (answer.json().get("detail") or {}).get("code") if answer.status_code == 403 else None), (403, "password_change_required"), f"{method} {path}")
                    checked += 1
        self.assertGreater(checked, 100)
        plain = TestClient(app)
        for address in (f"/api/recipes/{ready}/thumbnail", f"/api/recipes/{ready}/images/p.png"):
            self.assertEqual(plain.get(address, params={"token": token}).status_code, 403, address)
            self.assertEqual(plain.get(address, params={"token": self.ana.cookies["knitting_session"]}).status_code, 200, address)

        self.refused(client.put("/api/auth/change-password", json={"old_password": "wrong", "new_password": NEW}), 400, "wrong_password")
        self.refused(client.put("/api/auth/change-password", json={"old_password": temporary, "new_password": temporary}), 400, "password_same")
        answer = self.ok(client.put("/api/auth/change-password", json={"old_password": temporary, "new_password": NEW}))
        self.assertFalse(answer["user"]["must_change_password"])
        self.assertNotEqual(answer["token"], token)
        self.ok(client.get("/api/projects"))   # goes on without signing in again
        self.assertEqual(plain.get("/api/auth/me", headers={"X-Session-Token": token}).status_code, 401)
        self.assertEqual(self.login(made["username"], temporary).status_code, 401)
        self.assertEqual(self.login(made["username"], NEW).status_code, 200)

    def test_a_reset_replaces_everything_before_it(self):
        made, client = self.member()
        second = self.enter(made["username"])
        project = self.project(self.pattern(client=client), client)
        self.ok(self.count(project["id"], delta=3, client=client))
        first = self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))["temporary_password"]
        for old in (client, second):
            self.assertEqual(old.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.count(project["id"], client=client).status_code, 401)
        self.assertEqual(self.login(made["username"], PASSWORD).status_code, 401)
        waiting = self.enter(made["username"], first)
        newer = self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))["temporary_password"]
        self.assertEqual(waiting.put("/api/auth/change-password", json={"old_password": first, "new_password": NEW}).status_code, 401)
        self.assertEqual(self.login(made["username"], first).status_code, 401)
        late = self.enter(made["username"], newer)
        self.change("UPDATE users SET temporary_until=? WHERE id=?", (datetime.utcnow() - timedelta(minutes=1)).isoformat(), made["id"])
        self.refused(self.login(made["username"], newer), 403, "temporary_password_expired")
        self.refused(late.put("/api/auth/change-password", json={"old_password": newer, "new_password": NEW}), 401, "session_ended")
        last = self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))["temporary_password"]
        client = self.enter(made["username"], last)
        self.ok(client.put("/api/auth/change-password", json={"old_password": last, "new_password": NEW}))
        self.assertEqual(self.values(self.ok(client.get(f"/api/projects/{project['id']}"))["counters"])["row"], 3)   # exactly where it was
        self.assertEqual(self.admin.put(f"/api/admin/users/{made['id']}/reset-password", json={"password": "chosen-by-the-admin"}).status_code, 400)

    def test_changing_the_password_ends_all_other_sign_ins(self):
        made, client = self.member()
        other = self.enter(made["username"])
        self.change("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE id=?", pyotp.random_base32(), made["id"])
        challenge = self.ok(self.login(made["username"], PASSWORD))["challenge_token"]
        answer = client.put("/api/auth/change-password", json={"old_password": PASSWORD, "new_password": NEW})
        self.ok(answer)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.rows("SELECT token FROM sessions WHERE user_id=?", made["id"]), [(answer.json()["token"],)])
        self.refused(TestClient(app).post("/api/auth/2fa/challenge", json={"challenge_token": challenge, "code": "000000"}), 401, "challenge_expired")
        self.ok(client.get("/api/auth/me"))

    def test_an_administrator_wins_over_a_change_under_way(self):
        made, client = self.member()
        real = passwords.make_hash

        def slow(password):
            if password == NEW:   # while this is calculated, an administrator resets the same account
                mock_hash.stop()
                self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))
            return real(password)
        mock_hash = mock.patch.object(passwords, "make_hash", slow)
        mock_hash.start()
        self.assertEqual(client.put("/api/auth/change-password", json={"old_password": PASSWORD, "new_password": NEW}).status_code, 401)
        self.assertEqual(self.login(made["username"], NEW).status_code, 401)

    # ── turning off, roles, deleting ──
    def test_an_account_that_is_turned_off(self):
        made, client = self.member()
        project = self.project(self.pattern(client=client), client)
        self.ok(self.count(project["id"], delta=7, client=client))
        seen = self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={"active": False}))
        self.assertFalse(seen["active"])
        self.assertEqual(client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.count(project["id"], client=client).status_code, 401)
        self.refused(self.login(made["username"], PASSWORD), 403, "account_disabled")
        wrong, unknown = self.login(made["username"], "wrong-password"), self.login("nobody-here", "wrong-password")
        self.assertEqual((wrong.status_code, wrong.json()), (unknown.status_code, unknown.json()))   # says nothing to a stranger
        self.change("INSERT INTO sessions (token, user_id, created_date, expires_at) VALUES ('left-over', ?, '2026', '2099')", made["id"])
        self.assertEqual(TestClient(app).get("/api/auth/me", headers={"X-Session-Token": "left-over"}).status_code, 401)
        self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={"active": True}))
        self.assertEqual(TestClient(app).get("/api/auth/me", headers={"X-Session-Token": "left-over"}).status_code, 200)
        self.change("DELETE FROM sessions WHERE token='left-over'")
        self.assertEqual(self.values(self.ok(self.enter(made["username"]).get(f"/api/projects/{project['id']}"))["counters"])["row"], 7)

    def test_nobody_locks_the_household_out(self):
        own = self.ok(self.admin.get("/api/auth/me"))["id"]
        for call in (lambda: self.admin.put(f"/api/admin/users/{own}", json={"is_admin": False}), lambda: self.admin.put(f"/api/admin/users/{own}", json={"active": False}),
                     lambda: self.admin.put(f"/api/admin/users/{own}/reset-password"), lambda: self.admin.delete(f"/api/admin/users/{own}"), lambda: self.admin.delete(f"/api/admin/2fa/{own}")):
            self.refused(call(), 409, "own_account")
        self.ok(self.admin.get("/api/admin/users"))
        self.assertEqual({entry[2:] for entry in self.audit(own)}, {("refused", "own_account")})

    def test_two_administrators_acting_on_each_other_leave_one(self):
        for action in ({"is_admin": False}, {"active": False}, None):
            for _ in range(4):
                (one, first), (two, second) = self.member(is_admin=True), self.member(is_admin=True)
                gate = threading.Barrier(2)

                def act(client, target):
                    gate.wait()
                    return (client.put(f"/api/admin/users/{target}", json=action) if action else client.put(f"/api/admin/users/{target}/reset-password")).status_code
                with ThreadPoolExecutor(2) as pool:
                    outcome = sorted(future.result() for future in [pool.submit(act, first, two["id"]), pool.submit(act, second, one["id"])])
                self.assertEqual(outcome[0], 200)
                self.assertIn(outcome[1], (401, 403))
                left = self.rows("SELECT COUNT(*) FROM users WHERE id IN (?,?) AND is_admin=1 AND disabled_at IS NULL AND temporary_until IS NULL", one["id"], two["id"])
                self.assertEqual(left, [(1,)])

    def test_members_stay_members(self):
        made, client = self.member()
        checked = 0
        for route in app.routes:
            if isinstance(route, APIRoute) and route.path.startswith("/api/admin/"):
                for method in route.methods:
                    path = route.path.replace("{user_id}", made["id"])
                    self.assertEqual(client.request(method, re.sub(r"\{[^}]+\}", "x", path), json={"is_admin": True, "active": True}).status_code, 403, path)
                    checked += 1
        self.assertGreater(checked, 25)
        client.put("/api/auth/settings", json={"is_admin": True, "language": "en"})
        self.assertFalse(self.ok(client.get("/api/auth/me"))["is_admin"])
        promoted = self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={"is_admin": True}))
        self.assertTrue(promoted["is_admin"])
        self.ok(client.get("/api/admin/users"))
        self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={"is_admin": False}))
        self.assertEqual(client.get("/api/admin/users").status_code, 403)
        for body in ({}, {"is_admin": 1}, {"active": "no"}, {"password_hash": "x"}, {"username": "x"}, []):
            self.assertIn(self.admin.put(f"/api/admin/users/{made['id']}", json=body).status_code, (400, 422), body)
        self.assertEqual(self.admin.put("/api/admin/users/nobody", json={"active": False}).status_code, 404)

    def test_administrators_do_not_see_what_is_private(self):
        project = self.project(self.pattern())
        self.ok(self.ana.put(f"/api/projects/{project['id']}/notes", json={"base_revision": 0, "body": "a private thought"}))
        # Her own notes on a pattern, which need no project, are hers alone as well.
        self.ok(self.ana.put(f"/api/recipes/{project['recipe_id']}/notes", json={"base_revision": 0, "body": "a private note on the pattern"}))
        for method in ("get", "put"):
            answer = getattr(self.admin, method)(f"/api/recipes/{project['recipe_id']}/notes", **({"json": {"base_revision": 1, "body": "x"}} if method == "put" else {}))
            self.assertEqual((answer.status_code, "a private note on the pattern" in answer.text), (404, False), method)
        staged = self.ana.post("/api/import/upload-group", files=[("files", ("private.txt", b"Round 1: private", "text/plain"))], data={"group_name": "Private"})
        self.assertEqual(staged.status_code, 200, staged.text)
        self.assertEqual(self.admin.get(f"/api/projects/{project['id']}").status_code, 404)
        self.assertEqual(self.ok(self.admin.get("/api/import/queue"))["items"], [])
        [seen] = [user for user in self.ok(self.admin.get("/api/admin/users")) if user["username"] == "ana"]
        self.assertEqual(set(seen), {"id", "username", "email", "is_admin", "created_date", "active", "admission", "two_factor", "temporary_until", "verified_email"})
        for path in ("/api/admin/users", "/api/admin/user-actions", "/api/admin/logs"):
            text = self.admin.get(path).text
            for private in ("a private thought", "a private note on the pattern", "$2b$", self.ana.cookies["knitting_session"]):
                self.assertNotIn(private, text, path)

    def test_deleting_is_for_accounts_without_history(self):
        made, client = self.member()
        self.ok(client.put("/api/auth/navigation-progress", json={"activeView": "projects"}))
        staged = self.ok(client.post("/api/import/upload-group", files=[("files", ("mine.txt", b"Round 1: mine", "text/plain"))], data={"group_name": "Mine"}))
        self.refused(self.admin.delete(f"/api/admin/users/{made['id']}"), 409, "still_active")
        self.ok(self.admin.put(f"/api/admin/users/{made['id']}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{made['id']}"))
        self.assertEqual(self.rows("SELECT 1 FROM users WHERE id=?", made["id"]), [])
        self.assertEqual(self.rows("SELECT 1 FROM import_queue WHERE status='staged' AND user_id=?", made["id"]), [])
        self.assertFalse((DATA_DIR / staged["recipe"]["id"]).exists())
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])

        keeper, client = self.member()
        project = self.project(self.pattern(client=client), client)["id"]
        self.ok(self.admin.put(f"/api/admin/users/{keeper['id']}", json={"active": False}))
        self.refused(self.admin.delete(f"/api/admin/users/{keeper['id']}"), 409, "has_history")
        self.assertEqual(len(self.rows("SELECT 1 FROM project_sessions WHERE id=?", project)), 1)
        self.assertEqual([entry[1:] for entry in self.audit(made["id"])], [
            ("account_created", "done", ""), ("account_deleted", "refused", "still_active"), ("account_changed", "done", ""), ("account_deleted", "done", "")])

    def test_a_private_pattern_note_leaves_nothing_behind_when_the_account_goes(self):
        writer, client = self.member()
        recipe = self.pattern(client=client)
        self.ok(client.put(f"/api/recipes/{recipe}/notes", json={"base_revision": 0, "body": "Only mine"}))
        self.ok(self.admin.put(f"/api/admin/users/{writer['id']}", json={"active": False}))
        # The pattern itself keeps the account, and a refused deletion loses nothing.
        self.refused(self.admin.delete(f"/api/admin/users/{writer['id']}"), 409, "has_history")
        self.assertEqual([row[0] for row in self.rows("SELECT body FROM pattern_notes WHERE user_id=?", writer["id"])], ["Only mine"])
        self.ok(self.admin.put(f"/api/admin/users/{writer['id']}", json={"active": True}))
        self.ok(self.enter(writer["username"]).delete(f"/api/recipes/{recipe}"))
        self.assertEqual(self.rows("SELECT 1 FROM pattern_notes WHERE recipe_id=?", recipe), [])
        self.ok(self.admin.put(f"/api/admin/users/{writer['id']}", json={"active": False}))
        self.ok(self.admin.delete(f"/api/admin/users/{writer['id']}"))
        self.assertEqual(self.rows("SELECT 1 FROM pattern_notes WHERE user_id=?", writer["id"]), [])
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])

    def test_records_say_who_did_what_and_never_a_secret(self):
        made = self.ok(self.admin.post("/api/admin/users", json={"username": f"told-{new_id()[:8]}"}))
        secrets = [made["temporary_password"], self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))["temporary_password"]]
        client = self.enter(made["username"], secrets[-1])
        self.ok(client.put("/api/auth/change-password", json={"old_password": secrets[-1], "new_password": NEW}))
        self.login(made["username"], "a-wrong-password-typed")
        self.assertEqual([entry[:3] for entry in self.audit(made["id"])], [("admin", "account_created", "done"), ("admin", "password_reset", "done")])
        everything = json.dumps(self.rows("SELECT * FROM user_action_log")) + "".join(path.read_text(encoding="utf-8") for path in LOG_DIR.glob("*.log"))
        for secret in (*secrets, NEW, PASSWORD, "a-wrong-password-typed", "$2b$", client.cookies["knitting_session"]):
            self.assertNotIn(secret, everything)
        self.assertIn("reason=bad_password", everything)
        forged = self.login("x\nAUTH_OK   ip=1.2.3.4 user=admin", "nope")
        self.assertEqual(forged.status_code, 401)
        self.assertNotIn("\nAUTH_OK   ip=1.2.3.4", (LOG_DIR / "auth.log").read_text(encoding="utf-8"))

    # ── signing in ──
    def test_forgotten_passwords_change_nothing_and_tell_nothing(self):
        before = self.rows("SELECT * FROM users ORDER BY id"), self.rows("SELECT * FROM sessions ORDER BY token")
        answers = [TestClient(app).post("/api/auth/forgot-password", json={"email": name}) for name in ("ana@example.com", "nobody@example.com", "")]
        self.assertEqual({(answer.status_code, answer.text) for answer in answers}, {(200, answers[0].text)})
        self.assertEqual(answers[0].json()["code"], "ask_administrator")
        self.assertEqual((self.rows("SELECT * FROM users ORDER BY id"), self.rows("SELECT * FROM sessions ORDER BY token")), before)

    def test_guessing_is_limited(self):
        made, _ = self.member()
        attempts._attempts.clear()
        for _ in range(attempts.MOST - 1):
            self.assertEqual(self.login(made["username"], "wrong-guess-again").status_code, 401)
        self.assertEqual(self.login("ana", PASSWORD).status_code, 200)   # gives no new guesses at somebody else's
        self.assertEqual(self.login(made["username"], "wrong-guess-again").status_code, 401)
        self.refused(self.login(made["username"], PASSWORD), 429, "too_many_attempts")
        spoofed = TestClient(app).post("/api/auth/login", json={"username": made["username"], "password": PASSWORD}, headers={"X-Forwarded-For": "203.0.113.9"})
        self.refused(spoofed, 429, "too_many_attempts")
        later = attempts.time.time() + attempts.WINDOW + 1
        with mock.patch.object(attempts.time, "time", lambda: later):
            self.assertEqual(self.login(made["username"], PASSWORD).status_code, 200)

        attempts._attempts.clear()
        with ThreadPoolExecutor(12) as pool:   # all at once
            outcome = list(pool.map(lambda _: self.login(made["username"], "wrong-guess-again").status_code, range(24)))
        self.assertEqual((outcome.count(401), outcome.count(429)), (attempts.MOST, 24 - attempts.MOST))
        attempts._attempts.clear()
        self.assertTrue(all(attempts.start(f"2001:db8:1:2::{number}", "x") for number in range(attempts.MOST)))
        self.assertFalse(attempts.start("2001:db8:1:2:ffff::1", "x"))   # the same household
        self.assertTrue(attempts.start("2001:db8:1:3::1", "x"))

    def test_only_a_trusted_proxy_is_believed(self):
        class Asked:
            def __init__(self, client, **headers):
                self.client, self.headers = type("Client", (), {"host": client}), {key.replace("_", "-"): value for key, value in headers.items()}

        before = self.ok(self.admin.get('/api/admin/server-settings'))
        self.ok(self.admin.put('/api/admin/server-settings', json={'revision': before['revision'], 'trusted_proxies': '10.0.0.0/8'}))
        try:
            for client, sent, expected in (("10.0.0.1", "203.0.113.9", "203.0.113.9"), ("10.0.0.1", "6.6.6.6, 203.0.113.9", "203.0.113.9"), ("10.0.0.1", "6.6.6.6, 203.0.113.9, 10.0.0.7", "203.0.113.9"),
                                           ("10.0.0.1", "nonsense", "10.0.0.1"), ("198.51.100.4", "203.0.113.9", "198.51.100.4"), ("10.0.0.1", "", "10.0.0.1")):
                self.assertEqual(foundation._get_client_ip(Asked(client, **{"X_Forwarded_For": sent})), expected, sent)
        finally:
            current = self.ok(self.admin.get('/api/admin/server-settings'))
            self.ok(self.admin.put('/api/admin/server-settings', json={'revision': current['revision'], 'trusted_proxies': before['trusted_proxies']}))

    def test_the_cookies(self):
        answer = self.login("ana", PASSWORD)
        cookies = {value.split("=")[0]: value.lower() for value in answer.headers.get_list("set-cookie")}
        self.assertIn("httponly", cookies["knitting_session"])
        self.assertTrue(all("samesite=" in value and "path=/" in value for value in cookies.values()))
        client = self.enter("ana")
        del client.headers["X-CSRF-Token"]
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            self.assertEqual(client.request(method, "/api/projects").status_code, 403, method)
        self.assertEqual(client.get("/api/projects").status_code, 200)

    def test_expired_sign_ins_end(self):
        client = self.enter("ana")
        self.change("UPDATE sessions SET expires_at=? WHERE token=?", (datetime.utcnow() - timedelta(seconds=1)).isoformat(), client.cookies["knitting_session"])
        self.assertEqual(client.get("/api/auth/me").status_code, 401)
        self.enter("ana")   # forgets them
        self.assertEqual(self.rows("SELECT 1 FROM sessions WHERE token=?", client.cookies["knitting_session"]), [])

    def test_offline_work_is_never_taken_for_somebody_elses(self):
        project = self.project(self.pattern())["id"]
        ben = self.ok(self.ben.get("/api/auth/me"))["id"]
        answer = self.ana.post(f"/api/projects/{project}/counter-events", headers={"X-Stitch-User": ben}, json={"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 1})
        self.refused(answer, 401, "different_user")
        self.assertEqual(self.values(self.read(project)["counters"])["row"], 0)
        # Whoever comes back with a temporary password cannot send it before the new password either.
        made, client = self.member()
        project, event = self.project(self.pattern(client=client), client)["id"], new_id()
        temporary = self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))["temporary_password"]
        client = self.enter(made["username"], temporary)
        client.headers["X-Stitch-User"] = made["id"]
        self.refused(self.count(project, event_id=event, client=client), 403, "password_change_required")
        self.ok(client.put("/api/auth/change-password", json={"old_password": temporary, "new_password": NEW}))
        client.headers["X-CSRF-Token"] = client.cookies["knitting_csrf"]
        for _ in range(2):   # the same event once more changes nothing
            self.ok(self.count(project, event_id=event, client=client))
        self.assertEqual(self.values(self.ok(client.get(f"/api/projects/{project}"))["counters"])["row"], 1)

    # ── the second factor ──
    def test_the_second_factor(self):
        made, client = self.member()
        secret = self.ok(client.get("/api/auth/2fa/setup"))["secret"]
        self.assertNotIn("needs_2fa", self.ok(self.login(made["username"], PASSWORD)))   # not finished, so it locks nobody out
        self.refused(client.post("/api/auth/2fa/verify", json={"code": "000000"}), 400, "wrong_code")
        self.ok(client.post("/api/auth/2fa/verify", json={"code": pyotp.TOTP(secret).now()}))
        self.refused(client.get("/api/auth/2fa/setup"), 409, "two_factor_on")

        def challenge():
            answer = self.login(made["username"], PASSWORD)
            self.assertNotIn("set-cookie", answer.headers)
            return self.ok(answer)["challenge_token"]

        def give(token, code):
            return TestClient(app).post("/api/auth/2fa/challenge", json={"challenge_token": token, "code": code})
        token = challenge()
        self.assertEqual(TestClient(app).get("/api/auth/me", headers={"X-Session-Token": token}).status_code, 401)
        good = pyotp.TOTP(secret).now()
        self.assertEqual(give(token, good).status_code, 200)
        self.refused(give(token, good), 401, "challenge_expired")   # once
        attempts._attempts.clear()
        token = challenge()
        wrong = next(code for code in ("000000", "111111", "222222", "333333") if not pyotp.TOTP(secret).verify(code, valid_window=3))
        codes = [give(token, wrong).json()["detail"]["code"] for _ in range(5)]
        self.assertEqual(codes, ["wrong_code"] * 4 + ["challenge_expired"])
        self.refused(give(token, pyotp.TOTP(secret).now()), 401, "challenge_expired")

        temporary = self.ok(self.admin.put(f"/api/admin/users/{made['id']}/reset-password"))["temporary_password"]
        attempts._attempts.clear()
        token = self.ok(self.login(made["username"], temporary))["challenge_token"]   # a new password does not replace the device
        whole = {"X-Session-Token": self.ok(give(self.ok(self.login(made["username"], temporary))["challenge_token"], pyotp.TOTP(secret).now()))["token"]}
        self.assertEqual(TestClient(app).get("/api/auth/me", headers=whole).status_code, 200)
        self.ok(self.admin.delete(f"/api/admin/2fa/{made['id']}"))
        self.assertEqual(TestClient(app).get("/api/auth/me", headers=whole).status_code, 401)
        self.refused(give(token, pyotp.TOTP(secret).now()), 401, "challenge_expired")
        self.assertTrue(self.ok(self.login(made["username"], temporary))["user"]["must_change_password"])
        self.assertEqual([entry[1] for entry in self.audit(made["id"])], ["account_created", "password_reset", "two_factor_reset"])

    # ── limits ──
    def test_what_is_too_large_is_refused_and_changes_nothing(self):
        before = self.rows("SELECT COUNT(*) FROM recipes"), sorted(DATA_DIR.iterdir())
        small = {"USUAL": 2000, "LIBRARY": 5000, "ONE_PICTURE": 3000, "ANYBODY": 1000}

        def pieces(size):
            for _ in range(size // 100):
                yield b"x" * 100
        with mock.patch.multiple(limits, **small):
            for client, path, size, status in ((self.ana, "/api/projects", 2100, 413), (self.ana, "/api/recipes", 5100, 413), (self.ana, "/api/yarns", 3100, 413),
                                               (TestClient(app), "/api/auth/login", 2100, 401), (TestClient(app), "/api/recipes", 4000, 401)):
                for body in (b"x" * size, pieces(size)):   # with its size at the front, and without
                    answer = client.post(path, content=body, headers={"Content-Type": "application/json"} if path in ("/api/projects", "/api/auth/login") else {"Content-Type": "multipart/form-data; boundary=x"})
                    self.assertEqual(answer.status_code, status, (path, answer.text))
                    if status == 413:
                        self.assertEqual(answer.json()["code"], "request_too_large")
        self.assertEqual((self.rows("SELECT COUNT(*) FROM recipes"), sorted(DATA_DIR.iterdir())), before)
        self.ok(self.ana.post("/api/recipes", data={"title": "Still works"}, files=[("files", ("a.png", picture("red"), "image/png"))]))

    def test_a_small_file_that_unpacks_into_a_huge_one_is_refused(self):
        def chunk(kind, data):
            return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
        side = 30_000
        bomb = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", side.to_bytes(4, "big") * 2 + bytes([1, 0, 0, 0, 0]))
                + chunk(b"IDAT", zlib.compress(b"\0" * 4000)) + chunk(b"IEND", b""))
        before = self.rows("SELECT COUNT(*) FROM recipes"), self.rows("SELECT COUNT(*) FROM yarns"), sorted(DATA_DIR.iterdir()), sorted(YARN_DIR.iterdir())
        for path, sent in (("/api/recipes", {"data": {"title": "Bomb"}, "files": [("files", ("b.png", bomb, "image/png"))]}),
                           ("/api/import/upload-group", {"data": {"group_name": "Bomb"}, "files": [("files", ("b.png", bomb, "image/png"))]}),
                           ("/api/yarns", {"data": {"name": "Bomb"}, "files": {"image": ("b.png", bomb, "image/png")}}),
                           ("/api/inventory/pictures", {"files": {"file": ("b.png", bomb, "image/png")}})):
            self.assertEqual(self.ana.post(path, **sent).status_code, 400, path)
        self.assertEqual(self.admin.post("/api/admin/branding/icon", files={"icon": ("b.png", bomb, "image/png")}).status_code, 400)
        self.assertEqual((self.rows("SELECT COUNT(*) FROM recipes"), self.rows("SELECT COUNT(*) FROM yarns"), sorted(DATA_DIR.iterdir()), sorted(YARN_DIR.iterdir())), before)

    def test_no_address_leads_out_of_the_library(self):
        recipe = self.pattern(("a.png", picture("red"), "image/png"))
        (DATA_ROOT / "secret.png").write_bytes(b"\x89PNG secret")
        for path in (f"/api/recipes/{recipe}/images/..%2F..%2F..%2Fsecret.png", f"/api/recipes/%2e%2e/%2e%2e/secret.png", f"/api/recipes/{recipe}/review-sessions/x/assets/..%2F..%2F..%2Frecipes.db",
                     "/api/recipes/..%2F..", f"/api/recipes/{recipe}/images/a%00.png", "/api/yarns/..%2F../image"):
            answer = self.ana.get(path)
            self.assertNotEqual(answer.status_code, 200, path)
            self.assertNotIn(b"secret", answer.content)
        yarn = self.ok(self.ana.post("/api/yarns", data={"name": "Wool"}))["id"]
        colour = self.ok(self.ana.post(f"/api/yarns/{yarn}/colours", json={"name": "Sea", "image_path": "../secret.png"}))["id"]
        self.ana.put(f"/api/yarns/{yarn}/colours/{colour}", json={"name": "Sea", "image_path": str(DB_PATH)})
        self.change("UPDATE yarn_colours SET image_path='../secret.png' WHERE id=?", colour)   # also one recorded before this was checked
        self.assertEqual(self.ana.get(f"/api/yarns/{yarn}/colours/{colour}/image").status_code, 404)
        self.ok(self.ana.delete(f"/api/yarns/{yarn}/colours/{colour}"))
        self.assertTrue((DATA_ROOT / "secret.png").exists() and DB_PATH.exists())
        (DATA_ROOT / "secret.png").unlink()

    # ── drafts ──
    def test_a_draft_ends_after_a_day_and_the_lot_made_from_it_does_not(self):
        def upload(client):
            return self.ok(client.post("/api/inventory/pictures", files={"file": ("p.png", picture((len(os.urandom(1)), *os.urandom(2))), "image/png")}))["picture"]

        def lot(name, operation):
            return self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Wool", "quantity": "5", "operation_id": operation, "picture": name})
        used, unused, bens = upload(self.ana), upload(self.ana), upload(self.ben)
        operation = new_id()
        made = self.ok(lot(used, operation))["id"]
        self.assertEqual(self.ana.get(f"/api/inventory/pictures/{unused}").status_code, 200)
        self.assertEqual(self.ana.get(f"/api/inventory/pictures/{bens}").status_code, 404)
        self.refused(lot(bens, new_id()), 410, "draft_expired")
        old = (datetime.now(timezone.utc) - timedelta(days=1, seconds=1)).isoformat()
        self.change("UPDATE product_drafts SET created_at=? WHERE user_id=?", old, self.ana_user["id"])
        # Nobody has made another one since, so the rows are still there.
        self.assertEqual(self.ana.get(f"/api/inventory/pictures/{unused}").status_code, 404)
        self.refused(lot(unused, new_id()), 410, "draft_expired")
        self.assertEqual(self.ok(lot(used, operation))["id"], made)   # a phone that sends the same request again
        self.assertEqual(self.rows("SELECT COUNT(*), SUM(delta) FROM stock_movements WHERE item_id=?", made), [(1, 5000)])
        self.assertEqual(self.ben.get(f"/api/inventory/pictures/{bens}").status_code, 200)
        self.assertEqual(self.ana.get(f"/api/inventory/pictures/{used}").status_code, 200)   # belongs to the lot now
        for name in (used, unused, bens):
            os.utime(pictures.FOLDER / name, (1, 1))
        pictures.clean_up()
        self.assertEqual([(pictures.FOLDER / name).is_file() for name in (used, unused, bens)], [True, False, True])
        self.assertEqual(self.rows("SELECT user_id FROM product_drafts WHERE user_id=?", self.ana_user["id"]), [])

    def test_cleaning_up_never_takes_a_picture_that_is_being_used(self):
        data = picture("olive")
        name = self.ok(self.ana.post("/api/inventory/pictures", files={"file": ("p.png", data, "image/png")}))["picture"]
        self.change("DELETE FROM product_drafts")
        os.utime(pictures.FOLDER / name, (1, 1))   # old and unused: the next one to clean up takes it
        cleaning, go_on, real = threading.Event(), threading.Event(), pictures.database

        def slow(write=False):
            if threading.current_thread().name == "cleaner":
                cleaning.set()
                go_on.wait(10)
            return real(write=write)
        with mock.patch.object(pictures, "database", slow):
            cleaner = threading.Thread(target=pictures.clean_up, name="cleaner")
            cleaner.start()
            cleaning.wait(10)
            answers = []
            same = threading.Thread(target=lambda: answers.append(self.ana.post("/api/inventory/pictures", files={"file": ("p.png", data, "image/png")})))
            same.start()   # somebody takes the same photo again in this moment
            go_on.set()
            cleaner.join()
            same.join()
        self.assertEqual(self.ok(answers[0])["picture"], name)
        self.assertTrue((pictures.FOLDER / name).is_file())
        self.assertEqual(self.ana.get(f"/api/inventory/pictures/{name}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
