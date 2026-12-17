"""A mail server for tests. It keeps what it is given and delivers nothing, and it can misbehave on request.

In a test: Server(certificates(folder)). As a program it is the mail container of the browser tests: SMTP on 2525 (and
with TLS from the start on 4650), and on 8025 an HTTP page that lists the messages and takes the next behaviour. It makes
its own certificate authority, so no certificate and no key is kept anywhere.
"""
import base64
import datetime
import email
import email.policy
import ipaddress
import json
import socketserver
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

USER, PASSWORD = "stitch", "an-invented-mail-password"
# accept; refuse the login, the sender, the recipient or the text; answer nothing; answer without end; hang up after the
# text, with and without having taken it; offer no encryption. The last ones begin once the connection is encrypted: say nothing
# during the handshake, and answer a greeting, the login, the text (which is taken before) or the goodbye without end.
MODES = ("accept", "bad_login", "bad_sender", "bad_recipient", "bad_text", "stall", "drip", "cut", "taken_and_cut", "no_tls",
         "stall_tls", "drip_hello", "drip_login", "drip_text", "drip_bye")


def certificates(folder: Path, names=("localhost", "mail.test", "127.0.0.1")) -> dict[str, Path]:
    """`ca` to trust, and servers: `right`, `other_name`, `expired`, and `unknown` from an authority that nobody trusts."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now, made = datetime.datetime.now(datetime.timezone.utc), {}
    title = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])
    days = lambda number: now + datetime.timedelta(days=number)

    def issue(name, subject, issuer, signer, key, until, authority=False, alternatives=()):
        builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(days(-10)).not_valid_after(until).add_extension(x509.BasicConstraints(ca=authority, path_length=None), True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), False))
        if authority:
            builder = builder.add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
        else:
            kinds = [x509.DNSName(item) if not item[0].isdigit() else x509.IPAddress(ipaddress.ip_address(item)) for item in alternatives]
            builder = builder.add_extension(x509.SubjectAlternativeName(kinds), False)
        made[name] = folder / f"{name}.pem"
        made[name].write_bytes(builder.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM) + b"".join(
            [] if authority else [key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())]))

    trusted, stranger = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    issue("ca", title("Invented test authority"), title("Invented test authority"), trusted, trusted, days(30), True)
    issue("unknown_ca", title("Another authority"), title("Another authority"), stranger, stranger, days(30), True)
    for name, authority, signer, until, alternatives in (
            ("right", "Invented test authority", trusted, days(30), names), ("other_name", "Invented test authority", trusted, days(30), ("elsewhere.test",)),
            ("expired", "Invented test authority", trusted, days(-1), names), ("unknown", "Another authority", stranger, days(30), names)):
        issue(name, title("mail.test"), title(authority), signer, ec.generate_private_key(ec.SECP256R1()), until, alternatives=alternatives)
    return made


class _Talk(socketserver.StreamRequestHandler):
    timeout = 60

    def say(self, *lines):
        for number, line in enumerate(lines):
            self.wfile.write(f"{line[:3]}{' ' if number == len(lines) - 1 else '-'}{line[4:]}\r\n".encode())
        self.wfile.flush()

    def drip(self, mode: str, code: str):
        """Another line of the same answer every tenth of a second, until the mode changes. Then the answer ends, and whoever is still there can go on."""
        mail = self.server.owner
        if mail.mode != mode or not self.encrypted:
            return
        released = mail.released
        mail.dripping += 1
        try:
            while not released.wait(0.1):
                self.wfile.write(f"{code}-still thinking\r\n".encode())
                self.wfile.flush()
        finally:
            mail.dripping -= 1

    def hear(self) -> str:
        line = self.rfile.readline(8192)
        if not line:
            raise ConnectionError
        return line.decode("utf-8", "replace").rstrip("\r\n")

    def encrypt(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.server.owner.certificate)
        self.request = context.wrap_socket(self.request, server_side=True)
        self.setup()
        self.encrypted = True

    def handle(self):
        try:
            self.talk()
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            self.request.close()   # the encrypted one, which nobody else knows of

    def talk(self):
        mail, self.encrypted = self.server.owner, False
        mail.connections += 1
        if self.server.from_the_start:
            self.encrypt()
        if mail.mode == "stall":
            mail.released.wait(50)
            return
        if mail.mode == "drip":
            for _ in range(500):
                self.wfile.write(b"220-still thinking\r\n")
                self.wfile.flush()
                if mail.released.wait(0.1):
                    return
        self.say("220 mail.test ready")
        sender, to, user = "", [], ""
        while True:
            line = self.hear()
            word, _, rest = line.partition(" ")
            word = word.upper()
            if word in ("EHLO", "HELO"):
                offers = ["250 mail.test"]
                if not self.encrypted and mail.mode != "no_tls":
                    offers.append("250 STARTTLS")
                self.drip("drip_hello", "250")
                self.say(*offers, "250 AUTH PLAIN")
            elif word == "STARTTLS":
                self.say("220 go ahead")
                if mail.mode == "stall_tls":
                    mail.released.wait(50)
                    return
                self.encrypt()
            elif word == "AUTH":
                _, name, secret = base64.b64decode(rest.split(" ")[1]).decode().split("\0")
                mail.logins.append((name, secret, self.encrypted))
                if mail.mode == "bad_login" or (name, secret) != (USER, PASSWORD):
                    self.say("535 wrong: mail server secret detail")
                else:
                    user = name
                    self.drip("drip_login", "235")
                    self.say("235 welcome")
            elif word == "MAIL":
                sender = rest[rest.index("<") + 1:rest.index(">")]
                self.say("550 not you: mail server secret detail" if mail.mode == "bad_sender" else "250 ok")
            elif word == "RCPT":
                to.append(rest[rest.index("<") + 1:rest.index(">")])
                self.say("550 nobody here: mail server secret detail" if mail.mode == "bad_recipient" else "250 ok")
            elif word == "DATA":
                self.say("354 go on")
                lines = []
                while (line := self.rfile.readline(8192)) not in (b".\r\n", b""):
                    lines.append(line[1:] if line.startswith(b"..") else line)
                if mail.mode == "bad_text":
                    self.say("554 spam: mail server secret detail")
                    continue
                if mail.mode != "cut":
                    mail.keep(sender, to, b"".join(lines), self.encrypted, user)
                if mail.mode in ("cut", "taken_and_cut"):
                    return
                self.drip("drip_text", "250")
                self.say("250 taken")
                sender, to = "", []
            elif word == "QUIT":
                self.drip("drip_bye", "221")
                self.say("221 bye")
                return
            else:
                self.say("250 ok")


class _Listener(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True


class Server:
    """`certificate`: a file of certificates(). It can be exchanged while the server runs, and so can `mode`."""

    def __init__(self, certificate: Path, host="127.0.0.1", port=0, tls_port=0):
        self.certificate, self.mode, self.messages, self.logins, self.connections, self.released = certificate, "accept", [], [], 0, threading.Event()
        self.dripping = 0   # connections that are being held up at this moment
        self.listeners = []
        for number, from_the_start in ((port, False), (tls_port, True)):
            listener = _Listener((host, number), _Talk)
            listener.owner, listener.from_the_start = self, from_the_start
            threading.Thread(target=listener.serve_forever, daemon=True).start()
            self.listeners.append(listener)
        self.port, self.tls_port = (listener.server_address[1] for listener in self.listeners)

    def keep(self, sender, to, data, encrypted, user):
        message = email.message_from_bytes(data, policy=email.policy.default)
        self.messages.append({"from": sender, "to": to, "subject": str(message["Subject"]), "headers": [[key, str(value)] for key, value in message.items()],
                              "text": message.get_content(), "encrypted": encrypted, "user": user})

    def behave(self, mode: str, certificate: Path | None = None):
        assert mode in MODES, mode
        self.released.set()   # whoever still hangs in the one before
        self.mode, self.released = mode, threading.Event()
        self.certificate = certificate or self.certificate

    def wait_for(self, number: int, seconds=20) -> list[dict]:
        until = time.monotonic() + seconds
        while len(self.messages) < number and time.monotonic() < until:
            time.sleep(0.02)
        assert len(self.messages) >= number, f"{len(self.messages)} of {number} messages came"
        return self.messages

    def close(self):
        self.released.set()
        for listener in self.listeners:
            listener.shutdown()
            listener.server_close()


def main() -> None:
    folder = Path(sys.argv[1])   # shared with the app, which trusts ca.pem
    made = certificates(folder)
    for path in made.values():
        path.chmod(0o644)
    server = Server(made["right"], "0.0.0.0", 2525, 4650)

    class Control(BaseHTTPRequestHandler):
        def answer(self, what):
            data = json.dumps(what).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.answer({"messages": server.messages, "logins": len(server.logins), "connections": server.connections})

        def do_POST(self):
            wanted = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            server.behave(wanted.get("mode", "accept"), made[wanted.get("certificate", "right")])
            self.answer({})

        def log_message(self, *_):
            pass

    ThreadingHTTPServer(("0.0.0.0", 8025), Control).serve_forever()


if __name__ == "__main__":
    main()
