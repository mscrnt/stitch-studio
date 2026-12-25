"""End-to-end check of the real container, using only disposable state.

    python scripts/smoke_compose.py [--suite everyday|stock|scan|offline|library|household|access|community|progress|privacy|version|admission|mail|sharing|crafting|catalog|extraction|native|reader|transfer|charts|phone]
                                    [--part NAME] [--port 18188] [--image NAME] [--no-build]
                                    [--upgrade-from IMAGE] [--next IMAGE] [--output DIR] [--keep]

Builds the image, or with --no-build tests the one that is there, and runs
docker-compose.yml under a throwaway project name, image name, environment file and volume;
the repository's own .env, data and image are never touched. "everyday" drives a browser
through setup, import and two projects from one pattern, restarts and then recreates the
container, and checks everything survived and stays private. "stock" does the same for the
stash, project materials, the shopping list and the calculators. "scan" reads
drawn barcodes through a fake camera and imports from a pretend shop, which runs next to the
app on an isolated network. "library" imports patterns from files, text and a pretend pattern
site, finds, reads and edits them, keeps a text project offline, recreates the container and
looks inside every exported file. "household" manages accounts and backups, restores the
downloaded backup into a second, empty volume with the documented command, compares the two
installations and goes on working in the restored one. "offline" checks projects kept on a device: no connection, lost
answers, conflicts, sign-out, failing storage and app updates. Its parts run at the same
time, each with its own container on the next port; --part runs only the named one and can
be repeated. "access" uses every dialog with the keyboard alone and measures all pages as
they are drawn: contrast in every palette, sizes on a phone, and all six languages. "community"
reads and adds starter patterns, looks after the catalog, and restores a backup with two
personal copies into an empty volume. "progress" records parts, reminders, working time and
photos as two people, without a connection, through lost answers and changed clocks, and goes
on with all of it in a restored library. "privacy" gives three people the same things and looks on every
page, in every answer their browsers get and in six languages for anything of the others. With
--upgrade-from it begins on an older image, in which a household shared everything: after the
upgrade it compares every record and file, looks for what has no owner yet, gives it to its
owners with the documented commands, and goes on. "version" compares what Settings, About says
with the server and the labels of the image, and with --next puts a later image in its place while
a browser still has the earlier app. "admission" opens and closes the doors for people without an account: guests, requests
that wait for a yes, registration and invitations, also with lost answers and somebody else's unsent work on the device.
"mail" sets up a mail server that stands next to the app and delivers nothing, sees it fail in every way, makes accounts and new
passwords with the links in its messages, takes settings from the environment, and restores a backup into an empty volume.
"sharing" has one person share a yarn and a pattern with another by sharing name: a preview, a lost answer, a copy, refusals for
everybody else, a late change of account, the end of a share, six languages, and the same state in a recreated container.
"crafting" writes working steps and bookmarks on a pattern, follows them with keys and a remote, opens the focus view, keeps
the screen on with a pretend screen lock, and checks the private Home, menu preferences and the shopping form; with
--upgrade-from it begins on an older image, and it goes on with unsent work in a restored library. "catalog" looks up invented
barcodes, suggests, corrects, reviews and imports products as three people and an administrator, through lost answers, a
change of account and six languages on a phone, without changing anybody's stock; with --upgrade-from it begins on an
older image, and a restored library has the catalog but no preview to resume. "extraction" reads invented PDF and text
patterns into source text, page by page beside the original, through a lost answer, a cancel and retry, a held answer across a
change of account and six languages on a phone; with --upgrade-from it begins on an older image, and a restored library keeps
its results and starts nothing by itself. "native" reads an invented text pattern into a written-pattern draft, shows its
problems beside the source, corrects a count and keeps prose as written with reasons through a lost answer and a save from
another window, approves it into a new version, starts a project from it and checks a held answer across a change of account
and six languages on a phone; with --upgrade-from it begins on an older image, and a restored library keeps the draft and the
approved written pattern. "reader" reads an approved invented written pattern in a project: the app from before and this one on
one device, steps as written, moving without counting, sizes, repeats, the source beside it, steps and bookmarks in it, another
window, no connection, a held answer across a change of account, six languages on a phone and the library's reader; with
--upgrade-from it begins on an older image, and a restored library keeps every place. "transfer" passes an approved
written pattern on: the owner chooses it and writes an explanation, the person reads and copies it and reads a project of it
without a connection, the share ends and the copy stays, a remix, Community with its curator, a member and a guest, six
languages on a phone; with --upgrade-from it begins on an older image, and a restored library keeps what was passed on.
"charts" drags a region on a page of an invented PDF, reads it into a chart draft, reviews its grid, settings, legend words
and rows beside the source, approves it into a new version that the project does not take, reads and downloads it from
History, refuses it to others, six languages on a phone; with --upgrade-from it begins on an older image, and a restored
library keeps the draft and the approved chart. "phone" adds patterns, reads Home, the Workshop's patterns and Shared with me
and writes a first post on a touch phone of 390 and 320 pixels, a tablet and a desktop, light and dark, in English and
German: a new member with nothing to set up, an account from before without a profile, a profile that is off, an ended share
and an answer that arrives after another person signed in.
Needs Docker, `npm ci` in app/frontend and `npx playwright install chromium`.
"""
import argparse
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "stitch-studio:smoke"   # not the name that an owner's own installation runs from
PARTS = ("use", "decisions", "storage", "downloads", "unsent", "versions", "visits", "recovery", "viewer")   # of test-offline-browser.cjs
sys.path.insert(0, str(ROOT / "app/backend/tests"))
sys.path.insert(0, str(ROOT / "scripts"))
from test_stitch_foundation import tiny_pdf  # noqa: E402  (the same original fixture)


# The shop's network. Its addresses only look public: it is internal, so nothing on it reaches the internet. The app's
# own rules against private addresses stay as they are, and the suite really passes through them.
SHOP_NETWORK = "11.77.77.0/24"


def films(folder: Path) -> None:
    """What the fake camera sees: some fabric first, then a label held in an unsteady hand."""
    from barcode_fixtures import label, scene
    folder.mkdir()
    upca, ean13, middle = label("upca", "036000291452"), label("ean13", "4006381333931"), (430, 250)
    for name, items, wait in (("upca", [(upca, middle)], 90), ("ean13", [(ean13, middle)], 30), ("two", [(upca, (120, 120)), (ean13, (760, 420))], 30), ("nothing", [], 30)):
        with (folder / f"{name}.mjpeg").open("wb") as film:
            for frame in range(wait + 30):
                held = [(item, (x + frame % 7 * 3, y + frame % 5 * 4)) for item, (x, y) in items] if frame >= wait else []
                scene(*held, angle=frame % 9 - 4, blur=0.7, noise=8, shade=50, seed=2).resize((1280, 720)).convert("RGB").save(film, "JPEG", quality=75)


def library_files(folder: Path) -> None:
    """Patterns to import: a PDF with text, a scan without, and photos whose names only sort right as numbers."""
    from PIL import Image, ImageDraw
    folder.mkdir()
    photos = []
    for name, colour in (("page-1.jpg", "#7a9"), ("page-2.webp", "#a97"), ("page-10.png", "#97a")):
        photo = Image.new("RGB", (900, 700), colour)
        ImageDraw.Draw(photo).text((60, 60), name, fill="black", font_size=90)
        photo.save(folder / name)
        photos.append(photo)
    photos[0].save(folder / "scanned.pdf", save_all=True, append_images=photos[1:])
    (folder / "pattern.pdf").write_bytes(tiny_pdf("Round 1: 6 sc in magic ring", "Round 2: 2 sc in each st", "Round 3: sc, inc, repeat"))


def check_exports(folder: Path, facts: dict, words) -> dict:
    """Opens the files that the browser saved. `words` reads the text of a PDF with an independent program."""
    sha256 = lambda data: hashlib.sha256(data).hexdigest()
    found = {}
    for path in sorted(folder.glob("*.zip")):
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            assert archive.testzip() is None and len(set(names)) == len(names), path.name
            assert not any(name.startswith("/") or ".." in name or "\\" in name for name in names), names
            found[path.name] = names
            if "manifest.json" not in names:
                continue
            raw = archive.read("manifest.json").decode("utf-8")
            manifest = json.loads(raw)
            assert (manifest["schema"], manifest["version"]) == ("stitch-studio/export", 1), manifest["schema"]
            assert [item["path"] for item in manifest["files"]] == names[1:], names
            for item in manifest["files"]:
                data = archive.read(item["path"])
                assert (sha256(data), len(data)) == (item["sha256"], item["size"]), item["path"]
            for secret in ("library-owner", "library-member", "password", "recipes.db", "knitting_session", "/data/"):
                assert secret not in raw, f"{secret} in {path.name}"
            assert ("Private: for Nora" in raw) == (path.name == "project.zip"), path.name
            assert (manifest["project"] is not None) == (path.name == "project.zip"), path.name
            title = {"whale.zip": "Tiny whale", "project.zip": "Tiny whale", "stocking.zip": "Stocking", "square.zip": "Square",
                     "shawl.zip": "Photo shawl", "sunburst.zip": "Sunburst square"}[path.name]
            assert [item["sha256"] for item in manifest["files"] if item["role"] == "original"] == facts["originals"][title], path.name
    assert found["shawl-originals.zip"] == ["01-page-1.jpg", "02-page-2.webp", "03-page-10.png"], found
    assert sum(name.startswith("images/") for name in found["shawl.zip"]) == 3, "the turned page is in the package beside the originals"
    with zipfile.ZipFile(folder / "project.zip") as archive:
        assert archive.read("text/pattern.txt").decode("utf-8").startswith("Tiny whale *US terms*"), "a project takes its own version along"
    with zipfile.ZipFile(folder / "whale.zip") as archive:
        assert archive.read("text/pattern.txt").decode("utf-8") == facts["edited"]
    pdfs = {name: words((folder / name).read_bytes()) for name in ("whale.pdf", "stocking.pdf", "square.pdf", "square-print.pdf", "square-text.pdf", "shawl.pdf")}
    assert "*sc 1, inc* × 6 – blå" in pdfs["whale.pdf"] and "Rnd 61: sc around" in pdfs["whale.pdf"] and "Strømpe" in pdfs["stocking.pdf"], pdfs
    assert "window.stolen" not in pdfs["stocking.pdf"] or "<script>" in pdfs["stocking.pdf"], pdfs["stocking.pdf"]   # as harmless letters at most
    assert pdfs["square.pdf"] == pdfs["square-print.pdf"] and "Round 3: sc, inc, repeat" in pdfs["square-text.pdf"], pdfs
    return {"archives": found, "pdf_pages": {name: text.count("\f") for name, text in pdfs.items()}}


def check_mail_backup(file: Path, secrets: list) -> dict:
    """What somebody could do with a backup that they found: nothing with the mail server, and nothing with a link that is on its way."""
    with zipfile.ZipFile(file) as archive, tempfile.TemporaryDirectory() as folder:
        target = Path(archive.extract("database/recipes.db", folder))
        text = b"".join(archive.read(name) for name in archive.namelist())
        conn = sqlite3.connect(target)
        links, stored = conn.execute("SELECT COUNT(*) FROM mail_grants").fetchone()[0], conn.execute("SELECT COUNT(*) FROM app_settings WHERE key='mail_password'").fetchone()[0]
        conn.close()
    assert (links, stored) == (0, 0) and len(secrets) > 12
    assert not any(secret.encode() in text for secret in ("an-invented-mail-password", "disposable-", *secrets)), "a secret is in the backup"
    return {"mail_links": links, "mail_password": stored, "codes_looked_for": len(secrets)}


def photo_files(folder: Path, pattern: Path) -> None:
    """Progress photos: one as a phone takes it, lying on its side and with the place in it, and two that are no use."""
    from PIL import Image, ImageDraw
    folder.mkdir()
    shutil.copy(pattern, folder / "pattern.pdf")
    photo = Image.new("RGB", (800, 600), "#b98")
    ImageDraw.Draw(photo).ellipse((200, 100, 600, 500), fill="#753")
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010E] = "secret place"
    exif.get_ifd(0x8825).update({1: "N", 2: (60.0, 23.0, 30.0), 3: "E", 4: (5.0, 19.0, 20.0)})
    photo.save(folder / "with-place.jpg", exif=exif, comment=b"secret place")
    assert b"secret place" in (folder / "with-place.jpg").read_bytes()
    for name, colour in (("second.png", "#79a"), ("third.png", "#a79")):
        photo = Image.new("RGB", (500, 700), colour)
        ImageDraw.Draw(photo).rectangle((150, 100, 350, 600), fill="white")
        photo.save(folder / name)
    (folder / "broken.jpg").write_bytes((folder / "with-place.jpg").read_bytes()[:200])
    (folder / "large.jpg").write_bytes(bytes(20 * 1024 * 1024 + 1))


# Runs inside a container: every record and every file of an installation, as hashes. What a backup leaves out on
# purpose (app/backups/archive.py) is left out here too, so everything else has to be the same after a restore.
INVENTORY = r"""
import hashlib, json, sqlite3
from pathlib import Path
root = Path("/data")
conn = sqlite3.connect("file:/data/recipes.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not conn.execute("PRAGMA foreign_key_check").fetchall()
tables = {}
for [name] in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'pattern_search%'").fetchall():
    if name in ("sessions", "product_drafts", "backup_runs", "user_action_log"):
        continue
    rows = [{key: row[key] for key in row.keys() if key not in ("totp_pending", "temporary_until")} for row in conn.execute(f'SELECT * FROM "{name}"')]
    if name == "app_settings":
        rows = [row for row in rows if row["key"] not in ("mail_password", "ai_api_key", "library_id")]
    rows = sorted(json.dumps(row, sort_keys=True, default=repr) for row in rows)
    tables[name] = [len(rows), hashlib.sha256("\n".join(rows).encode()).hexdigest()]
files = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for part in ("recipes", "revisions", "stock", "yarns", "branding") for path in sorted((root / part).rglob("*")) if path.is_file()}
library = conn.execute("SELECT value FROM app_settings WHERE key='library_id'").fetchone()[0]
print(json.dumps({"library": library, "tables": tables, "files": files, "sessions": conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], "schema": conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]}))
"""


# Their browser scripts prepare the accounts in a step of its own.
FIRST = {"community": "earlier", "progress": "earlier", "privacy": "fresh", "crafting": "earlier", "catalog": "earlier", "extraction": "earlier", "native": "earlier", "reader": "earlier",
         "transfer": "earlier", "charts": "earlier", "chart-reader": "earlier", "chart-transfer": "earlier", "import": "earlier", "ai-controls": "earlier"}
# Runs inside a container: what an upgrade has to leave as it was, as sorted rows of the columns that the older version had.
OLD_ROWS = r"""
import json, sqlite3, sys
conn = sqlite3.connect("file:/data/recipes.db?mode=ro", uri=True)
wanted = json.loads(sys.argv[1]) if sys.argv[1:] else {name: [column[1] for column in conn.execute(f'PRAGMA table_info("{name}")')]
          for [name] in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'pattern_search%'")}
print(json.dumps({name: [columns, sorted(json.dumps(row, default=repr) for row in conn.execute(f'SELECT {",".join(columns)} FROM "{name}"'))] for name, columns in wanted.items()}))
"""


def run(*command, check=True, **options):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", **options)
    if check and result.returncode:
        sys.exit(f"$ {' '.join(command)}\n{result.stdout}{result.stderr}\nexit={result.returncode}")
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=("everyday", "stock", "scan", "offline", "library", "household", "access", "community", "progress", "privacy", "version", "admission", "mail", "sharing", "social", "moderation", "publishing", "crafting", "catalog", "extraction", "native", "reader", "transfer", "charts", "chart-reader", "chart-transfer", "import", "ai-controls", "phone"), default="everyday")
    parser.add_argument("--part", action="append", choices=PARTS, help="only this part of the offline suite")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--no-build", action="store_true", help="test the existing --image")
    parser.add_argument("--upgrade-from", metavar="IMAGE", help="the privacy, crafting, catalog, extraction, native, reader, transfer and charts suites can begin with this older image")
    parser.add_argument("--next", metavar="IMAGE", help="the version suite can go on with this image, which has another version")
    parser.add_argument("--port", type=int, default=18188)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--keep", action="store_true", help="leave the container running")
    parser.add_argument('--ocr-language-data', type=Path, help='extraction suite: explicitly install a pinned English OCR pack from this file in the disposable app')
    options = parser.parse_args()
    if options.ocr_language_data and options.suite != 'extraction':
        parser.error('--ocr-language-data belongs to the extraction suite')
    work = Path(tempfile.mkdtemp(prefix="stitch-smoke-"))
    output = (options.output or work / "output").resolve()
    output.mkdir(parents=True, exist_ok=True)

    (work / "smoke.env").write_text(f"STITCH_PORT={options.port}\nSTITCH_BIND=127.0.0.1\nSTITCH_GRAVATAR=off\n", encoding="utf-8")
    (work / "pattern.pdf").write_bytes(tiny_pdf(
        "Round 1: 6 sc in magic ring", "Round 2: 2 sc in each st", "Round 3: sc, inc, repeat", "Border: sc around"))
    # Shell variables would override the file, so drop any that Compose reads.
    clean = {key: value for key, value in os.environ.items()
             if not key.startswith(("STITCH_", "COMPOSE_", "TRUSTED_PROXIES", "ALLOWED_ORIGINS")) and key != "TZ"}
    project = f"stitch-smoke-{uuid.uuid4().hex[:8]}"
    if options.upgrade_from and options.suite not in ("privacy", "crafting", "catalog", "extraction", "native", "reader", "transfer", "charts", "chart-reader", "chart-transfer", "import", "ai-controls"):
        parser.error("--upgrade-from belongs to the privacy, crafting, catalog, extraction, native, reader, transfer and charts suites")
    if options.next and options.suite != "version":
        parser.error("--next belongs to the version suite")

    def use(image):
        if options.suite=='ai-controls':
            provider={'image':image,'entrypoint':['python','-B','-c',(ROOT / 'app/backend/tests/import_ai_fixture.py').read_text(encoding='utf-8')],'read_only':True,
                      'networks':{'provider':{'aliases':['ai-fixture.test']}},
                      'healthcheck':{'test':['CMD','python','-c',"import socket; socket.create_connection(('127.0.0.1',8081),2)"],'interval':'1s'}}
            app={'image':image,'environment':{'STITCH_AI_ENABLED':'true'},'networks':['default','provider'],'depends_on':{'provider':{'condition':'service_healthy'}}}
            (work/'image.yml').write_text(json.dumps({'services':{'app':app,'provider':provider},'networks':{'provider':{'internal':True}}}),encoding='utf-8')
            return
        extra = "    environment:\n      STITCH_AI_ENABLED: 'true'\n" if options.suite == "ai-controls" else ""
        (work / "image.yml").write_text(f"services:\n  app:\n    image: {image}\n{extra}", encoding="utf-8")

    use(options.image)
    compose = ["docker", "compose", "--env-file", str(work / "smoke.env"), "-p", project,
               "-f", str(ROOT / "docker-compose.yml"), "-f", str(work / "image.yml")]
    container = f"{project}-app-1"
    evidence = {}

    def inside(script):
        return run("docker", "exec", container, "sh", "-c", script)

    def browser(phase, port=None, name=None):
        if phase == 'before' and options.ocr_language_data:
            code = ("import subprocess,sys,tempfile\n"
                    "with tempfile.NamedTemporaryFile() as pack:\n"
                    " pack.write(sys.stdin.buffer.read());pack.flush()\n"
                    " raise SystemExit(subprocess.call([sys.executable,'-m','app.cli','ocr-install','en','--from-file',pack.name]))\n")
            with options.ocr_language_data.open('rb') as source:
                installed = subprocess.run(['docker','exec','-i',name or container,'python','-c',code], stdin=source,
                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
            assert installed.returncode == 0, installed.stdout.decode('utf-8', 'replace')
            evidence['ocr_fixture'] = json.loads(installed.stdout)
        script = {"stock": "test-stock-browser.cjs", "library": "test-library-browser.cjs", "household": "test-household-browser.cjs",
                  "access": "test-access-browser.cjs", "community": "test-community-browser.cjs", "progress": "test-progress-browser.cjs", "privacy": "test-privacy-browser.cjs",
                  "version": "test-version-browser.cjs", "admission": "test-admission-browser.cjs", "mail": "test-mail-browser.cjs",
                  "sharing": "test-sharing-browser.cjs", "social": "test-social-browser.cjs",
                  "moderation": "test-moderation-browser.cjs", "publishing": "test-publishing-browser.cjs",
                  "crafting": "test-crafting-browser.cjs", "catalog": "test-catalog-browser.cjs",
                  "extraction": "test-extraction-browser.cjs", "native": "test-native-browser.cjs", "reader": "test-reader-browser.cjs",
                  "transfer": "test-transfer-browser.cjs", "charts": "test-charts-browser.cjs", "chart-reader": "test-chart-reader-browser.cjs", "chart-transfer": "test-chart-transfer-browser.cjs", "import": "test-import-browser.cjs", "ai-controls": "test-ai-controls-browser.cjs", "phone": "test-phone-browser.cjs"}.get(options.suite, "smoke-studio-browser.cjs")
        line = run("node", f"scripts/{script}", phase, f"http://127.0.0.1:{port or options.port}",
                   str(work / {"library": "library", "progress": "photos"}.get(options.suite, "pattern.pdf")), str(output), name or container, cwd=ROOT / "app/frontend").splitlines()[-1]
        evidence[phase] = json.loads(line)

    def restore_into(into, file):
        """The documented command, for the empty volume of another project name."""
        # Stream the fixture into /tmp rather than requiring the daemon to mount a host drive.
        launch = ("import shutil,subprocess,sys,tempfile\n"
                  "with tempfile.NamedTemporaryFile(suffix='.zip') as saved:\n"
                  " shutil.copyfileobj(sys.stdin.buffer,saved);saved.flush()\n"
                  " raise SystemExit(subprocess.call([sys.executable,'-m','app.cli','restore-backup',saved.name]))\n")
        with file.open("rb") as source:
            result = subprocess.run([*into, "run", "--rm", "--no-deps", "-T", "--entrypoint", "python", "app", "-c", launch],
                                    capture_output=True, text=True, encoding="utf-8", env=clean, stdin=source)
        return {"exit": result.returncode, "said": [line for line in (result.stdout + result.stderr).splitlines() if not line.lstrip().startswith(("Container", "Network", "Volume"))]}

    def versions():
        """Each image with the browser of the one before it, which has kept the app."""
        for phase, image in (("before", options.image), ("after", options.next)):
            if image is None:
                evidence[phase] = "left out: no --next image"
                return
            use(image)
            run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
            labels = json.loads(run("docker", "image", "inspect", "-f", "{{json .Config.Labels}}", run("docker", "inspect", "-f", "{{.Image}}", container)))
            (output / "labels.json").write_text(json.dumps({key: labels[f"org.opencontainers.image.{key}"] for key in ("version", "revision")}), encoding="utf-8")
            browser(phase)
        evidence["next_image"] = run("docker", "inspect", "-f", "{{.Image}}", container)

    def look(name):
        return json.loads(run("docker", "exec", "-i", name, "python", "-", input=INVENTORY))

    def upgrade():
        """A household on the older image, then the new one on the same volume, started three times. Then its records get their owners."""
        def rows(columns=None):
            return json.loads(run("docker", "exec", "-i", container, "python", "-", *([json.dumps(columns)] if columns else []), input=OLD_ROWS))

        def command(*arguments, mapping=None, code=0):
            result = subprocess.run(["docker", "exec", "-i", container, "python", "-m", "app.cli", *arguments], input=json.dumps(mapping) if mapping else "",
                                    capture_output=True, text=True, encoding="utf-8")
            assert result.returncode == code, result.stdout + result.stderr
            return json.loads(result.stdout) if result.stdout else result.stderr

        use(options.upgrade_from)
        run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
        evidence["upgraded_from"] = run("docker", "inspect", "-f", "{{.Image}}", container)
        browser("earlier")
        run(*compose, "stop", "app", env=clean)   # the browser has left, and nothing is written any more
        run(*compose, "start", "app", env=clean)
        run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
        before, old = look(container), rows()
        use(options.image)
        run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
        after = look(container)
        columns = {name: columns for name, (columns, _) in old.items()}
        now = rows(columns)
        different = {name for name in old if old[name][1] != now[name][1]}
        expected_changes = {"schema_migrations"} if before["schema"] != after["schema"] else set()
        assert different == expected_changes and before["files"] == after["files"] and before["library"] == after["library"], different
        for _ in range(2):
            run(*compose, "restart", env=clean)
            run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
            assert look(container) == after, "another start changed something"
        evidence["upgrade"] = {"schema": [before["schema"], after["schema"]], "same_tables": len(old) - 1, "same_files": len(before["files"])}
        if options.suite in ("crafting", "catalog", "extraction", "native", "reader", "transfer", "charts", "chart-reader", "chart-transfer", "import", "ai-controls"):
            return   # its projects and lots had owners already: what follows is about the households from before owners
        facts = json.loads((output / "facts.json").read_text("utf-8"))
        log = run("docker", "logs", container) + subprocess.run(["docker", "logs", container], capture_output=True, text=True, encoding="utf-8").stderr
        assert "ownership-report" in log and "quagga" not in log, "the log says that records wait, and no names"
        browser("hidden")
        evidence["ownership_report"] = command("ownership-report")
        assert evidence["ownership_report"]["waiting"] == {"patterns": 2, "yarns": 0, "lots": 1, "shopping": 1, "projects": 0}, evidence["ownership_report"]
        mapping = {"assign": {"privacy-owner": {"patterns": [facts["blanket"]], "lots": "rest"}, "ana": {"patterns": [facts["cowl"]]}, "ben": {"shopping": [facts["entry"]]}}}
        held = look(container)
        evidence["refused"] = command("assign-ownership", "-", "--apply", mapping=mapping, code=1)   # what ana holds of the wool ties it to her project
        mapping["separate"] = True
        trial = command("assign-ownership", "-", mapping=mapping)
        assert look(container) == held, "a refusal or a trial changed something"
        done = evidence["assigned"] = command("assign-ownership", "-", "--apply", mapping=mapping)
        assert (trial["assigned"], trial["still_waiting"]) == (done["assigned"], done["still_waiting"]) and not any(done["still_waiting"].values()), done
        command("assign-ownership", "-", "--apply", mapping=mapping, code=1)
        browser("given")

    def restore_anew():
        """The backup that the browser took away, in a volume that was empty."""
        saved = output / f"{options.suite}-backup.zip"
        (work / "restored.env").write_text(f"STITCH_PORT={options.port + 1}\nSTITCH_BIND=127.0.0.1\nSTITCH_GRAVATAR=off\n", encoding="utf-8")
        second = ["docker", "compose", "--env-file", str(work / "restored.env"), "-p", f"{project}-restored", *compose[compose.index("-f"):]]
        try:
            evidence["restore"] = restore_into(second, saved)
            assert evidence["restore"]["exit"] == 0, evidence["restore"]
            run(*second, "up", "-d", "--no-build", "--wait", env=clean)
            before, restored = look(container), look(f"{project}-restored-app-1")
            different = [name for part in ("tables", "files") for name in {**before[part], **restored[part]} if before[part].get(name) != restored[part].get(name)]
            # The browser went on after its backup: another page, and one more part of a project, which was worked on last then.
            later = {"community": set(), "progress": {"project_sessions", "project_parts", "project_record_ops"},
                     "crafting": {"project_sessions", "project_cues", "project_aid_ops", "project_positions"},
                     "mail": {"app_settings", "mail_grants"},   # mail is off in a restored library, and no link works
                     # A suggestion after the backup; and a preview that waited is not in it, nor is its file.
                     "catalog": {"catalog_submissions", "catalog_rounds", "catalog_requests", "catalog_imports", "catalog_import_rows"},
                     # What waited at the backup is interrupted in the copy and finished here, with results that came later;
                     # and the requests that started it came after the backup.
                     "extraction": {"extraction_jobs", "extraction_requests"},
                     "native": set(), "reader": set(), "transfer": set(), "charts": set(), "chart-reader": set(), "chart-transfer": set(), "import": set(), "ai-controls": {"ai_import_connections", "ai_import_keys", "ai_import_requests", "ai_import_policy", "ai_import_consents"}}[options.suite]
            if options.suite in ("catalog", "extraction"):
                later |= set(json.loads((output / "facts.json").read_text("utf-8"))["unbacked"])
            assert set(different) <= {"app_navigation_progress", *later} and before["library"] != restored["library"], different
            evidence["same_in_both"] = {"tables": {name: count for name, (count, _) in restored["tables"].items()}, "files": len(restored["files"])}
            browser("restored", options.port + 1, f"{project}-restored-app-1")
        finally:
            shutil.rmtree(output / "profile", ignore_errors=True)
            saved.unlink(missing_ok=True)   # made-up people, but a backup all the same
            if not options.keep:
                run(*second, "down", "-v", "--remove-orphans", check=False, env=clean)

    def restore_elsewhere():
        """The steps of the README, with the file that the browser downloaded. The second project name gives a second, empty volume."""
        other, saved, damaged = f"{project}-restored", output / "household-backup.zip", output / "damaged-backup.zip"
        (work / "restored.env").write_text(f"STITCH_PORT={options.port + 1}\nSTITCH_BIND=127.0.0.1\nSTITCH_GRAVATAR=off\n", encoding="utf-8")
        second, third = (["docker", "compose", "--env-file", str(work / "restored.env"), "-p", name, *compose[compose.index("-f"):]] for name in (other, f"{other}-again"))

        def written(name):
            return run("docker", "logs", name) + run("docker", "exec", name, "sh", "-c", "cat /data/logs/*.log")

        try:
            before = look(container)
            evidence["check_in_running_app"] = run("docker", "exec", container, "sh", "-c", "python -m app.cli check-backup \"$(ls -d /data/backups/full/*.zip | tail -1)\"").splitlines()
            evidence["restore_damaged"] = restore_into(second, damaged)
            assert evidence["restore_damaged"]["exit"] == 1, evidence["restore_damaged"]
            evidence["left_by_damaged"] = run("docker", "run", "--rm", "--entrypoint", "ls", "-v", f"{other}_stitch-data:/data", options.image, "-A", "/data")
            assert evidence["left_by_damaged"] == "", evidence["left_by_damaged"]
            evidence["restore"] = restore_into(second, saved)
            assert evidence["restore"]["exit"] == 0, evidence["restore"]
            evidence["restore_again"] = restore_into(second, saved)
            assert evidence["restore_again"]["exit"] == 1 and "not empty" in "".join(evidence["restore_again"]["said"]), evidence["restore_again"]
            run(*second, "up", "-d", "--no-build", "--wait", env=clean)
            restored = look(f"{other}-app-1")
            assert restored["sessions"] == 0 and before["sessions"] > 0
            different = [name for part in ("tables", "files") for name in {**before[part], **restored[part]} if before[part].get(name) != restored[part].get(name)]
            # Which page the administrator looked at last: the browser went on clicking after this backup.
            assert set(different) <= {"app_navigation_progress"} and before["schema"] == restored["schema"], different
            evidence["same_in_both"] = {"schema": restored["schema"], "tables": restored["tables"], "files": restored["files"]}
            browser("after", options.port + 1)
            result = subprocess.run(["docker", "exec", "-i", f"{other}-app-1", "python", "-m", "app.cli", "reset-password", "household-owner", "--password-stdin"],
                                    input="recovered-owner-password\n", capture_output=True, text=True, encoding="utf-8")
            evidence["recovery_command"] = [result.returncode, (result.stdout + result.stderr).strip()]
            assert result.returncode == 0, evidence["recovery_command"]
            browser("recovered", options.port + 1)
            assert look(container) == before, "the first installation changed"   # and it still runs: the way back
            # Now the restored one takes the place of the first, at its address.
            browser("later")
            logs = written(container)
            run(*compose, "stop", "app", env=clean)
            (work / "restored.env").write_text(f"STITCH_PORT={options.port}\nSTITCH_BIND=127.0.0.1\nSTITCH_GRAVATAR=off\n", encoding="utf-8")
            run(*second, "up", "-d", "--no-build", "--wait", env=clean)
            browser("moved")
            logs += written(f"{other}-app-1")
            evidence["restore_third"] = restore_into(third, saved)["exit"]
            run(*second, "stop", "app", env=clean)
            run(*third, "up", "-d", "--no-build", "--wait", env=clean)
            third_name = look(f"{other}-again-app-1")["library"]
            assert len({before["library"], restored["library"], third_name}) == 3, "a restored library needs its own name"
            browser("again")
            logs += written(f"{other}-again-app-1")
            assert "disposable-" not in logs and "recovered-owner" not in logs, "a password reached the logs"
        finally:
            shutil.rmtree(output / "profile", ignore_errors=True)
            damaged.unlink(missing_ok=True)
            saved.unlink(missing_ok=True)   # made-up people, but a backup all the same
            if not options.keep:
                for one in (second, third):
                    run(*one, "down", "-v", "--remove-orphans", check=False, env=clean)

    def offline(part, port):
        """One part of the offline suite. Returns its evidence, or the text of its failure."""
        name = f"{project}-{part}-1"
        result = subprocess.run(["node", "scripts/test-offline-browser.cjs", f"http://127.0.0.1:{port}",
                                 str(work / "pattern.pdf"), str(output), name, part],
                                capture_output=True, text=True, encoding="utf-8", cwd=ROOT / "app/frontend")
        if result.returncode:
            return f"part {part}:\n{result.stdout}{result.stderr}"
        logs = run("docker", "logs", name) + run("docker", "exec", name, "sh", "-c", "cat /data/logs/*.log")
        assert "disposable" not in logs, "password reached the logs"
        return json.loads(result.stdout.splitlines()[-1])

    try:
        if options.suite == "offline":
            if not options.no_build:
                run(*compose, "build", env=clean)
            ports = {part: options.port + index for index, part in enumerate(options.part or PARTS)}
            # The same service once per part. The shared bridge saves a network for every run.
            (work / "parts.yml").write_text("services:\n" + "".join(
                f"  {part}:\n    extends:\n      file: {json.dumps(str(ROOT / 'docker-compose.yml'))}\n      service: app\n"
                f"    image: {options.image}\n    network_mode: bridge\n"
                f"    ports: !override [\"127.0.0.1:{port}:8080\"]\n    volumes: [\"{part}:/data\"]\n"
                for part, port in ports.items()) + "volumes:\n" + "".join(f"  {part}:\n" for part in ports), encoding="utf-8")
            compose = [*compose[:compose.index("-f")], "-f", str(work / "parts.yml")]
            run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
            evidence["image"] = run("docker", "inspect", "-f", "{{.Image}}", f"{project}-{next(iter(ports))}-1")
            with ThreadPoolExecutor(len(ports)) as pool:
                results = list(pool.map(offline, ports, ports.values()))
            failures = [result for result in results if isinstance(result, str)]
            if failures:
                sys.exit("\n".join(failures))
            evidence["offline"] = results
            evidence["scenarios"] = len({item["name"] for result in results for item in result["scenarios"]})
            evidence["result"] = "PASS"
            return
        if options.suite in ("scan", "library"):
            (work / "image.yml").write_text(f"""services:
  app:
    image: {options.image}
    networks: [default, shop]
  shop:
    image: {options.image}
    entrypoint: [python, /shop.py]
    healthcheck: {{test: [CMD, python, -c, "import socket; socket.create_connection(('127.0.0.1', 80), 2)"]}}
    read_only: true
    volumes: [{json.dumps(f"{(ROOT / 'scripts/fixture_shop.py').as_posix()}:/shop.py:ro")}, {json.dumps(f"{(work / 'pattern.pdf').as_posix()}:/cowl.pdf:ro")}]
    networks: {{shop: {{aliases: [shop.test, img.shop.test, patterns.test]}}}}
networks:
  shop:
    internal: true
    ipam: {{config: [{{subnet: {SHOP_NETWORK}}}]}}
""", encoding="utf-8")
        if options.suite == "mail":
            mail = {"image": options.image, "user": "0:0", "entrypoint": ["python", "/smtp.py", "/certs"], "read_only": True, "networks": {"mail": {"aliases": ["mail.test"]}},
                    "volumes": [f"{(ROOT / 'app/backend/tests/smtp_fixture.py').as_posix()}:/smtp.py:ro", "certs:/certs"],
                    "healthcheck": {"test": ["CMD", "python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8025), 2)"], "interval": "1s"}}
            # Its certificate is from an authority that it has just made up. Only this container is told to trust it, and nothing in the app turns a check off.
            app = {"image": options.image, "environment": {"SSL_CERT_FILE": "/certs/ca.pem"}, "volumes": ["certs:/certs:ro"], "networks": ["default", "mail"],
                   "depends_on": {"mail": {"condition": "service_healthy"}}}
            (work / "image.yml").write_text(json.dumps({"services": {"app": app, "mail": mail}, "networks": {"mail": {"internal": True}}, "volumes": {"certs": {}}}), encoding="utf-8")
        if options.suite == "library":
            library_files(work / "library")
        if options.suite == "progress":
            photo_files(work / "photos", work / "pattern.pdf")
        if options.suite == "scan":
            films(work / "films")
            if not options.no_build:
                run(*compose, "build", "app", env=clean)
            run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
            evidence["image"] = run("docker", "inspect", "-f", "{{.Image}}", container)
            evidence["scan"] = json.loads(run("node", "scripts/test-scan-browser.cjs", f"http://127.0.0.1:{options.port}", str(work / "films"),
                                              str(output), cwd=ROOT / "app/frontend").splitlines()[-1])
            asked = [json.loads(line) for line in run("docker", "logs", f"{project}-shop-1").splitlines() if line.startswith("{")]
            evidence["shop_saw_headers"] = sorted({name for request in asked for name in request["headers"]})
            evidence["shop_saw_paths"] = sorted({request["host"] + request["path"] for request in asked})
            assert evidence["shop_saw_headers"] == ["accept", "accept-encoding", "accept-language", "connection", "host", "user-agent"], evidence
            evidence["result"] = "PASS"
            return
        if not options.no_build:
            run(*compose, "build", "app", env=clean)
        if options.upgrade_from:
            upgrade()
        run(*compose, "up", "-d", "--no-build", "--wait", env=clean)
        evidence["image"] = run("docker", "inspect", "-f", "{{.Image}}", container)
        if options.suite == "version":
            versions()
            evidence["result"] = "PASS"
            return
        if options.suite in FIRST and not options.upgrade_from:
            browser(FIRST[options.suite])
        browser("before")
        if options.suite == "household":
            restore_elsewhere()
            evidence["result"] = "PASS"
            return
        evidence["effective_ids"] = inside("grep -E '^(Uid|Gid|CapEff|NoNewPrivs):' /proc/1/status").replace("\t", " ").splitlines()
        evidence["process_1"] = inside("tr '\\0' ' ' < /proc/1/cmdline")
        evidence["data_owners"] = inside("find /data -exec stat -c '%u:%g' {} + | sort | uniq -c")
        evidence["data_entries"] = inside("ls -A /data /data/logs").split()
        evidence["writable_outside_data_and_tmp"] = inside("touch /app/probe 2>&1 || true")
        assert evidence["effective_ids"][0].split()[1:] == ["99"] * 4, evidence["effective_ids"]

        run(*compose, "restart", env=clean)
        run(*compose, "up", "-d", "--wait", env=clean)
        started = time.monotonic()
        run(*compose, "stop", "app", env=clean)
        evidence["stop_seconds"] = round(time.monotonic() - started, 2)
        evidence["stop_exit_code"] = int(run("docker", "inspect", "-f", "{{.State.ExitCode}}", container))
        evidence["shutdown_log"] = [line for line in run("docker", "logs", "--tail", "6", container).splitlines() if "INFO" in line]
        assert evidence["stop_seconds"] < 8 and evidence["stop_exit_code"] in (0, 143), evidence
        # Recreate from the image: only the volume may carry state across.
        run(*compose, "rm", "-f", "app", env=clean)
        run(*compose, "up", "-d", "--wait", env=clean)
        if options.suite == "library":
            evidence["exports"] = check_exports(output / "downloads", json.loads((output / "facts.json").read_text("utf-8")), lambda data: subprocess.run(
                ["docker", "exec", "-i", container, "pdftotext", "-layout", "-enc", "UTF-8", "-", "-"], input=data, capture_output=True, check=True).stdout.decode("utf-8"))
        browser("after")
        if options.suite == "mail":
            (work / "managed.yml").write_text(json.dumps({"services": {"app": {"environment": {"KNITTING_MAIL_HOST": "mail.test", "KNITTING_MAIL_PASSWORD": "an-invented-mail-password"}}}}), encoding="utf-8")
            run(*compose, "-f", str(work / "managed.yml"), "up", "-d", "--no-build", "--wait", env=clean)
            browser("managed")
            evidence["backup"] = check_mail_backup(output / "mail-backup.zip", json.loads((output / "facts.json").read_text("utf-8"))["secrets"])
        if options.suite in ("community", "progress", "mail", "crafting", "catalog", "extraction", "native", "reader", "transfer", "charts", "chart-reader", "chart-transfer", "import", "ai-controls"):
            restore_anew()
        evidence["health"] = run("docker", "inspect", "-f", "{{.State.Health.Status}}", container)
        evidence["integrity_check"] = inside(
            "python -c \"import sqlite3; print(sqlite3.connect('file:/data/recipes.db?mode=ro', uri=True)"
            ".execute('PRAGMA integrity_check').fetchone()[0])\"")
        for name in ("token", "%74oken", "ToKe%6E"):
            inside(f"wget -q -O /dev/null 'http://127.0.0.1:8080/api/recipes?{name}=dummy-credential&probe=1' || true")
        logs = run("docker", "logs", container) + inside("cat /data/logs/*.log")
        assert "disposable-smoke-password" not in logs, "password reached the logs"
        if options.suite in ("admission", "mail", "moderation", "publishing", "catalog", "extraction", "native", "reader", "transfer", "charts", "chart-reader", "chart-transfer", "ai-controls"):
            private = ["disposable-", *(["an-invented-mail-password", "@example.com", "secret detail"] if options.suite == "mail" else []), *json.loads((output / "facts.json").read_text("utf-8"))["secrets"]]
            assert len(private) > 3 and not any(item in logs for item in private), \
                f"a password, an invitation, an address or a link reached the logs: {[item[:12] for item in private if item in logs]}"
        assert "dummy-credential" not in logs, "query credential reached the logs"
        evidence["redacted_log_lines"] = sorted({line.split('"')[1] for line in logs.splitlines() if "probe=1" in line})
        assert len(evidence["redacted_log_lines"]) == 3, evidence["redacted_log_lines"]
        evidence["image_id"] = run("docker", "inspect", "-f", "{{.Image}}", container)
        root_run = subprocess.run(["docker", "run", "--rm", "--user", "0:0", options.image], capture_output=True, text=True)
        evidence["refuses_root"] = [root_run.returncode, root_run.stderr.strip()]
        assert root_run.returncode == 1
        evidence["result"] = "PASS"
    finally:
        for name in ("session.json", "facts.json"):
            (output / name).unlink(missing_ok=True)
        shutil.rmtree(output / "profile", ignore_errors=True)
        if not options.keep:
            run(*compose, "down", "-v", "--remove-orphans", check=False, env=clean)
        text = json.dumps(evidence, indent=2)
        (output / f"smoke-{options.suite}.json").write_text(text + "\n", encoding="utf-8")
        print(text)


if __name__ == "__main__":
    main()
