import sys
import unittest
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.mail import resolve_mail_settings, validate_mail_settings


class MailConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.stored = {
            "mail_enabled": "true",
            "mail_host": "db.example.com",
            "mail_port": "587",
            "mail_username": "db-user",
            "mail_password": "db-password",
            "mail_from": "db@example.com",
            "mail_tls": "true",
            "mail_announcements_enabled": "false",
        }

    def test_database_settings_remain_the_default(self):
        settings, managed = resolve_mail_settings(self.stored, {})

        self.assertEqual(settings["mail_host"], "db.example.com")
        self.assertEqual(settings["mail_security"], "starttls")
        self.assertEqual(managed, set())

    def test_environment_defaults_remain_editable_in_saved_settings(self):
        settings, managed = resolve_mail_settings(
            self.stored,
            {
                "KNITTING_MAIL_HOST": " 127.0.0.1 ",
                "KNITTING_MAIL_PORT": "25",
                "KNITTING_MAIL_USERNAME": "",
                "KNITTING_MAIL_SECURITY": "none",
            },
        )

        self.assertEqual(settings["mail_host"], self.stored['mail_host'])
        self.assertEqual(settings["mail_port"], self.stored['mail_port'])
        self.assertEqual(settings["mail_username"], "db-user")
        self.assertEqual(settings["mail_security"], "none")
        self.assertEqual(managed, {"mail_security"})
        bootstrap, defaults = resolve_mail_settings({}, {"KNITTING_MAIL_HOST": "127.0.0.1", "KNITTING_MAIL_PORT": "25"})
        self.assertEqual((bootstrap['mail_host'], bootstrap['mail_port'], defaults), ('127.0.0.1', '25', {'mail_host', 'mail_port'}))

    def test_legacy_false_tls_value_means_implicit_ssl(self):
        settings, _managed = resolve_mail_settings({**self.stored, "mail_tls": "false"}, {})
        self.assertEqual(settings["mail_security"], "ssl")

    def test_explicit_database_security_replaces_legacy_toggle(self):
        settings, _managed = resolve_mail_settings(
            {**self.stored, "mail_tls": "false", "mail_security": "none"},
            {},
        )
        self.assertEqual(settings["mail_security"], "none")

    def test_validation_allows_an_unauthenticated_local_relay(self):
        settings = {
            "mail_enabled": "true",
            "mail_host": "127.0.0.1",
            "mail_port": "25",
            "mail_username": "",
            "mail_password": "",
            "mail_from": "knitting@example.com",
            "mail_security": "none",
            "mail_announcements_enabled": "false",
        }
        validated = validate_mail_settings(settings)
        self.assertEqual(validated["security"], "none")
        self.assertEqual(validated["port"], 25)

    def test_validation_rejects_incomplete_credentials(self):
        settings, _managed = resolve_mail_settings(
            {**self.stored, "mail_password": ""},
            {},
        )
        with self.assertRaisesRegex(ValueError, "provided together"):
            validate_mail_settings(settings)

    def test_validation_rejects_unknown_security_and_invalid_port(self):
        settings, _managed = resolve_mail_settings(self.stored, {})
        with self.assertRaisesRegex(ValueError, "one of"):
            validate_mail_settings({**settings, "mail_security": "sometimes"})
        with self.assertRaisesRegex(ValueError, "between 1 and 65535"):
            validate_mail_settings({**settings, "mail_port": "70000"})

    def test_an_invalid_announcement_flag_does_not_block_other_mail(self):
        settings, _managed = resolve_mail_settings({**self.stored, "mail_announcements_enabled": "typo"}, {})
        self.assertTrue(validate_mail_settings(settings)["enabled"])


if __name__ == "__main__":
    unittest.main()
