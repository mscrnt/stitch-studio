"""Tests of the version of the app (version.py) and of what gives a tested image that name (release.py).

    python scripts/test_release.py

GitHub and the registry are a small server on this computer, with invented commits, files and images. Nothing real is asked
or changed, and Docker is not needed. Git is only used in temporary folders.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import textwrap
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import release
import version

ROOT = Path(__file__).resolve().parents[1]
COMMIT, OTHER = "a" * 40, "b" * 40
REPO = f"/repos/{release.REPOSITORY}/"
IMAGES = f"/v2/{release.REPOSITORY}/"
RUN = f"https://github.com/{release.REPOSITORY}/actions/runs/77"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def files_of(said: str) -> dict[str, bytes]:
    """VERSION and everything that has a copy of it, from this repository, with another version."""
    files = {name: (ROOT / name).read_bytes() for name in version.COPIES}
    now = version.stated(lambda name: (ROOT / name).read_bytes())
    for name, places in version.COPIES.items():
        for before in places:
            files[name] = files[name].replace((before + now).encode(), (before + said).encode())
    return files | {version.FILE: said.encode() + b"\n"}


class World:
    """GitHub with one published image of one commit, and the registry that has it."""
    files_port = uploads_port = 0

    def __init__(self, said="0.1.0-rc.1"):
        self.version, self.files = said, files_of(said)
        self.compared = {"status": "ahead", "merge_base_commit": {"sha": COMMIT}}
        self.run = {"head_sha": COMMIT, "head_branch": "main", "status": "completed", "conclusion": "success", "path": release.WORKFLOW}
        self.git_tags, self.tag_objects, self.blobs, self.manifests, self.releases, self.assets = {}, {}, {}, {}, {}, {}
        self.writes, self.asked, self.trouble, self.numbers, self.list_lag = [], [], {}, iter(range(100, 9999)), 0
        self.before_write = lambda what: None
        self.after_listing = lambda: None   # between what the list says and the next question
        self.unfinished, self.target, self.with_token = set(), None, []
        self.upload_url = "http://127.0.0.1:{port}/repos/{repo}/releases/{number}/assets{{?name,label}}"
        self.image(said)
        self.sources()

    def image(self, said, revision=COMMIT, source=f"https://github.com/{release.REPOSITORY}", **more):
        labels = {f"org.opencontainers.image.{key}": value for key, value in {"version": said, "revision": revision, "source": source}.items()}
        config = json.dumps({"os": "linux", "architecture": "amd64", "config": {"Labels": labels}, **more}).encode()
        self.config = "sha256:" + sha(config)
        self.manifest = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json", "config": {"digest": self.config}, "layers": []}, indent=3).encode()
        self.digest = "sha256:" + sha(self.manifest)
        self.blobs[self.config] = config
        self.manifests |= {self.digest: self.manifest, f"sha-{COMMIT}": self.manifest}

    def sources(self, change=None, image=None, sums=None):
        """The release of the commit, as the workflow makes it. `change` can do something to its files before the checksums are made."""
        files = {"corresponding-source-1.tar": b"sources", "inventory.tsv": b"a list", "sources.tsv": b"more", "build-inputs.tsv": b"inputs", "stated.tsv": b"stated", "notices.tar.gz": b"notices",
                 "checks.json": json.dumps({"image": {"seconds": 1, "found": {"identity": {"version": self.version, "revision": COMMIT, "source": "commit"}}}, "result": "PASS"}).encode()}
        (change or (lambda files: None))(files)
        files["SHA256SUMS"] = "".join(f"{sha(data)}  {name}\n" for name, data in files.items()).encode()
        (sums or (lambda files: None))(files)
        files["image.json"] = json.dumps({"pull": f"ghcr.io/{release.REPOSITORY}@{self.digest}", "tag": f"sha-{COMMIT}", "version": self.version, "digest": self.digest, "config": self.config,
                                          "platform": "linux/amd64", "commit": COMMIT, "run": RUN} | (image or {})).encode()
        self.releases[1] = {"id": 1, "tag_name": f"image-{COMMIT}", "draft": False, "prerelease": False, "upload_url": "unused"}
        self.assets[1] = {next(self.numbers): (name, data) for name, data in files.items()}

    def public(self, name):
        return next((item for item in self.releases.values() if item["tag_name"] == name and not item["draft"]), None)

    def names(self):
        """What the version leads to now."""
        found = self.public(f"v{self.version}")
        return {"git": self.git_tags.get(f"v{self.version}"), "image": self.manifests.get(self.version), "release": found and [name for name, _ in self.assets[found["id"]].values()]}


    def address_for_files(self, number):
        return self.upload_url.format(port=self.uploads_port, repo=release.REPOSITORY, number=number)

    def draft(self, number=2, files=None, **other):
        """A draft of this version, by default as release.py makes it."""
        made = release.Release(None, self.version, COMMIT, self.digest, version.kind_of(self.version))
        made.record = {"pull": f"ghcr.io/{release.REPOSITORY}@{self.digest}", "sources": f"https://github.com/{release.REPOSITORY}/releases/tag/image-{COMMIT}"}
        self.releases[number] = {**made.described, "draft": True, "id": number, "upload_url": self.address_for_files(number)} | other
        self.assets[number] = files or {}

    def everything(self):
        """All that a refusal has to leave as it was."""
        files = {key: {number: [name, sha(data)] for number, (name, data) in items.items()} for key, items in self.assets.items()}
        return json.dumps([self.releases, files, self.git_tags, {key: sha(data) for key, data in self.manifests.items()}])


class Handler(BaseHTTPRequestHandler):
    world: World

    def log_message(self, *_):
        pass

    def answer(self, status, content=b"", **headers):
        content = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def go(self):
        world, address = self.world, urllib.parse.urlsplit(self.path)
        path, query, method = urllib.parse.unquote(address.path), urllib.parse.parse_qs(address.query), self.command
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        what = f"{method} {path}"
        if self.server.server_port == world.files_port and not path.startswith("/files/"):
            return self.answer(400)
        if self.headers.get("Authorization"):
            world.with_token.append((self.server.server_port, method))
        uploading = re.fullmatch(re.escape(REPO) + r"releases/(\d+)/assets", path) if method == "POST" else None
        if path.startswith(REPO) and bool(uploading) != (self.server.server_port == world.uploads_port):   # each address knows only its own
            return self.answer(404, b"wrong address")
        if method == "GET":
            world.asked.append(path)
        else:
            world.before_write(what)
        for pattern, trouble in world.trouble.items():
            if re.search(pattern, what):
                if callable(trouble):
                    trouble = trouble()
                if isinstance(trouble, str):
                    return self.answer(307 if "?same" in trouble else 302, b"elsewhere", Location=trouble)
                if trouble:
                    if uploading and trouble >= 500:   # what GitHub can leave behind
                        number = next(world.numbers)
                        world.unfinished.add(number)
                        world.assets[int(uploading[1])][number] = (query["name"][0], b"")
                    return self.answer(trouble, b"trouble")
        if path.startswith("/files/"):   # another server: whoever sends our token there has lost it
            if self.headers.get("Authorization") or self.server.server_port != world.files_port:
                return self.answer(400, b"a token was sent to another server")
            return self.answer(200, next(data for files in world.assets.values() for number, (_, data) in files.items() if str(number) == path[7:]) if path[7:].isdigit() else world.blobs[path[7:]])
        if path == "/token":
            return self.answer(200, {"token": "push" if "push" in query["scope"][0] else "pull"})
        if path.startswith(IMAGES):
            if self.headers.get("Authorization") != ("Bearer pull" if method == "GET" else "Bearer push"):
                return self.answer(401)
            kind, _, name = path.removeprefix(IMAGES).partition("/")
            if method == "PUT":
                world.writes.append(f"image {name}")
                world.manifests[name] = body
                return self.answer(201)
            if kind == "blobs" and name in world.blobs:
                return self.answer(307, Location=f"http://127.0.0.1:{world.files_port}/files/{name}")
            return self.answer(200, world.manifests[name]) if kind == "manifests" and name in world.manifests else self.answer(404)
        if self.headers.get("Authorization") != "Bearer secret":
            return self.answer(401)
        if uploading:
            files = world.assets[int(uploading[1])]
            if query["name"][0] in [name for name, _ in files.values()]:
                return self.answer(422, b"already_exists")
            world.writes.append("file " + query["name"][0])
            files[next(world.numbers)] = (query["name"][0], body)
            return self.answer(201, {})
        self.github(method, path.removeprefix(REPO), query, body)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = go

    def github(self, method, path, query, body):
        world = self.world
        data = json.loads(body) if body else {}
        there = lambda found: self.answer(200, found) if found is not None else self.answer(404)
        listed = lambda number: [{"id": key, "name": name, "state": "starter" if key in world.unfinished else "uploaded", "size": len(content), "digest": "sha256:" + sha(content)} for key, (name, content) in world.assets[number].items()]
        page = lambda items: items[100 * (int(query["page"][0]) - 1):][:100] if "page" in query else items[:30]
        if method == "GET" and path == f"compare/{COMMIT}...main":
            return there(world.compared)
        if method == "GET" and path.startswith("contents/"):
            return there(world.files.get(path[9:]) if query["ref"] == [COMMIT] else None)
        if method == "GET" and path == "actions/runs/77":
            return there(world.run)
        if method == "GET" and path.startswith("git/ref/tags/"):
            found = world.git_tags.get(path[13:])
            return there(found and {"object": {"type": "tag" if found in world.tag_objects else "commit", "sha": found}})
        if method == "GET" and path.startswith("git/tags/"):
            return there({"object": {"type": "commit", "sha": world.tag_objects[path[9:]]}})
        if method == "POST" and path == "git/refs":
            name = data["ref"].removeprefix("refs/tags/")
            if name in world.git_tags:
                return self.answer(422, {"message": "Reference already exists"})
            world.writes.append(f"tag {name}")
            world.git_tags[name] = data["sha"]
            return self.answer(201, {})
        if path.startswith("releases/assets/"):
            number = int(path[16:])
            if method == "DELETE":
                world.writes.append("delete a file")
                for files in world.assets.values():
                    files.pop(number, None)
                return self.answer(204)
            return self.answer(302, Location=f"http://127.0.0.1:{world.files_port}/files/{number}")
        if method == "GET" and path.startswith("releases/tags/"):
            return there(world.public(path[14:]))
        if method == "GET" and path == "releases":
            world.list_lag -= 1
            listed_now = json.dumps(page([item for item in world.releases.values() if item["id"] == 1 or world.list_lag < 0])).encode()
            world.after_listing()
            return self.answer(200, listed_now)
        if found := re.fullmatch(r"releases/(\d+)/assets", path):
            return there(page(listed(int(found[1]))))
        if method == "GET" and (found := re.fullmatch(r"releases/(\d+)", path)):
            return there(world.releases.get(int(found[1])))
        if method == "POST" and path == "releases":
            number = next(world.numbers)
            world.writes.append("draft")
            world.releases[number] = {**data, "id": number, "upload_url": world.address_for_files(number)}
            if world.target and data["tag_name"] in world.git_tags:
                world.releases[number]["target_commitish"] = world.target
            world.assets[number] = {}
            return self.answer(201, world.releases[number])
        if method == "PATCH" and (found := re.fullmatch(r"releases/(\d+)", path)):
            world.writes.append("public")
            world.releases[int(found[1])] |= data
            return self.answer(200, {})
        self.answer(500, f"unknown: {method} {path}".encode())


class Releases(unittest.TestCase):
    def setUp(self):
        self.world = World()
        ports = []
        for _ in range(3):   # GitHub's API with the registry, the server that gives files, and the one that takes them
            server = ThreadingHTTPServer(("127.0.0.1", 0), type("Here", (Handler,), {"world": property(lambda _: self.world)}))
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            ports.append(server.server_port)
        self.at, World.files_port, World.uploads_port = f"http://127.0.0.1:{ports[0]}", ports[1], ports[2]
        self.waited = []

    def make(self, **other):
        values = {"version": self.world.version, "commit": COMMIT, "digest": self.world.digest, "kind": version.kind_of(self.world.version)} | other
        return release.Release(release.Web("secret", "somebody", self.at, f"http://127.0.0.1:{World.uploads_port}", self.at, self.waited.append), **values)

    def refuses(self, words, **other):
        """Publishing fails with these words, and nothing at all was changed."""
        before = list(self.world.writes), self.world.everything()
        with self.assertRaisesRegex(release.Refused, words):
            self.make(**other).publish()
        self.assertEqual((self.world.writes, self.world.everything()), before, "nothing may be changed before everything was looked at")

    ORDER = ["tag v{0}", "image {0}", "draft", "file release.json", "public"]

    def done(self, said):
        self.assertEqual(self.world.names(), {"git": COMMIT, "image": self.world.manifest, "release": ["release.json"]})
        self.assertEqual(len([item for item in self.world.releases.values() if item["tag_name"] == f"v{said}"]), 1, "one release")

    def test_a_tested_image_gets_its_name(self):
        for said, kind, latest in (("0.1.0-dev.1", "prerelease", "false"), ("0.1.0-rc.1", "prerelease", "false"), ("0.1.0", "final", "true")):
            with self.subTest(said):
                self.world = World(said)
                self.assertEqual(self.make().check()["there_already"], [])
                self.assertEqual(self.world.writes, [], "looking changes nothing")
                self.make().publish()
                self.assertEqual(self.world.writes, [step.format(said) for step in self.ORDER], "and nothing else: no build, no other tag")
                self.done(said)
                made = self.world.public(f"v{said}")
                self.assertEqual((made["prerelease"], made["make_latest"], made["target_commitish"], "not a finished" in made["body"]), (kind == "prerelease", latest, COMMIT, kind == "prerelease"))
                record = json.loads(next(data for name, data in self.world.assets[made["id"]].values()))
                self.assertEqual((record["version"], record["kind"], record["commit"], record["digest"], record["config"]), (said, kind, COMMIT, self.world.digest, self.world.config))

                again = self.make().publish()
                self.assertEqual(again["there_already"], ["git_tag", "container_tag", "release"])
                self.assertEqual(len(self.world.writes), 5, "the same once more changes nothing")

    def test_the_kind_has_to_fit(self):
        for said, kind in (("0.1.0-dev.1", "final"), ("0.1.0-rc.1", "final"), ("0.1.0", "prerelease")):
            with self.subTest(said):
                self.world = World(said)
                self.refuses("cannot be published as", kind=kind)
        self.world = World("0.1.0-dev.1")
        self.refuses("is 0.1.0-dev.1, not 0.1.0", version="0.1.0", kind="final")

    def test_malformed_wishes(self):
        for wrong in ("", "latest", "v0.1.0", "0.1", "0.1.0-dev", "0.1.0-rc.0", "0.1.0+1", "0.1.0\n", "00.1.0", "0.1.0-rc.1/../x"):
            self.refuses("is not a version", version=wrong)
        for wrong in ("", "main", COMMIT[:12], COMMIT.upper(), COMMIT + "\n"):
            self.refuses("is not a full commit", commit=wrong)
        for wrong in ("", "tested", "sha256:abc", "a" * 64, f"ghcr.io/{release.REPOSITORY}@{self.world.digest}"):
            self.refuses("is not a digest", digest=wrong)
        self.assertEqual(self.world.asked, [], "nobody was asked about that")

    def test_the_commit(self):
        world = self.world
        for compared in (None, {"status": "diverged", "merge_base_commit": {"sha": OTHER}}, {"status": "behind", "merge_base_commit": {"sha": COMMIT}}, {"status": "ahead", "merge_base_commit": {"sha": OTHER}}):
            world.compared = compared
            self.refuses("is not on main")
        world.compared = {"status": "identical", "merge_base_commit": {"sha": COMMIT}}
        good = world.files
        for name in version.COPIES:
            world.files = good | {name: files_of("0.1.0")[name]}
            self.refuses(f"{re.escape(name)} says 0.1.0, and VERSION says 0.1.0-rc.1")
        world.files = files_of("0.1.0-rc.2")
        self.refuses("is 0.1.0-rc.2, not 0.1.0-rc.1")
        world.files = {name: data for name, data in good.items() if name != "VERSION"}
        self.refuses("has no file VERSION")
        world.files = good | {"VERSION": b"0.1.0-rc.1\n0.1.0\n"}
        self.refuses("not one version")
        world.files = good
        self.make().check()

    def test_the_run_that_built_it(self):
        for key, wrong in (("conclusion", "failure"), ("conclusion", "cancelled"), ("conclusion", None), ("status", "in_progress"), ("head_sha", OTHER), ("head_branch", "try-out"), ("path", ".github/workflows/other.yml")):
            self.world.run = World().run | {key: wrong}
            self.refuses(f"has {key} ")
        self.world.run = None
        self.refuses("is not there")
        for address in ("https://github.com/somebody/else/actions/runs/77", "77", None, RUN + "/../78"):
            self.world = World()
            self.world.sources(image={"run": address})
            self.refuses("is not there")

    def test_the_sources(self):
        world = self.world
        world.releases[1]["draft"] = True
        self.refuses("there is no release image-aaaa")
        del world.releases[1]
        self.refuses("there is no release image-aaaa")
        for name in ("inventory.tsv", "sources.tsv", "build-inputs.tsv", "stated.tsv", "notices.tar.gz", "checks.json", "corresponding-source-1.tar"):
            world.sources(change=lambda files: files.pop(name))
            self.refuses("is not complete")
            world.sources(sums=lambda files: files.pop(name))   # listed and not there
            self.refuses("is not complete")
            world.sources(sums=lambda files: files.update({name: b"something else"}))
            self.refuses(f"other files than its SHA256SUMS: {re.escape(name)}")
        for name in ("SHA256SUMS", "image.json"):
            world.sources()
            world.assets[1] = {number: item for number, item in world.assets[1].items() if item[0] != name}
            self.refuses("is not complete: " + name)
        world.sources(sums=lambda files: files.update({"more.txt": b"who knows"}))
        self.refuses("other files than its SHA256SUMS: more.txt")
        world.sources(change=lambda files: files.update({"inventory.tsv": b""}))
        self.refuses("is not complete: inventory.tsv")

    def test_the_checks(self):
        good = {"version": self.world.version, "revision": COMMIT, "source": "commit"}
        checks = lambda result="PASS", **identity: (lambda files: files.update({"checks.json": json.dumps({"image": {"found": {"identity": good | identity}}, "result": result}).encode()}))
        for result in ("FAILED: upgrade", "PASS, without upgrade", None):
            self.world.sources(change=checks(result))
            self.refuses("The checks of this image ended with")
        for wrong in ({"version": "0.1.0"}, {"revision": OTHER}, {"revision": None, "source": "modified"}):
            self.world.sources(change=checks(**wrong))
            self.refuses("about another image")
        self.world.sources(change=lambda files: files.update({"checks.json": b'{"result": "PASS", "image": {"found": {}}}'}))   # from before there were versions
        self.refuses("about another image")

    def test_the_record_of_the_image(self):
        for key, wrong in (("version", "0.1.0"), ("version", None), ("commit", OTHER), ("digest", "sha256:" + "1" * 64), ("tag", "tested"), ("platform", "linux/arm64"), ("pull", "ghcr.io/somebody/else")):
            self.world.sources(image={key: wrong})
            self.refuses(f"has {key} ")
        self.world.sources()
        self.refuses("has digest ", digest="sha256:" + "1" * 64)

    def test_the_image(self):
        world = self.world
        good = world.manifests
        world.manifests = {name: data for name, data in good.items() if not name.startswith("sha256")}
        self.refuses("The registry does not have sha256")
        world.manifests = good | {world.digest: b"{}"}
        self.refuses("sent something else")
        world.manifests = good | {f"sha-{COMMIT}": b"{}"}
        self.refuses("leads to another image")
        world.manifests = {name: data for name, data in good.items() if not name.startswith("sha-")}
        self.refuses("leads to another image")
        world.manifests = good
        world.sources(image={"config": "sha256:" + "1" * 64})
        self.refuses("another configuration")
        for wrong, words in (({"said": "0.1.0"}, "its version is '0.1.0'"), ({"revision": OTHER}, "its revision is 'bbbb"), ({"revision": "modified"}, "its revision is 'modified'"),
                             ({"source": "https://example.test"}, "its source is"), ({"architecture": "arm64"}, "another platform")):
            self.world = World()
            self.world.image(**{"said": self.world.version} | wrong)
            self.world.sources()
            self.refuses(words)
        self.world = World()
        self.world.blobs[self.world.config] = b"{}"
        self.refuses("configuration of the image is not there")

    def test_a_name_is_never_given_twice(self):
        world, said = self.world, self.world.version
        world.git_tags[f"v{said}"] = OTHER
        self.refuses(f"already there for commit {OTHER}")
        world.git_tags[f"v{said}"], world.tag_objects["c" * 40] = "c" * 40, OTHER
        self.refuses(f"already there for commit {OTHER}")
        world.tag_objects["c" * 40] = COMMIT   # a tag with a message, for this commit
        self.assertEqual(self.make().check()["there_already"], ["git_tag"])
        world.manifests[said] = world.manifest + b"\n"
        self.refuses("already leads to sha256:")
        del world.manifests[said]
        looked = self.make()
        looked.check()
        for prerelease, files in ((False, {9: ("release.json", looked.record_text)}), (True, {9: ("release.json", b"{}")}), (True, {})):
            world.releases[2] = {"id": 2, "tag_name": f"v{said}", "draft": False, "prerelease": prerelease, "upload_url": ""}
            world.assets[2] = files
            self.refuses("There is already another release")

    def test_no_answer_is_not_a_no(self):
        self.make().check()
        addresses = set(self.world.asked)
        self.assertGreater(len(addresses), 15)
        free = {f"{REPO}git/ref/tags/v{self.world.version}", f"{REPO}releases/tags/v{self.world.version}", f"{IMAGES}manifests/{self.world.version}"}
        self.assertLess(free, addresses, "all three names were asked for")
        for path in sorted(addresses):
            for status in (401, 403, 429, 500, 503) + ((404,) if path not in free else ()):
                with self.subTest(path=path, status=status):
                    self.world.trouble = {f"^GET {re.escape(path)}$": status}
                    self.refuses("")
        self.world.trouble = {}
        self.at = "http://127.0.0.1:9"   # nobody there
        self.refuses("No usable answer")

    def test_a_short_trouble_is_waited_for(self):
        answers = iter([503, 502])
        self.world.trouble = {"manifests/0": lambda: next(answers, None)}
        self.make().publish()
        self.assertEqual(self.waited, [5, 5])
        self.done(self.world.version)

    def test_broken_off_and_started_again(self):
        steps = ["POST .*/git/refs", "PUT .*/manifests/", "POST .*/releases$", "POST .*/assets$", "PATCH "]
        for done, step in enumerate(steps):
            for lag in (0, 5):   # GitHub's list does not have the draft yet
                with self.subTest(step, lag=lag):
                    self.world = World()
                    self.world.trouble = {f"^{step}": 503}
                    with self.assertRaises(release.Refused):
                        self.make().publish()
                    self.assertEqual(len(self.world.writes), done)
                    self.assertIsNone(self.world.names()["release"], "the release is public last")
                    self.world.trouble, self.world.list_lag = {}, lag
                    self.make().publish()
                    self.done(self.world.version)
                    made = [item for item in self.world.writes if item != "delete a file"]
                    self.assertEqual(made, [step.format(self.world.version) for step in self.ORDER], "each step once, and what was there is kept")
                    self.assertEqual(self.world.writes.count("delete a file"), int("assets" in step), "only the empty rest of the upload")
                    self.assertLessEqual(len(self.waited), 6, "it does not wait for ever")
                    self.waited.clear()
                    before = self.world.everything()
                    self.make().publish()
                    self.assertEqual(self.world.everything(), before, "once more changes nothing")

    def test_a_refused_change_says_who_refused(self):
        for step, words in (("POST .*/git/refs", "GitHub does not make the tag v0.1.0-rc.1: 403"), ("PUT .*/manifests/", "The registry answers 403 to PUT"), ("POST .*/releases$", "GitHub answers 403 to POST"),
                            ("POST .*/assets$", "GitHub answers 403 to the upload of release.json"), ("PATCH ", "GitHub answers 403 to PATCH")):
            with self.subTest(step):
                self.world = World()
                self.world.trouble = {f"^{step}": 403}
                with self.assertRaisesRegex(release.Refused, words):
                    self.make().publish()
                self.assertIsNone(self.world.names()["release"])

    def test_the_registry_has_to_have_kept_it(self):
        def image(what):   # it says yes and has something else afterwards
            if what.endswith("/releases"):
                self.fail("a release although the container tag is wrong")

        self.world.before_write = image
        self.world.manifests = type("Forgetful", (dict,), {"__setitem__": lambda self, name, data: dict.__setitem__(self, name, data + b" ")})(self.world.manifests)
        with self.assertRaisesRegex(release.Refused, "does not lead to the tested image"):
            self.make().publish()
        self.assertIsNone(self.world.names()["release"])

    def tagged(self):
        """Both tags are there, as they are when release.py begins a draft."""
        self.world = World()
        self.world.git_tags[f"v{self.world.version}"], self.world.manifests[self.world.version] = COMMIT, self.world.manifest
        return self.world

    def record(self):
        looked = self.make()
        looked.check()
        return looked.record_text

    def test_a_draft_of_this_image_is_finished(self):
        record = self.record()
        for what, files, unfinished, writes in (("nothing in it", {}, (), ["file release.json", "public"]), ("its record", {5: ("release.json", record)}, (), ["public"]),
                                                ("an upload that broke off", {5: ("release.json", b"")}, (5,), ["delete a file", "file release.json", "public"])):
            for target in (COMMIT, "main"):
                with self.subTest(what, target=target):
                    self.tagged().draft(files=dict(files), target_commitish=target)
                    self.world.unfinished = set(unfinished)
                    self.assertEqual(self.make().check()["there_already"], ["git_tag", "container_tag", "draft"])
                    self.make().publish()
                    self.assertEqual(self.world.writes, writes)
                    self.done(self.world.version)

    def test_a_draft_of_something_else_is_left_alone(self):
        record, notes = self.record(), {5: ("other-draft-notes.txt", b"somebody's work")}
        wrong = (("another commit", {"target_commitish": OTHER}, {}), ("another branch", {"target_commitish": "try-out"}, {}), ("another kind", {"prerelease": False}, {}), ("another title", {"name": "Mine"}, {}),
                 ("a text about another image", {"body": "Built for " + OTHER}, {}), ("no text", {"body": None}, {}), ("another file", {}, notes), ("another file beside the record", {}, {6: ("release.json", record), **notes}),
                 ("another record", {}, {6: ("release.json", b"half")}), ("an empty record", {}, {6: ("release.json", b"")}), ("two records", {}, {6: ("release.json", record), 7: ("release.json", record)}),
                 ("everything", {"target_commitish": OTHER, "body": "x"}, notes))
        for what, other, files in wrong:
            with self.subTest(what):
                self.tagged().draft(files=files, **other)
                self.refuses("was not begun for this image, or was changed since")
                self.assertRaisesRegex(release.Refused, "was not begun for this image", self.make().check)   # only looking says so, too
                self.world.git_tags.clear()   # and then no tag is made either
                del self.world.manifests[self.world.version]
                self.refuses("this script makes both tags first")
        self.tagged().draft(files={5: ("notes.txt", b"")})
        self.world.unfinished = {5}
        self.refuses("its files")

    def test_more_than_one(self):
        self.tagged().draft()
        self.world.draft(3)
        self.refuses("more than one release or draft")
        self.tagged().draft(files={5: ("release.json", self.record())}, draft=False)
        self.assertEqual(self.make().publish()["there_already"], ["git_tag", "container_tag", "release"])
        self.world.draft(3)
        self.refuses("more than one release or draft")

    def test_a_draft_that_appears_or_changes_meanwhile(self):
        """Somebody works on GitHub while this runs. What they did is there afterwards, and no release is public."""
        own = lambda: next(number for number, item in self.world.releases.items() if item["draft"])
        other = lambda: self.world.draft(2, {6: ("more.txt", b"somebody's work")}, target_commitish=OTHER)
        meanwhile = {"before the container tag": ("git/refs", other, "this script makes both tags first"),
                     "before the draft": ("PUT ", other, "was not begun for this image"),
                     "a second one": ("/releases$", lambda: self.world.draft(2), "more than one release or draft"),
                     "its text": ("/assets$", lambda: self.world.releases[own()].update(body="Wait, not yet"), "was not begun for this image"),
                     "a file": ("/assets$", lambda: self.world.assets[own()].update({6: ("more.txt", b"somebody's work")}), "was not begun for this image"),
                     "it is deleted": ("/assets$", lambda: self.world.releases.pop(own()), "is gone"),
                     "the Git tag": ("/assets$", lambda: self.world.git_tags.update({f"v{self.world.version}": OTHER}), "already there for commit"),
                     "the container tag": ("/assets$", lambda: self.world.manifests.update({self.world.version: b"{}"}), "already leads to sha256:")}
        for what, (step, change, words) in meanwhile.items():
            with self.subTest(what):
                self.world = World()
                self.world.before_write = lambda asked: change() if re.search(step, asked) else None
                with self.assertRaisesRegex(release.Refused, words):
                    self.make().publish()
                self.assertNotIn("public", self.world.writes)
                self.assertNotIn("delete a file", self.world.writes)
                self.assertIsNone(self.world.names()["release"])
                if change is other or what == "a file":
                    self.assertIn(("more.txt", b"somebody's work"), self.world.assets[own()].values())

    def test_a_draft_that_changes_in_the_last_moment(self):
        def change():
            if "file release.json" in self.world.writes:
                next(item for item in self.world.releases.values() if item["draft"])["body"] = "Wait, not yet"

        self.world.after_listing = change
        with self.assertRaisesRegex(release.Refused, "was not begun for this image, or was changed since"):
            self.make().publish()
        self.assertEqual(self.world.writes, [step.format(self.world.version) for step in self.ORDER[:-1]])

    def test_where_files_are_sent(self):
        """Our token goes to the address for the files of this release, and nowhere else."""
        web, sent = release.Web("secret", "somebody"), []
        web.call = lambda method, url, headers, body=None: sent.append((method, url, headers["Authorization"], body)) or (201, b"{}")
        place = "https://uploads.github.com/repos/mscrnt/stitch-studio/releases/42/assets"
        for address in (place + "{?name,label}", place):
            web.upload({"id": 42, "upload_url": address}, "release.json", b"x")
            self.assertEqual(sent.pop(), ("POST", place + "?name=release.json", "Bearer secret", b"x"))
        for old, new in (("uploads.github.com", "uploads.example.test"), ("https:", "http:"), ("github.com", "github.com.example.test"), ("github.com", "github.com:8443"), ("uploads", "api"),
                         ("mscrnt", "somebody"), ("42", "43"), ("42", "42/../43"), ("/assets", "/assets/7"), ("/assets", "/assets?name=x"), ("https://uploads.github.com", "")):
            with self.subTest(new), self.assertRaisesRegex(release.Refused, "Nothing was sent there"):
                web.upload({"id": 42, "upload_url": place.replace(old, new)}, "release.json", b"x")
        for nothing in ({}, {"upload_url": None}):
            self.assertRaisesRegex(release.Refused, "Nothing was sent there", web.upload, {"id": 42, **nothing}, "release.json", b"x")
        self.assertEqual(sent, [])

    def test_the_whole_way_with_the_right_and_a_wrong_address(self):
        self.make().publish()
        self.assertEqual([item for item in self.world.with_token if item[0] != int(self.at.rsplit(":")[-1])], [(World.uploads_port, "POST")], "one file was sent there, and no other server got our token")
        self.world = World()
        self.world.upload_url = "http://127.0.0.1:{port}/repos/somebody/else/releases/{number}/assets{{?name,label}}"
        with self.assertRaisesRegex(release.Refused, "Nothing was sent there"):
            self.make().publish()
        self.assertNotIn((World.uploads_port, "POST"), self.world.with_token)
        self.assertIsNone(self.world.names()["release"])

    def test_a_change_is_never_sent_somewhere_else(self):
        for step in ("POST .*/git/refs", "PUT .*/manifests/", "POST .*/releases$", "POST .*/assets$", "PATCH "):
            for to in ("http://127.0.0.1:{}/files/x", "http://127.0.0.1:{}/files/x?same"):
                with self.subTest(step, to=to):
                    self.world = World()
                    self.world.trouble = {f"^{step}": to.format(World.files_port)}
                    with self.assertRaisesRegex(release.Refused, "30[27]"):
                        self.make().publish()
                    self.assertNotIn("/files/x", self.world.asked)
                    self.assertIsNone(self.world.names()["release"])

    def test_github_says_the_default_branch_for_a_tag_that_is_there(self):
        self.world.target = "main"
        self.make().publish()
        self.done(self.world.version)

    def test_somebody_else_is_faster(self):
        def git(what):
            if "git/refs" in what:
                self.world.git_tags[f"v{self.world.version}"] = OTHER

        def image(what):
            if "git/refs" in what:
                self.world.manifests[self.world.version] = b"{}"

        self.world.before_write = git
        with self.assertRaisesRegex(release.Refused, "does not lead to a"):
            self.make().publish()
        self.assertEqual((self.world.writes, self.world.git_tags), ([], {f"v{self.world.version}": OTHER}), "theirs stays")
        self.world = World()
        self.world.before_write = image
        with self.assertRaisesRegex(release.Refused, "already leads to sha256:"):
            self.make().publish()
        self.assertEqual(self.world.manifests[self.world.version], b"{}", "it was not replaced")
        self.assertIsNone(self.world.names()["release"])

    @unittest.skipIf(os.name == "nt", "needs bash and jq, as on GitHub")
    def test_what_the_image_workflow_writes_down_fits(self):
        text = (ROOT / ".github/workflows/image.yml").read_text("utf-8")
        step = textwrap.dedent(re.search(r"- name: Add the digest to the release\n        run: \|\n((?:          .*\n|\n?)+)", text)[1])
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", "gh() { echo \"$@\"; }\n" + step], cwd=folder, capture_output=True, text=True, env={
                "PATH": os.environ["PATH"], "IMAGE": f"ghcr.io/{release.REPOSITORY}", "DIGEST": self.world.digest, "CONFIG": self.world.config, "GITHUB_SHA": COMMIT, "PRODUCT_VERSION": self.world.version,
                "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": release.REPOSITORY, "GITHUB_RUN_ID": "77", "RELEASE": f"image-{COMMIT}", "GITHUB_STEP_SUMMARY": f"{folder}/summary"})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.world.sources(image=json.loads(Path(folder, "image.json").read_text()))
        self.make().publish()
        self.done(self.world.version)


class Versions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for name, data in files_of("0.1.0-dev.1").items():
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_bytes(data)

    def problems(self):
        return version.problems_of(lambda name: (self.folder / name).read_bytes())

    def test_this_repository(self):
        self.assertEqual(version.problems_of(lambda name: (ROOT / name).read_bytes()), [])
        packages = json.loads((ROOT / "app/frontend/package.json").read_text("utf-8")), json.loads((ROOT / "app/frontend/package-lock.json").read_text("utf-8"))
        said = (ROOT / "VERSION").read_text("utf-8").strip()
        self.assertEqual([packages[0]["version"], packages[1]["version"], packages[1]["packages"][""]["version"]], [said] * 3)

    def test_every_copy_counts(self):
        self.assertEqual(self.problems(), [])
        for name, places in version.COPIES.items():
            good = (self.folder / name).read_bytes()
            for before in places:
                for wrong in ("1.0.0", "0.1.0", ""):
                    with self.subTest(name, wrong=wrong):
                        (self.folder / name).write_bytes(good.replace((before + "0.1.0-dev.1").encode(), (before + wrong).encode()))
                        self.assertEqual(len(self.problems()), 1)
                        self.assertIn(name, self.problems()[0])
            (self.folder / name).write_bytes(good + b"\nARG PRODUCT_VERSION=0.1.0\n" if name == "Dockerfile" else b"{}")
            self.assertTrue(self.problems(), f"{name} with a second or no version")
            (self.folder / name).write_bytes(good)

    def test_sync(self):
        before = {name: (self.folder / name).read_bytes() for name in version.COPIES}
        (self.folder / "VERSION").write_bytes(b"12.0.3-beta.14\n")
        self.assertEqual(version.sync(self.folder), list(version.COPIES))
        self.assertEqual((self.problems(), version.sync(self.folder)), ([], []))
        for name, data in before.items():   # nothing but the version
            self.assertEqual((self.folder / name).read_bytes().replace(b"12.0.3-beta.14", b"0.1.0-dev.1"), data, name)
        (self.folder / "VERSION").write_bytes(b"1.0.0\n")
        (self.folder / "Dockerfile").write_bytes(b"FROM scratch\n")
        with self.assertRaises(SystemExit):
            version.sync(self.folder)
        self.assertIn(b"12.0.3-beta.14", (self.folder / "app/frontend/package.json").read_bytes(), "all or nothing")

    def test_malformed(self):
        for wrong in (b"", b"\n", b"0.1.0", b"0.1.0\r\n", b"0.1.0\n\n", b" 0.1.0\n", b"v0.1.0\n", b"0.1\n", b"0.1.0-dev\n", b"0.1.0-dev.01\n", b"0.1.0-final.1\n", b"0.1.0+local\n", b"0.1.0\n0.2.0\n", "٠.1.0\n".encode(), b"\xff\n"):
            (self.folder / "VERSION").write_bytes(wrong)
            self.assertRegex(self.problems()[0], "not one version", wrong)
        (self.folder / "VERSION").unlink()
        self.assertTrue(self.problems())
        self.assertEqual([version.kind_of(said) for said in ("0.1.0", "0.1.0-rc.1", "0.1.0-dev.1")], ["final", "prerelease", "prerelease"])

    # All of these are ignored by Git. Docker, with the .dockerignore of this repository, does or does not send them to a build.
    # The data/yarn-catalog names are invented stand-ins: a product list kept there stays private and never enters an image.
    LEFT_OUT = ("app/frontend/node_modules/x/y.js", "app/frontend/dist/index.html", "app/frontend/build/index.html", "app/backend/app/__pycache__/x.cpython-312.pyc", "app/backend/app/x.pyc",
                "app/backend/.env", "app/frontend/.env.local", "app/backend/tests/node_modules/x.txt", "data/x.txt", "logs/x.txt", "node_modules/x.js", "x.log", ".env",
                "data/yarn-catalog/invented-sentinel.csv", "data/yarn-catalog/nested/invented-sentinel.pdf",
                "data/models/ocr/eng.traineddata", "app/backend/app/ocr/invented.traineddata")
    SENT = ("app/backend/node_modules/example.txt", "app/frontend/src/node_modules/x.js", "app/backend/x.log", "app/backend/logs/x.log", "app/frontend/public/x.secret",
            "licenses/node_modules/x.txt", "app/backend/.venv/x.py", "app/backend/node_modules/größe.txt", "scripts/x.log")

    def test_what_docker_sends(self):
        sent = version.admitted((ROOT / ".dockerignore").read_text("utf-8"))
        self.assertEqual([name for name in self.LEFT_OUT + self.SENT if sent(name)], list(self.SENT))
        for name, expected in {"Dockerfile": True, "VERSION": True, "README.md": False, "scripts/image_notices.py": True, "scripts/release.py": True, "docs/x.md": False, "app/backend/app/main.py": True,
                               "app/backend/tests/x.py": False, ".git/config": False, ".secrets": False, "app/backend/.secrets": False}.items():
            self.assertEqual(sent(name), expected, name)
        sent = version.admitted("# a comment\n\n*\n!keep\nkeep/no?.txt\n!keep/*/yes.txt\n**/never\n")
        self.assertEqual([name for name in ("a", "keep/a", "keep/no1.txt", "keep/no12.txt", "keep/no/yes.txt", "keep/never/yes.txt", "keep/a/b/never") if sent(name)], ["keep/a", "keep/no12.txt", "keep/no/yes.txt"])
        for line in ("[ab]", "a\\b", "a**", "**a", "../x", "./x"):
            with self.subTest(line), self.assertRaises(ValueError):
                version.admitted(line)

    def test_nobody_knows_what_docker_sends(self):
        self.ask("init", "--quiet")
        for rules in (None, "*\n!app/[ab]\n"):
            if rules:
                (self.folder / ".dockerignore").write_text(rules)
            self.ask("add", ".")
            self.ask("commit", "--quiet", "-m", "x")
            self.assertEqual(version.source(self.folder), "unknown")

    def ask(self, *command):
        done = subprocess.run(["git", "-c", "user.name=Nobody", "-c", "user.email=nobody@example.test", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=none", *command], cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_the_source_of_a_build(self):
        self.assertEqual(version.source(self.folder), "unknown", "no Git here")
        (self.folder / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes() + b"*.secret\n")
        (self.folder / ".dockerignore").write_bytes((ROOT / ".dockerignore").read_bytes())
        (self.folder / ".gitattributes").write_text("* -text\n")
        self.ask("init", "--quiet")
        self.assertEqual(version.source(self.folder), "unknown", "no commit yet")
        self.ask("add", ".")
        self.ask("commit", "--quiet", "-m", "first")
        commit = self.ask("rev-parse", "HEAD")
        self.assertEqual(version.source(self.folder), commit)
        self.assertEqual(version.source(self.folder / "app"), "unknown", "only for the whole repository")
        package = self.folder / "app/frontend/package.json"
        good = package.read_bytes()
        changes = {
            "a changed file": lambda: package.write_bytes(good + b" "), "a new file": lambda: (self.folder / "app/new.py").write_text("new"),
            "a file less": package.unlink, "an ignored file that goes into the image": lambda: (self.folder / "app/backend.secret").write_text("x"),
        }
        for what, change in changes.items():
            with self.subTest(what):
                change()
                self.assertEqual(version.source(self.folder), "modified")
                package.write_bytes(good)
                for name in ("app/new.py", "app/backend.secret"):
                    (self.folder / name).unlink(missing_ok=True)
                self.assertEqual(version.source(self.folder), commit)
        for name, state in {**dict.fromkeys(self.LEFT_OUT, commit), **dict.fromkeys(self.SENT, "modified")}.items():
            with self.subTest(name):
                path = self.folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("invented")
                self.assertEqual(self.ask("status", "--porcelain", "--untracked-files=all"), "", "Git does not mention it")
                self.assertEqual(version.source(self.folder), state)
                path.unlink()
        package.write_bytes(good + b" ")
        self.ask("add", ".")
        self.assertEqual(version.source(self.folder), "modified", "also when it is about to be committed")

    def test_a_version_that_is_taken(self):
        self.ask("init", "--quiet")
        self.ask("add", ".")
        self.ask("commit", "--quiet", "-m", "first")
        self.assertEqual(version.reused(self.folder, "0.1.0-dev.1"), [])
        self.ask("tag", "v0.1.0-dev.1")
        self.assertEqual(version.reused(self.folder, "0.1.0-dev.1"), [], "the same commit")
        self.ask("commit", "--quiet", "--allow-empty", "-m", "second")
        self.assertIn("already the name of commit", version.reused(self.folder, "0.1.0-dev.1")[0])
        self.assertEqual(version.reused(self.folder, "0.1.0-dev.2"), [])
        self.ask("tag", "-a", "-m", "with a message", "v0.1.0-dev.3")
        self.assertEqual(version.reused(self.folder, "0.1.0-dev.3"), [])


if __name__ == "__main__":
    unittest.main()
