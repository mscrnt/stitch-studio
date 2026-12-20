"""Checks the image as a package: how it starts, stops, updates, sits behind a proxy, and what it contains.

    python scripts/check_package.py IMAGE [--part NAME] [--before IMAGE] [--backup IMAGE] [--licenses DIR] [--revision COMMIT]
                                    [--port 18500] [--output DIR]

Every container runs with the options that Unraid would make of templates/stitch-studio.xml, on
volumes and names made for this run, which are removed afterwards. Nothing else is touched. The
parts run at the same time, each on ports of its own:

    image     what is inside, compared with the sources, and the notices
    start     first start, refusals, time zone, one server only, unusable and unfinished storage
    stop      restart, recreation, repeated requests, interrupted backups, work that does not end
    upgrade   --before: an image from before backups existed (ST-005), filled and then updated
    move      --backup: an image that has backups (ST-006). Backup, restore into a new volume, and the way back
    proxy     https in front, headers that a visitor made up, and what shared caches may keep

The two older images are built from their commits, see README.md. Without them their parts are left out.
--licenses is the folder of notices that the image was built with, if it is not the one in the repository, and --revision the
commit that the image has to name as its source. Without it the image may not name any, because nobody vouches for that.
"""
import argparse
import hashlib
import http.client
import http.cookies
import io
import json
import re
import shlex
import socket
import ssl
import struct
import subprocess
import sys
import tarfile
import time
import uuid
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/backend/tests"), str(ROOT / "scripts")]
import third_party  # noqa: E402
import version  # noqa: E402
from test_stitch_foundation import tiny_pdf  # noqa: E402

TEMPLATE = ROOT / "templates/stitch-studio.xml"
PASSWORD = "disposable-package-password"
RUN = f"stitch-pack-{uuid.uuid4().hex[:8]}"
PARTS = ("image", "start", "stop", "upgrade", "move", "proxy")

# Everything that is stored: each row of each table, and the hash of each file. Reads only.
STORED = r"""
import hashlib, json, sqlite3
from pathlib import Path
root, conn = Path("/data"), sqlite3.connect("file:/data/recipes.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not conn.execute("PRAGMA foreign_key_check").fetchall()
names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'pattern_search%'")]
tables = {name: [{key: repr(row[key]) for key in row.keys()} for row in conn.execute(f'SELECT * FROM "{name}"')] for name in names}
parts = ("recipes", "revisions", "stock", "yarns", "branding")
files = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for part in parts for path in sorted((root / part).rglob("*")) if path.is_file()}
print(json.dumps({"tables": tables, "files": files, "snapshots": sorted(path.name for path in (root / "backups").glob("before-*.db")),
                  "full": sorted(path.name for path in (root / "backups/full").glob("*"))}))
"""

# The real server around an app that only sleeps.
SLEEPER = """
import asyncio, os, sys, time, types
os.makedirs('/data/logs', exist_ok=True)
async def app(scope, receive, send):
    if scope['type'] == 'http':
        print('working', flush=True)
        await asyncio.to_thread(time.sleep, 60)
sys.modules['main'] = types.ModuleType('main')
sys.modules['main'].app = app
import serve
serve.main()
"""

# The real server on a file system without locks.
UNLOCKABLE = """
import errno, fcntl, os
def flock(*_):
    raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
fcntl.flock = flock
import serve
serve.main()
"""

# The real server around something that works in the background like a backup, in a temporary folder, and notes every problem.
WRITER = """
import os, sys, tempfile, threading, types
from pathlib import Path
os.makedirs('/data/logs', exist_ok=True)
def work():
    with tempfile.TemporaryDirectory(dir='/data', ignore_cleanup_errors=True) as folder:
        parts = [Path(folder, str(number)) for number in range(2000)]   # so many that deleting them takes a moment
        for part in parts:
            part.mkdir()
        print('writing', flush=True)
        while True:
            for part in parts:
                try:
                    (part / 'file').write_bytes(b'x')
                except OSError as problem:
                    Path('/data/noted').write_text(repr(problem))
async def app(scope, receive, send):
    pass
sys.modules['main'] = types.ModuleType('main')
sys.modules['main'].app = app
threading.Thread(target=work, daemon=True).start()
import serve
serve.main()
"""


def docker(*command, check=True, **options) -> subprocess.CompletedProcess:
    done = subprocess.run(["docker", *command], capture_output=True, text=True, encoding="utf-8", errors="replace", **options)
    if check and done.returncode:
        raise AssertionError(f"docker {' '.join(command)[:300]}\n{done.stdout[-1500:]}{done.stderr[-1500:]}")
    return done


def equal(found, expected, what):
    if found != expected:
        raise AssertionError(f"{what}: expected {str(expected)[:600]}, found {str(found)[:600]}")


def true(value, what):
    if not value:
        raise AssertionError(what)


def until(condition, what, seconds=60):
    end = time.monotonic() + seconds
    while not condition():
        true(time.monotonic() < end, what() if callable(what) else what)
        time.sleep(0.2)


def unraid(name: str, image: str, data: str, port: int, variables: dict) -> list[str]:
    """The docker command that Unraid makes of the template (xmlToCommand in unraid/webgui, include/Helpers.php), with a
    volume in place of the host folder and a port of this computer. Unraid passes ExtraParams on as they are written."""
    tree, variables = ET.parse(TEMPLATE).getroot(), dict(variables)
    equal((tree.findtext("Privileged"), tree.get("version"), tree.findtext("Network")), ("false", "2", "bridge"), "template")
    command = ["--name", name, "--net=bridge", "--pids-limit", "2048", "-e", "TZ=America/Los_Angeles", "-e", "HOST_OS=Unraid"]
    for config in tree.findall("Config"):
        target, value = config.get("Target"), config.text or config.get("Default", "").split("|")[0]
        match config.get("Type"):
            case "Port":
                equal((target, config.get("Mode")), ("8080", "tcp"), "port of the template")
                command += ["-p", f"127.0.0.1:{port}:8080/tcp"]
            case "Path":
                equal((target, value), ("/data", "/mnt/user/appdata/stitch-studio"), "folder of the template")
                command += ["-v", f"{data}:/data:{config.get('Mode')}"]
            case "Variable":
                command += ["-e", f"{target}={variables.pop(target, value)}"]
            case kind:
                raise AssertionError(f"unknown setting of type {kind}")
    for key, value in variables.items():
        command += ["-e", f"{key}={value}"]
    return [*command, *shlex.split(tree.findtext("ExtraParams")), "--", image]


class Person:
    """Somebody with a browser: keeps cookies and sends the CSRF token."""

    def __init__(self, connect):
        self.connect, self.cookies, self.cookie_lines = connect, {}, []

    def ask(self, method, path, body=None, headers=None, files=None):
        headers = dict(headers or {})
        if files:
            mark, parts = uuid.uuid4().hex, []
            for key, value in (body or {}).items():
                parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
            for field, name, kind, data in files:
                parts += [f'--{mark}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\nContent-Type: {kind}\r\n\r\n'.encode(), data, b"\r\n"]
            payload = b"".join(parts) + f"--{mark}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={mark}"
        else:
            payload = None if body is None else json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json")
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in self.cookies.items())
            headers.setdefault("X-CSRF-Token", self.cookies.get("knitting_csrf", ""))
        connection = self.connect()
        try:
            connection.request(method, path, payload, headers)
            answer = connection.getresponse()
            content = answer.read()
        finally:
            connection.close()
        for line in answer.headers.get_all("Set-Cookie") or ():
            self.cookie_lines.append(line)
            self.cookies |= {key: morsel.value for key, morsel in http.cookies.SimpleCookie(line).items()}
        return answer.status, answer.headers, content

    def ok(self, method, path, body=None, **more):
        status, _, content = self.ask(method, path, body, **more)
        true(status in (200, 202), f"{method} {path}: {status} {content[:300]!r}")
        return json.loads(content) if content[:1] in (b"{", b"[") else content


class Box:
    """One container, with the options of the template."""

    def __init__(self, image, name, port, volume=None, extra=(), command=(), **variables):
        self.name, self.port, self.volume = f"{RUN}-{name}", port, f"{RUN}-{volume or name}"
        options = unraid(self.name, image, self.volume, port, variables)
        # Docker uses the last of two values, so "extra" can change what the template says.
        docker("create", *options[:-2], *extra, *options[-2:], *command)

    def start(self, wait=True):
        docker("start", self.name)
        if wait:
            until(lambda: self.health() == "healthy", lambda: f"{self.name} did not become healthy:\n{self.log()[-1500:]}")
        return self

    def about(self):
        return json.loads(docker("inspect", self.name).stdout)[0]

    def health(self):
        return self.about()["State"]["Health"]["Status"]

    def log(self):
        done = docker("logs", self.name)
        return done.stdout + done.stderr

    def run(self, *command, **options):
        return docker("exec", "-i", self.name, *command, **options).stdout

    def stored(self):
        return json.loads(self.run("python", "-", input=STORED))

    def stop(self, grace=10):
        """As Unraid does it: SIGTERM, and 10 seconds later SIGKILL. Exit code 137 would mean that it was killed."""
        started = time.monotonic()
        docker("stop", "-t", str(grace), self.name)
        return {"seconds": round(time.monotonic() - started, 2), "exit": self.about()["State"]["ExitCode"]}

    def remove(self):
        docker("rm", "-f", self.name)

    def person(self, name=None, path="/api/auth/login", password=PASSWORD):
        person = Person(lambda: http.client.HTTPConnection("127.0.0.1", self.port, timeout=60))
        if name:
            person.ok("POST", path, {"username": name, "password": password})
        return person


def on_volume(image, volume, *command, root=False, program="sh", **options) -> str:
    """Looks at or prepares a volume without the app."""
    return docker("run", "--rm", "-i", "--network", "none", *(("--user", "0") if root else ()), "-v", f"{RUN}-{volume}:/data", "--entrypoint", program, image, *command, **options).stdout


def stored_in(image, volume):
    return json.loads(on_volume(image, volume, "-", program="python", input=STORED))


def new_id():
    return str(uuid.uuid4())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def picture(shade):
    """A PNG without any library."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + bytes([shade, 80, 160]) * 64 for _ in range(48))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 48, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def add_yarn(person):
    shown = person.ok("POST", "/api/inventory/pictures", files=[("file", "yarn.png", "image/png", picture(200))])["picture"]
    return shown, person.ok("POST", "/api/inventory", {"type": "yarn", "unit": "g", "name": "Merino", "quantity": "100", "picture": shown, "operation_id": new_id()})["id"]


def add_photos(person):
    return person.ok("POST", "/api/recipes", {"title": "Photo pattern"}, files=[("files", f"{n}.png", "image/png", picture(60 * n)) for n in (1, 2)])["id"]


def fill(box):
    """A small household: two people, patterns, a project with counts, notes and a place, and stock with a picture."""
    admin = box.person("pack-owner", "/api/setup/admin")
    answer = admin.ok("POST", "/api/admin/users", {"username": "pack-member", "password": PASSWORD})
    member = box.person("pack-member", password=(answer or {}).get("temporary_password") or PASSWORD)
    pdf = tiny_pdf("Round 1: 6 sc in magic ring", "Round 2: 2 sc in each st")
    recipe = member.ok("POST", "/api/recipes", {"title": "Package bear"}, files=[("files", "bear.pdf", "application/pdf", pdf)])["id"]
    add_photos(member)
    project = member.ok("POST", "/api/projects", {"recipe_id": recipe})["id"]
    event = {"event_id": new_id(), "kind": "delta", "counter": "row", "delta": 7}
    member.ok("POST", f"/api/projects/{project}/counter-events", event)
    member.ok("PUT", f"/api/projects/{project}/notes", {"base_revision": 0, "body": "left ear first"})
    member.ok("PUT", f"/api/projects/{project}/position", {"base_revision": 0, "source": "pdf", "page": 2, "page_offset": 0.25, "zoom": 1.5, "section": "Ears"})
    _, lot = add_yarn(member)
    purchase = {"operation_id": new_id(), "quantity": "50"}
    member.ok("POST", f"/api/inventory/{lot}/purchases", purchase)
    member.ok("PUT", f"/api/projects/{project}/materials/{lot}", {"operation_id": new_id(), "quantity": "30", "expected": "0"})
    return {"admin": admin, "member": member, "recipe": recipe, "project": project, "lot": lot, "event": event, "purchase": purchase, "pdf": sha(pdf)}


def seen(home, member=None):
    """What the member sees, in the words that every version uses."""
    member = member or home["member"]
    project, lot = member.ok("GET", f"/api/projects/{home['project']}"), member.ok("GET", f"/api/inventory/{home['lot']}")
    return {"counters": {item["key"]: item["value"] for item in project["counters"]["items"]}, "notes": project["notes"]["body"], "page": project["position"]["page"],
            "section": project["position"]["section"], "revision": project["revision_id"], "stock": [lot["on_hand"], lot["reserved"], lot["available"]],
            "pattern": sha(member.ok("GET", f"/api/recipes/{home['recipe']}/pdf")), "yarn": sha(member.ok("GET", f"/api/inventory/pictures/{lot['picture']}"))}


def repeat(home, member=None):
    """Sends a count and a purchase once more, as a browser does when it never got the answer."""
    member = member or home["member"]
    member.ok("POST", f"/api/projects/{home['project']}/counter-events", home["event"])
    member.ok("POST", f"/api/inventory/{home['lot']}/purchases", home["purchase"])


def count(home, member, counter, delta):
    member.ok("POST", f"/api/projects/{home['project']}/counter-events", {"event_id": new_id(), "kind": "delta", "counter": counter, "delta": delta})


def same_rows(before, after, except_for=()):
    """Every table has the same rows with the same values, and every file the same bytes. New columns, tables and files are allowed."""
    for name, rows in before["tables"].items():
        if name not in except_for:
            columns = rows[0] if rows else ()
            found = [json.dumps({key: row.get(key) for key in columns}, sort_keys=True) for row in after["tables"][name]]
            equal(sorted(found), sorted(json.dumps(row, sort_keys=True) for row in rows), f"table {name}")
    equal({name: after["files"].get(name) for name in before["files"]}, before["files"], "files")


def say_whose(box, member, home):
    """Before version 8 nothing said whose patterns and stock were. They are there and hidden until the operator names the owner, as in the guide."""
    equal([member.ask("GET", path)[0] for path in (f"/api/recipes/{home['recipe']}", f"/api/inventory/{home['lot']}", f"/api/projects/{home['project']}")], [404, 404, 200], "records without an owner")
    waiting = json.loads(box.run("python", "-m", "app.cli", "ownership-report"))["waiting"]
    true(waiting["patterns"] and waiting["lots"] and not waiting["projects"], f"the report names {waiting}")
    done = json.loads(box.run("python", "-m", "app.cli", "assign-ownership", "-", "--apply", input='{"assign": {"pack-member": "rest"}}'))
    equal((done["applied"], set(done["still_waiting"].values())), (True, {0}), "giving the records to their owner")


def wait_for_backup(admin):
    until(lambda: not admin.ok("GET", "/api/admin/backups")["running"], "the backup does not end", 120)
    return admin.ok("GET", "/api/admin/backups")["runs"][0]


# ── What scripts/third_party.py collected ───────────────────────────────────

def check_sources(files, rows):
    """The notices and the list of sources belong to exactly the packages of this image."""
    sources, inputs, stated = (third_party.table(files[f"licenses/{name}"]) for name in third_party.LISTS)
    beside, problems = {}, []
    for row in sources:
        true(re.fullmatch(r"git-blob-sha1:[0-9a-f]{40}|sha256:[0-9a-f]{64}|sha512:[0-9a-f]{128}", row["checksum"]) and row["address"].startswith("https://"),
             f"{row['item']}: {row['name']} has no usable checksum or address")
        beside.setdefault(row["item"], {})[row["name"]] = row
    third_party.check_image(rows, beside, problems)
    equal(problems, [], "sources that do not belong to this image")
    equal([row for row in inputs if row["item"] not in beside], [], "build inputs without a source")
    # A link in a recipe is complete with its name and its target, and the list has both. Its checksum is that of the target as text.
    links = {f"{row['item']}/{row['name']}": row["link"] for row in sources if row["mode"] == "120000" or row["link"]}
    for name, target in links.items():
        item, _, link = name.rpartition("/")
        true(beside[item][link]["mode"] == "120000" and beside[item][link]["checksum"] == f"git-blob-sha1:{third_party.digest('git', target.encode())}"
             and beside[item].get(target, {}).get("mode") in ("100644", "100755"), f"the link {name} cannot be made again")
    # What has no notice in its source is named, with its license in the words of the source, and the text of that license is there.
    folders = {name.removeprefix("licenses/").rsplit("/", 1)[0] for name, content in files.items() if content and name.startswith("licenses/")}
    equal({item for item in beside if item.startswith(("alpine/", "rust/", "gcc/")) and item not in folders}, {row["item"] for row in stated}, "parts without a notice")
    for row in stated:
        for term in terms_of(row["license"]):
            true(files.get(f"licenses/spdx/{term}.txt"), f"the text of {term} is missing, for {row['item']}")
    count = lambda kind: sum(item.startswith(kind) for item in beside)
    return {"source_files_listed": len(sources), "links": links, "alpine_recipes": count("alpine/"), "rust_libraries": count("rust/"), "recipes_only_for_building": count("build/"),
            "gcc_versions": sorted(item for item in beside if item.startswith("gcc/")), "no_notice_in_the_source": {row["item"]: row["license"] for row in stated}}


def terms_of(expression):
    return [term for term in re.split(r" (?:AND|OR|WITH) |[()]", expression) if term]


def has_license_text(files, row, term):
    """A named standard text, or the exact known custom notice for its origin.

    image() already compares every repository notice byte-for-byte. Alpine calls
    Leptonica's own redistribution terms `custom`; no SPDX text has that name.
    This exception does not accept unknown custom licenses or unrelated notices.
    """
    if files.get(f'licenses/spdx/{term}.txt') or term in ('Public Domain', 'Public-Domain'):
        return True
    return (term == 'custom' and row['kind'] == 'alpine' and row['source'].endswith(' (leptonica)')
            and row['notices'] == 'alpine/leptonica/'
            and bool(files.get('licenses/alpine/leptonica/leptonica-license.txt')))


# ── The parts ────────────────────────────────────────────────────────────────

def identity_of(image):
    """What the labels of the image say it is, in the words of the app."""
    labels = json.loads(docker("image", "inspect", "-f", "{{json .Config.Labels}}", image).stdout)
    revision = labels.get("org.opencontainers.image.revision", "")
    commit = bool(version.COMMIT.fullmatch(revision))
    return {"version": labels.get("org.opencontainers.image.version"), "revision": revision if commit else None, "source": "commit" if commit else revision}


def check_identity(image, options, files):
    """The labels, the server and the app say the same, and it is the version of these files."""
    said = identity_of(image)
    expected = {"version": version.stated(lambda name: (ROOT / name).read_bytes()), "revision": options.revision, "source": "commit" if options.revision else said["source"]}
    equal(said, expected, "the version and source that the image names")
    true(options.revision or said["source"] in ("modified", "unknown"), f"a source called {said['source']!r}")
    text = json.dumps(said, separators=(",", ":"))
    equal(files.get("app/backend/identity.json"), text.encode(), "what the server was told")
    scripts = [content for name, content in files.items() if re.fullmatch(r"app/frontend/build/assets/index-[\w-]+\.js", name)]
    equal(sum(content.count(text.encode()) for content in scripts), 1, "how often the app has exactly this in it")
    return said


def check_image(image, options, port):
    about = json.loads(docker("image", "inspect", image).stdout)[0]
    config = about["Config"]
    equal((config["User"], config["Entrypoint"], list(config["ExposedPorts"]), list(config["Volumes"])), ("99:100", ["/entrypoint.sh"], ["8080/tcp"], ["/data"]), "how it starts")
    true("org.opencontainers.image.licenses" not in config["Labels"], "no single license is true for the whole image")
    true("/licenses" in config["Labels"]["org.opencontainers.image.description"], "the description has to name /licenses")
    true(not any("STITCH_AI_ENABLED" in line for line in config["Env"]), "AI has to be off")
    if options.revision:
        equal(config["Labels"].get("org.opencontainers.image.source"), ET.parse(TEMPLATE).findtext("Project"), "where the image says its source is")
    layers = [line for line in docker("history", "--format", "{{.Size}}", image).stdout.split() if line != "0B"]
    true(len(layers) <= 2, f"deleted files can be hidden in {len(layers)} layers")

    name = f"{RUN}-image"
    docker("create", "--name", name, image)
    exported = subprocess.run(["docker", "export", name], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(exported)) as archive:
        files = {member.name: archive.extractfile(member).read() if member.isfile() and member.name.startswith(("app/backend", "app/frontend/build/assets/index-", "app/LICENSE", "licenses/", "entrypoint.sh")) else None
                 for member in archive}
    tools = ("gcc", "cc", "g++", "pip", "pip3", "npm", "node")
    equal([name for name in files if name.rsplit("/", 1)[-1] in tools and not name.startswith("licenses/") or "/ensurepip/" in name or "/reportlab/fonts/" in name], [], "things the app does not need")
    equal([name for name in files if name.startswith("app/backend/tests") or name.endswith((".env", ".db"))], [], "tests or data")
    equal([name for name in files if name.endswith('.traineddata')], [], 'OCR language weights must be installed explicitly, outside the image')
    identity = check_identity(image, options, files)
    compared = 0
    originals = {path.relative_to(ROOT).as_posix(): path for path in (*(ROOT / "app/backend").rglob("*"), ROOT / "entrypoint.sh")}
    originals |= {f"licenses/{path.relative_to(options.licenses).as_posix()}": path for path in options.licenses.rglob("*")}
    for inner, source in sorted(originals.items()):
        if source.is_file() and "/tests/" not in inner and "__pycache__" not in inner and not inner.endswith("fix_oversized_pdf_thumbnails.py"):
            true(files.get(inner) == source.read_bytes(), f"{inner} in the image is not the one in the sources")
            compared += 1
    true(files["licenses/LICENSE"] == files["app/LICENSE"] == (ROOT / "LICENSE").read_bytes(), "the app's own license")

    rows = third_party.table(files["licenses/inventory.tsv"])
    listed = {kind: {row["name"]: row["version"] for row in rows if row["kind"] == kind} for kind in ("alpine", "python", "npm", "base")}
    script = "cat /usr/lib/apk/db/installed 2>/dev/null || cat /lib/apk/db/installed"
    installed = [{line[0]: line[2:] for line in block.splitlines() if line[1:2] == ":"}
                 for block in docker("run", "--rm", "--network", "none", "--entrypoint", "sh", image, "-c", script).stdout.split("\n\n")]
    equal(listed["alpine"], {block["P"]: block["V"] for block in installed if block.get("o")}, "listed Alpine packages")
    locked = dict(line.strip().lower().replace("_", "-").split("==") for line in (ROOT / "app/backend/requirements.lock").read_text("utf-8").splitlines() if "==" in line and line[0] != "#")
    equal({name.lower().replace("_", "-"): version for name, version in listed["python"].items()}, locked, "listed Python packages")
    for row in rows:
        true(row["license"] and row["source"].startswith("https://"), f"{row['name']} has no license or source")
        if row["notices"]:
            true(any(content for name, content in files.items() if name.startswith(f"licenses/{row['notices']}")), f"the notice of {row['name']} is missing")
        else:
            equal(row["kind"], "alpine", f"{row['name']} has no notice, and its kind")
        if row["kind"] == "alpine":
            for term in terms_of(row["license"]):
                true(has_license_text(files, row, term), f"the text of {term} is missing, for {row['name']}")
    collected = check_sources(files, rows)
    true({"poppler", "cairo", "busybox"} <= set(listed["alpine"]) and {"zxing-wasm", "react", "lucide-react", "@fontsource/dm-sans"} <= set(listed["npm"]), "the list is not complete")
    true("usr/share/fonts/foxit/LICENSE_FOXIT" in files, "the notice of the symbol fonts")
    return {"identity": identity, "size": about["Size"], "layers_with_files": len(layers), "source_files_compared": compared, "labels": config["Labels"],
            "listed": {kind: len(found) for kind, found in listed.items()}, "alpine_without_own_notice": [row["name"] for row in rows if not row["notices"]], "collected": collected}


def check_start(image, options, port):
    told = {}

    def refuses(name, words, port, **more):
        """Never ready, however often Docker starts it again."""
        box = Box(image, name, port, **more).start(wait=False)
        until(lambda: words in box.log() and box.about()["RestartCount"] >= 2, lambda: f"{name}: {box.log()[-600:]}")
        about = box.about()
        true(about["State"]["Health"]["Status"] != "healthy", f"{name} looks ready")
        told[name] = {"said": next(line for line in box.log().splitlines() if words in line), "restarts": about["RestartCount"]}
        box.remove()

    started = time.monotonic()
    first = Box(image, "first", port, WEB_CONCURRENCY="4", FORWARDED_ALLOW_IPS="*").start()
    told["ready_after_seconds"] = round(time.monotonic() - started, 2)
    true("WEB_CONCURRENCY is ignored" in first.log(), "a setting that does nothing has to be mentioned")
    processes = [line.strip() for line in first.run("sh", "-c", "for p in /proc/[0-9]*/cmdline; do tr '\\0' ' ' < $p; echo; done").splitlines() if "python" in line]
    equal(processes, ["python serve.py"], "server processes")
    equal(first.run("sh", "-c", "grep -E '^(Uid|Gid|CapEff|NoNewPrivs):' /proc/1/status").split(),
          ["Uid:", *["99"] * 4, "Gid:", *["100"] * 4, "CapEff:", "0" * 16, "NoNewPrivs:", "1"], "rights of the process")
    equal(first.run("sh", "-c", "df -k /tmp | tail -1").split()[1], str(1024 * 1024), "size of /tmp in KB")
    writable = [line.split()[1] for line in first.run("cat", "/proc/mounts").splitlines() if line.split()[3].startswith("rw") and not line.split()[1].startswith(("/proc", "/sys", "/dev"))]
    equal(sorted(writable), ["/data", "/tmp"], "what can be written")
    told["time_zone"] = first.run("date", "+%Z %z").strip()   # the template has none of its own: this is what Unraid sets
    true(told["time_zone"].startswith("P"), f"time zone {told['time_zone']}")
    owner = first.person("pack-owner", "/api/setup/admin")
    line, clocks = first.run("tail", "-1", "/data/logs/auth.log"), first.run("date", "+%Y-%m-%d %H").strip()
    true("AUTH_OK" in line and line.startswith(clocks), f"log time {line!r}, clock {clocks!r}")
    made = first.stored()["tables"]["users"][0]["created_date"].strip("'")
    true(made.startswith(time.strftime("%Y-%m-%dT%H", time.gmtime())), f"stored times are in UTC: {made}")
    status, _, content = first.person().ask("GET", "/api/health")
    equal((status, json.loads(content)), (200, {"status": "ok"}), "health")
    status, headers, content = first.person().ask("GET", "/api/version")
    equal((status, headers["Cache-Control"], json.loads(content)), (200, "no-store", {"product": "stitch-studio", **identity_of(image), "api": 1}), "what the server says it is")
    true("/api/health" not in first.log() + first.run("cat", "/data/logs/uvicorn.log"), "ordinary health checks fill the log")

    # A second server on the same folder, while the first one runs.
    before = first.stored()
    refuses("second", "Another Stitch Studio is using /data", port + 1, volume="first")
    equal(first.stored(), before, "the first installation")
    owner.ok("GET", "/api/auth/me")
    refuses("unlockable", "/data cannot be locked", port + 7, extra=("--entrypoint", "python"), command=("-c", UNLOCKABLE))
    equal(on_volume(image, "unlockable", "-c", "find /data -type f"), "", "files of a server without a lock")
    # The folder becomes unusable while the app runs.
    for mode, status, answer in (("500", 503, {"detail": "Storage unavailable"}), ("755", 200, {"status": "ok"})):
        on_volume(image, "first", mode, "/data/recipes", root=True, program="chmod")
        found, _, content = first.person().ask("GET", "/api/health")
        equal((found, json.loads(content)), (status, answer), f"health with mode {mode}")
    first.remove()

    lost = Box(image, "lost", port + 2, extra=("-e", "TZ=Nowhere/Land"), command=("sh", "-c", "echo not-run")).start()
    true("Unknown time zone TZ=Nowhere/Land. Using UTC" in lost.log() and "not-run" not in lost.log(), "an unknown time zone")
    lost.remove()

    root = docker("run", "--rm", "--user", "0:0", image, check=False)
    equal((root.returncode, "Refusing to run as root" in root.stderr), (1, True), "root")

    def owners():
        return on_volume(image, "foreign", "-c", "stat -c '%n %u:%g %a' /data /data/*", root=True)
    on_volume(image, "foreign", "-c", "echo mine > /data/theirs; chown -R 1234:2345 /data", root=True)
    before = owners()
    refuses("foreign", "chown -R 99:100", port + 3)
    equal(owners(), before, "a folder that belongs to somebody else")
    fitting = Box(image, "fitting", port + 4, volume="foreign", extra=("--user", "1234:2345")).start()
    true("uid=1234 gid=2345" in fitting.log(), "another user")
    equal(fitting.run("stat", "-c", "%u:%g", "/data/recipes.db", "/data/recipes", "/data/logs").split(), ["1234:2345"] * 3, "the owner of new files")
    fitting.remove()
    # One folder inside came from somebody else, for example from a copy made as root.
    on_volume(image, "partly", "-c", "mkdir -m 755 /data/revisions; chown 0:0 /data/revisions", root=True)
    refuses("partly", "/data/revisions is not writable", port + 6)

    on_volume(image, "unfinished", "-c", "echo half > /data/recipes.db; touch /data/.restore-incomplete")
    refuses("unfinished", "did not finish", port + 5)
    equal(on_volume(image, "unfinished", "-c", "cat /data/recipes.db; ls -A /data").split()[:2], ["half", ".restore-incomplete"], "an unfinished restore")
    return told


def check_stop(image, options, port):
    told = {}
    box = Box(image, "stop", port).start()
    home = fill(box)
    before = seen(home)
    count(home, home["member"], "round", 3)   # stopped right after the answer, which has to stay true
    told["after_a_write"] = box.stop()
    true(told["after_a_write"]["exit"] == 0 and told["after_a_write"]["seconds"] < 5, f"an ordinary stop: {told['after_a_write']}")
    box.start()
    before["counters"]["round"] += 3
    equal(seen(home), before, "after a restart")
    repeat(home)
    equal(seen(home), before, "after a repeated count and purchase")
    stored = box.stored()
    box.remove()   # from here on only the volume can know anything
    box = Box(image, "stop", port).start()
    equal(seen(home), before, "in a new container")
    same_rows(stored, box.stored())

    # Backups that are interrupted. The large files only make them last long enough.
    for number in range(4):
        noise = tiny_pdf(f"Page {number}") + b"%" + hashlib.shake_256(bytes([number])).digest(22_000_000).hex().encode()
        home["member"].ok("POST", "/api/recipes", {"title": f"Large {number}"}, files=[("files", f"large-{number}.pdf", "application/pdf", noise)])
    home["admin"].ok("POST", "/api/admin/backups")
    good = wait_for_backup(home["admin"])
    equal(good["status"], "succeeded", "a backup")
    for way in ("SIGTERM", "SIGTERM", "SIGTERM", "SIGKILL"):   # more than once: how far the backup is differs each time
        begun = home["admin"].ok("POST", "/api/admin/backups")["id"]
        true(home["admin"].ok("GET", "/api/admin/backups")["running"], "the backup was already finished: the test needs larger files")
        if way == "SIGTERM":
            told["during_a_backup"] = box.stop()
            true(told["during_a_backup"]["seconds"] < 10 and told["during_a_backup"]["exit"] != 137, f"stopping during a backup: {told['during_a_backup']}")
        else:
            docker("kill", box.name)   # the forced end, on purpose, and only for this container
            told["killed_during_a_backup"] = {"exit": box.about()["State"]["ExitCode"]}
            equal(told["killed_during_a_backup"]["exit"], 137, "a killed container")
        box.start()
        overview = home["admin"].ok("GET", "/api/admin/backups")
        run = next(run for run in overview["runs"] if run["id"] == begun)
        equal((run["status"], run["problem"], run["available"], overview["running"]), ("failed", "interrupted", False, False), f"a backup ended by {way}")
        equal(overview["last_success"]["id"], good["id"], "the last good backup")
        equal(box.stored()["full"], [good["file_name"]], "files in the backup folder")
        home["admin"].ok("POST", f"/api/admin/backups/{good['id']}/validate")
        equal(seen(home), before, f"after {way}")
    home["admin"].ok("POST", "/api/admin/backups")
    equal(wait_for_backup(home["admin"])["status"], "succeeded", "the next backup")
    box.remove()

    # Work in a thread that does not end.
    stuck = f"{RUN}-stuck"
    docker("run", "-d", "--name", stuck, "--read-only", "--tmpfs", "/tmp", "-v", f"{stuck}:/data", "-p", f"127.0.0.1:{port + 1}:8080", "--entrypoint", "python", image, "-c", SLEEPER)
    until(lambda: "startup complete" in docker("logs", stuck).stdout, "the sleeping server does not start")
    asking = http.client.HTTPConnection("127.0.0.1", port + 1, timeout=30)
    asking.request("GET", "/")
    until(lambda: "working" in docker("logs", stuck).stdout, "the sleeping request did not arrive")
    started = time.monotonic()
    docker("stop", "-t", "30", stuck)   # more patient than anybody, to see when it ends by itself
    told["with_endless_work"] = {"seconds": round(time.monotonic() - started, 2), "exit": int(docker("inspect", "-f", "{{.State.ExitCode}}", stuck).stdout)}
    true(7 <= told["with_endless_work"]["seconds"] < 9.5 and told["with_endless_work"]["exit"] == 1, f"endless work: {told['with_endless_work']}")
    true("with work unfinished" in docker("logs", stuck).stderr, "the log has to say that work was left")
    asking.close()

    # Work in the background must end with the server, and not see its folder disappear first.
    writer = f"{RUN}-writer"
    docker("run", "-d", "--name", writer, "-v", f"{writer}:/data", "--entrypoint", "python", image, "-c", WRITER)
    for number in range(1, 4):
        until(lambda: min(docker("logs", writer).stdout.count(word) for word in ("startup complete", "writing")) == number, "the writing server does not start")
        docker("stop", "-t", "10", writer)
        equal((json.loads(docker("inspect", "-f", "{{json .State.ExitCode}}", writer).stdout), on_volume(image, "writer", "-c", "cat /data/noted 2>/dev/null || true")), (0, ""), "problems noted while stopping")
        docker("start", writer)
    return told


def check_upgrade(image, options, port):
    """An installation from before ST-006 cannot make a full backup, so a copy of its stopped volume is the way back."""
    if not options.before:
        return "left out: no --before image"
    old = Box(options.before, "old", port).start()
    home = fill(old)
    before, rows = seen(home), old.stored()
    old.stop()
    old.remove()
    for copy in ("kept", "broken"):
        docker("run", "--rm", "--user", "0", "--network", "none", "-v", f"{RUN}-old:/from:ro", "-v", f"{RUN}-{copy}:/to", "--entrypoint", "cp", image, "-a", "/from/.", "/to/")

    def versions(stored):
        return [int(row["version"]) for row in stored["tables"]["schema_migrations"]]

    new = Box(image, "new", port, volume="old").start()
    after = new.stored()
    # Settings and the diary get new lines, and the list of upgrades grows. Everything else has to be as it was.
    same_rows(rows, after, except_for=("app_settings", "user_action_log", "schema_migrations"))
    true(len(versions(after)) > len(versions(rows)) and versions(after) == list(range(1, len(versions(after)) + 1)), "upgrades")
    equal(len(after["snapshots"]), len(rows["snapshots"]) + 1, "recovery snapshots")
    say_whose(new, home["member"], home)
    after = new.stored()
    same_rows(rows, after, except_for=("app_settings", "user_action_log", "schema_migrations"))
    equal(seen(home), before, "what the member sees, with the sign-in from before")
    repeat(home)
    equal(seen(home), before, "after a count and a purchase were sent again")
    new.run("python", "-m", "app.cli", "reset-password", "pack-owner", "--password-stdin", input="another-package-password\n")
    equal(home["admin"].ask("GET", "/api/auth/me")[0], 401, "the administrator's sign-in from before the recovery")
    admin = new.person("pack-owner", password="another-package-password")
    admin.ok("POST", "/api/admin/backups")
    run = wait_for_backup(admin)
    equal((run["status"], run["problem_count"]), ("succeeded", 0), "the first full backup")
    new.stop()
    new.start()
    again = new.stored()
    equal((versions(again), again["snapshots"]), (versions(after), after["snapshots"]), "a second start")
    new.stop()
    stopped = stored_in(image, "old")
    wrong = Box(options.before, "wrong", port + 1, volume="old").start(wait=False)
    until(lambda: "newer Stitch Studio" in wrong.log(), lambda: f"the old version on new data: {wrong.log()[-600:]}")
    true(wrong.health() != "healthy", "the old version on new data looks ready")
    wrong.remove()
    equal(stored_in(image, "old")["tables"], stopped["tables"], "data that the old version refused")
    new.remove()

    back = Box(options.before, "back", port + 2, volume="kept").start()   # the way back
    equal(seen(home, back.person("pack-member")), before, "the old installation")
    back.remove()

    # An upgrade that fails, because something is in its way.
    def edit(sql):
        on_volume(image, "broken", "-c", f"import sqlite3; conn = sqlite3.connect('/data/recipes.db'); conn.execute('{sql}'); conn.commit()", program="python")
    edit("CREATE TABLE backup_runs (in_the_way TEXT)")
    untouched = stored_in(image, "broken")
    failing = Box(image, "failing", port + 3, volume="broken").start(wait=False)
    until(lambda: failing.about()["RestartCount"] >= 3 or failing.health() == "healthy", "the failing start is not repeated")
    restarts = failing.about()["RestartCount"]
    true(failing.health() != "healthy", "a failed upgrade looks ready")
    true("All database changes of this start were undone" in failing.log(), failing.log()[-800:])
    docker("stop", failing.name)
    left = stored_in(image, "broken")
    equal((left["tables"], left["files"]), (untouched["tables"], untouched["files"]), "data after a failed upgrade")
    equal(len(left["snapshots"]), len(untouched["snapshots"]) + 1, "snapshots, however often it was tried")
    edit("DROP TABLE backup_runs")
    failing.start()
    member = failing.person("pack-member")
    say_whose(failing, member, home)
    equal(seen(home, member), before, "after the obstacle was removed")
    failing.remove()
    return {"schema": [versions(rows)[-1], versions(after)[-1]], "tables_compared": len(rows["tables"]), "files_compared": len(rows["files"]), "failed_upgrade_restarts": restarts}


def check_move(image, options, port):
    """The documented update: full backup, restore into a new volume with the new image, switch over, and the way back."""
    if not options.backup:
        return "left out: no --backup image"
    told = {}
    old = Box(options.backup, "previous", port).start()
    home = fill(old)
    home["admin"].ok("POST", "/api/admin/backups")
    run = wait_for_backup(home["admin"])
    equal(run["status"], "succeeded", "a backup")
    # The file is put in its place by the commands of the guide, on a volume that stands for the disk of the server.
    guide = (ROOT / "docs/DEPLOYMENT.md").read_text("utf-8")
    private = next(block for block in re.findall(r"```sh\n(.*?)```", guide, re.S) if "stitch-restore/backup.zip" in block and "chown" in block)
    subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--user", "0", "-v", f"{RUN}-disk:/mnt/user/appdata", "--entrypoint", "sh", image, "-ec",
                    "mkdir -p /path/to; umask 022; cat > /path/to/backup.zip\n" + private], input=home["admin"].ok("GET", f"/api/admin/backups/{run['id']}/download"), check=True, capture_output=True)
    rights = on_volume(image, "disk", "-c", "stat -c '%a %u:%g' /data/stitch-restore /data/stitch-restore/backup.zip", root=True).splitlines()
    equal(rights, ["700 0:0", "600 99:100"], "rights of the backup and its folder")
    handed_over = ("--mount", f"type=volume,source={RUN}-disk,target=/backup.zip,volume-subpath=stitch-restore/backup.zip,readonly")   # like "-v FILE:/backup.zip:ro"
    stranger = docker("run", "--rm", "--network", "none", "--user", "1234:100", *handed_over, "--entrypoint", "cat", image, "/backup.zip", check=False)
    equal((stranger.returncode, "Permission denied" in stranger.stderr), (1, True), "another user with the backup")
    told["backup_rights"] = rights
    before, rows = seen(home), old.stored()
    told["old_stop"] = old.stop()
    for action in ("check-backup", "restore-backup"):
        docker("run", "--rm", "--network", "none", "--user", "99:100", "--read-only", "--tmpfs", "/tmp:size=1g,mode=1777", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
               "-v", f"{RUN}-next:/data", *handed_over, "--entrypoint", "python", image, "-m", "app.cli", action, "/backup.zip")
    new = Box(image, "next", port).start()   # at the address of the old one
    after = new.stored()
    same_rows(rows, after, except_for=("sessions", "app_settings", "user_action_log", "backup_runs", "product_drafts", "schema_migrations"))
    steps = [stored["tables"]["schema_migrations"] for stored in (rows, after)]   # the new version may add its own after those of the backup
    equal(steps[1][:len(steps[0])], steps[0], "the upgrades that the backup had")

    def library(stored):
        return next(row["value"] for row in stored["tables"]["app_settings"] if row["key"] == "'library_id'")
    true(library(rows) != library(after), "a restored library needs its own name, or browsers would trust old copies")
    equal(home["member"].ask("GET", "/api/auth/me")[0], 401, "a sign-in from before")
    member = new.person("pack-member")
    say_whose(new, member, home)
    equal(seen(home, member), before, "the new installation")
    repeat(home, member)
    equal(seen(home, member), before, "after requests were sent again")
    count(home, member, "row", 5)
    told["new_stop"] = new.stop()
    old.start()
    equal(old.stored()["files"], rows["files"], "files of the old installation")
    equal(seen(home), before, "the old installation, with its sign-ins")
    return told


def check_proxy(image, options, port):
    network, name, base = f"{RUN}-tunnel", "stitch.example.test", options.subnet.rsplit(".", 1)[0]
    app, tunnel = f"{base}.2", f"{base}.3"
    docker("network", "create", "--subnet", options.subnet, network)
    box = Box(image, "proxied", port, TRUSTED_PROXIES=tunnel)
    docker("network", "connect", "--ip", app, network, box.name)
    box.start()
    docker("run", "-d", "--name", f"{RUN}-proxy", "--network", network, "--ip", tunnel, "--read-only", "--tmpfs", "/tmp", "-p", f"127.0.0.1:{port + 1}:8443",
           "-v", f"{(ROOT / 'scripts/fixture_proxy.py').as_posix()}:/proxy.py:ro", "--entrypoint", "python", image, "/proxy.py", name, app)
    until(lambda: "ready" in docker("logs", f"{RUN}-proxy").stdout, lambda: docker("logs", f"{RUN}-proxy").stderr)
    trust = ssl.create_default_context(cadata=docker("exec", f"{RUN}-proxy", "cat", "/tmp/certificate.pem").stdout)

    class Outside(http.client.HTTPSConnection):
        """https://stitch.example.test with its certificate checked, at a port of this computer."""

        def connect(self):
            self.sock = trust.wrap_socket(socket.create_connection(("127.0.0.1", port + 1), 30), server_hostname=name)

    def outside():
        return Person(lambda: Outside(name))

    def last_address():
        return [line.split("ip=")[1].split()[0] for line in box.run("cat", "/data/logs/auth.log").splitlines() if "AUTH_" in line][-1]

    visitor, credentials = {"X-Test-Visitor": "203.0.113.7", "Origin": f"https://{name}"}, {"username": "pack-owner", "password": PASSWORD}
    owner = outside()
    owner.ok("POST", "/api/setup/admin", credentials, headers=visitor)
    equal(len(owner.cookie_lines), 2, "cookies")
    true(all("; secure" in line.lower() and "samesite=lax" in line.lower() for line in owner.cookie_lines) and "httponly" in owner.cookie_lines[0].lower(), "cookies through https")
    equal(last_address(), "203.0.113.7", "the visitor's address")
    # Somebody writes an address of their own in front. Only what the proxy added counts.
    wrong = {"username": "pack-owner", "password": "wrong"}
    outside().ask("POST", "/api/auth/login", wrong, headers={**visitor, "X-Forwarded-For": "198.51.100.1", "X-Forwarded-Proto": "http"})
    equal(last_address(), "203.0.113.7", "a made-up address through the proxy")
    # The same headers without the proxy: the sender is not trusted, so they mean nothing.
    direct = box.person()
    lie = {"X-Forwarded-For": "198.51.100.2", "X-Forwarded-Proto": "https", "X-Real-IP": "198.51.100.2", "CF-Connecting-IP": "198.51.100.2", "Forwarded": "for=198.51.100.2;proto=https"}
    direct.ok("POST", "/api/auth/login", credentials, headers=lie)
    peer = last_address()
    true(not peer.startswith("198.51.100") and peer != tunnel, f"a made-up address was believed: {peer}")
    true(not any("; secure" in line.lower() for line in direct.cookie_lines), "a made-up protocol was believed")
    # A container next to the app is not trusted either, only the one address.
    ask = (f"import json, urllib.request as u; r = u.Request('http://{app}:8080/api/auth/login', json.dumps({credentials}).encode(), "
           "{'Content-Type': 'application/json', 'X-Forwarded-For': '198.51.100.3', 'X-Forwarded-Proto': 'https'}); print('; secure' in str(u.urlopen(r).headers).lower())")
    beside = docker("run", "--rm", "--network", network, "--entrypoint", "python", image, "-c", ask).stdout.strip()
    true(beside == "False" and last_address().startswith(f"{base}."), f"a neighbour was believed: {last_address()}")

    equal(owner.ask("POST", "/api/shopping", {"name": "x"}, headers={"X-CSRF-Token": "wrong"})[0], 403, "a request without the right token")
    equal(outside().ask("GET", "/api/recipes")[0], 401, "without signing in")
    true("access-control-allow-origin" not in owner.ask("GET", "/api/auth/me", headers={"Origin": "https://evil.example"})[1], "another website may not read answers")
    # A shared cache keeps addresses that end in .jpg or .png by itself, unless the answer forbids it.
    photos, (shown, _), kept = add_photos(owner), add_yarn(owner), {}
    photo = next(name for name in box.run("ls", f"/data/recipes/{photos}").split() if name.endswith((".png", ".jpg")) and name != "thumbnail.jpg")
    for path in (f"/api/recipes/{photos}/images/{photo}", f"/api/recipes/{photos}/thumbnail", f"/api/inventory/pictures/{shown}", "/api/auth/me", "/api/recipes", "/api/inventory/export.csv"):
        status, headers, _ = owner.ask("GET", path)
        equal(status, 200, path)
        kept[path.replace(photos, "ID").replace(shown, "NAME").replace(photo, "NAME")] = headers["Cache-Control"]
        true("private" in str(headers["Cache-Control"]) or "no-store" in str(headers["Cache-Control"]), f"a shared cache could keep {path}: {headers['Cache-Control']}")
    status, headers, _ = owner.ask("GET", "/")
    equal((status, headers["Cache-Control"], "'wasm-unsafe-eval'" in headers["Content-Security-Policy"], headers["Permissions-Policy"].split(",")[0]), (200, "no-cache", True, "camera=(self)"), "the page")
    status, headers, worker = owner.ask("GET", "/sw.js")
    equal((status, headers["Cache-Control"], b"/api/" in worker.split(b"};\n", 1)[0]), (200, "no-cache", False), "the service worker and what it keeps")
    wasm = next(name for name in box.run("ls", "/app/frontend/build/assets").split() if name.endswith(".wasm"))
    status, headers, content = owner.ask("GET", f"/assets/{wasm}")
    equal((status, headers["Content-Type"], headers["Cache-Control"], content[:4]), (200, "application/wasm", "public, max-age=31536000, immutable", b"\0asm"), "the barcode reader")
    # The pause after wrong passwords hits the one visitor, not everybody behind the proxy.
    attacker = outside()
    codes = [attacker.ask("POST", "/api/auth/login", wrong, headers={"X-Test-Visitor": "203.0.113.66", "X-Forwarded-For": f"198.51.100.{n}"})[0] for n in range(14)]
    true(429 in codes, f"changing made-up addresses avoided the pause: {codes}")
    outside().ok("POST", "/api/auth/login", credentials, headers=visitor)
    return {"trusted": tunnel, "cookies": [line.split(";", 1)[1].strip() for line in owner.cookie_lines], "untrusted_peer": peer, "cache": kept}


def clean_up():
    for kind, listing, removal in (("container", ("ps", "-aq"), ("rm", "-f")), ("volume", ("volume", "ls", "-q"), ("volume", "rm")), ("network", ("network", "ls", "-q"), ("network", "rm"))):
        for name in docker(*listing, "--filter", f"name={RUN}-").stdout.split():
            docker(*removal, name, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image")
    parser.add_argument("--part", action="append", choices=PARTS)
    parser.add_argument("--before", help="image of commit d7e26df (ST-005)")
    parser.add_argument("--backup", help="image of commit 5501070 (ST-006)")
    parser.add_argument("--licenses", type=Path, default=ROOT / "licenses", help="the notices that the image was built with")
    parser.add_argument("--revision", help="the full commit that the image names as its source")
    parser.add_argument("--port", type=int, default=18500, help="the first of 60 ports")
    parser.add_argument("--subnet", default="10.213.77.0/28", help="an unused network for the proxy")
    parser.add_argument("--output", type=Path, default=Path("package-output"))
    options = parser.parse_args()
    options.output = options.output.resolve()
    options.output.mkdir(parents=True, exist_ok=True)
    parts = options.part or PARTS
    evidence = {"image": docker("image", "inspect", "-f", "{{.Id}}", options.image).stdout.strip()}

    def attempt(part):
        started = time.monotonic()
        try:
            found = globals()[f"check_{part}"](options.image, options, options.port + 10 * PARTS.index(part))
        except Exception as exc:   # the other parts go on, and this one is a failure
            found = f"FAILED {type(exc).__name__}: {exc}"
        return part, found, round(time.monotonic() - started, 1)

    try:
        with ThreadPoolExecutor(len(parts)) as pool:
            for part, found, seconds in pool.map(attempt, parts):
                evidence[part] = {"seconds": seconds, "found": found}
    finally:
        clean_up()
    failed = [part for part in parts if str(evidence[part]["found"]).startswith("FAILED")]
    left = [part for part in parts if str(evidence[part]["found"]).startswith("left out")]
    evidence["result"] = f"FAILED: {', '.join(failed)}" if failed else "PASS" + (f", without {', '.join(left)}" if left else "")
    text = json.dumps(evidence, indent=2)
    (options.output / "package.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
