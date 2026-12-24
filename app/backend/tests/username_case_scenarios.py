"""ST-170: a username signs in whatever its case. Run by test_username_case.py in a fresh process with disposable storage.

Admin, admin and ADMIN are one account. The account keeps the spelling it was made with; its password, two-step check,
admission and being turned off count exactly as before. Case is folded the Unicode way (casefold) and canonically
equivalent spellings are one (NFC); nothing else is folded. All accounts here are invented.
"""
import sqlite3
import unicodedata
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pyotp
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.access import registration
from app.auth import attempts, identity
from app.core.database import database
from app.core.paths import DB_PATH
from app.db.versions import v0046_username_keys
from app.main import app
from project_scenarios import PASSWORD, Household

YPO = chr(0x345)   # COMBINING GREEK YPOGEGRAMMENI, which case folding makes an iota


class UsernameCase(Household):
    maxDiff = None

    def setUp(self):
        attempts._attempts.clear()
        self.addCleanup(self.tidy)

    def tidy(self):
        with database(write=True) as conn:
            conn.execute("DELETE FROM invitations")
            for (user,) in conn.execute("SELECT id FROM users WHERE username NOT IN ('admin','ana','ben')").fetchall():
                conn.execute("DELETE FROM sessions WHERE user_id=?", (user,))
                conn.execute("DELETE FROM user_action_log WHERE user_id=?", (user,))
                conn.execute("DELETE FROM users WHERE id=?", (user,))
            conn.execute("UPDATE access_policy SET registration_mode='invite_only', revision=revision+1")
        attempts._attempts.clear()

    # ── helpers ──
    def make(self, name, **more):
        return self.admin.post("/api/admin/users", json={"username": name, "password": PASSWORD, **more})

    def enter(self, name, password=PASSWORD):
        return TestClient(app).post("/api/auth/login", json={"username": name, "password": password})

    def who(self, name, password=PASSWORD):
        answer = self.ok(self.enter(name, password))
        return answer["user"]["id"], answer["user"]["username"]

    def join(self, name, **more):
        return TestClient(app).post("/api/access/register", json={"username": name, "password": PASSWORD, **more})

    def policy(self, **changes):
        now = self.ok(self.admin.get("/api/admin/access"))
        return self.ok(self.admin.put("/api/admin/access", json={**{key: now[key] for key in now if key != "effective"}, **changes}))

    def accounts(self, name):
        return self.rows("SELECT id, username FROM users WHERE username_key=?", identity.username_key(name))

    # ── sign-in ──
    def test_any_case_signs_in_to_the_same_account_which_keeps_its_spelling(self):
        made = self.ok(self.make("Mika"))
        for name in ("Mika", "mika", "MIKA", "mIKA", "  Mika  "):
            self.assertEqual(self.who(name), (made["id"], "Mika"), name)
        self.assertEqual(self.rows("SELECT username, username_key FROM users WHERE id=?", made["id"]), [("Mika", "mika")])
        # what the account owns and how it is listed are under the one id and spelling
        self.assertEqual([user["username"] for user in self.ok(self.admin.get("/api/admin/users")) if user["id"] == made["id"]], ["Mika"])

    def test_the_password_keeps_its_case(self):
        self.ok(self.make("Mika"))
        for password in (PASSWORD.upper(), PASSWORD.capitalize()):
            self.refused(self.enter("mika", password), 401, "wrong_sign_in")
        self.refused(self.enter("nobody-here"), 401, "wrong_sign_in")   # the same answer as for an unknown name

    def test_turned_off_and_waiting_accounts_are_refused_in_any_case(self):
        off = self.ok(self.make("Odile"))
        self.ok(self.admin.put(f"/api/admin/users/{off['id']}", json={"active": False}))
        for name in ("odile", "ODILE"):
            self.refused(self.enter(name), 403, "account_disabled")
        self.policy(registration_mode="approval_required")
        self.assertEqual(self.join("Wren").status_code, 202)
        for name in ("wren", "WREN"):
            self.refused(self.enter(name), 403, "account_pending")

    def test_the_two_step_check_still_comes_after_the_password(self):
        made = self.ok(self.make("Tove"))
        secret = pyotp.random_base32()
        with database(write=True) as conn:
            conn.execute("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE id=?", (secret, made["id"]))
        self.refused(self.enter("TOVE", PASSWORD.upper()), 401, "wrong_sign_in")
        client = TestClient(app)
        first = self.ok(client.post("/api/auth/login", json={"username": "tOVE", "password": PASSWORD}))
        self.assertEqual((first.get("needs_2fa"), "user" in first), (True, False))
        self.refused(client.post("/api/auth/2fa/challenge", json={"challenge_token": first["challenge_token"], "code": "000000"}), 401, "wrong_code")
        done = self.ok(client.post("/api/auth/2fa/challenge", json={"challenge_token": first["challenge_token"], "code": pyotp.TOTP(secret).now()}))
        self.assertEqual((done["user"]["id"], done["user"]["username"]), (made["id"], "Tove"))

    def test_guesses_in_another_case_are_the_same_account_to_the_limit(self):
        self.ok(self.make("Mika"))
        for name in ("MIKA", "Mika", "mika"):
            self.refused(self.enter(name, "not-the-password"), 401, "wrong_sign_in")
        self.assertEqual([key for _, key in attempts._attempts["testclient"]], ["mika"] * 3)
        self.who("mIkA")   # signing in forgets this account's guesses, in whichever case they were made
        self.assertNotIn("testclient", attempts._attempts)
        for _ in range(attempts.MOST):
            self.enter("MIKA", "not-the-password")
        self.refused(self.enter("mika"), 429, "too_many_attempts")   # casing buys no more guesses

    # ── one account for each name, whoever makes it ──
    def test_every_way_of_making_an_account_refuses_another_case(self):
        self.refused(self.make("ANA"), 400, "username_taken")
        self.refused(self.make("Ben"), 400, "username_taken")
        self.policy(registration_mode="approval_required")   # open needs a mailbox first
        self.refused(self.join("Ana"), 400, "username_taken")
        self.refused(self.admin.post("/api/admin/invitations", json={"days": 1, "username": "BEN"}), 400, "username_taken")
        with database() as conn:   # mail/join.py asks the same before it makes the account
            for name in ("ANA", "aNa"):
                with self.assertRaises(HTTPException) as refused:
                    registration._free(conn, name)
                self.assertEqual(refused.exception.detail["code"], "username_taken")
        self.refused(TestClient(app).post("/api/setup/admin", json={"username": "ADMIN", "password": PASSWORD}), 409, "setup_done")
        self.assertEqual([len(self.accounts(name)) for name in ("ana", "ben", "admin")], [1, 1, 1])

    def test_an_invitation_for_one_name_is_used_with_that_spelling_only_as_before(self):
        made = self.ok(self.admin.post("/api/admin/invitations", json={"days": 7, "username": "kim"}))
        self.refused(self.join("Kim", invitation=made["invitation"]), 409, "invitation_other_name")
        self.ok(self.join("kim", invitation=made["invitation"]))
        self.assertEqual(self.who("KIM")[1], "kim")

    def test_of_many_at_the_same_time_one_account_is_made(self):
        def admin_client():
            client = TestClient(app)
            client.cookies.update(self.admin.cookies)
            client.headers["X-CSRF-Token"] = self.admin.headers["X-CSRF-Token"]
            return client
        names = ("Pia", "PIA", "pia", "pIA", "Pia", "piA")
        with ThreadPoolExecutor(len(names)) as pool:
            answers = list(pool.map(lambda name: admin_client().post("/api/admin/users", json={"username": name, "password": PASSWORD}), names))
        self.assertEqual(sorted(answer.status_code for answer in answers), [200] + [400] * 5)
        self.assertTrue(all(answer.json()["detail"]["code"] == "username_taken" for answer in answers if answer.status_code == 400))
        self.assertEqual(len(self.accounts("pia")), 1)
        self.policy(registration_mode="approval_required")
        with ThreadPoolExecutor(6) as pool:
            joined = list(pool.map(lambda name: self.join(name).status_code, ("Sol", "SOL", "sol", "sOL", "Sol", "soL")))
        self.assertEqual(sorted(joined), [202] + [400] * 5)
        self.assertEqual(len(self.accounts("sol")), 1)

    def test_the_database_decides_without_the_question_before(self):
        """Two writers that did not ask first: the unique key refuses the second, with the answer for a taken name."""
        def write(name):
            try:
                with database(write=True) as conn:
                    identity.add_user(conn, id=f"raw-{name}", username=name, password_hash="x", is_admin=0, created_date="2026-12-24")
                return "made"
            except HTTPException as refused:
                return refused.detail["code"]
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sorted(pool.map(write, ("Quin", "QUIN", "quin", "qUIN"))), ["made"] + ["username_taken"] * 3)

    def test_no_account_without_its_key(self):
        def insert(name, key, *column):
            with closing(sqlite3.connect(DB_PATH)) as conn, conn:
                conn.execute(f"INSERT INTO users (id, username, password_hash, created_date{''.join(', ' + c for c in column)}) VALUES (?,?,'x','2026-12-24'{', ?' * len(column)})",
                             (f"raw-{name}", name, *([key] if column else [])))
        for name, key, column in (("Raw", None, ()), ("Raw", "", ("username_key",)), ("Raw", "Raw", ("username_key",)), ("Raw", "rawx", ("username_key",)),
                                  ("Grüße", "Grüße", ("username_key",))):
            with self.assertRaises(sqlite3.IntegrityError) as refused:
                insert(name, key, *column)
            self.assertIn("username_key_required", str(refused.exception), (name, key))
        with self.assertRaises(sqlite3.IntegrityError) as refused:
            insert("ANA", "ana", "username_key")
        self.assertIn("UNIQUE constraint failed: users.username_key", str(refused.exception))
        with closing(sqlite3.connect(DB_PATH)) as conn, conn:
            for change in ("username_key=NULL", "username_key='Ana'", "username='ANNA'"):
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(f"UPDATE users SET {change} WHERE username='ana'")
        self.assertEqual(self.rows("SELECT username, username_key FROM users WHERE username='ana'"), [("ana", "ana")])

    # ── which names are the same ──
    def test_unicode_case_and_canonical_spellings_are_one_name(self):
        for made, others in (("Straße", ("STRASSE", "strasse", "STRAẞE")), ("ΣΟΦΊΑ", ("σοφία", "Σοφία")),
                             ("Οδυσσεας", ("ΟΔΥΣΣΕΑΣ", "οδυσσεασ")), ("Zoë", ("zoë", "ZOË", "ZOË")), ("Дарья", ("ДАРЬЯ", "дарья")),
                             ("ﬁona", ("fiona", "FIONA", "ﬁONA")),   # full case folding: the ligature is f and i
                             ("ᾼλφα", ("ᾳλφα", "α" + YPO + "λφα", "Α" + YPO + "λφα", "αιλφα", "ΑΙΛΦΑ"))):
            account = self.ok(self.make(made))
            for other in others:
                self.refused(self.make(other), 400, "username_taken")
                self.assertEqual(self.who(other), (account["id"], made), other)
        self.assertEqual(self.who("ΟΔΥΣΣΕΑς")[1], "Οδυσσεας")   # a final sigma is a sigma

    def test_nothing_else_is_folded(self):
        """Compatibility forms that case folding leaves as they are, inner spaces and the dotted capital I are other names
        here (an administrator may make them; registering for oneself still refuses lookalikes, as before)."""
        for first, second in (("Ａbe", "Abe"), ("Ann Lee", "Ann  Lee"), ("x²", "x2"), ("İnci", "inci"), ("ℌal", "Hal")):
            one, two = self.ok(self.make(first)), self.ok(self.make(second))
            self.assertNotEqual(one["id"], two["id"])
            self.assertEqual((self.who(first), self.who(second)), ((one["id"], first), (two["id"], second)))
        self.policy(registration_mode="approval_required")   # open needs a mailbox first
        self.refused(self.join("ＡBE"), 400, "username_taken")   # the lookalike rule of registration, unchanged

    def test_the_upgrade_folds_as_the_app_does(self):
        for name in ("Admin", "Straße", "ΣΟΦΊΑ", "Οδυσσεας", "Zoë", "ﬁona", "İnci", "ǅemal", "ﾊﾟ", "Ꭰꭰ", "a b", "@x"):
            self.assertEqual(v0046_username_keys._key(name), identity.username_key(name), name)
            self.assertEqual(identity.username_key(identity.username_key(name)), identity.username_key(name), name)
            self.assertTrue(unicodedata.is_normalized("NFC", identity.username_key(name)), name)
        # Unicode's own reason for decomposing before folding (D145): U+0345 and the Greek letters written with it.
        for family, key in ((("ᾼ", "ᾳ", "α" + YPO, "Α" + YPO, "αι", "ΑΙ", "Αι"), "αι"), (("ᾈ", "ᾀ", "ἀ" + YPO, "ἀι", "ἈΙ"), "ἀι")):
            self.assertEqual({identity.username_key(name) for name in family}, {key}, family)
            self.assertEqual({v0046_username_keys._key(name) for name in family}, {key}, family)

    # ── what finds people by name ──
    def test_sharing_finds_a_person_in_any_case(self):
        self.ok(self.make("Ἀλίκη")), self.ok(self.make("fiona"))
        for name, found in (("ἀλίκη", "Ἀλίκη"), ("ἈΛΊΚΗ", "Ἀλίκη"), ("@ἀλίκη", "Ἀλίκη"), ("BEN", "ben"), ("@Ben", "ben"), ("FIONA", "fiona"),
                            ("ﬁona", "fiona")):
            self.assertEqual(self.ok(self.ana.post("/api/sharing/find", json={"name": name}))["name"], found, name)
        self.refused(self.ana.post("/api/sharing/find", json={"name": "ANA"}), 409, "share_self")
        self.refused(self.ana.post("/api/sharing/find", json={"name": "Ｆiona"}), 404, "share_name_unknown")   # not folded here either


if __name__ == "__main__":
    unittest.main()
