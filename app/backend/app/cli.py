"""Commands for whoever runs the server. They work without the web app and never start it."""

from __future__ import annotations

import argparse
import getpass
import json
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.auth import passwords
from app.auth.identity import username_key
from app.core.paths import DATA_ROOT, DB_PATH

DEFAULT_DB_PATH = DB_PATH


class PasswordResetError(Exception):
    """An expected error that can be shown safely to the operator."""


def reset_password(db_path: Path, username: str, new_password: str, *, reset_two_factor: bool = False, enable: bool = False) -> None:
    """Give an account a permanent password and end all its sign-ins and temporary passwords."""
    username = username.strip()
    if not username:
        raise PasswordResetError("Username is required.")
    try:
        password_hash = passwords.make_hash(new_password)
    except passwords.Refused as exc:
        raise PasswordResetError(f"{exc}.") from exc
    if not db_path.is_file():
        raise PasswordResetError(f"Database not found at {db_path}.")

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(db_path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN IMMEDIATE")
        # In any case from version 46 on, as at sign-in. An older database has only the exact spelling to go by.
        keyed = any(column["name"] == "username_key" for column in conn.execute("PRAGMA table_info(users)"))
        user = conn.execute(
            "SELECT * FROM users WHERE username_key = ?" if keyed else "SELECT * FROM users WHERE username = ?",
            (username_key(username) if keyed else username,),
        ).fetchone()
        if user is None:
            raise PasswordResetError(f"User '{username}' was not found.")
        # A database that the current version has not opened yet lacks some of these.
        known = set(user.keys())
        if "admission" in known and user["admission"] != "active":
            raise PasswordResetError(f"The account '{username}' was never approved. An administrator does that under Settings, Users.")
        if "disabled_at" in known and user["disabled_at"] and not enable:
            raise PasswordResetError(f"The account '{username}' is turned off. Add --enable to turn it on again.")

        values = {"password_hash": password_hash, "temporary_until": None}
        if enable:
            values["disabled_at"] = None
        if reset_two_factor:
            values |= {"totp_secret": None, "totp_pending": None, "totp_enabled": 0}
        values = {key: value for key, value in values.items() if key in known}
        conn.execute(f"UPDATE users SET {', '.join(f'{key} = ?' for key in values)} WHERE id = ?", (*values.values(), user["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))

        # Current installations have this table. Keep recovery compatible with
        # older databases that predate the audit log.
        audit_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'user_action_log'"
        ).fetchone()
        if audit_table:
            conn.execute(
                """
                INSERT INTO user_action_log
                    (id, user_id, username, action, recipe_id, recipe_title,
                     metadata_json, created_at)
                VALUES (?, ?, ?, ?, NULL, '', ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    user["id"],
                    user["username"],
                    "password_updated",
                    json.dumps({"method": "container_cli", **({"two_factor_reset": True} if reset_two_factor else {}),
                                **({"enabled": True} if enable else {})}),
                    datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
                ),
            )
        conn.commit()
    except sqlite3.Error as exc:
        raise PasswordResetError(f"Could not update the database: {exc}") from exc
    finally:
        if conn is not None:
            if conn.in_transaction:
                conn.rollback()
            conn.close()


def _read_password(from_stdin: bool) -> str:
    """Never from the command line, where other programs and the shell history can see it."""
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    if not sys.stdin.isatty():
        raise PasswordResetError("This needs a terminal to type the password without showing it. "
                                 "Use 'docker compose exec' without -T, or --password-stdin to read it from a protected file or pipe.")
    password = getpass.getpass("New password: ")
    if getpass.getpass("Confirm new password: ") != password:
        raise PasswordResetError("Passwords do not match.")
    return password


def _reset_password_command(args) -> None:
    reset_password(DEFAULT_DB_PATH, args.username, _read_password(args.password_stdin),
                   reset_two_factor=args.reset_two_factor, enable=args.enable)
    print(f"Password reset for '{args.username}'. Existing sessions have been signed out."
          + (" Two-factor sign-in is off." if args.reset_two_factor else ""))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    reset = subparsers.add_parser("reset-password", help="reset a user's password, also when no administrator can sign in")
    reset.add_argument("username", help="the exact username to update")
    reset.add_argument("--password-stdin", action="store_true", help="read the password from the first line of standard input")
    reset.add_argument("--reset-two-factor", action="store_true", help="also turn off two-factor sign-in, for a lost device")
    reset.add_argument("--enable", action="store_true", help="also turn the account on again")
    check = subparsers.add_parser("check-backup", help="check a backup archive completely, without restoring it")
    check.add_argument("archive", type=Path)
    restore = subparsers.add_parser("restore-backup", help="restore a backup archive into a new, empty data folder or volume")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--into", type=Path, default=DATA_ROOT, metavar="FOLDER", help=f"the empty data folder (default: {DATA_ROOT})")
    subparsers.add_parser("ownership-report", help="list the ids of records from before version 8 that have no owner, which no account sees")
    assign = subparsers.add_parser("assign-ownership", help="give these records to accounts, as a mapping file says")
    assign.add_argument("mapping", help="a JSON file, or - to read it from standard input")
    assign.add_argument("--apply", action="store_true", help="do it. Without this the mapping is only checked")
    subparsers.add_parser("link-files", help="with the app stopped: let pattern files with the same bytes as a stored copy share it on disk (ST-187); a running app does this at every start")
    subparsers.add_parser('ocr-languages', help='show optional OCR language data, licences and installation status')
    ocr = subparsers.add_parser('ocr-install', help='explicitly install one verified OCR language pack for local imports')
    ocr.add_argument('language', choices=('en', 'de', 'fr', 'es', 'hu', 'no'))
    source = ocr.add_mutually_exclusive_group(required=True)
    source.add_argument('--download', action='store_true', help='download the pinned Apache-2.0 tessdata_fast pack from GitHub; makes OCR available for new imports')
    source.add_argument('--from-file', type=Path, help='install a previously downloaded pack after size and checksum verification')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in ('ocr-languages', 'ocr-install'):
        from app.ocr import models
        try:
            answer = models.describe() if args.command == 'ocr-languages' else models.install(args.language, args.from_file, args.download)
            print(json.dumps(answer, ensure_ascii=False, indent=2))
            return 0
        except (models.Unavailable, OSError) as exc:
            print(f'OCR: {exc}', file=sys.stderr)
            return 1
    if args.command == "link-files":
        from app.projects import revisions
        print(json.dumps(revisions.link_library()))
        return 0
    if args.command in ("ownership-report", "assign-ownership"):
        from app import ownership
        return ownership.command(args)
    if args.command != "reset-password":
        from app.backups import restore
        return restore.command(args)
    try:
        _reset_password_command(args)
    except (PasswordResetError, EOFError, KeyboardInterrupt) as exc:
        message = str(exc) or "Password reset cancelled."
        print(f"Error: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
