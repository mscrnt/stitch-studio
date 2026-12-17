"""Mail configuration resolution and SMTP delivery.

Deployment environment variables override the matching database-backed admin
settings. Blank environment values are treated as unset so the variables can be
listed in example Compose files without disabling the existing admin settings.

Nothing of what a mail server or the network answers leaves this module: a failure
is one of the codes in PROBLEMS. Who may be written to, and when, is in app/mail.
"""
from __future__ import annotations

import ipaddress
import os
import re
import smtplib
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TooLate
from email.headerregistry import Address as Mailbox
from email.message import EmailMessage
from email.policy import SMTP as WIRE
from email.utils import formatdate, make_msgid, parseaddr
from typing import Mapping
from urllib.parse import urlsplit

from app.mail import addresses

MAIL_ENVIRONMENT_KEYS = {
    "mail_enabled": "KNITTING_MAIL_ENABLED",
    "mail_host": "KNITTING_MAIL_HOST",
    "mail_port": "KNITTING_MAIL_PORT",
    "mail_username": "KNITTING_MAIL_USERNAME",
    "mail_password": "KNITTING_MAIL_PASSWORD",
    "mail_from": "KNITTING_MAIL_FROM",
    "mail_security": "KNITTING_MAIL_SECURITY",
    "mail_origin": "KNITTING_MAIL_ORIGIN",
    "mail_announcements_enabled": "KNITTING_MAIL_ANNOUNCEMENTS_ENABLED",
}

MAIL_DEFAULTS = {
    "mail_enabled": "false",
    "mail_host": "",
    "mail_port": "587",
    "mail_username": "",
    "mail_password": "",
    "mail_from": "",
    "mail_security": "starttls",
    "mail_origin": "",
    "mail_announcements_enabled": "false",
}

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}
_SECURITY_MODES = {"none", "starttls", "ssl"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,251}[A-Za-z0-9])?|\[?[0-9A-Fa-f:.]{2,45}\]?")
# Names that mean something at home and nothing on the internet.
_AT_HOME = (".local", ".localhost", ".localdomain", ".lan", ".home", ".home.arpa", ".internal")

STEP_SECONDS = 10      # for one answer of the mail server
WHOLE_SECONDS = 25     # for everything about one message, however slowly the server goes on answering
LONGER_SECONDS = 5     # that somebody waits beyond that, for a worker that has to come to an end first
AT_ONCE = 3
MOST_WAITING = 10      # messages that wait for one of those

PROBLEMS = ("unreachable", "timeout", "tls_failed", "encryption_missing", "not_local", "login_refused", "sender_refused", "recipient_refused", "rejected", "busy")


class SettingsProblem(ValueError):
    """`code` is for the screens, the text for everybody else. Neither repeats what was entered."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class NotSent(Exception):
    """The message may not have arrived. `code` is one of PROBLEMS."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def parse_mail_boolean(value: object, setting_name: str) -> bool:
    normalized = str(value).strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise SettingsProblem("switch_invalid", f"{setting_name} must be true or false")


def resolve_mail_settings(
    stored: Mapping[str, object],
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], set[str]]:
    """Return effective settings and the fields managed by the environment."""
    environment = os.environ if environ is None else environ
    settings = {**MAIL_DEFAULTS, **{key: str(value) for key, value in stored.items()}}

    # Preserve the historical database meaning: true was STARTTLS and false was
    # implicit SSL. A saved explicit security mode takes precedence.
    if not stored.get("mail_security"):
        legacy_tls = str(stored.get("mail_tls", "true")).strip().lower()
        settings["mail_security"] = "starttls" if legacy_tls == "true" else "ssl"

    managed: set[str] = set()
    for setting_key, environment_key in MAIL_ENVIRONMENT_KEYS.items():
        raw_value = environment.get(environment_key)
        if raw_value is None or not str(raw_value).strip():
            continue
        settings[setting_key] = str(raw_value) if setting_key == "mail_password" else str(raw_value).strip()
        managed.add(setting_key)

    return settings, managed


def validate_mail_settings(settings: Mapping[str, object], require_enabled: bool = True) -> dict[str, object]:
    """Validate and normalize effective settings for SMTP use."""
    enabled = parse_mail_boolean(settings.get("mail_enabled", "false"), "Mail enabled")
    if not enabled and require_enabled:
        raise SettingsProblem("off", "Mail is not enabled")

    try:
        port = int(str(settings.get("mail_port", "587")).strip())
    except (TypeError, ValueError):
        raise SettingsProblem("port_invalid", "Mail port must be an integer") from None
    if not 1 <= port <= 65535:
        raise SettingsProblem("port_invalid", "Mail port must be between 1 and 65535")

    security = str(settings.get("mail_security", "starttls")).strip().lower()
    if security not in _SECURITY_MODES:
        raise SettingsProblem("security_invalid", "Mail security must be one of: none, starttls, ssl")

    host = str(settings.get("mail_host", "")).strip()
    username = str(settings.get("mail_username", "")).strip()
    password = str(settings.get("mail_password", ""))
    sender = str(settings.get("mail_from", "")).strip() or username

    if host and not _HOST.fullmatch(host):
        raise SettingsProblem("host_invalid", "Mail host must be a name or an IP address, without a protocol or port")
    if _CONTROL.search(username + password):
        raise SettingsProblem("login_invalid", "Mail username and password must not contain control characters")
    if bool(username) != bool(password):
        raise SettingsProblem("login_incomplete", "Mail username and password must be provided together")
    if enabled:
        if not host:
            raise SettingsProblem("host_missing", "Mail host is required when mail is enabled")
        if not sender:
            raise SettingsProblem("sender_missing", "Mail from address is required when mail is enabled")
    name, from_address = _sender(sender) if sender else ("", "")

    return {
        "enabled": enabled,
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_name": name,
        "from_address": from_address,
        "security": security,
    }


def _sender(text: str) -> tuple[str, str]:
    """`Name <address>` or only the address."""
    name, address = parseaddr(text)
    try:
        if _CONTROL.search(text) or len(text) > 320:
            raise ValueError
        return name, addresses.parse(address, local_network=True).wire
    except ValueError:
        raise SettingsProblem("sender_invalid", "Mail from address must be an address, or a name followed by <address>") from None


def is_local(host: str) -> bool:
    """Whether an address or a name cannot be one on the internet."""
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return "." not in host or host.lower().endswith(_AT_HOME)
    address = getattr(address, "ipv4_mapped", None) or address
    return not address.is_global and not address.is_multicast


def validate_origin(text: object) -> str:
    """Where links in messages lead: this server as people reach it. Never taken from a request, which can claim any name."""
    text = str(text or "").strip()
    if not text:
        raise SettingsProblem("origin_missing", "The address of this Stitch Studio is needed for links in messages")
    problem = SettingsProblem("origin_invalid", "The address must look like https://stitch.example.com, without a path")
    try:
        parts = urlsplit(text)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise problem from None
    if (_CONTROL.search(text) or " " in text or "\\" in text or len(text) > 300 or parts.scheme not in ("http", "https") or parts.path not in ("", "/") or "?" in text
            or "#" in text or "@" in parts.netloc or parts.netloc.endswith(":") or not _HOST.fullmatch(host) or port == 0):
        raise problem
    if parts.scheme == "http" and not is_local(host):
        raise SettingsProblem("origin_needs_https", "Only an address in the local network may start with http://")
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}{f':{port}' if port else ''}"


# ── Delivery ─────────────────────────────────────────────────────────────────

class _Deadline:
    """The end of one attempt. It can come from another thread and at any moment: while a name is looked up, while connecting, or in the middle of a word.

    It knows the socket that is in use right now. Encrypting makes a new one out of the one before, which is worth nothing from then on.
    """

    def __init__(self):
        self._lock, self._sock, self._over, self._until = threading.Lock(), None, False, None

    def begin(self) -> None:
        self._until = time.monotonic() + WHOLE_SECONDS

    def left(self) -> float:
        return max(0.01, self._until - time.monotonic())

    def check(self) -> None:
        """Before everything that is sent. Nobody waits for it any more."""
        if self._over:
            raise NotSent("timeout")

    def watch(self, sock: socket.socket) -> None:
        with self._lock:
            self._sock = sock
        self.check()

    def stop(self) -> None:
        with self._lock:
            self._over = True
            if self._sock is not None:
                try:   # not SSLSocket.shutdown: that one forgets the encryption first, and another thread that is sending would go on in plain text
                    socket.socket.shutdown(self._sock, socket.SHUT_RDWR)
                except OSError:
                    pass

    def watch_no_more(self) -> None:
        with self._lock:
            self._sock = None

    @property
    def over(self) -> bool:
        return self._over


class _Connection(smtplib.SMTP):
    """One that a deadline can end at every step. Without it smtplib would connect, encrypt and speak out of reach."""

    def __init__(self, config: Mapping[str, object], deadline: _Deadline):
        self._deadline, self._from_the_start = deadline, config["security"] == "ssl"
        super().__init__(str(config["host"]).strip("[]"), int(config["port"]), timeout=STEP_SECONDS, local_hostname=str(config["from_address"]).rpartition("@")[2])

    def _get_socket(self, host, port, timeout):
        problem = OSError("no address")
        for family, kind, protocol, _, address in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
            self._deadline.check()   # looking up a name cannot be interrupted, but nothing comes after it
            sock = socket.socket(family, kind, protocol)
            try:
                self._deadline.watch(sock)
                sock.settimeout(min(timeout, self._deadline.left()))
                sock.connect(address)
                self._deadline.check()
                sock.settimeout(timeout)
            except OSError as exc:
                sock.close()
                problem = exc
            except BaseException:
                sock.close()
                raise
            else:
                return self.wrap_socket(sock, host) if self._from_the_start else sock
        raise problem

    def wrap_socket(self, sock, server_hostname):
        """What smtplib asks an SSLContext for. The handshake begins only after the new socket is known to the deadline, and checks the certificate and the name."""
        with sock:
            encrypted = ssl.create_default_context().wrap_socket(sock, server_hostname=server_hostname, do_handshake_on_connect=False)
        try:
            self._deadline.watch(encrypted)
            encrypted.do_handshake()
        except BaseException:
            encrypted.close()
            raise
        return encrypted

    def close(self):
        self._deadline.watch_no_more()
        super().close()

    def send(self, s):   # everything that smtplib says goes through here: greetings, the login, addresses and the text
        self._deadline.check()
        super().send(s)


def _speak(config: Mapping[str, object], to: str, message: EmailMessage, deadline: _Deadline) -> None:
    server = _Connection(config, deadline)
    try:
        if config["security"] == "starttls":
            try:
                server.starttls(context=server)
            except (smtplib.SMTPNotSupportedError, smtplib.SMTPResponseException):
                raise NotSent("encryption_missing") from None
        elif config["security"] == "none" and not is_local(server.sock.getpeername()[0]):
            raise NotSent("not_local")   # before anything that should not be read on the way
        if config["username"]:
            server.login(str(config["username"]), str(config["password"]))
        server.send_message(message, str(config["from_address"]), [to])
    except BaseException:
        server.close()
        raise
    try:   # it has been accepted: whatever happens to the goodbye, it is on its way
        server.quit()
    except (NotSent, smtplib.SMTPException, OSError):
        server.close()


def _code(exc: Exception) -> str:
    for kind, code in ((NotSent, getattr(exc, "code", "")), (ssl.SSLError, "tls_failed"), (smtplib.SMTPAuthenticationError, "login_refused"),
                       (smtplib.SMTPNotSupportedError, "login_refused"), (smtplib.SMTPRecipientsRefused, "recipient_refused"), (smtplib.SMTPSenderRefused, "sender_refused"),
                       (TimeoutError, "timeout"), (smtplib.SMTPServerDisconnected, "unreachable"), (smtplib.SMTPConnectError, "unreachable"),
                       (smtplib.SMTPException, "rejected")):
        if isinstance(exc, kind):
            return code
    return "unreachable"


def _attempt(config: Mapping[str, object], to: str, message: EmailMessage, deadline: _Deadline) -> None:
    """One try. Nothing that the other side does makes it longer than WHOLE_SECONDS, except that a name that is being looked up has to be waited for."""
    deadline.begin()
    timer = threading.Timer(WHOLE_SECONDS, deadline.stop)
    timer.daemon = True
    timer.start()
    try:
        _speak(config, to, message, deadline)
    except Exception as exc:   # cut off in the middle of it: nobody knows whether the mail server took it
        raise NotSent("timeout" if deadline.over and not isinstance(exc, NotSent) else _code(exc)) from None
    finally:
        deadline.watch_no_more()
        timer.cancel()


_lines = ThreadPoolExecutor(AT_ONCE, "mail")
_places = threading.BoundedSemaphore(AT_ONCE + MOST_WAITING)


def send_mail(settings: Mapping[str, object], to: str, subject: str, body: str) -> None:
    """Send one plain-text message, once. Returns when the mail server has accepted it; otherwise SettingsProblem or NotSent."""
    config, recipient = validate_mail_settings(settings), addresses.parse(to)
    message = EmailMessage(policy=WIRE)
    message["Subject"] = subject
    message["From"] = Mailbox(str(config["from_name"]), addr_spec=str(config["from_address"]))
    message["To"] = Mailbox(addr_spec=recipient.wire)
    message["Date"] = formatdate()
    message["Message-ID"] = make_msgid(domain=str(config["from_address"]).rpartition("@")[2])
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(body)
    if not _places.acquire(blocking=False):
        raise NotSent("busy")
    deadline = _Deadline()
    work = _lines.submit(_attempt, config, recipient.wire, message, deadline)
    work.add_done_callback(lambda _: _places.release())
    try:
        work.result(WHOLE_SECONDS + LONGER_SECONDS)
    except TooLate:
        if work.cancel():   # it never had its turn, so nothing was sent
            raise NotSent("busy") from None
        deadline.stop()
        raise NotSent("timeout") from None
