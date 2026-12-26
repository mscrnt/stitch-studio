"""Tests of what publishes the image: the collector of sources and its check, the Unraid template, and the rights of the workflow.

    python scripts/test_publication.py

Everything is invented and in memory or a temporary folder. Nothing is downloaded and Docker is not needed.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import third_party
import check_package
import unraid_template

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_inputs", ROOT / ".github/release-inputs/seed.py")
release_inputs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_inputs)
COMMIT, OTHER = "a" * 40, "b" * 40
LICENSE = b"Copyright 2026 Nobody\n"
PYTHON = b"the sources of Python"
PYTHON_AT = "https://www.python.org/ftp/python/9.9/Python-9.9.tar.xz"


def packed(**files) -> bytes:
    """A .tar.gz with a folder around it, as projects publish their sources."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(f"thing-1/{name}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return output.getvalue()


def recipe(name, text="", **files) -> bytes:
    lines = "".join(f"{hashlib.sha512(data).hexdigest()}  {file}\n" for file, data in files.items())
    return f'# Maintainer: Nobody <nobody@example.test>\npkgname={name}\npkgver=1\nlicense="MIT"\n{text}\n'.encode() + (f'sha512sums="\n{lines}"\n'.encode() if files else b"")


SOURCE, PATCH = packed(LICENSE=LICENSE, main=b"loop"), b"--- a\n+++ b\n"
# Folders of recipes: every entry is what Git has there. A tuple is a link.
RECIPES = {
    "alpine-base": {"APKBUILD": recipe("alpine-base")},
    "loop": {"APKBUILD": recipe("loop", '_tools="hook-dev"\nmakedepends="$_tools !wrong yarn>2"\ninstall="$pkgname.pre-install $pkgname.post-install"', **{"loop-1.tar.gz": SOURCE, "fix.patch": PATCH}),
             "fix.patch": PATCH, "loop.pre-install": b"#!/bin/sh\n", "loop.post-install": ("loop.pre-install",)},
    "hook": {"APKBUILD": recipe("hook", **{"hook-1.tar.gz": SOURCE + b"hook"})},
    "yarn": {"APKBUILD": recipe("yarn")}, "gcc": {"APKBUILD": recipe("gcc")}, "make": {"APKBUILD": recipe("make")}, "abuild": {"APKBUILD": recipe("abuild")},
}
PACKAGES = {"hook-dev": "hook", "yarn": "yarn", "gcc": "gcc", "make": "make", "abuild": "abuild", "build-base": "alpine-base"}
ARCHIVES = {"loop-1.tar.gz": SOURCE, "hook-1.tar.gz": SOURCE + b"hook"}
INVENTORY = "kind\tname\tversion\tlicense\tsource\tnotices\n" + "".join("\t".join(row) + "\n" for row in (
    ("alpine", "alpine-release", "9.9.1-r0", "MIT", f"https://example.test/tree/{COMMIT} (alpine-base)", ""),
    ("alpine", "loop-libs", "1-r0", "GPL-2.0-only", f"https://example.test/tree/{COMMIT} (loop)", "alpine/loop/"),
    ("python", "plain", "1.0", "MIT", "https://pypi.org/project/plain/1.0/", "python/plain-1.0/"),
    ("base", "Python", "9.9", "PSF-2.0", f"{PYTHON_AT} sha256:{hashlib.sha256(PYTHON).hexdigest()}", "cpython/")))


class World:
    """Stands for all the servers that the collector may ask."""

    def __init__(self):
        self.recipes = {name: dict(files) for name, files in RECIPES.items()}
        self.archives = dict(ARCHIVES)
        self.upstream, self.asked = {}, []   # archives only at the address of their recipe; every address asked

    def blobs(self):
        for name, files in self.recipes.items():
            for file, content in files.items():
                data = content[0].encode() if isinstance(content, tuple) else content
                yield name, file, data, "120000" if isinstance(content, tuple) else "100755" if file.endswith("-install") else "100644"

    def index(self):
        text = "\n\n".join(f"P:{package}\nV:1-r0\no:{origin}\nc:{COMMIT}\nD:gcc make" for package, origin in PACKAGES.items())
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as archive:
            member = tarfile.TarInfo("APKINDEX")
            member.size = len(text)
            archive.addfile(member, io.BytesIO(text.encode()))
        return output.getvalue()

    def read(self, net, url, limit=0):
        parts = urllib.parse.urlsplit(url)
        self.asked.append(url)
        if url in self.upstream:
            return self.upstream[url]
        if parts.path.endswith("/tree"):
            area, name = urllib.parse.parse_qs(parts.query)["path"][0].split("/")
            if area == "main" and name in self.recipes:
                return json.dumps([{"type": "blob", "mode": mode, "name": file, "path": f"main/{name}/{file}", "id": third_party.digest("git", data)}
                                   for other, file, data, mode in self.blobs() if other == name]).encode()
        elif "/blobs/" in parts.path:
            return next(data for _, _, data, _ in self.blobs() if third_party.digest("git", data) == parts.path.split("/")[-2])
        elif parts.path.endswith("APKINDEX.tar.gz"):
            return self.index()
        elif url == PYTHON_AT:
            return PYTHON
        elif (data := self.archives.get(parts.path.rsplit("/", 1)[1])) is not None:
            return data
        raise third_party.Refused(f"404 for {url}")


class Sources(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.world = Path(folder.name), World()
        self.inventory = self.folder / "inventory.tsv"
        self.inventory.write_text(INVENTORY, "utf-8", newline="\n")
        for what in (mock.patch.object(third_party, "LIBGCC", ()), mock.patch.object(third_party, "WRITTEN", ("alpine", *third_party.LISTS)),
                     mock.patch.object(third_party.Net, "read", lambda net, url, limit=0: self.world.read(net, url))):
            what.start()
            self.addCleanup(what.stop)

    def collect(self, name="one"):
        """(exit code, what it said, archives, notices)"""
        cache, output = self.folder / name, self.folder / f"{name}-licenses"
        cache.mkdir(exist_ok=True)
        output.mkdir()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            code = third_party.collect(self.inventory, cache, output)
        return code, said.getvalue(), sorted(cache.glob("*.tar")), output

    def again(self, archives, change):
        """The same archives after `change` had its way with {name: (member, content)}."""
        entries = {}
        for archive in archives:
            with tarfile.open(archive) as old:
                entries |= {member.name: (member, old.extractfile(member).read() if member.isreg() else None) for member in old}
        change(entries)
        changed = self.folder / "changed.tar"
        with tarfile.open(changed, "w") as new:
            for member, content in entries.values():
                if content is not None:
                    member.size = len(content)
                new.addfile(member, io.BytesIO(content) if content is not None else None)
        return [changed]

    def problems(self, archives, inventory=None, licenses=None):
        return third_party.check_archives(archives, inventory, licenses)["problems"]

    def test_everything_is_there(self):
        code, said, archives, output = self.collect()
        self.assertEqual((code, len(archives)), (0, 1), said)
        self.assertEqual(self.problems(archives, self.inventory, output), [])
        items = {row["item"] for row in third_party.table((output / "sources.tsv").read_bytes())}
        self.assertEqual(items, {"alpine/alpine-base", "alpine/loop", "cpython", *(f"build/9.9/{name}" for name in ("hook", "yarn", "gcc", "make", "abuild"))})
        self.assertEqual({(row["recipe"], row["input"]) for row in third_party.table((output / "build-inputs.tsv").read_bytes())},
                         {("alpine/loop", "hook-dev"), ("alpine/loop", "yarn"), *(("*/9.9", name) for name in ("abuild", "gcc", "make"))})
        self.assertEqual((output / "alpine/loop/LICENSE").read_bytes(), LICENSE)
        self.assertEqual([(row["item"], row["license"], row["people"]) for row in third_party.table((output / "stated.tsv").read_bytes())],
                         [("alpine/alpine-base", "MIT", "Maintainer: Nobody <nobody@example.test>")])
        self.assertEqual(archives[0].read_bytes(), self.collect("two")[2][0].read_bytes(), "the same sources make the same archive")

    def test_parts(self):
        with mock.patch.object(third_party, "ARCHIVE_LIMIT", 60_000):
            code, _, archives, output = self.collect()
        self.assertEqual(code, 0)
        self.assertGreater(len(archives), 2)
        self.assertEqual(self.problems(archives, self.inventory, output), [])
        self.assertIn("not in the archives: ", self.problems(archives[:-1])[0])
        with self.assertRaises(SystemExit):
            self.problems(archives[1:])

    def test_a_file_is_missing_or_different(self):
        _, _, archives, _ = self.collect()
        for name in ("alpine/loop/APKBUILD", "alpine/loop/fix.patch", "alpine/loop/loop.pre-install", "alpine/loop/loop.post-install", "alpine/loop/loop-1.tar.gz", "build/9.9/hook/hook-1.tar.gz", "cpython/Python-9.9.tar.xz"):
            with self.subTest(missing=name):
                self.assertIn(f"not in the archives: {name}", self.problems(self.again(archives, lambda entries: entries.pop(name))))

        def other_content(entries):
            entries["alpine/loop/fix.patch"] = (entries["alpine/loop/fix.patch"][0], PATCH + b"more")
        self.assertEqual(self.problems(self.again(archives, other_content)), ["another file: alpine/loop/fix.patch"])

        def other_link(entries):
            entries["alpine/loop/loop.post-install"][0].linkname = "fix.patch"
        self.assertEqual(self.problems(self.again(archives, other_link)), ["another link: alpine/loop/loop.post-install"])

        def something_more(entries):
            entries["more"] = (tarfile.TarInfo("more"), b"")
        self.assertEqual(self.problems(self.again(archives, something_more)), ["not in the list: more"])

    def test_what_the_list_leaves_out_as_well(self):
        """The list agrees with the archive, and still the recipe asks for more."""
        _, _, archives, _ = self.collect()

        def without(*names, rows="sources.tsv"):
            def change(entries):
                member, text = entries[rows]
                kept = [line for line in text.decode().splitlines() if not any(line.startswith(name.replace("/*", "").rpartition("/")[0] + "\t" + name.rpartition("/")[2]) for name in names)]
                entries[rows] = (member, ("\n".join(kept) + "\n").encode())
                if rows == "sources.tsv":
                    for name in names:
                        entries.pop(name)
            return self.problems(self.again(archives, change))
        self.assertEqual(without("alpine/loop/fix.patch"), ["alpine/loop needs fix.patch, which is not there"])
        self.assertEqual(without("alpine/loop/loop-1.tar.gz"), ["alpine/loop needs loop-1.tar.gz, which is not there"])
        self.assertEqual(without("build/9.9/hook/hook-1.tar.gz"), ["build/9.9/hook needs hook-1.tar.gz, which is not there"])
        self.assertIn("alpine/loop installs $pkgname.pre-install, which is not there", without("alpine/loop/loop.pre-install", "alpine/loop/loop.post-install"))
        self.assertIn("alpine/loop is built with yarn, and its recipe build/9.9/yarn is not there", without("build/9.9/yarn/APKBUILD"))
        self.assertEqual(without("alpine/loop/yarn", rows="build-inputs.tsv"), ["alpine/loop is built with yarn, which is not listed", "nothing needs build/9.9/yarn"])
        self.assertIn("the tools that every recipe is built with are not listed", without("*/9.9/abuild", rows="build-inputs.tsv"))

    def test_another_image(self):
        _, _, archives, output = self.collect()
        for old, new, problem in ((COMMIT + " (loop)", OTHER + " (loop)", "loop-libs 1-r0 is not from the recipe that is here"), ("Python-9.9.tar.xz", "Python-9.8.tar.xz", "the source of Python 9.9 is not there"),
                                  ("(loop)", "(knot)", "not there: alpine/knot"), ("plain\t1.0\tMIT", "plain\t1.0\tMPL-2.0", "the source of plain 1.0 is not there")):
            with self.subTest(new):
                self.assertIn(old, INVENTORY)
                self.inventory.write_text(INVENTORY.replace(old, new), "utf-8", newline="\n")
                self.assertIn(problem, self.problems(archives, self.inventory, output))
        self.inventory.write_text(INVENTORY, "utf-8", newline="\n")
        (output / "sources.tsv").write_bytes(b"another list")
        self.assertEqual(self.problems(archives, self.inventory, output), [f"sources.tsv in {output} is another one"])

    def test_the_collector_refuses(self):
        def change(**files):
            self.world.recipes["loop"].update({name.replace("__", "."): data for name, data in files.items()})
        for what, words, act in (
                ("a script that is not there", "installs $pkgname.post-install, which is not there", lambda: self.world.recipes["loop"].pop("loop.post-install")),
                ("what a link leads to is not there", "which is not beside it", lambda: self.world.recipes["loop"].pop("loop.pre-install")),
                ("another archive", "wrong sha512", lambda: self.world.archives.update({"loop-1.tar.gz": SOURCE + b"x"})),
                ("another patch", "fix.patch of loop differs from its recipe", lambda: change(fix__patch=b"x")),
                ("a link out of the folder", "unusable name", lambda: self.world.recipes["loop"].update({"loop.post-install": ("../secret",)})),
                ("a build input that nobody knows", "is built with knot, which Alpine 9.9 does not have", lambda: change(APKBUILD=recipe("loop", 'makedepends="knot"'))),
                ("the archive of a build input is gone", "INCOMPLETE build/9.9/hook: 404", lambda: self.world.archives.pop("hook-1.tar.gz"))):
            with self.subTest(what):
                self.world = World()
                act()
                code, said, archives, output = self.collect(what.replace(" ", "-"))
                self.assertEqual((code, archives, list(output.iterdir())), (1, [], []), said)
                self.assertIn(words, said)

    def test_an_archive_that_only_its_recipe_address_has(self):
        """Not on the distfiles yet: the one address bound to its name and checksum, asked after them, and only with that checksum."""
        upstream = "https://gitlab.alpinelinux.org/alpine/loop/-/archive/v1/loop-1.tar.gz"
        bound = mock.patch.object(third_party, "UPSTREAM", {("loop-1.tar.gz", hashlib.sha512(SOURCE).hexdigest()): upstream})
        bound.start()
        self.addCleanup(bound.stop)
        self.world.archives.pop("loop-1.tar.gz")
        self.world.upstream[upstream] = SOURCE
        code, said, archives, output = self.collect()
        self.assertEqual((code, len(archives)), (0, 1), said)
        self.assertEqual(self.problems(archives, self.inventory, output), [])
        self.assertEqual([url for url in self.world.asked if url.endswith("/loop-1.tar.gz")],
                         ["https://distfiles.alpinelinux.org/distfiles/v9.9/loop-1.tar.gz", "https://distfiles.alpinelinux.org/distfiles/edge/loop-1.tar.gz", upstream])
        row = next(row for row in third_party.table((output / "sources.tsv").read_bytes()) if row["name"] == "loop-1.tar.gz")
        self.assertEqual((row["item"], row["address"]), ("alpine/loop", upstream))
        self.assertIn("alpine/loop: loop-1.tar.gz is from the address of its recipe, because Alpine's distfiles did not have it", said)
        self.assertEqual((output / "alpine/loop/LICENSE").read_bytes(), LICENSE)

        self.world = World()
        self.world.archives.pop("loop-1.tar.gz")
        self.world.upstream[upstream] = SOURCE + b"changed"
        code, said, archives, output = self.collect("wrong")
        self.assertEqual((code, archives, list(output.iterdir())), (1, [], []), said)
        self.assertIn(f"wrong sha512 from {upstream}", said)

    def test_an_archive_that_this_release_brings_along(self):
        """0.1.0 only: the archive in .github/release-inputs goes into a fresh cache before the collection, which then asks no address for it."""
        steps = re.findall(r"^      - name: (.*)", (ROOT / ".github/workflows/image.yml").read_text("utf-8"), re.M)
        self.assertEqual(steps[steps.index("Find the sources that were verified before"):][:3],
                         ["Find the sources that were verified before", "Add the archive that this release brings along to that cache",
                          "Collect the notices and sources of what is in this image"])
        name, checksum = next(iter(third_party.UPSTREAM))
        self.assertEqual(release_inputs.seed(self.folder / "real"), [f"{name}: from {third_party.UPSTREAM[name, checksum]}"])

        upstream = "https://gitlab.alpinelinux.org/alpine/loop/-/archive/v1/loop-1.tar.gz"
        bound = mock.patch.object(third_party, "UPSTREAM", {("loop-1.tar.gz", hashlib.sha512(SOURCE).hexdigest()): upstream})
        bound.start()
        self.addCleanup(bound.stop)
        self.world.archives.pop("loop-1.tar.gz")   # and no address has it
        inputs = self.folder / "inputs"
        inputs.mkdir()
        (inputs / "README.md").write_text("about it", "utf-8")
        (inputs / "loop-1.tar.gz").write_bytes(SOURCE + b"changed")
        with self.assertRaisesRegex(SystemExit, "loop-1.tar.gz here is not the archive that its recipe names"):
            release_inputs.seed(self.folder / "one", inputs)
        self.assertFalse((self.folder / "one").exists())

        (inputs / "loop-1.tar.gz").write_bytes(SOURCE)
        self.assertEqual(release_inputs.seed(self.folder / "one", inputs), [f"loop-1.tar.gz: from {upstream}"])
        code, said, archives, output = self.collect()
        self.assertEqual((code, len(archives)), (0, 1), said)
        self.assertEqual(self.problems(archives, self.inventory, output), [])
        self.assertEqual([url for url in self.world.asked if url.endswith("/loop-1.tar.gz")], [])
        row = next(row for row in third_party.table((output / "sources.tsv").read_bytes()) if row["name"] == "loop-1.tar.gz")
        self.assertEqual((row["item"], row["address"]), ("alpine/loop", upstream))
        self.assertIn("alpine/loop: loop-1.tar.gz is from the address of its recipe, because Alpine's distfiles did not have it", said)

    def test_addresses(self):
        net = third_party.Net(self.folder)
        mock.patch.stopall()
        for url in ("http://pypi.org/x", "https://pypi.org.example.test/x", "https://user@pypi.org/x", "https://github.com/x", "file:///etc/passwd"):
            with self.subTest(url), self.assertRaises(third_party.Refused):
                REAL_READ(net, url)

    def test_one_large_distributor_source_still_needs_its_checksum(self):
        net = third_party.Net(self.folder)
        payload, url = b'a source larger than the ordinary cap', 'https://distfiles.alpinelinux.org/distfiles/v3.24/tessdata-4.1.0.tar.gz'
        expected = hashlib.sha512(payload).hexdigest()

        def bounded(_url, limit=4):
            if len(payload) > limit:
                raise third_party.Refused('larger than the cap')
            return payload

        with mock.patch.object(third_party, 'FILE_LIMIT', 4), mock.patch.object(third_party, 'VERIFIED_LIMITS', {('sha512', expected): 100}, create=True), mock.patch.object(net, 'read', bounded):
            path, origin = net.verified([url], 'sha512', expected)
            self.assertEqual((path.read_bytes(), origin), (payload, url))
            with self.assertRaises(third_party.Refused):
                net.verified([url], 'sha512', 'f' * 128)
            path.unlink()
            with mock.patch.object(net, 'read', lambda _url, limit: payload + b'changed'), self.assertRaisesRegex(third_party.Refused, 'wrong sha512'):
                net.verified([url], 'sha512', expected)
            self.assertFalse(path.exists())

    def test_the_leptonica_notice_keeps_its_full_text(self):
        source = self.folder / 'leptonica.tar.gz'
        source.write_bytes(packed(**{'leptonica-license.txt': LICENSE, 'src/main.c': b'code'}))
        self.assertEqual(third_party.notices(source, 'leptonica'), {'leptonica-license.txt': LICENSE})
        row = {'kind': 'alpine', 'source': 'https://example.test/tree/commit (leptonica)', 'notices': 'alpine/leptonica/'}
        files = {'licenses/alpine/leptonica/leptonica-license.txt': LICENSE}
        self.assertTrue(check_package.has_license_text(files, row, 'custom'))
        self.assertFalse(check_package.has_license_text({}, row, 'custom'))
        self.assertFalse(check_package.has_license_text(files, {**row, 'source': 'https://example.test/tree/commit (unknown)'}, 'custom'))
        self.assertFalse(check_package.has_license_text(files, row, 'MIT'))
        self.assertTrue(check_package.has_license_text({**files, 'licenses/spdx/MIT.txt': LICENSE}, row, 'MIT'))


REAL_READ = third_party.Net.read


class Template(unittest.TestCase):
    IMAGE = "ghcr.io/mscrnt/stitch-studio@sha256:" + "0" * 64
    TAKEN = "LISTEN 0 4096 0.0.0.0:8080 0.0.0.0:*\nLISTEN 0 4096 [::]:22 [::]:*\n0.0.0.0:6881-6883->6881-6883/tcp, [::]:9000->80/tcp\n"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file, self.taken = Path(folder.name, "my.xml"), Path(folder.name, "taken.txt")
        self.taken.write_text(self.TAKEN, "utf-8")

    def make(self, *more, image=IMAGE, port="8480"):
        arguments = ["unraid_template.py", "--image", image, "--port", port, "--output", str(self.file), "--taken", str(self.taken), *more]
        with mock.patch("sys.argv", arguments), contextlib.redirect_stdout(io.StringIO()):
            return unraid_template.main()

    def test_a_copy(self):
        self.assertEqual(self.make("--data", "/mnt/user/appdata/stitch-studio-2", "--trusted-proxies", "172.30.5.2"), 0)
        self.assertEqual(unraid_template.values(unraid_template.ET.parse(self.file)),
                         {"image": self.IMAGE, "port": "8480", "data": "/mnt/user/appdata/stitch-studio-2", "trusted_proxies": "172.30.5.2"})

    def test_refused_values(self):
        for words, more in (("with a digest", {"image": "ghcr.io/mscrnt/stitch-studio:tested"}), ("with a digest", {"image": self.IMAGE.replace("mscrnt", "somebody")}),
                            ("is taken", {"port": "8080"}), ("is taken", {"port": "6882"}), ("is taken", {"port": "9000"}), ("not a port", {"port": "80"}), ("not a port", {"port": "70000"})):
            with self.subTest(more), self.assertRaisesRegex(SystemExit, words):
                self.make(**more)
        for words, *more in (("not a folder", "--data", "/mnt/user/appdata"), ("not a folder", "--data", "/boot/config"), ("not a folder", "--data", "/mnt/user/appdata/.."),
                             ("too many", "--trusted-proxies", "0.0.0.0/0"), ("not an address", "--trusted-proxies", "*")):
            with self.subTest(more), self.assertRaisesRegex(SystemExit, words):
                self.make(*more)
        self.assertFalse(self.file.exists())

    def test_other_rights(self):
        self.make()
        text = self.file.read_text("utf-8")
        for old, new in ((" --read-only", ""), ("--cap-drop=ALL", "--cap-add=ALL"), ("--user=99:100", "--user=0:0"), ("<Privileged>false", "<Privileged>true"),
                         ("<Network>bridge", "<Network>host"), ('Target="/data"', 'Target="/data2"'), ("false</Config>", "true</Config>")):
            with self.subTest(new):
                self.assertIn(old, text)
                self.file.write_text(text.replace(old, new), "utf-8")
                with self.assertRaises((SystemExit, StopIteration)):
                    if problems := unraid_template.check(self.file):
                        raise SystemExit("\n".join(problems))


class Workflow(unittest.TestCase):
    """GitHub's own rules are checked by actionlint. These are ours."""
    TEXT, RELEASE = ("\n".join(line for line in (ROOT / ".github/workflows" / name).read_text("utf-8").splitlines() if not line.lstrip().startswith("#")) for name in ("image.yml", "release.yml"))

    def jobs(self, text):
        jobs = dict(re.findall(r"^  (\w+):\n((?:    .*\n|\n)+)", text.split("\njobs:\n")[1] + "\n", re.M))
        return jobs, {name: dict(line.split(": ") for line in re.search(r"^    permissions:\n((?:      .*\n)+)", job, re.M)[1].replace("      ", "").splitlines()) for name, job in jobs.items()}

    def test_rights(self):
        self.assertEqual(sorted(path.name for path in (ROOT / ".github/workflows").iterdir()), ["image.yml", "release.yml"])
        self.assertIn("\npermissions: {}\n", self.TEXT)
        jobs, rights = self.jobs(self.TEXT)
        self.assertEqual(rights, {"build": {"contents": "read"}, "backend": {"contents": "read"}, "checks": {"contents": "read"},
                                  "sources": {"contents": "write"}, "registry": {"packages": "write"}, "record": {"contents": "write"}})
        self.assertIn("if: github.repository == 'mscrnt/stitch-studio' && github.ref == 'refs/heads/main'", jobs["build"])
        needs = {name: re.findall(r"\w+", re.search(r"^    needs: (.*)$", job, re.M)[1]) for name, job in jobs.items() if name != "build"}
        self.assertEqual(needs, {"backend": ["build"], "checks": ["build"], "sources": ["build", "backend", "checks"], "registry": ["build", "sources"],
                                 "record": ["build", "registry"]}, "the sources are public before the image, and both only after every test")
        for name, job in jobs.items():
            if rights[name] != {"contents": "read"}:
                self.assertNotIn("checkout", job, "only jobs that cannot write run code of the repository")
        self.assertEqual(set(re.findall(r"runs-on: (.*)", self.TEXT)), {"ubuntu-24.04"})

    def test_a_name_needs_a_person(self):
        """No push, schedule or other workflow publishes a version, and publishing builds nothing."""
        self.assertEqual(re.findall(r"^  (\w+):", self.RELEASE.split("\non:\n")[1].split("\npermissions:")[0], re.M), ["workflow_dispatch"])
        inputs = dict(re.findall(r"^      (\w+):\n((?:        .*\n)+)", self.RELEASE.split("\njobs:\n")[0], re.M))
        self.assertEqual(list(inputs), ["version", "commit", "digest", "kind", "publish"])
        for name, text in inputs.items():
            self.assertIn("required: true", text, name)
            self.assertEqual("default:" in text, name == "publish", name)
        self.assertIn("default: false", inputs["publish"])
        jobs, rights = self.jobs(self.RELEASE)
        self.assertEqual(rights, {"check": {"actions": "read", "contents": "read", "packages": "read"}, "publish": {"actions": "read", "contents": "write", "packages": "write"}})
        self.assertIn("if: github.repository == 'mscrnt/stitch-studio' && github.ref == 'refs/heads/main'", jobs["check"])
        self.assertRegex(jobs["publish"], r"(?m)^    needs: check\n    if: inputs\.publish$")
        # The job that may write runs one script of the standard library, from main. Nothing that somebody else wrote.
        ask = 'python3 scripts/release.py --version "$PRODUCT_VERSION" --commit "$SOURCE_COMMIT" --digest "$DIGEST" --kind "$KIND"'
        self.assertEqual([re.findall(r"run: (.*)", job) for job in jobs.values()], [["python3 scripts/test_release.py", ask + ' | tee -a "$GITHUB_STEP_SUMMARY"'], [ask + ' --publish | tee -a "$GITHUB_STEP_SUMMARY"']])
        self.assertEqual({action.split("@")[0] for action in re.findall(r"uses: (\S+)", self.RELEASE)}, {"actions/checkout"})
        self.assertNotIn("ref:", self.RELEASE, "the script is the one of main, whatever commit is named")
        # What builds images never gives them the name of a version.
        self.assertNotRegex(self.TEXT, r"scripts/release\.py|refs/tags|--tag \"?\$IMAGE:\$|:\$PRODUCT_VERSION")
        self.assertEqual(self.TEXT.count('--build-arg "SOURCE_REVISION=$GITHUB_SHA"'), self.TEXT.count("docker build --platform"), "every build knows its commit")

    def test_nothing_unexpected(self):
        for word in ("secrets.", "pull_request", "self-hosted", "workflow_run", "id-token"):
            self.assertNotIn(word, self.TEXT + self.RELEASE)
        actions = re.findall(r"uses: (\S+)( # v\d+\.\d+\.\d+)?", self.TEXT + self.RELEASE)
        self.assertGreater(len(actions), 5)
        for action, version in actions:
            self.assertRegex(action, r"^actions/[a-z-]+@[0-9a-f]{40}$")
            self.assertTrue(version, f"{action} does not say which version it is")
        # What GitHub fills in goes through the environment, never into the text of a command.
        for block in re.findall(r"^( +)run: \|\n((?:\1  .*\n|\n)+)", self.TEXT + "\n", re.M):
            self.assertNotIn("${{", block[1])
        self.assertNotRegex(self.TEXT + self.RELEASE, r"run: .*\$\{\{")


# Pretends to be gh, with a folder for GitHub. It knows only what the workflow asks for.
GH = '''
import hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
home, args = Path(os.environ["GITHUB_IS"]), sys.argv[1:]
state, assets = home / "release.json", home / "assets"
release = json.loads(state.read_text()) if state.exists() else None
option = lambda name: args[args.index(name) + 1]
def asked(what):
    """Whether GitHub already answers with what it has. At first it can be behind."""
    count = home / f"asked-{what}"
    count.write_text(str(number := int(count.read_text()) + 1 if count.exists() else 1))
    return number > int(os.environ.get(f"{what}_LAG", 0))
def answer(data):
    sys.exit(subprocess.run(["jq", "-r", option("--jq")], input=json.dumps(data), text=True).returncode)
if args[0] == "api" and "/assets" in args[1]:
    assert f"/releases/{release['id']}/" in args[1], args
    answer([{"name": file.name, "digest": "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()} for file in assets.iterdir()] if asked("ASSETS") else [])
elif args[0] == "api":
    others = [{"id": 5, "tag_name": "image-other", "draft": False}]
    answer(others + [release] if release and asked("LIST") else others)
elif args[:2] == ["release", "create"]:
    assert release is None and "--draft" in args, "a second release"
    assets.mkdir()
    state.write_text(json.dumps({"id": 77, "tag_name": args[2], "draft": True}))
elif args[:2] == ["release", "upload"]:
    assert release["draft"] and args[2] == release["tag_name"] and args[-1] == "--clobber", args
    for file in args[3:-1]:
        shutil.copy(file, assets)
    if os.environ.get("DAMAGED"):
        (assets / os.environ["DAMAGED"]).write_text("half of it")
elif args[:2] == ["release", "edit"]:
    assert args[2] == release["tag_name"] and args[3:] == ["--draft=false", "--latest=false"], args
    state.write_text(json.dumps(release | {"draft": False}))
else:
    sys.exit(f"unknown: {args}")
'''


@unittest.skipIf(os.name == "nt", "needs bash and jq, as on GitHub")
class SourcesFirst(unittest.TestCase):
    """The step of the workflow that publishes the sources, as it is in the file. The image is only published after it has succeeded."""
    FILES = {"corresponding-source-1.tar": "sources", "inventory.tsv": "a list"}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.github, self.files = self.folder / "github", self.folder / "work/release"
        self.github.mkdir()
        self.files.mkdir(parents=True)
        for name, text in self.FILES.items():
            (self.files / name).write_text(text)
        (self.files / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}\n" for name, text in self.FILES.items()))
        (self.folder / "gh.py").write_text(GH)
        text = (ROOT / ".github/workflows/image.yml").read_text("utf-8")
        step = re.search(r"- name: Publish the sources.*?\n        run: \|\n((?:          .*\n|\n)+)", text)[1]
        # Nobody waits here. How often the step would have waited is written down.
        (self.folder / "step.sh").write_text('gh() { "$PYTHON" ../gh.py "$@"; }\nsleep() { echo "$1" >> ../waited; }\n' + textwrap.dedent(step))

    def run_step(self, **more):
        (self.folder / "waited").write_text("")
        for count in self.github.glob("asked-*"):
            count.unlink()
        done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "../step.sh"], cwd=self.files.parent, capture_output=True, text=True, timeout=60, env={
            "PATH": os.environ["PATH"], "PYTHON": sys.executable, "GITHUB_IS": str(self.github), "RELEASE": "image-abc", "GITHUB_SHA": "abc", "GH_REPO": "some/thing", "IMAGE": "i", "CONFIG": "c", "PRODUCT_VERSION": "0.1.0-dev.1", **more})
        return done.returncode, done.stdout + done.stderr

    def waited(self):
        return [int(line) for line in (self.folder / "waited").read_text().split()]

    def state(self):
        """(is there a public release, names of its files)"""
        file = self.github / "release.json"
        return (not json.loads(file.read_text())["draft"], sorted(path.name for path in (self.github / "assets").iterdir())) if file.exists() else None

    @property
    def all(self):
        return sorted([*self.FILES, "SHA256SUMS"])

    def test_list_is_behind(self):
        for late in (0, 2, 29):
            with self.subTest(late):
                self.setUp()
                code, said = self.run_step(LIST_LAG=str(late))
                self.assertEqual((code, self.state(), self.waited()), (0, (True, self.all), [2] * late), said)

    def test_release_never_listed(self):
        code, said = self.run_step(LIST_LAG="999")
        self.assertEqual((code, self.state()), (1, (False, [])), said)
        self.assertIn("::error::GitHub does not list the draft of image-abc. Nothing was published.", said)
        self.assertEqual(sum(self.waited()), 60, "it gives up after a minute")
        # Running the failed job again finds the draft, and makes no second one.
        code, said = self.run_step()
        self.assertEqual((code, self.state()), (0, (True, self.all)), said)

    def test_files_are_listed_late(self):
        code, said = self.run_step(ASSETS_LAG="1")
        self.assertEqual((code, self.state(), self.waited()), (0, (True, self.all), [20]), said)

    def test_other_files(self):
        code, said = self.run_step(DAMAGED="inventory.tsv")
        self.assertEqual((code, self.state()), (1, (False, self.all)), said)
        self.assertEqual(self.waited(), [20], "it looks twice and no more")
        self.assertEqual(self.run_step()[0], 0, "the next run replaces the files of a draft")
        # Nothing replaces what is public: equal files are fine, others are refused.
        self.assertEqual(self.run_step()[0], 0)
        (self.github / "assets/inventory.tsv").write_text("another list")
        self.assertEqual(self.run_step()[0], 1)
        self.assertEqual((self.github / "assets/inventory.tsv").read_text(), "another list")

    def test_wrong_before_it_starts(self):
        (self.files / "inventory.tsv").write_text("changed on the way")
        code, said = self.run_step()
        self.assertEqual((code, self.state()), (1, None), said)


if __name__ == "__main__":
    unittest.main()
