"""A pretend tunnel for `check_package.py --part proxy`: https on the outside, plain http to the app, and the
headers that Cloudflare documents. It adds the address it saw to X-Forwarded-For and keeps what the visitor wrote
there, as a real one does. It makes its own certificate at every start. Never use it for anything else."""
import datetime
import http.client
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

NAME, APP = sys.argv[1], sys.argv[2]


def certificate() -> None:
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.datetime.now(datetime.timezone.utc)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, NAME)])
    made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(hours=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(NAME)]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), False).sign(key, hashes.SHA256()))
    with open("/tmp/key.pem", "wb") as file:
        file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with open("/tmp/certificate.pem", "wb") as file:
        file.write(made.public_bytes(serialization.Encoding.PEM))


class Tunnel(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def pass_on(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        headers = {name: value for name, value in self.headers.items() if name.lower() not in ("connection", "x-forwarded-for", "x-forwarded-proto", "x-test-visitor")}
        before = self.headers.get("X-Forwarded-For")
        # All visitors of the fixture come from this computer, so the test says which address the "edge" saw.
        seen = self.headers.get("X-Test-Visitor", self.client_address[0])
        headers |= {"X-Forwarded-For": f"{before}, {seen}" if before else seen, "X-Forwarded-Proto": "https"}
        app = http.client.HTTPConnection(APP, 8080, timeout=30)
        app.request(self.command, self.path, body, headers)
        answer = app.getresponse()
        content = answer.read()
        self.send_response(answer.status)
        for name, value in answer.getheaders():
            if name.lower() not in ("connection", "transfer-encoding", "content-length", "date", "server"):
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = do_POST = do_PUT = do_DELETE = pass_on


certificate()
server = ThreadingHTTPServer(("0.0.0.0", 8443), Tunnel)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/tmp/certificate.pem", "/tmp/key.pem")
server.socket = context.wrap_socket(server.socket, server_side=True)
print("ready", flush=True)
server.serve_forever()
