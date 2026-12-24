"""Outgoing mail, open registration, proven addresses and forgotten passwords, run by test_mail.py in a fresh process.

Everything goes over a real connection to the mail server of smtp_fixture.py, whose certificate authority only this process trusts.
"""
import io
import json
import logging
import os
import re
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest import mock

import pyotp
from fastapi import HTTPException
from fastapi.testclient import TestClient

import smtp_fixture
from app.admin import service as admin_service
from app.auth import attempts
from app.auth.service import require_admin
from app.core import library, mail
from app.core.database import database
from app.core.paths import DB_PATH
from app.mail import addresses, join, own, post, settings
from app.main import app
from project_scenarios import PASSWORD, Household, new_id

ORIGIN, NEW = "https://stitch.example.com", "a-new-disposable-password"
LINK = re.compile(re.escape(ORIGIN) + r"/#mail_link=((join|address|reset|welcome)\.[\w-]{43})\s")
FOLDER = Path(tempfile.mkdtemp())
CERTIFICATES = smtp_fixture.certificates(FOLDER)
os.environ["SSL_CERT_FILE"] = str(CERTIFICATES["ca"])
TOLD = "mail server secret detail"   # what the mail server says when it refuses


class Mail(Household):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = smtp_fixture.Server(CERTIFICATES["right"])
        cls.log = io.StringIO()
        for name in ("stitch.mail", "knitting.auth"):
            logging.getLogger(name).addHandler(logging.StreamHandler(cls.log))
            logging.getLogger(name).setLevel(logging.INFO)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def setUp(self):
        self.addCleanup(self.tidy)
        self.server.behave("accept", CERTIFICATES["right"])
        self.server.messages.clear()
        self.server.logins.clear()
        attempts._attempts.clear()
        post._sent.clear()
        post.forget_last()
        for name, value in (("AGAIN_AFTER", 0.05),):
            patch = mock.patch.object(post, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.configure()

    def tidy(self):
        post._waiting.join()
        with database(write=True) as conn:
            for table in ("mail_grants", "mail_identities"):
                conn.execute(f"DELETE FROM {table}")
            for (user,) in conn.execute("SELECT id FROM users WHERE username NOT IN ('admin','ana','ben')").fetchall():
                conn.execute("DELETE FROM sessions WHERE user_id=?", (user,))
                conn.execute("DELETE FROM users WHERE id=?", (user,))
            conn.execute("UPDATE users SET email='', disabled_at=NULL, language='en'")
            conn.execute("UPDATE access_policy SET registration_mode='invite_only', revision=1")
            conn.execute("DELETE FROM user_action_log")
            conn.execute("DELETE FROM app_settings WHERE key LIKE 'mail_%'")

    # ── helpers ──
    def configure(self, **changes):
        revision = self.ok(self.admin.get("/api/admin/mail"))["revision"]
        return self.ok(self.admin.put("/api/admin/mail", json={
            "revision": revision, "mail_enabled": "true", "mail_host": "localhost", "mail_port": self.server.port, "mail_username": smtp_fixture.USER,
            "mail_password": smtp_fixture.PASSWORD, "mail_from": "Stitch Studio <stitch@example.com>", "mail_security": "starttls", "mail_origin": ORIGIN, **changes}))

    def put(self, client=None, **changes):
        return (client or self.admin).put("/api/admin/mail", json={"revision": self.ok(self.admin.get("/api/admin/mail"))["revision"], **changes})

    def mode(self, name):
        now = self.ok(self.admin.get("/api/admin/access"))
        self.ok(self.admin.put("/api/admin/access", json={**{key: now[key] for key in now if key != "effective"}, "registration_mode": name}))

    @staticmethod
    def send(path, client=None, **body):
        return (client or TestClient(app)).post(path, json=body)

    def enroll(self, email="kim@example.com", **more):
        return self.send("/api/access/enroll", email=email, language=more.pop("language", "en"), **more)

    def link_in(self, message) -> str:
        return LINK.search(message["text"])[1]

    def link_for(self, email="kim@example.com") -> str:
        before = len(self.server.messages)
        self.assertEqual(self.enroll(email).status_code, 202)
        return self.link_in(self.server.wait_for(before + 1)[before])

    def finish(self, link, username="kim", password=PASSWORD, client=None):
        return self.send("/api/access/enroll/complete", client, link=link, username=username, password=password)

    def enter(self, name, password=PASSWORD):
        return TestClient(app).post("/api/auth/login", json={"username": name, "password": password})

    def proven(self, client, email):
        """Goes all the way for a member."""
        before = len(self.server.messages)
        self.ok(client.put("/api/auth/email", json={"password": PASSWORD, "email": email}))
        return self.ok(client.post("/api/auth/email/confirm", json={"link": self.link_in(self.server.wait_for(before + 1)[before])}))

    def forgot(self, email, client=None):
        answer = self.send("/api/auth/forgot-password", client, email=email)
        post._waiting.join()
        return answer

    def reset_link(self, email) -> str:
        before = len(self.server.messages)
        self.assertEqual(self.forgot(email).json()["code"], "requested")
        return self.link_in(self.server.wait_for(before + 1)[before])

    def member(self, name="mia"):
        self.ok(self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD}))
        return self.sign_in("/api/auth/login", name)

    def id_of(self, name) -> str:
        return self.rows("SELECT id FROM users WHERE username=?", name)[0][0]

    @staticmethod
    def everything() -> str:
        with closing(sqlite3.connect(DB_PATH)) as conn:
            return "\n".join(conn.iterdump())

    def _nothing_changed(self, before: str):
        """Except that a refusal is noted."""
        different = [line for line in set(self.everything().splitlines()) ^ set(before.splitlines()) if "user_action_log" not in line]
        self.assertEqual(different, [])

    # ── the transport ──
    def test_a_message_goes_out_encrypted_and_whole(self):
        for name, changes in (("starttls", {}), ("ssl", {"mail_port": self.server.tls_port, "mail_security": "ssl"})):
            with self.subTest(name):
                self.configure(**changes)
                self.server.messages.clear()
                self.ok(self.send("/api/admin/mail/test", self.admin, to="Nora.Example+yarn@Bücher.example"))
                [message] = self.server.messages
                headers = dict(message["headers"])
                self.assertEqual((message["from"], message["to"], message["encrypted"], message["user"]), ("stitch@example.com", ["Nora.Example+yarn@xn--bcher-kva.example"], True, "stitch"))
                self.assertEqual((headers["From"], headers["Auto-Submitted"]), ("Stitch Studio <stitch@example.com>", "auto-generated"))
                self.assertTrue(headers["Message-ID"].endswith("@example.com>") and headers["Date"])
        self.assertEqual({login[2] for login in self.server.logins}, {True}, "the password never goes out before the encryption")

    def test_every_failure_is_a_word_and_never_what_the_server_said(self):
        cases = [("bad_login", "right", "mail_login_refused"), ("bad_sender", "right", "mail_sender_refused"), ("bad_recipient", "right", "mail_recipient_refused"),
                 ("bad_text", "right", "mail_rejected"), ("cut", "right", "mail_unreachable"), ("no_tls", "right", "mail_encryption_missing"),
                 ("accept", "other_name", "mail_tls_failed"), ("accept", "expired", "mail_tls_failed"), ("accept", "unknown", "mail_tls_failed")]
        for mode, certificate, code in cases:
            with self.subTest(mode=mode, certificate=certificate):
                self.server.behave(mode, CERTIFICATES[certificate])
                self.server.logins.clear()
                answer = self.send("/api/admin/mail/test", self.admin, to="nora@example.com")
                self.refused(answer, 424, code)
                self.assertNotIn(TOLD, answer.text)
                if code in ("mail_tls_failed", "mail_encryption_missing"):
                    self.assertEqual(self.server.logins, [], "no password without a proven, encrypted connection")
                self.assertEqual(self.ok(self.admin.get("/api/admin/mail"))["last"]["problem"], code[5:])
        self.assertEqual(self.server.messages, [])
        self.assertNotIn(TOLD, self.log.getvalue())
        self.assertNotIn("nora@", self.log.getvalue())
        post._sent.clear()
        self.configure(mail_port=9)
        self.refused(self.send("/api/admin/mail/test", self.admin, to="nora@example.com"), 424, "mail_unreachable")

    def test_a_slow_server_holds_nobody_for_long(self):
        with mock.patch.object(mail, "STEP_SECONDS", 0.6), mock.patch.object(mail, "WHOLE_SECONDS", 1.2):
            for mode, code in (("stall", "mail_unreachable"), ("drip", "mail_timeout")):
                self.server.behave(mode)
                began = time.monotonic()
                self.refused(self.send("/api/admin/mail/test", self.admin, to="nora@example.com"), 424, code)
                self.assertLess(time.monotonic() - began, 4, mode)
            self.server.behave("stall")
            with ThreadPoolExecutor(24) as pool:   # and at most a few at a time
                codes = [answer.json()["detail"]["code"] for answer in pool.map(lambda number: self._quiet(number), range(24))]
        self.assertLessEqual(set(codes), {"unreachable", "timeout", "busy"})
        self.assertGreater(codes.count("busy"), 5)
        self.server.behave("accept")
        post._sent.clear()
        self.ok(self.send("/api/admin/mail/test", self.admin, to="nora@example.com"))

    def _quiet(self, number):
        class Answer:
            def __init__(self, code): self.code = code
            def json(self): return {"detail": {"code": self.code}}
        with database() as conn:
            now = post.effective(conn)[0]
        try:
            mail.send_mail(now, f"nora{number}@example.com", "x", "y")
        except mail.NotSent as exc:
            return Answer(exc.code)
        return Answer("sent")

    def _effective(self):
        with database() as conn:
            return post.effective(conn)[0]

    def _result(self, config, number=0):
        try:
            mail.send_mail(config, f"nora{number}@example.com", "x", "y")
            return "sent"
        except mail.NotSent as exc:
            return exc.code

    def _all_workers_are_back(self, config):
        """As many at once as there are workers, and each one gets through without waiting for a lost one."""
        self.server.behave("accept")
        before, began = len(self.server.messages), time.monotonic()
        with ThreadPoolExecutor(mail.AT_ONCE) as pool:
            self.assertEqual(list(pool.map(lambda number: self._result(config, number), range(mail.AT_ONCE))), ["sent"] * mail.AT_ONCE)
        self.assertLess(time.monotonic() - began, 1.5)
        self.assertEqual(len(self.server.messages), before + mail.AT_ONCE)

    def test_the_deadline_ends_an_encrypted_conversation(self):
        """Encrypting replaces the socket. What the deadline ends has to be the new one, at every step, and nothing may be said afterwards."""
        starttls = self._effective()
        from_the_start = {**starttls, "mail_port": str(self.server.tls_port), "mail_security": "ssl"}
        for name, config in (("starttls", starttls), ("ssl", from_the_start)):
            for mode, logins, taken in (("stall_tls", 0, 0), ("drip_hello", 0, 0), ("drip_login", 1, 0), ("drip_text", 1, 1)):
                if (name, mode) == ("ssl", "stall_tls"):
                    continue   # it has no such moment
                with self.subTest(security=name, mode=mode):
                    self.server.messages.clear()
                    self.server.logins.clear()
                    self.server.behave(mode)
                    # Each line comes long before a step would be over, so only the deadline for the whole can end it.
                    with mock.patch.object(mail, "STEP_SECONDS", 8), mock.patch.object(mail, "WHOLE_SECONDS", 0.8), mock.patch.object(mail, "LONGER_SECONDS", 6):
                        began = time.monotonic()
                        with ThreadPoolExecutor(mail.AT_ONCE) as pool:
                            codes = list(pool.map(lambda number: self._result(config, number), range(mail.AT_ONCE)))
                        self.assertEqual(codes, ["timeout"] * mail.AT_ONCE, "it may have been taken: that is for nobody to say")
                        self.assertLess(time.monotonic() - began, 2.5, "the worker itself came back, and not only whoever waited for it")
                    until = time.monotonic() + 5
                    while self.server.dripping and time.monotonic() < until:
                        time.sleep(0.05)
                    self.assertEqual(self.server.dripping, 0, "the connection is still open")
                    self.server.behave("accept")   # the answers end here, so whoever was still there would go on
                    time.sleep(0.3)
                    self.assertEqual((len(self.server.logins), len(self.server.messages)), (logins * mail.AT_ONCE, taken * mail.AT_ONCE))
                    self._all_workers_are_back(config)

    def test_a_message_that_was_taken_is_sent_whatever_the_goodbye_does(self):
        self.server.behave("drip_bye")
        with mock.patch.object(mail, "STEP_SECONDS", 8), mock.patch.object(mail, "WHOLE_SECONDS", 0.8):
            began = time.monotonic()
            self.assertEqual(self._result(self._effective()), "sent")
            self.assertLess(time.monotonic() - began, 2.5)
        self.assertEqual(len(self.server.messages), 1)
        self._all_workers_are_back(self._effective())

    def test_nothing_comes_after_a_deadline_that_ran_out_on_the_way(self):
        """While the name is looked up, and while connecting, there is nothing to cut off yet. And if somebody stopped waiting, that counts as well."""
        config, look_up = self._effective(), socket.getaddrinfo

        def slow_name(*args, **more):
            time.sleep(1.2)
            return look_up(*args, **more)

        class SlowWay(socket.socket):
            def connect(self, address):
                time.sleep(1.2)
                super().connect(address)

        for what, change in (("the name", mock.patch.object(socket, "getaddrinfo", slow_name)), ("the way", mock.patch.object(socket, "socket", SlowWay))):
            for whole, longer, quick in ((0.4, 5, False), (0.2, 0.2, True), (5, -4.6, True)):   # the last: only whoever waits has given up
                with self.subTest(what, whole=whole), mock.patch.object(mail, "WHOLE_SECONDS", whole), mock.patch.object(mail, "LONGER_SECONDS", longer):
                    self.server.logins.clear()
                    self.server.messages.clear()
                    connections, began = self.server.connections, time.monotonic()
                    with change:
                        self.assertEqual(self._result(config), "timeout")
                        self.assertEqual(time.monotonic() - began < 1, quick)
                        time.sleep(1.5)
                    self.assertEqual((self.server.logins, self.server.messages), ([], []))
                    if what == "the name":
                        self.assertEqual(self.server.connections, connections, "it connected for nobody")
            self._all_workers_are_back(config)

    def test_what_never_had_its_turn_was_not_sent(self):
        config, free = self._effective(), threading.Event()
        held = [mail._lines.submit(free.wait, 20) for _ in range(mail.AT_ONCE)]
        with mock.patch.object(mail, "WHOLE_SECONDS", 0.3), mock.patch.object(mail, "LONGER_SECONDS", 0):
            self.assertEqual([self._result(config, number) for number in range(mail.AT_ONCE + mail.MOST_WAITING + 1)], ["busy"] * (mail.AT_ONCE + mail.MOST_WAITING + 1))
        free.set()
        for work in held:
            work.result()
        time.sleep(0.2)
        self.assertEqual((self.server.logins, self.server.messages), ([], []))
        self._all_workers_are_back(config)

    def test_a_stopped_connection_never_goes_on_in_plain_text(self):
        """SSLSocket.shutdown would first forget that the socket is encrypted. Another thread that is just sending would then send the password as it is."""
        deadline = mail._Deadline()
        deadline.begin()
        server = mail._Connection(mail.validate_mail_settings(self._effective()), deadline)
        server.starttls(context=server)
        deadline.stop()
        self.assertIsNotNone(server.sock._sslobj)
        with self.assertRaises(OSError):   # what another thread was just about to send
            server.sock.sendall(b"AUTH PLAIN secret\r\n")
        with mock.patch.object(server.sock, "sendall") as sent, self.assertRaises(mail.NotSent):
            server.docmd("AUTH PLAIN secret")
        sent.assert_not_called()
        server.close()
        self.assertEqual(self.server.logins, [])

    def test_without_encryption_only_in_the_local_network(self):
        self.configure(mail_security="none")
        self.ok(self.send("/api/admin/mail/test", self.admin, to="nora@example.com"))
        self.assertFalse(self.server.messages[0]["encrypted"])
        self.server.logins.clear()
        with mock.patch.object(mail, "is_local", return_value=False):   # as if the name led to the internet
            self.refused(self.send("/api/admin/mail/test", self.admin, to="nora@example.com"), 424, "mail_not_local")
        self.assertEqual((len(self.server.messages), self.server.logins), (1, []))
        for host, local in (("127.0.0.1", True), ("192.168.4.5", True), ("10.1.2.3", True), ("172.18.0.4", True), ("100.64.0.9", True), ("::1", True), ("fd00::5", True), ("::ffff:192.168.1.2", True),
                            ("8.8.8.8", False), ("::ffff:8.8.8.8", False), ("2001:4860:4860::8888", False)):
            self.assertEqual(mail.is_local(host), local, host)

    # ── the settings ──
    def test_the_password_goes_in_and_never_comes_out(self):
        shown = self.admin.get("/api/admin/mail")
        self.assertNotIn(smtp_fixture.PASSWORD, shown.text)
        self.assertNotIn("mail_password\"", shown.text)
        self.assertEqual((shown.json()["mail_password_set"], shown.json()["problem"], shown.json()["links_problem"]), (True, "", ""))
        stored = lambda: self.rows("SELECT value FROM app_settings WHERE key='mail_password'")[0][0]
        for kept in ({}, {"mail_password": settings.MASK}, {"mail_password": ""}):
            self.ok(self.put(mail_from="stitch@example.com", **kept))
            self.assertEqual(stored(), smtp_fixture.PASSWORD)
        for elsewhere in ({"mail_host": "mail.test"}, {"mail_security": "none"}, {"mail_host": ""}, {"mail_host": "mail.test", "mail_enabled": "false"}):   # otherwise it could be sent to a server of one's own
            for kept in ({}, {"mail_password": settings.MASK}, {"mail_password": ""}):
                with self.subTest(**elsewhere, **kept):
                    before = self.everything()
                    self.refused(self.put(**elsewhere, **kept), 400, "mail_password_again")
                    self._nothing_changed(before)
        self.ok(self.put(mail_port=self.server.tls_port, mail_security="ssl"))   # the same server, and it shows its certificate
        self.ok(self.put(mail_security="starttls", mail_port=self.server.port, mail_password=""))
        self.ok(self.put(mail_security="none", mail_password=smtp_fixture.PASSWORD))
        for kept in ({}, {"mail_password": settings.MASK}, {"mail_password": ""}):   # without a certificate anything can answer at another port
            self.refused(self.put(mail_port=2526, **kept), 400, "mail_password_again")
        self.assertEqual(stored(), smtp_fixture.PASSWORD)
        self.ok(self.put(mail_security="starttls"))
        self.ok(self.put(mail_host="mail.test", mail_password=smtp_fixture.PASSWORD))   # entered again, and it is the same one
        self.assertEqual(stored(), smtp_fixture.PASSWORD)
        self.ok(self.put(mail_host="localhost", mail_password=smtp_fixture.PASSWORD))
        self.ok(self.put(mail_host="mail.test", mail_password="another one"))
        self.assertEqual(stored(), "another one")
        self.refused(self.put(mail_password=None), 400, "mail_login_incomplete")
        shown = self.ok(self.put(mail_password=None, mail_username=""))
        self.assertEqual((stored(), shown["mail_password_set"]), ("", False))
        noted = [json.loads(row[0]) for row in self.rows("SELECT metadata_json FROM user_action_log WHERE action='mail_changed'")]
        self.assertTrue(any("mail_password" in note.get("changed", []) for note in noted))
        self.assertNotIn("another one", json.dumps(noted))
        self.assertNotIn("mail.test", json.dumps(noted))

    def test_settings_are_for_administrators_and_checked(self):
        for method, path in (("GET", ""), ("PUT", ""), ("POST", "/test"), ("POST", "/templates/test")):
            self.assertEqual(self.ana.request(method, f"/api/admin/mail{path}", json={}).status_code, 403)
            self.assertEqual(TestClient(app).request(method, f"/api/admin/mail{path}", json={}).status_code, 401)
        for change, code in (({"mail_host": "https://mail.test"}, "mail_host_invalid"), ({"mail_host": "a b"}, "mail_host_invalid"), ({"mail_host": ""}, "mail_host_missing"),
                             ({"mail_port": 0}, "mail_port_invalid"), ({"mail_port": "smtp"}, "mail_port_invalid"), ({"mail_security": "maybe"}, "mail_security_invalid"),
                             ({"mail_from": "nobody"}, "mail_sender_invalid"), ({"mail_from": "a@example.com\r\nBcc: x@example.com"}, "mail_sender_invalid"),
                             ({"mail_from": "Knit, Purl <a@example.com\n>"}, "mail_sender_invalid"), ({"mail_username": "a\r\nb"}, "mail_login_invalid"),
                             ({"mail_origin": "stitch.example.com"}, "mail_origin_invalid"), ({"mail_origin": "javascript:alert(1)"}, "mail_origin_invalid"),
                             ({"mail_origin": "https://user:secret@example.com"}, "mail_origin_invalid"), ({"mail_origin": "https://example.com/app"}, "mail_origin_invalid"),
                             ({"mail_origin": "https://example.com/?a=b"}, "mail_origin_invalid"), ({"mail_origin": "https://example.com/#x"}, "mail_origin_invalid"),
                             ({"mail_origin": "https://exa mple.com"}, "mail_origin_invalid"), ({"mail_origin": "http://example.com"}, "mail_origin_needs_https"),
                             ({"mail_enabled": "perhaps"}, "invalid_request"), ({"mail_tmpl_welcome_subject": "a\nb"}, "invalid_request"), ({"mail_debug": "1"}, "invalid_request"),
                             ({"mail_password": ["x"]}, "invalid_request"), ({"mail_revision": "7"}, "invalid_request")):
            with self.subTest(change):
                before = self.everything()
                self.refused(self.put(**({"mail_password": smtp_fixture.PASSWORD} | change if "mail_host" in change else change)), 400, code)
                self.assertEqual([line for line in self.everything().splitlines() if "app_settings" in line], [line for line in before.splitlines() if "app_settings" in line])
        for given, kept in (("https://Stitch.Example.com/", "https://stitch.example.com"), ("http://nas:8080", "http://nas:8080"), ("http://192.168.1.5:18088/", "http://192.168.1.5:18088"),
                            ("http://studio.local", "http://studio.local"), ("https://[fd00::5]:8443", "https://[fd00::5]:8443")):
            self.assertEqual(self.ok(self.put(mail_origin=given))["mail_origin"], kept)

    def test_two_administrators_do_not_undo_each_other(self):
        old = self.ok(self.admin.get("/api/admin/mail"))["revision"]
        self.ok(self.put(mail_from="first@example.com"))
        detail = self.refused(self.admin.put("/api/admin/mail", json={"revision": old, "mail_from": "second@example.com"}), 409, "mail_stale")
        self.assertEqual(detail["current"]["mail_from"], "first@example.com")
        self.ok(self.admin.put("/api/admin/mail", json={"revision": old, "mail_from": "first@example.com"}))   # the answer to the first one got lost
        for password in ({}, {"mail_password": ""}, {"mail_password": settings.MASK}, {"mail_password": None}, {"mail_password": "another one"}):
            before = self.everything()
            detail = self.refused(self.admin.put("/api/admin/mail", json={"revision": old, "mail_host": "mail.test", **password}), 409, "mail_stale")
            self.assertEqual(detail["current"]["mail_host"], "localhost")
            self._nothing_changed(before)
        self.member("vera")
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('vera')}", json={"is_admin": True}))
        vera = self.sign_in("/api/auth/login", "vera")
        late = require_admin({"is_admin": 1, "id": self.id_of("vera"), "username": "vera"})
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('vera')}", json={"is_admin": False}))
        with self.assertRaises(HTTPException) as refused:   # was one when the request came in
            settings.change({"revision": old + 1, "mail_host": "evil.test", "mail_password": "x"}, late)
        self.assertEqual(refused.exception.detail["code"], "not_administrator")
        self.assertEqual(self.put(vera, mail_enabled="false").status_code, 403)

    def test_switching_off_always_works(self):
        with database(write=True) as conn:
            conn.executemany("UPDATE app_settings SET value=? WHERE key=?", (("nonsense", "mail_port"), ("", "mail_password"), ("also not this", "mail_origin")))
        shown = self.ok(self.admin.get("/api/admin/mail"))
        self.assertEqual((shown["problem"], shown["mail_enabled"]), ("port_invalid", "true"))
        self.assertEqual(self.ok(self.put(mail_enabled="false"))["problem"], "off")
        self.refused(self.put(mail_enabled="true"), 400, "mail_port_invalid")
        self.configure()
        for password in ("", settings.MASK):
            self.assertEqual(self.ok(self.put(mail_enabled="false", mail_password=password))["mail_password_set"], True)
        self.refused(self.put(mail_host="mail.test", mail_password=""), 400, "mail_password_again")   # also while it is off
        self.assertEqual(self.ok(self.put(mail_host="mail.test", mail_password=None))["mail_password_set"], False)

    def test_saved_choices_override_environment_defaults_without_sending_a_kept_password_elsewhere(self):
        with mock.patch.dict(os.environ, {"KNITTING_MAIL_PASSWORD": smtp_fixture.PASSWORD, "KNITTING_MAIL_ORIGIN": "https://other.example.com"}):
            shown = self.ok(self.admin.get("/api/admin/mail"))
            self.assertEqual((shown["environment_managed"], shown["mail_origin"]), ([], ORIGIN))
            self.ok(self.put(mail_origin='https://chosen.example.com'))
            self.assertEqual(self.ok(self.admin.get('/api/admin/mail'))['mail_origin'], 'https://chosen.example.com')
            for password in ('', settings.MASK):
                self.refused(self.put(mail_host='mail.test', mail_password=password), 400, 'mail_password_again')
            self.ok(self.put(mail_host='mail.test', mail_password='a-new-password'))
            self.ok(self.put(mail_host='localhost', mail_password=smtp_fixture.PASSWORD))
            self.assertEqual(self.ok(self.put(mail_enabled="false"))["problem"], "off")
            self.ok(self.put(mail_enabled="true"))
            self.mode("open")
            self.enroll()
            self.assertIn("https://chosen.example.com/#mail_link=join.", self.server.messages[0]["text"])
        with mock.patch.dict(os.environ, {"KNITTING_MAIL_ENABLED": "false"}):
            self.assertEqual(self.ok(TestClient(app).get("/api/access"))["open_signup"], True)
            self.ok(self.put(mail_enabled="false"))
            self.assertEqual(self.ok(TestClient(app).get("/api/access"))["open_signup"], False)

    def test_looking_sends_nothing(self):
        self.mode("open")
        for client in (self.admin, self.ana, TestClient(app)):
            for path in ("/api/admin/mail", "/api/access", "/api/auth/email", "/api/auth/me", "/api/admin/users", "/api/admin/access"):
                client.get(path)
        post._waiting.join()
        self.assertEqual((self.server.messages, self.server.logins), ([], []))

    def test_what_administrators_can_send(self):
        self.refused(self.send("/api/admin/mail/templates/test", self.admin, subject="s", text="t"), 409, "own_address_needed")
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('admin')}/email", json={"email": "Admin@Example.com"}))
        self.assertEqual(self.send("/api/admin/mail/templates/test", self.admin, subject="s", text="t", to="x@example.com").status_code, 400)
        evil = TestClient(app, base_url="http://evil.example", headers=dict(self.admin.headers), cookies=dict(self.admin.cookies))
        self.ok(self.send("/api/admin/mail/templates/test", evil, subject="For {USERNAME}", text="{APP_URL} {PASSWORD} {OTHER} {USERNAME}"))
        self.assertEqual((self.server.messages[0]["to"], self.server.messages[0]["subject"], self.server.messages[0]["text"].replace("\r\n", "\n").strip()),
                         (["Admin@example.com"], "For admin", ORIGIN + " (ask your administrator) {OTHER} admin\n\nOpen this link and sign in. That also confirms that this email address is yours:\n\n"
                          f"{ORIGIN}/#mail_link=welcome.preview\n\nThe link works for seven days and only once."))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)], "a preview proves nothing")
        self.member()
        welcome = f"/api/admin/users/{self.id_of('mia')}/welcome-mail"
        self.refused(evil.post(welcome), 400, "no_address")
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('mia')}/email", json={"email": "mia@example.com"}))
        self.assertEqual([evil.post(welcome).status_code for _ in range(4)], [200] * 3 + [429])
        self.assertIn(ORIGIN, self.server.messages[1]["text"])
        self.assertNotIn("evil", self.server.messages[1]["text"])
        self.refused(self.send("/api/admin/mail/test", self.admin, to="a@example.com\r\nRCPT TO:<b@example.com>"), 400, "email_invalid")
        self.assertEqual([self.send("/api/admin/mail/test", self.admin, to="x@example.com").status_code for _ in range(10)], [200] * 9 + [429])
        self.ok(self.put(mail_origin=""))
        self.refused(evil.post(welcome), 409, "mail_origin_missing")

    def test_announcements_go_to_members_and_give_up_early(self):
        self.ok(self.put(mail_announcements_enabled="true"))
        with database(write=True) as conn:
            conn.execute("UPDATE users SET email=username || '@example.com'")
            for number in range(6):
                conn.execute("INSERT INTO users (id, username, username_key, password_hash, email, created_date, admission, disabled_at) VALUES (?,?,?,'x',?,'2026-01-01',?,?)",
                             (f"n{number}", f"n{number}", f"n{number}", f"n{number}@example.com", "pending" if number == 0 else "active", "2026-02-01" if number == 1 else None))
        note = lambda: (self.ok(self.admin.post("/api/admin/announcements", json={"title": "New\r\nBcc: x@example.com", "body": "Wool!"})), post._waiting.join())
        note()
        self.assertEqual(sorted(message["to"][0] for message in self.server.messages), sorted(f"{name}@example.com" for name in ("admin", "ana", "ben", "n2", "n3", "n4", "n5")))
        self.assertEqual({message["subject"] for message in self.server.messages}, {"Stitch Studio: New Bcc: x@example.com"})
        self.server.behave("bad_login")
        self.server.logins.clear()
        note()
        self.assertEqual(len(self.server.logins), 3)

    # ── addresses ──
    def test_when_two_addresses_are_the_same(self):
        key = lambda text: addresses.parse(text).key
        self.assertEqual(key(" Kim.Lee@Example.COM "), "kim.lee@example.com")
        self.assertEqual(addresses.parse(" Kim.Lee@Example.COM ").text, "Kim.Lee@Example.COM")
        self.assertEqual(key("kim@bücher.example"), key("KIM@XN--BCHER-KVA.example"))
        self.assertEqual(key("kim@ｅxample.com"), key("kim@example.com"))
        self.assertEqual(len({key(text) for text in ("kimlee@gmail.com", "kim.lee@gmail.com", "kimlee+a@gmail.com", "kimlee@googlemail.com")}), 4, "no guesses about providers")
        for text in ("", "kim", "@example.com", "kim@", "kim@host", "kim@example..com", "kim@-a.com", "kim@1.2.3.4", "kim@[1.2.3.4]", "a b@example.com", '"a b"@example.com', "kim@example.com.", ".kim@example.com",
                     "kim.@example.com", "k..m@example.com", "kim@example.com, lee@example.com", "Kim <kim@example.com>", "kim@example.com\nBcc: lee@example.com", "kim\r@example.com", "a@b@example.com",
                     "x" * 65 + "@example.com", "kim@" + "a" * 64 + ".com", "kim@" + "a." * 130 + "com", "kim@exa_mple.com", None, 5, ["kim@example.com"]):
            with self.subTest(text), self.assertRaises(addresses.Unusable) as refused:
                addresses.parse(text)
            self.assertEqual(refused.exception.code, "email_invalid")
        with self.assertRaises(addresses.Unusable) as refused:
            addresses.parse("jürgen@example.com")
        self.assertEqual(refused.exception.code, "email_international")

    # ── open registration ──
    def test_no_account_before_the_mailbox(self):
        self.mode("open")
        before = self.rows("SELECT COUNT(*) FROM users")[0][0]
        self.refused(self.send("/api/access/register", username="kim", password=PASSWORD), 409, "email_proof_needed")
        for body in ({}, {"email": "nobody"}, {"email": "kim@example.com", "username": "kim"}, {"email": "kim@example.com", "password": PASSWORD}, {"email": "kim@example.com", "is_admin": True}):
            self.assertEqual(self.send("/api/access/enroll", **body).status_code, 400)
        self.assertEqual(self.server.messages, [])
        client = TestClient(app)
        answer = self.send("/api/access/enroll", client, email="Kim@Example.com", language="de")
        self.assertEqual((answer.status_code, answer.json(), dict(client.cookies)), (202, {"state": "mail_sent"}, {}))
        [message] = self.server.messages
        self.assertEqual((message["to"], message["subject"], message["encrypted"]), (["Kim@example.com"], "Registrierung bei Stitch Studio abschließen", True))
        # Whatever somebody does now, there is nothing that could become a member.
        self.assertEqual(self.rows("SELECT COUNT(*) FROM users"), [(before,)])
        self.assertEqual(self.ok(self.admin.get("/api/auth/me"))["applicants_waiting"], 0)
        self.refused(self.enter("kim"), 401, "wrong_sign_in")
        self.refused(self.enter("Kim@Example.com"), 401, "wrong_sign_in")
        link = self.link_in(message)
        for _ in range(12):   # opening it, also by a program that looks at mail
            self.assertEqual(self.ok(self.send("/api/access/enroll/check", link=link))["email"], "Kim@Example.com")
        for name, password, code in (("", PASSWORD, "username_invalid"), ("ANA", PASSWORD, "username_taken"), ("aNa", PASSWORD, "username_taken"),
                                     ("kim", "short", "password_too_short")):
            self.refused(self.finish(link, name, password), 400, code)
        self.assertEqual(self.send("/api/access/enroll/complete", link=link, username="kim", password=PASSWORD, is_admin=True).status_code, 400)
        answer = self.finish(link, "kim", PASSWORD, client)
        self.assertEqual((answer.status_code, answer.json(), dict(client.cookies), "set-cookie" in answer.headers), (201, {"state": "joined", "username": "kim"}, {}, False))
        self.assertEqual(self.rows("SELECT admission, is_admin, email, language FROM users WHERE username='kim'"), [("active", 0, "Kim@Example.com", "de")])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions WHERE user_id=?", self.id_of("kim")), [(0,)])
        self.refused(self.finish(link, "lee"), 403, "link_invalid")
        self.assertEqual(self.ok(self.enter("kim"))["user"]["is_admin"], False)
        self.assertEqual(self.ok(self.enter("KIM"))["user"]["id"], self.id_of("kim"))   # ST-170: in any case, the same member
        [listed] = [person for person in self.ok(self.admin.get("/api/admin/users")) if person["username"] == "kim"]
        self.assertEqual((listed["email"], listed["verified_email"], listed["admission"]), ("Kim@Example.com", "Kim@Example.com", "active"))

    def test_an_address_of_a_member_gets_the_same_answer(self):
        self.proven(self.ana, "Ana@example.com")
        self.mode("open")
        answers = {(answer.status_code, answer.text) for answer in (self.enroll("ANA@example.com"), self.enroll("nobody@example.com"))}
        self.assertEqual(answers, {(202, '{"state":"mail_sent"}')})
        told, new = self.server.messages[1:]
        self.assertEqual((told["to"], told["subject"]), (["Ana@example.com"], "You already have an account at Stitch Studio"))
        self.assertNotIn("mail_link", told["text"])
        self.assertIn("mail_link=join.", new["text"])
        self.server.behave("bad_recipient")
        self.assertEqual({(answer.status_code, answer.text) for answer in (self.enroll("ana@example.com"), self.enroll("nobody@example.com"))},
                         {(424, self.enroll("third@example.com").text)})

    def test_an_address_that_only_was_typed_in_is_free(self):
        """Neither what an administrator wrote nor the try of a stranger keeps the owner of a mailbox out."""
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('ben')}/email", json={"email": "kim@example.com"}))
        self.mode("open")
        stranger, owner = self.link_for(), self.link_for("KIM@example.com")
        self.refused(self.send("/api/access/enroll/check", link=stranger), 403, "link_invalid")   # a newer one arrived
        self.assertEqual(self.finish(owner).status_code, 201)
        self.assertEqual(self.rows("SELECT address FROM mail_identities WHERE user_id=?", self.id_of("ben")), [])

    def test_a_failure_leaves_no_member_and_the_link_before(self):
        self.mode("open")
        first = self.link_for()
        for mode, certificate in (("bad_recipient", "right"), ("accept", "unknown"), ("cut", "right")):
            self.server.behave(mode, CERTIFICATES[certificate])
            answer = self.enroll()
            self.refused(answer, 424, "mail_failed")
            self.assertNotIn(TOLD, answer.text)
        self.server.behave("accept", CERTIFICATES["right"])
        self.ok(self.send("/api/access/enroll/check", link=first))
        self.ok(self.put(mail_enabled="false"))   # a link that has arrived needs no mail any more
        self.assertEqual(self.ok(TestClient(app).get("/api/access")), {"registration_mode": "open", "community": False, "social": False, "open_signup": False, "recovery": False})
        self.refused(self.enroll("lee@example.com"), 409, "mail_unavailable")
        self.assertEqual(self.finish(first).status_code, 201)
        self.ok(self.enter("kim"))

    def test_a_lost_answer_of_the_mail_server(self):
        """It took the message and hung up: the person hears of a failure, and the link that came all the same works."""
        self.mode("open")
        self.server.behave("taken_and_cut")
        self.refused(self.enroll(), 424, "mail_failed")
        link = self.link_in(self.server.messages[0])
        self.server.behave("accept")
        self.assertEqual(self.finish(link).status_code, 201)

    def test_one_link_makes_one_account(self):
        self.mode("open")
        link = self.link_for()
        with ThreadPoolExecutor(6) as pool:
            codes = sorted(pool.map(lambda number: self.finish(link, f"kim{number}").status_code, range(6)))
        self.assertEqual(codes, [201] + [403] * 5)
        self.server.behave("taken_and_cut")   # two links for one mailbox at the same time
        self.enroll("lee@example.com"), self.enroll("lee@example.com")
        links = [self.link_in(message) for message in self.server.messages[1:]]
        with ThreadPoolExecutor(2) as pool:
            codes = sorted(pool.map(lambda number: self.finish(links[number], f"lee{number}").status_code, range(2)))
        self.assertEqual(codes[0], 201)
        self.assertIn(codes[1], (403, 409))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_identities"), [(2,)])

    def test_the_way_in_is_decided_at_the_end(self):
        self.mode("open")
        for mode in ("invite_only", "approval_required"):
            link = self.link_for(f"{mode}@example.com")
            self.mode(mode)
            self.refused(self.finish(link), 403, "registration_closed")
            self.refused(self.enroll(), 403, "registration_closed")
            self.mode("open")
            self.refused(self.finish(link), 403, "link_invalid")   # opening it again does not bring old links back
        real = join.new_password_hash
        link = self.link_for()
        with mock.patch.object(join, "new_password_hash", lambda password: (self.mode("invite_only"), real(password))[1]):
            self.refused(self.finish(link), 403, "registration_closed")
        self.assertEqual(self.rows("SELECT username FROM users WHERE username='kim'"), [])

    def test_links_have_one_purpose_one_library_and_an_end(self):
        self.mode("open")
        mia = self.member()
        self.proven(mia, "mia@example.com")
        joining = self.link_for()
        self.ok(mia.put("/api/auth/email", json={"password": PASSWORD, "email": "mia2@example.com"}))
        links = {"join": joining, "address": self.link_in(self.server.messages[-1]), "reset": self.reset_link("mia@example.com")}
        ways = {"join": lambda link: self.finish(link), "address": lambda link: mia.post("/api/auth/email/confirm", json={"link": link}),
                "reset": lambda link: self.send("/api/auth/recovery/complete", link=link, password=NEW)}
        for way, use in ways.items():
            for purpose, link in links.items():
                for tried in ([link] if way != purpose else []) + [link.replace(purpose, way) + ("x" if way == purpose else ""), link.partition(".")[2], "", way + "."]:
                    attempts._attempts.clear()
                    self.refused(use(tried), 403, "link_invalid")
        attempts._attempts.clear()
        with database(write=True) as conn:
            name = library.name(conn)
            library.rename(conn)
        for way, use in ways.items():
            self.refused(use(links[way]), 403, "link_invalid")
        with database(write=True) as conn:
            conn.execute("UPDATE app_settings SET value=? WHERE key='library_id'", (name,))
            conn.execute("UPDATE mail_grants SET expires_at='2026-01-01'")
        for way, use in ways.items():
            self.refused(use(links[way]), 403, "link_invalid")
        self.assertEqual(self.enter("mia", PASSWORD).status_code, 200)

    def test_nothing_secret_is_kept_or_told(self):
        self.mode("open")
        self.proven(self.ana, "ana@example.com")
        links = [self.link_for(), self.reset_link("ana@example.com")]
        kept = self.everything()
        hashes = [row[0] for row in self.rows("SELECT token_sha256 FROM mail_grants")]
        self.assertEqual(len(hashes), 2)
        shown = " ".join(client.get(path).text for client in (self.admin, self.ana) for path in (
            "/api/admin/mail", "/api/admin/users", "/api/admin/access", "/api/admin/logs?source=all", "/api/admin/user-actions", "/api/auth/email", "/api/auth/me", "/api/access"))
        for link in links:
            secret = link.partition(".")[2]
            self.assertNotIn(secret, kept + shown + self.log.getvalue())
        for value in (*hashes, smtp_fixture.PASSWORD):
            self.assertNotIn(value, shown + self.log.getvalue())
        self.assertNotIn("ana@example.com", TestClient(app).get("/api/access").text)

    def test_strangers_do_not_make_it_write_to_the_world(self):
        self.mode("open")
        self.assertEqual([self.enroll().status_code for _ in range(4)], [202] * 3 + [429])
        self.assertEqual([self.enroll(f"kim{number}@example.com").status_code for number in range(7)], [202] * 6 + [429])   # ten from one place
        attempts._attempts.clear()
        with mock.patch.object(attempts, "start", return_value=True):   # many places
            codes = [self.enroll(f"lee{number}@example.com").status_code for number in range(60)]
            self.assertEqual((codes.count(202), codes[-1]), (post.MOST_FROM_STRANGERS - 9, 429))
            self.proven(self.ana, "ana@example.com")
            self.assertEqual(self.forgot("ana@example.com").status_code, 200)   # counted apart

    # ── one's own address ──
    def test_an_address_needs_the_account_and_the_mailbox(self):
        self.assertEqual(self.ok(self.ana.get("/api/auth/email")), {"entered": "", "verified": "", "waiting": None, "available": True})
        change = lambda **body: self.ana.put("/api/auth/email", json=body)
        self.refused(change(password="wrong password", email="ana@example.com"), 400, "wrong_password")
        self.refused(change(password=PASSWORD, email="ana"), 400, "email_invalid")
        shown = self.ok(change(password=PASSWORD, email="Ana@example.com"))
        self.assertEqual((shown["entered"], shown["verified"], shown["waiting"]["address"]), ("", "", "Ana@example.com"))
        [message] = self.server.messages
        self.assertNotIn(" ana", message["text"], "a stranger who gets this is not told any name")
        link = self.link_in(message)
        self.assertEqual(self.send("/api/auth/email/confirm", link=link).status_code, 401)
        self.refused(self.ben.post("/api/auth/email/confirm", json={"link": link}), 409, "link_other_account")
        self.forgot("ana@example.com")
        self.assertEqual(len(self.server.messages), 1, "an address that waits is no way back in")
        shown = self.ok(self.ana.post("/api/auth/email/confirm", json={"link": link}))
        self.assertEqual(shown, {"entered": "Ana@example.com", "verified": "Ana@example.com", "waiting": None, "available": True})
        self.refused(self.ana.post("/api/auth/email/confirm", json={"link": link}), 403, "link_invalid")
        self.ok(self.ana.get("/api/auth/me"))   # nobody was signed out

    def test_a_link_says_which_address_it_confirms(self):
        """Not the last one that was asked for: that message may never have gone out, and then the link before it still works."""
        look = lambda link, client=None: (client or self.ana).post("/api/auth/email/check", json={"link": link})
        waiting = lambda: (self.ok(self.ana.get("/api/auth/email"))["waiting"] or {}).get("address")
        self.ok(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": "first@example.com"}))
        first = self.link_in(self.server.messages[-1])
        self.server.behave("bad_recipient")
        self.refused(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": "second@example.com"}), 424, "mail_failed")
        self.server.behave("taken_and_cut")   # this one did go out, and nobody was told
        self.refused(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": "third@example.com"}), 424, "mail_failed")
        third = self.link_in(self.server.messages[-1])
        self.server.behave("accept")
        before = self.everything()
        self.assertEqual((self.ok(look(first)), self.ok(look(third)), waiting()), ({"email": "first@example.com"}, {"email": "third@example.com"}, "first@example.com"))
        self._nothing_changed(before)   # looking uses nothing up
        # Nobody else is told, and neither is whoever comes with another kind of link.
        self.assertEqual(look(first, TestClient(app)).status_code, 401)
        refused = look(first, self.ben)
        self.refused(refused, 409, "link_other_account")
        self.assertNotIn("first", refused.text)
        self.refused(look("join." + first.partition(".")[2]), 403, "link_invalid")
        self.refused(look("address.nothing"), 403, "link_invalid")
        self.assertEqual(look(first + "x" * 200).status_code, 400)
        # Somebody else confirmed the same mailbox in between.
        self.ok(self.ben.put("/api/auth/email", json={"password": PASSWORD, "email": "FIRST@example.com"}))
        theirs = self.link_in(self.server.messages[-1])
        self.assertEqual(self.ok(look(first))["email"], "first@example.com")
        shown = self.ok(self.ana.post("/api/auth/email/confirm", json={"link": first}))
        self.assertEqual((shown["verified"], shown["waiting"]), ("first@example.com", None))
        self.refused(look(theirs, self.ben), 409, "email_taken")
        self.refused(self.ben.post("/api/auth/email/confirm", json={"link": theirs}), 409, "email_taken")
        for used in (first, third):
            self.refused(look(used), 403, "link_invalid")

    def test_the_address_before_stays_until_the_new_one_is_proven(self):
        self.proven(self.ana, "old@example.com")
        self.ok(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": "new@example.com"}))
        link = self.link_in(self.server.messages[-1])
        self.assertEqual(self.ok(self.ana.get("/api/auth/email"))["verified"], "old@example.com")
        reset = self.reset_link("old@example.com")
        self.assertEqual(self.server.messages[-1]["to"], ["old@example.com"])
        self.ok(self.ana.post("/api/auth/email/confirm", json={"link": link}))
        post._waiting.join()
        self.assertEqual((self.server.messages[-1]["to"], self.server.messages[-1]["subject"]), (["old@example.com"], "Your Stitch Studio account has another email address now"))
        self.refused(self.send("/api/auth/recovery/check", link=reset), 403, "link_invalid")
        sent = len(self.server.messages)
        self.forgot("old@example.com")
        self.assertEqual(len(self.server.messages), sent)
        self.assertEqual(self.ok(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": ""})), {"entered": "", "verified": "", "waiting": None, "available": True})
        self.forgot("new@example.com")
        post._waiting.join()
        self.assertEqual([message["subject"] for message in self.server.messages[sent:]], ["Your Stitch Studio account has another email address now"])

    def test_one_mailbox_has_one_account(self):
        self.proven(self.ben, "shared@example.com")
        answer = self.ok(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": "Shared@example.com"}))
        self.assertEqual(answer["waiting"]["address"], "Shared@example.com")   # the same as for any other address
        self.assertEqual((self.server.messages[-1]["to"], "mail_link" in self.server.messages[-1]["text"]), (["shared@example.com"], False))
        # Both ask before either of them confirms.
        people = [self.member("mia"), self.member("noa")]
        self.server.messages.clear()
        for person in people:
            self.ok(person.put("/api/auth/email", json={"password": PASSWORD, "email": "both@example.com"}))
        links = [self.link_in(message) for message in self.server.messages]
        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(lambda number: people[number].post("/api/auth/email/confirm", json={"link": links[number]}), range(2)))
        self.assertEqual(sorted(answer.status_code for answer in answers), [200, 409])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_identities WHERE address_key='both@example.com'"), [(1,)])

    def test_what_an_administrator_types_in_proves_nothing(self):
        self.proven(self.ana, "ana@example.com")
        ana = f"/api/admin/users/{self.id_of('ana')}"
        self.refused(self.admin.put(f"{ana}/email", json={"email": "nonsense"}), 400, "email_invalid")
        self.ok(self.admin.put(f"{ana}/email", json={"email": "Admin.Says@example.com"}))
        self.assertEqual([(person["email"], person["verified_email"]) for person in self.ok(self.admin.get("/api/admin/users")) if person["username"] == "ana"],
                         [("Admin.Says@example.com", "ana@example.com")])
        sent = len(self.server.messages)
        self.forgot("admin.says@example.com")
        self.assertEqual(len(self.server.messages), sent)
        self.assertEqual(self.reset_link("ana@example.com")[:6], "reset.")
        self.ok(self.admin.put(f"{ana}/email", json={"email": ""}))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_identities"), [(0,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)])
        self.mode("approval_required")   # neither do an approval and an invitation
        self.assertEqual(self.send("/api/access/register", username="kim", password=PASSWORD).status_code, 202)
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('kim')}/admission", json={"decision": "active", "seen": "pending"}))
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('kim')}/email", json={"email": "kim@example.com"}))
        self.forgot("kim@example.com")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)])

    def test_links_do_not_outlast_what_happens_to_the_account(self):
        mia = self.member()
        path = f"/api/admin/users/{self.id_of('mia')}"
        self.proven(mia, "mia@example.com")

        def both():
            post._sent.clear()
            before = len(self.server.messages)
            self.ok(mia.put("/api/auth/email", json={"password": PASSWORD, "email": "next@example.com"}))
            return self.link_in(self.server.messages[before]), self.reset_link("mia@example.com")
        for what in (lambda: self.admin.put(f"{path}/reset-password", json={}), lambda: self.admin.put(path, json={"active": False})):
            address, reset = both()
            self.ok(what())
            self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)])
            self.refused(self.send("/api/auth/recovery/complete", link=reset, password=NEW), 403, "link_invalid")
            with database(write=True) as conn:
                conn.execute("UPDATE users SET disabled_at=NULL, temporary_until=NULL, password_hash=(SELECT password_hash FROM users WHERE username='ana') WHERE username='mia'")
            mia = self.sign_in("/api/auth/login", "mia")
            self.refused(mia.post("/api/auth/email/confirm", json={"link": address}), 403, "link_invalid")
        address, reset = both()
        self.ok(self.admin.put(f"{path}/email", json={"email": "other@example.com"}))
        self.refused(mia.post("/api/auth/email/confirm", json={"link": address}), 403, "link_invalid")
        self.ok(self.admin.put(path, json={"active": False}))
        self.assertEqual(self.admin.delete(path).status_code, 200)
        self.assertEqual(self.rows("SELECT (SELECT COUNT(*) FROM mail_grants) + (SELECT COUNT(*) FROM mail_identities)"), [(0,)])

    # ── a welcome that an administrator sends ──
    def welcomed(self, name="mia", email="Mia@example.com", own_password=False):
        """A new account with the address an administrator typed in, and the welcome to it. Answers with its temporary password and the link."""
        made = self.ok(self.admin.post("/api/admin/users", json={"username": name, "email": email, **({"password": PASSWORD} if own_password else {})}))
        return made.get("temporary_password"), self.welcome_link(name)

    def welcome_link(self, name):
        before = len(self.server.messages)
        self.ok(self.admin.post(f"/api/admin/users/{self.id_of(name)}/welcome-mail"))
        message = self.server.wait_for(before + 1)[before]
        link = self.link_in(message)
        self.assertEqual(link.partition(".")[0], "welcome")
        return link

    def first_sign_in(self, name, temporary):
        client = TestClient(app)
        answer = self.ok(client.post("/api/auth/login", json={"username": name, "password": temporary}))
        self.assertTrue(answer["user"]["must_change_password"])
        client.headers["X-CSRF-Token"] = client.cookies["knitting_csrf"]
        return client

    def first_password(self, client, temporary, link):
        answer = client.put("/api/auth/change-password", json={"old_password": temporary, "new_password": NEW, "mail_link": link})
        if "knitting_csrf" in answer.cookies:   # a new sign-in for this device
            client.headers["X-CSRF-Token"] = answer.cookies["knitting_csrf"]
        return answer

    def proof_of(self, name):
        return self.rows("SELECT address FROM mail_identities WHERE user_id=?", self.id_of(name))

    def test_a_welcome_proves_the_address_with_the_first_password(self):
        temporary, link = self.welcomed()
        [message] = self.server.messages
        self.assertEqual((message["to"], temporary in message["text"], "mia" in message["text"]), (["Mia@example.com"], False, True))
        self.assertEqual(self.proof_of("mia"), [], "sending it proves nothing")
        self.assertEqual(self.ok(self.admin.post(f"/api/admin/users/{self.id_of('mia')}/welcome-mail")), {"message": "Sent"})
        newer = self.link_in(self.server.wait_for(2)[1])
        client = self.first_sign_in("mia", temporary)
        self.assertEqual(client.post("/api/auth/email/check", json={"link": newer}).status_code, 403, "not before the first password")
        answer = self.first_password(client, temporary, link)   # a newer one was sent, so this one ended
        self.assertEqual((answer.status_code, answer.json()["email_problem"], self.proof_of("mia")), (200, "link_invalid", []))
        self.assertFalse(answer.json()["user"]["must_change_password"], "the password changed all the same")
        # Again, with the newer one.
        temporary = self.ok(self.admin.put(f"/api/admin/users/{self.id_of('mia')}/reset-password", json={}))["temporary_password"]
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)], "a new password ends a welcome too")
        newest = self.welcome_link("mia")
        sent = len(self.server.messages)
        client = self.first_sign_in("mia", temporary)
        answer = self.ok(self.first_password(client, temporary, newest))
        self.assertEqual((answer["email_confirmed"], answer["user"]["must_change_password"], "email_problem" in answer), ("Mia@example.com", False, False))
        self.assertEqual(self.ok(client.get("/api/auth/email")), {"entered": "Mia@example.com", "verified": "Mia@example.com", "waiting": None, "available": True})
        post._waiting.join()
        self.assertEqual(len(self.server.messages), sent, "no second message, and nothing else to do")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)])
        self.assertEqual([person["verified_email"] for person in self.ok(self.admin.get("/api/admin/users")) if person["username"] == "mia"], ["Mia@example.com"])
        self.assertEqual(self.reset_link("mia@example.com")[:6], "reset.", "now a forgotten password can go to it")
        self.refused(client.post("/api/auth/email/confirm", json={"link": newest}), 403, "link_invalid")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM user_action_log WHERE action='recovery_address_confirmed'"), [(1,)])

    def test_a_welcome_to_somebody_who_has_a_password_already(self):
        """Like the accounts from before there were such links: signing in and then opening it is all."""
        _, link = self.welcomed(own_password=True)
        mia = self.sign_in("/api/auth/login", "mia")
        self.assertEqual(self.ok(mia.post("/api/auth/email/check", json={"link": link})), {"email": "Mia@example.com"})
        self.assertEqual(self.ok(mia.post("/api/auth/email/confirm", json={"link": link}))["verified"], "Mia@example.com")
        self.assertEqual(self.proof_of("mia"), [("Mia@example.com",)])
        self.ok(mia.get("/api/auth/me"))

    def test_a_welcome_proves_nothing_for_anybody_else(self):
        temporary, link = self.welcomed()
        other, _ = self.welcomed("noa", "noa@example.com")
        for client in (TestClient(app), self.ana):
            self.assertIn(client.post("/api/auth/email/confirm", json={"link": link}).status_code, (401, 409))
        self.refused(self.ana.post("/api/auth/email/confirm", json={"link": link}), 409, "link_other_account")
        self.assertEqual(TestClient(app).get("/api/auth/email/confirm").status_code, 405, "fetching an address uses nothing up")
        noa = self.first_sign_in("noa", other)
        answer = self.ok(self.first_password(noa, other, link))
        self.assertEqual((answer["email_problem"], self.proof_of("noa"), self.proof_of("mia")), ("link_other_account", [], []))
        for wrong in ("join." + link.partition(".")[2], "reset." + link.partition(".")[2], "welcome.preview", link + "x"):
            client = self.first_sign_in("mia", temporary)
            self.assertEqual(client.post("/api/auth/email/check", json={"link": wrong}).status_code, 403)
        # It still works for its own account.
        mia = self.first_sign_in("mia", temporary)
        self.assertEqual(self.ok(self.first_password(mia, temporary, link))["email_confirmed"], "Mia@example.com")

    def test_a_welcome_ends_with_what_happens_to_the_account(self):
        temporary, link = self.welcomed()
        mia = f"/api/admin/users/{self.id_of('mia')}"
        self.ok(self.admin.put(f"{mia}/email", json={"email": "other@example.com"}))
        client = self.first_sign_in("mia", temporary)
        self.assertEqual((self.ok(self.first_password(client, temporary, link))["email_problem"], self.proof_of("mia")), ("link_invalid", []))
        temporary = self.ok(self.admin.put(f"{mia}/reset-password", json={}))["temporary_password"]
        link = self.welcome_link("mia")
        with database(write=True) as conn:
            conn.execute("UPDATE mail_grants SET expires_at='2000-01-01T00:00:00'")
        client = self.first_sign_in("mia", temporary)
        self.assertEqual(self.ok(self.first_password(client, temporary, link))["email_problem"], "link_invalid")
        # Somebody else proved the mailbox: then there is no welcome that could.
        self.proven(self.ben, "taken@example.com")
        self.ok(self.admin.put(f"{mia}/email", json={"email": "TAKEN@example.com"}))
        sent = len(self.server.messages)
        self.refused(self.admin.post(f"{mia}/welcome-mail"), 409, "email_taken")
        self.assertEqual((len(self.server.messages), self.rows("SELECT COUNT(*) FROM mail_grants WHERE user_id=?", self.id_of("mia"))), (sent, [(0,)]))

    def test_a_lost_answer_to_the_first_password(self):
        temporary, link = self.welcomed()
        client = self.first_sign_in("mia", temporary)
        self.ok(self.first_password(client, temporary, link))   # and nobody heard the answer
        self.assertIn(self.first_password(client, temporary, link).status_code, (400, 401))
        mia = TestClient(app)
        self.ok(mia.post("/api/auth/login", json={"username": "mia", "password": NEW}))
        mia.headers["X-CSRF-Token"] = mia.cookies["knitting_csrf"]
        self.refused(mia.post("/api/auth/email/confirm", json={"link": link}), 403, "link_invalid")
        shown = self.ok(mia.get("/api/auth/email"))
        self.assertEqual((shown["entered"], shown["verified"]), ("Mia@example.com", "Mia@example.com"), "which is how a screen finds out")

    def test_a_preview_of_the_welcome_proves_nothing(self):
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('admin')}/email", json={"email": "admin@example.com"}))
        self.ok(self.send("/api/admin/mail/templates/test", self.admin, subject="Hi {USERNAME}", text="Open {LINK} now"))
        self.assertEqual(self.server.messages[-1]["text"].replace("\r\n", "\n").strip(), f"Open {ORIGIN}/#mail_link=welcome.preview now")
        self.assertEqual((self.rows("SELECT COUNT(*) FROM mail_grants"), self.rows("SELECT COUNT(*) FROM mail_identities")), ([(0,)], [(0,)]))
        # A welcome of its own, from before there was {LINK}, gets the link all the same, in the language of the account.
        self.ok(self.put(mail_tmpl_welcome_subject="Hello {USERNAME}", mail_tmpl_welcome_body="Hi {USERNAME}, see {APP_URL}."))
        self.ok(self.admin.post("/api/admin/users", json={"username": "mia", "email": "mia@example.com"}))
        with database(write=True) as conn:
            conn.execute("UPDATE users SET language='de' WHERE username='mia'")
        link = self.welcome_link("mia")
        text = self.server.messages[-1]["text"].replace("\r\n", "\n")
        self.assertTrue(text.startswith(f"Hi mia, see {ORIGIN}.\n\nÖffnen Sie diesen Link"), text)
        self.assertIn(f"{ORIGIN}/#mail_link={link}\n", text)

    # ── a forgotten password ──
    def test_asking_tells_nothing_and_changes_nothing(self):
        self.proven(self.ana, "ana@example.com")
        off = self.member("off")
        self.proven(off, "off@example.com")
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('off')}", json={"active": False}))
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('ben')}/email", json={"email": "ben@example.com"}))
        before, sessions = self.rows("SELECT * FROM users ORDER BY id"), self.rows("SELECT * FROM sessions ORDER BY token")
        self.server.messages.clear()
        self.server.behave("stall")   # with the mail server as slow as it can be
        slow, quick = [], []
        with mock.patch.object(mail, "STEP_SECONDS", 1.0), mock.patch.object(post, "AGAIN_AFTER", 0):
            for email, into in (("ana@example.com", slow), ("nobody@example.com", quick), ("off@example.com", quick), ("ben@example.com", quick)):
                began = time.monotonic()
                answer = self.send("/api/auth/forgot-password", email=email)
                into.append((time.monotonic() - began, answer.status_code, answer.text))
            post._waiting.join()
        self.assertEqual(len({item[1:] for item in slow + quick}), 1)
        self.assertLess(max(item[0] for item in slow + quick), 0.5, "nobody waits for the mail server, so time tells nothing either")
        self.server.behave("accept")
        for email in ("ANA@example.com", "nobody@example.com", "off@example.com", "ben@example.com"):
            self.forgot(email)
        self.assertEqual([message["to"] for message in self.server.messages], [["ana@example.com"]])
        self.assertEqual((self.rows("SELECT * FROM users ORDER BY id"), self.rows("SELECT * FROM sessions ORDER BY token")), (before, sessions))
        self.ok(self.ana.get("/api/auth/me"))
        self.refused(self.forgot("nonsense"), 400, "email_invalid")
        attempts._attempts.clear()
        codes = {email: [self.forgot(email).status_code for _ in range(2)] for email in ("ana@example.com", "nobody@example.com")}
        self.assertEqual(codes["ana@example.com"], codes["nobody@example.com"])

    def test_a_link_sets_the_password_and_ends_every_sign_in(self):
        mia = self.member()
        self.proven(mia, "mia@example.com")
        secret = self.ok(mia.get("/api/auth/2fa/setup"))["secret"]
        self.ok(mia.post("/api/auth/2fa/verify", json={"code": pyotp.TOTP(secret).now()}))
        waiting = self.ok(self.enter("mia"))["challenge_token"]
        link = self.reset_link("mia@example.com")
        self.assertEqual(self.ok(self.send("/api/auth/recovery/check", link=link)), {"username": "mia"})
        self.refused(self.send("/api/auth/recovery/complete", link=link, password="short"), 400, "password_too_short")
        self.ok(mia.get("/api/auth/me"))
        self.ok(mia.put("/api/auth/email", json={"password": PASSWORD, "email": "next@example.com"}))
        next_link = self.link_in(self.server.messages[-1])
        self.server.behave("bad_recipient")   # the notice afterwards can fail, and nothing else does
        client = TestClient(app)
        answer = self.send("/api/auth/recovery/complete", client, link=link, password=NEW)
        self.assertEqual((self.ok(answer), dict(client.cookies)), ({"state": "password_set", "username": "mia"}, {}))
        post._waiting.join()
        self.assertEqual(mia.get("/api/auth/me").status_code, 401)
        self.refused(self.send("/api/auth/2fa/challenge", challenge_token=waiting, code=pyotp.TOTP(secret).now()), 401, "challenge_expired")
        self.refused(self.enter("mia"), 401, "wrong_sign_in")
        again = self.ok(self.enter("mia", NEW))
        self.assertTrue(again["needs_2fa"], "the second factor stays")
        self.ok(self.send("/api/auth/2fa/challenge", challenge_token=again["challenge_token"], code=pyotp.TOTP(secret).now()))
        self.refused(self.send("/api/auth/recovery/complete", link=link, password=NEW + "2"), 403, "link_invalid")
        self.assertEqual(self.rows("SELECT COUNT(*) FROM mail_grants"), [(0,)], next_link)
        for other in (self.ana, self.ben, self.admin):
            self.ok(other.get("/api/auth/me"))
        self.assertEqual([json.loads(row[0]) for row in self.rows("SELECT metadata_json FROM user_action_log WHERE action='password_updated'")], [{"method": "email"}])

    def test_of_two_only_one_resets(self):
        mia = self.member()
        self.proven(mia, "mia@example.com")
        link = self.reset_link("mia@example.com")
        with ThreadPoolExecutor(5) as pool:
            answers = list(pool.map(lambda number: self.send("/api/auth/recovery/complete", link=link, password=f"{NEW}-{number}").status_code, range(5)))
        self.assertEqual(sorted(answers), [200] + [403] * 4)
        self.assertEqual(self.enter("mia", f"{NEW}-{answers.index(200)}").status_code, 200)
        # An administrator turns the account off while the new password is being hashed.
        post._sent.clear()
        attempts._attempts.clear()
        link, real = self.reset_link("mia@example.com"), own.new_password_hash
        off = lambda password: (self.ok(self.admin.put(f"/api/admin/users/{self.id_of('mia')}", json={"active": False})), real(password))[1]
        with mock.patch.object(own, "new_password_hash", off):
            self.refused(self.send("/api/auth/recovery/complete", link=link, password=NEW), 403, "link_invalid")
        self.refused(self.enter("mia", f"{NEW}-{answers.index(200)}"), 403, "account_disabled")

    def test_a_temporary_password_is_replaced_too(self):
        mia = self.member()
        self.proven(mia, "mia@example.com")
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('mia')}/reset-password", json={}))
        self.ok(self.send("/api/auth/recovery/complete", link=self.reset_link("mia@example.com"), password=NEW))
        self.assertEqual(self.ok(self.enter("mia", NEW))["user"]["must_change_password"], False)
        self.ok(self.admin.put(f"/api/admin/users/{self.id_of('mia')}/reset-password", json={}))   # and an administrator still can

    def test_a_mail_server_that_comes_back_gets_it_the_second_time(self):
        self.proven(self.ana, "ana@example.com")
        self.server.messages.clear()
        real, calls = mail.send_mail, []

        def first_fails(*args):
            calls.append(args)
            if len(calls) == 1:
                raise mail.NotSent("unreachable")
            return real(*args)
        with mock.patch.object(post, "send_mail", first_fails):
            self.forgot("ana@example.com")
            self.assertEqual((len(calls), len(self.server.messages)), (2, 1))
            self.server.behave("bad_recipient")
            calls.clear()
            calls.append(None)
            self.forgot("ana@example.com")
            self.assertEqual(len(calls), 2, "a refusal is final")

    def test_without_mail_an_administrator_helps(self):
        self.proven(self.ana, "ana@example.com")
        link = self.reset_link("ana@example.com")
        self.ok(self.put(mail_enabled="false"))
        sent = len(self.server.messages)
        answers = {(answer.status_code, answer.text) for answer in (self.forgot("ana@example.com"), self.forgot("nobody@example.com"), TestClient(app).post("/api/auth/forgot-password"))}
        self.assertEqual(len(answers), 1)
        self.assertIn("ask_administrator", answers.pop()[1])
        self.assertEqual(len(self.server.messages), sent)
        self.ok(self.send("/api/auth/recovery/check", link=link))
        self.refused(self.ana.put("/api/auth/email", json={"password": PASSWORD, "email": "next@example.com"}), 409, "mail_unavailable")

    def test_the_database_itself_refuses(self):
        with closing(sqlite3.connect(DB_PATH, isolation_level=None)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            ana = self.id_of("ana")
            grant = "INSERT INTO mail_grants (purpose, user_id, address, address_key, token_sha256, created_at, expires_at) VALUES (?,?,'a','a',?,'x','x')"
            for values in (("join", ana, "1"), ("reset", None, "2"), ("address", None, "3"), ("other", ana, "4"), ("reset", "nobody", "5")):
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(grant, values)
            conn.execute("INSERT INTO mail_identities VALUES (?,'a@example.com','a@example.com','x')", (ana,))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO mail_identities VALUES (?,'A@example.com','a@example.com','x')", (self.id_of("ben"),))


if __name__ == "__main__":
    unittest.main()
