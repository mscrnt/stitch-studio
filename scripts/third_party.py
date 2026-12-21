"""Collects the notices and the sources of the software inside the image.

    python scripts/third_party.py INVENTORY --cache DIR [--output licenses]
    python scripts/third_party.py --check DIR/corresponding-source-1.tar ... [--inventory INVENTORY] [--licenses licenses]

INVENTORY is /licenses/inventory.tsv of the image: build it, run this, and build it again, so that the notices are in it.
When Alpine's versions have moved in between, scripts/check_package.py says so, and this has to run again. Every file comes from one of the HOSTS, over HTTPS, without
sign-in, one at a time, and is accepted only with the checksum that its distributor recorded. Nothing that was
downloaded is run or unpacked to disk: build recipes are read as text, archives in memory. The cache is a folder of its
own outside the repository. It keeps verified files, so that another run only asks for the rest, and gets report.txt and
corresponding-source-1.tar, -2 and so on, the sources that go with the image. In the output only what WRITTEN names
is replaced, and only when every item is complete.

A recipe is its whole folder in Git, or it is incomplete. A link in it is kept as a link: its target is text that is
verified like any other file, and nothing follows it.

Besides the sources of what is in the image (`image` under `part`) there are those of what its recipes say they are
built with (`build`): makedepends, build-base and abuild, as the same Alpine release has them on this day. That is one step.
What those packages were built with themselves is not collected. build-inputs.tsv says which of them belongs to which recipe.

--check compares the archives with the list inside them, again without unpacking them, and each recipe with what it
names: files, patches, scripts and build inputs. With an inventory and a folder of notices it also says whether they belong to that image.
"""
import argparse
import hashlib
import io
import json
import re
import shutil
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

HOSTS = {"gitlab.alpinelinux.org", "distfiles.alpinelinux.org", "pypi.org", "files.pythonhosted.org", "static.crates.io", "ftp.gnu.org", "www.python.org",
         "dl-cdn.alpinelinux.org"}   # the last one only for the index of packages: their names, recipes and commits
GITLAB = "https://gitlab.alpinelinux.org"
PROJECT = f"{GITLAB}/api/v4/projects/alpine%2Faports/repository"
DISTFILES = "https://distfiles.alpinelinux.org/distfiles"
INDEX = "https://dl-cdn.alpinelinux.org/alpine"
MARK, ARCHIVE = "stitch-studio-third-party-cache", "corresponding-source-{}.tar"
LISTS = ("sources.tsv", "build-inputs.tsv", "stated.tsv")   # they are in the first archive, too
WRITTEN = ("alpine", "gcc", "rust", *LISTS)
# Of sources.tsv. `mode` is the one in Git, 120000 for a link, and `link` is where that leads. `part`: image or build.
COLUMNS = ("item", "name", "size", "checksum", "address", "mode", "link", "part")
INPUT_COLUMNS = ("recipe", "input", "item")
STATED_COLUMNS = ("item", "license", "stated_in", "checksum", "people")   # of everything that has no notice of its own
FILE_LIMIT, TOTAL_LIMIT, TIME_LIMIT, NOTICE_LIMIT = 300_000_000, 4_000_000_000, 7200, 1_000_000
# Alpine's Tesseract recipe also names its 668,504,362-byte training-data source.
# Only that exact distributor checksum gets the larger cap; it is still verified
# before caching, and remains inside the overall download/time limits.
VERIFIED_LIMITS = {('sha512', 'c0b55fb5542d25ebd4b56d25155cc8254027c9503af298641686388886403ee26ebf9ef47d21d530d372deeba6a01f6eb17705e1ab46bb02f9f7bf4f63805cd0'): 700_000_000}
ARCHIVE_LIMIT = 1_900_000_000   # a file of a GitHub release has to be below 2 GiB
SAFE = re.compile(r"\.?[A-Za-z0-9_][A-Za-z0-9._+@-]*")
NOTICE = re.compile(r"(?i)(un)?(licen[cs]e|copying|copyright|notice|authors)\d*([-_.].*)?")
# Where a source keeps its terms under another name or in another folder.
ELSEWHERE = {
    "freetype": r"docs/(FTL|GPLv2)\.TXT", "libjpeg-turbo": r"README\.ijg", "nss": r"nss/(COPYING|trademarks\.txt)", "nspr": r"nspr/LICENSE",
    "util-linux": r"(Documentation/licenses/[^/]+|lib[a-z0-9]+/COPYING)", "e2fsprogs": r"lib/(et|uuid)/(COPYING|copyright|NOTICE)[^/]*",
    "krb5": r"(src/)?NOTICE|doc/notice\.rst", "libpng": r"LICENSES/[^/]+", "gettext": r"gettext-runtime/(intl/)?COPYING[^/]*", "busybox": r"archival/libarchive/bz/LICENSE",
    "leptonica": r"leptonica-license\.txt",
}
# A source without a file for its terms. These of its files begin with a notice.
HEADERS = {"ca-certificates": ("c_rehash.c", "certdata.txt")}
CRATES = ("bcrypt", "cryptography", "pydantic_core", "watchfiles")   # with Rust compiled into them, and a copy of libgcc_s
COPYLEFT = re.compile(r"\b[AL]?GPL|\bMPL")
# The copies of libgcc_s: GCC version, and the Alpine release that had it. Without a release it is from the GNU project itself.
LIBGCC = (("13.2.1_git20240309", "3.20"), ("14.2.0", "3.21"), ("12.4.0", ""))
# GNU publishes no list of checksums for this one, only a signature. It was good on 2026-12-16 (gpgv, with ftp.gnu.org/gnu/gnu-keyring.gpg),
# from the key D3A9 3CAD 751C 2AF4 F8C7 AD51 6C35 B993 09B5 FA62, which gcc.gnu.org/mirrors.html names for releases.
GNU_SHA512 = {"12.4.0": "5bd29402cad2deb5d9388d0236c7146414d77e5b8d5f1c6c941c7a1f47691c3389f08656d5f6e8e2d6717bf2c81f018d326f632fb468f42925b40bd217fc4853"}
# Archives that Alpine's distfiles did not have yet, at the address that their recipe names. Each is bound to its name and to the
# sha512 that its recipe records, which is checked again like any other; the distfiles are asked first. A recipe's addresses are
# never read from the recipe itself. apk-tools 3.0.14: main/apk-tools/APKBUILD at aports 4454b54876e1cccc7c6a462253931d0dd5e16008
# says source="https://gitlab.alpinelinux.org/alpine/apk-tools/-/archive/v$pkgver/apk-tools-v$pkgver.tar.gz"; distfiles v3.24 and
# edge answered 404 for it on 2026-12-21.
UPSTREAM = {("apk-tools-v3.0.14.tar.gz", "a2d43c36597bdb923f6ef0b911b839c8ba093c6d7553aab7b519582f7430ca4ae84e1c84b93415fb266e128b582aa14521cd6beaa118ad53c6daaa36f5d66435"):
            "https://gitlab.alpinelinux.org/alpine/apk-tools/-/archive/v3.0.14/apk-tools-v3.0.14.tar.gz"}


class Refused(Exception):
    pass


class SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl)[:2] != urllib.parse.urlsplit(req.full_url)[:2]:
            raise Refused(f"redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Net:
    def __init__(self, cache: Path):
        self.cache, self.total, self.until = cache, 0, time.monotonic() + TIME_LIMIT
        self.open = urllib.request.build_opener(SameHost).open

    def read(self, url: str, limit=FILE_LIMIT) -> bytes:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in HOSTS:
            raise Refused(f"not an approved address: {url}")
        for attempt in range(3):
            if time.monotonic() > self.until:
                raise SystemExit("The time limit is reached. What was verified stays in the cache.")
            time.sleep(0.2)
            try:
                with self.open(urllib.request.Request(url, headers={"User-Agent": "third-party-notices/1"}), timeout=60) as answer:
                    data = bytearray()
                    while block := answer.read(1 << 20):
                        data += block
                        self.total += len(block)
                        if len(data) > limit:
                            raise Refused(f"larger than {limit} bytes: {url}")
                        if self.total > TOTAL_LIMIT or time.monotonic() > self.until:
                            raise SystemExit("The limit for all downloads is reached. What was verified stays in the cache.")
                    return bytes(data)
            except urllib.error.HTTPError as error:
                if (error.code < 500 and error.code != 429) or attempt == 2:   # 429: too many requests just now
                    raise Refused(f"{error.code} for {url}") from None
            except OSError as error:
                if attempt == 2:
                    raise Refused(f"{error} for {url}") from None
            time.sleep(20 * (attempt + 1))

    def verified(self, urls: list[str], algorithm: str, expected: str) -> tuple[Path, str]:
        """The file with this checksum, from the cache or the first address that has it. `git` is the checksum of a Git blob."""
        if not re.fullmatch(r"[0-9a-f]{40,128}", expected):
            raise Refused(f"no usable checksum for {urls[0]}")
        target = self.cache / f"{algorithm}-{expected}"
        origin = self.cache / f"{algorithm}-{expected}.url"
        limit = VERIFIED_LIMITS.get((algorithm, expected), FILE_LIMIT)
        if target.is_file() and target.stat().st_size <= limit and origin.is_file() and digest(algorithm, target.read_bytes()) == expected:
            return target, origin.read_text("utf-8")
        problems = []
        for url in urls:
            try:
                data = self.read(url, limit)
            except Refused as error:
                problems.append(str(error))
                continue
            if digest(algorithm, data) != expected:
                problems.append(f"wrong {algorithm} from {url}")
                continue
            target.write_bytes(data)
            origin.write_text(url, "utf-8")
            return target, url
        raise Refused("; ".join(problems))


def digest(algorithm: str, data: bytes) -> str:
    if algorithm == "git":
        return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
    return hashlib.new(algorithm, data).hexdigest()


def safe(name: str) -> str:
    if not SAFE.fullmatch(name):
        raise Refused(f"unusable name: {name!r}")
    return name


def plain(name: str) -> str:
    """The name of a package without the version that is asked for."""
    return re.split(r"[=<>~]", name)[0]


def install_scripts(recipe: str, names) -> list[str]:
    """What a recipe installs as scripts of the package (install="..."), and what of that is not among these names."""
    own = re.search(r"^pkgname=[\"']?([A-Za-z0-9._+-]+)", recipe, re.M)[1]
    missing = []
    for token in " ".join(re.findall(r'^\s*install="([^"]*)"', recipe, re.M)).split():
        token = re.sub(r"\$\{(\w+)\}", r"$\1", token)
        if token == "$install":
            continue
        pattern = ".+".join(map(re.escape, re.split(r"\$\w+", token.replace("$pkgname", own))))   # what is left is the name of a part
        if not any(re.fullmatch(pattern, name) for name in names):
            missing.append(token)
    return missing


def build_inputs(recipe: str) -> list[str]:
    """The packages that a recipe says it is built with. Nothing is run: a variable stands for every value that it gets anywhere in the text."""
    values: dict[str, list[str]] = {}
    for name, *value in re.findall(r"""^\s*(\w+)=(?:"([^"]*)"|'([^']*)'|([^\s;]*))""", recipe, re.M):
        values.setdefault(name, []).append("".join(value))

    def filled(text: str, depth=0) -> str:
        return re.sub(r"\$\{?(\w+)\}?", lambda found: " ".join(filled(value, depth + 1) for value in values.get(found[1], ())) if depth < 5 else "", text)

    tokens = " ".join(filled(value) for name in ("makedepends", "makedepends_build", "makedepends_host") for value in values.get(name, ())).split()
    return sorted({plain(token) for token in tokens if not token.startswith("!")})


def files_of(path: Path):
    """(path without the outermost folder, size, read) of the ordinary files of an archive. Links and devices are left out."""
    def inner(name: str) -> str:
        return "/".join(PurePosixPath(name.removeprefix("./")).parts[1:]) or name

    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if not info.is_dir():
                    yield inner(info.filename), info.file_size, lambda info=info: archive.read(info)
    elif tarfile.is_tarfile(path):
        with tarfile.open(path) as archive:
            for member in archive:
                if member.isreg():
                    yield inner(member.name), member.size, lambda member=member: archive.extractfile(member).read()


def header(text: str) -> str:
    """The comment that a file begins with."""
    if text.startswith("/*"):
        return text[:text.index("*/") + 2] + "\n"
    lines = []
    for line in text.lstrip("\n").splitlines():
        if not line.startswith("#"):
            break
        lines.append(line)
    return "\n".join(lines) + "\n"


def notices(path: Path, origin="") -> dict[str, bytes]:
    found, extra, headers = {}, ELSEWHERE.get(origin, ""), HEADERS.get(origin, ())
    for name, size, read in files_of(path):
        if size <= NOTICE_LIMIT and (("/" not in name and NOTICE.fullmatch(name)) or (extra and re.fullmatch(extra, name))):
            flat = name.replace("/", "-")
            if SAFE.fullmatch(flat):
                found[flat] = read()
        elif name in headers:
            found[f"{name}.header.txt"] = header(read().decode("utf-8", "replace")).encode("utf-8")
    return found


def stated(name: str, data: bytes) -> tuple[str, str]:
    """(license, people) in the words of a recipe or a Cargo.toml."""
    text = data.decode("utf-8")
    if name == "Cargo.toml":
        package = tomllib.loads(text)["package"]
        return package["license"], "; ".join(package.get("authors", ()))
    people = re.findall(r"^# *((?:Maintainer|Contributor): *\S.*?)\s*$", text, re.M)
    return re.search(r'^license="([^"$]+)"', text, re.M)[1], "; ".join(people)


def sums(recipe: str) -> list[tuple[str, str]]:
    """The literal list at the end of a recipe, read as text: [(checksum, name)]."""
    lists = re.findall(r'^sha512sums="([^"]*)"', recipe, re.M)
    if not lists and not re.search(r"^\s*sha512sums", recipe, re.M):
        return []   # the recipe has no files
    if len(lists) != 1 or re.search(r"[$`\\/]", lists[0]):
        raise Refused("the list of checksums is not a literal one")
    result = []
    for line in filter(None, map(str.strip, lists[0].splitlines())):
        checksum, name = line.split(maxsplit=1)
        result.append((checksum, safe(name)))
    return result


class Collection:
    def __init__(self, net: Net, release: str):
        self.net, self.release = net, release
        self.notices: dict[str, dict[str, bytes]] = {}
        self.stated: list[tuple[str, ...]] = []
        self.sources: list[tuple] = []
        self.indexes: dict[str, dict[str, tuple[str, ...]]] = {}
        self.recipes: dict[tuple[str, str], str] = {}   # by name and commit: which item it is
        self.needs: list[tuple[str, str, list[str]]] = []   # recipe of the image, its Alpine release, what it is built with
        self.inputs: list[tuple[str, str, str]] = []
        self.problems: list[str] = []
        self.remarks: list[str] = []

    def add(self, item: str, name: str, path: Path, algorithm: str, checksum: str, url: str, mode="100644", link="") -> None:
        self.sources.append((item, name, path, algorithm, checksum, url, "build" if item.startswith("build/") else "image", mode, link))

    def index(self, release: str) -> dict[str, tuple[str, ...]]:
        """Alpine's list of a release: recipe, commit and version of each package, also by the other names that it provides. "*" has
        the names of what build-base asks for. This list only says where to look: what is found there has checksums of its own."""
        if release not in self.indexes:
            names: dict[str, tuple[str, ...]] = {}
            for area in ("main", "community"):
                data = self.net.read(f"{INDEX}/v{safe(release)}/{area}/x86_64/APKINDEX.tar.gz", 20_000_000)
                with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                    blocks = archive.extractfile("APKINDEX").read().decode("utf-8").split("\n\n")
                for field in ({line[0]: line[2:] for line in block.splitlines() if line[1:2] == ":"} for block in blocks):
                    if field.get("o"):
                        found = (field["o"], field["c"], field["V"])
                        names[field["P"]] = found
                        for other in field.get("p", "").split():
                            names.setdefault(plain(other), found)
                        if field["P"] == "build-base":
                            names["*"] = tuple(map(plain, field["D"].split()))
            self.indexes[release] = names
        return self.indexes[release]

    def recipe(self, item: str, origin: str, ref: str, version="", release="") -> dict[str, bytes]:
        """One Alpine recipe with everything beside it, its archives, and the notices in them."""
        safe(origin), safe(ref)
        for area in ("main", "community"):
            listing: list[dict] = []
            try:
                for page in range(1, 21):
                    query = urllib.parse.urlencode({"path": f"{area}/{origin}", "ref": ref, "per_page": 100, "page": page})
                    listing += (more := json.loads(self.net.read(f"{PROJECT}/tree?{query}", 5_000_000)))
                    if len(more) < 100:
                        break
                else:
                    raise Refused(f"the folder of {origin} has too many entries")
            except Refused as error:
                if "404" in str(error):
                    continue
                raise
            if listing:
                break
        else:
            raise Refused(f"no recipe {origin} at {ref}")
        beside, found, names = {}, {}, {entry["name"] for entry in listing}
        for entry in listing:
            if entry["type"] != "blob" or entry["mode"] not in ("100644", "100755", "120000"):
                raise Refused(f"{entry['path']} is neither a file nor a link")
            name = safe(entry["name"])
            # GitLab's interface for programs. Its pages for people refuse a program, and that is respected.
            path, _ = self.net.verified([f"{PROJECT}/blobs/{entry['id']}/raw"], "git", entry["id"])
            link = ""
            if entry["mode"] == "120000":
                link = safe(path.read_bytes().decode("utf-8"))
                if link not in names - {name}:
                    raise Refused(f"{entry['path']} leads to {link}, which is not beside it")
                self.remarks.append(f"{item}: {name} is a link to {link}")
            else:
                beside[name] = path
            self.add(item, name, path, "git-blob-sha1", entry["id"], f"{GITLAB}/alpine/aports/-/blob/{ref}/{area}/{origin}/{name}", entry["mode"], link)
        if "APKBUILD" not in beside:
            raise Refused(f"no APKBUILD for {origin} at {ref}")
        text = beside["APKBUILD"].read_bytes().decode("utf-8")
        if version and not re.search(rf"^pkgver={re.escape(version)}$", text, re.M):
            raise Refused(f"{origin} at {ref} is not version {version}, but {re.findall(r'^pkgver=.*', text, re.M)}")
        if missing := install_scripts(text, names):
            raise Refused(f"{origin} installs {', '.join(missing)}, which is not there")
        for checksum, name in sums(text):
            if name in beside:
                if digest("sha512", beside[name].read_bytes()) != checksum:
                    raise Refused(f"{name} of {origin} differs from its recipe")
                continue
            urls = [f"{DISTFILES}/{folder}/{urllib.parse.quote(name)}" for folder in (f"v{release or self.release}", "edge")]
            if upstream := UPSTREAM.get((name, checksum)):
                urls.append(upstream)
            path, url = self.net.verified(urls, "sha512", checksum)
            if url == upstream:
                self.remarks.append(f"{item}: {name} is from the address of its recipe, because Alpine's distfiles did not have it")
            self.add(item, name, path, "sha512", checksum, url)
            if not item.startswith("build/"):
                found.update(notices(path, origin))
        self.recipes[origin, ref] = item
        if item.startswith("build/"):
            return {}   # it is not in the image, and the archive has its notices with the rest
        self.needs.append((item, release or self.release, build_inputs(text)))
        for name, path in beside.items():
            if NOTICE.fullmatch(name):
                found.setdefault(name, path.read_bytes())
        if not found:
            terms, people = stated("APKBUILD", beside["APKBUILD"].read_bytes())
            self.stated.append((item, terms, "APKBUILD", f"git-blob-sha1:{digest('git', beside['APKBUILD'].read_bytes())}", people))
        return found

    def build_recipe(self, item: str, origin: str, commit: str, release: str) -> None:
        self.recipe(item, origin, commit, release=release)

    def build_recipes(self) -> None:
        """What the recipes of the image are built with: for each input which recipe it is, and that recipe, if it is not there already."""
        for release in sorted({release for _, release, _ in self.needs}):
            index = self.index(release)
            basics = ["abuild", *index["*"]]   # they are there for every recipe, and none names them
            for recipe, names in [(f"*/{release}", basics), *((recipe, names) for recipe, own, names in self.needs if own == release)]:
                for name in names:
                    if name not in index:
                        self.problems.append(f"{recipe} is built with {name}, which Alpine {release} does not have")
                        continue
                    origin, commit, _ = index[name]
                    if (origin, commit) not in self.recipes:
                        item = self.recipes[origin, commit] = f"build/{release}/{safe(origin)}"
                        self.attempt(item, self.build_recipe, item, origin, commit, release)
                    self.inputs.append((recipe, name, self.recipes[origin, commit]))

    def older_gcc(self, item: str, version: str, release: str) -> dict[str, bytes]:
        _, commit, newest = self.index(release)["gcc"]
        self.remarks.append(f"{item}: recipe of {newest}, the newest of Alpine {release}, commit {commit}")
        return self.recipe(item, "gcc", commit, version, release)

    def gnu_gcc(self, item: str, version: str) -> dict[str, bytes]:
        base, name = f"https://ftp.gnu.org/gnu/gcc/gcc-{version}", f"gcc-{version}.tar.xz"
        path, url = self.net.verified([f"{base}/{name}"], "sha512", GNU_SHA512[version])
        self.add(item, name, path, "sha512", GNU_SHA512[version], url)
        signature = self.net.read(f"{base}/{name}.sig", 100_000)
        checksum = digest("sha256", signature)
        target = self.net.cache / f"sha256-{checksum}"
        target.write_bytes(signature)
        self.add(item, f"{name}.sig", target, "sha256", checksum, f"{base}/{name}.sig")
        self.remarks.append(f"{item}: the checksum is the one in this script, of the file whose signature was checked")
        return notices(path)

    def python(self, name: str, version: str) -> None:
        """The source archive of a Python package, and of every Rust library that its lock file names."""
        facts = json.loads(self.net.read(f"https://pypi.org/pypi/{urllib.parse.quote(safe(name))}/{safe(version)}/json", 20_000_000))
        source = next((item for item in facts["urls"] if item["packagetype"] == "sdist"), None)
        if source is None:
            raise Refused(f"{name} {version} has no source archive")
        path, url = self.net.verified([source["url"]], "sha256", source["digests"]["sha256"])
        self.add(f"python/{name}", safe(source["filename"]), path, "sha256", source["digests"]["sha256"], url)
        if name.replace("-", "_") not in CRATES:
            return
        locks = [read() for inner, _, read in files_of(path) if inner.split("/")[-1] == "Cargo.lock"]
        if not locks:
            raise Refused(f"{name} {version} has no Cargo.lock")
        for lock in locks:
            for crate in tomllib.loads(lock.decode("utf-8"))["package"]:
                if "source" not in crate:
                    continue   # a part of the package itself
                key = f"{safe(crate['name'])}-{safe(crate['version'])}"
                if f"rust/{key}" in self.notices:
                    continue
                try:
                    if not crate["source"].startswith("registry+https://github.com/rust-lang/crates.io-index"):
                        raise Refused(f"it is from {crate['source']}")
                    file, address = self.net.verified([f"https://static.crates.io/crates/{crate['name']}/{key}.crate"], "sha256", crate["checksum"])
                except Refused as error:
                    self.problems.append(f"rust/{key}: {error}")
                    continue
                self.add(f"rust/{key}", f"{key}.crate", file, "sha256", crate["checksum"], address)
                self.notices[f"rust/{key}"] = notices(file)
                if not self.notices[f"rust/{key}"]:
                    manifest = next(read() for inner, _, read in files_of(file) if inner == "Cargo.toml")
                    terms, people = stated("Cargo.toml", manifest)
                    self.stated.append((f"rust/{key}", terms, "Cargo.toml", f"sha256:{digest('sha256', manifest)}", people))

    def cpython(self, address: str, checksum: str) -> None:
        path, url = self.net.verified([address], "sha256", checksum)
        self.add("cpython", safe(address.rsplit("/", 1)[1]), path, "sha256", checksum, url)

    def attempt(self, item: str, work, *arguments) -> None:
        print(f"{item} ...", end=" ", flush=True)
        before = len(self.problems)
        try:
            found = work(*arguments)
            if found is not None:
                self.notices[item] = found
                print(f"{len(found)} notices", end=" ")
        except (Refused, ValueError, KeyError, TypeError, tarfile.TarError, zipfile.BadZipFile, EOFError) as error:
            self.problems.append(f"{item}: {error}")
        print("INCOMPLETE" if len(self.problems) > before else "ok", f"({self.net.total / 1e6:.0f} MB)", flush=True)

    def report(self) -> list[str]:
        files = {entry[2] for entry in self.sources}
        building = {entry[0] for entry in self.sources if entry[6] == "build"}
        return [f"downloaded now: {self.net.total} bytes", f"source files: {len(files)}, {sum(path.stat().st_size for path in files)} bytes",
                f"build inputs: {len({item for _, _, item in self.inputs})} recipes, {len(building)} of them only for that",
                f"items with notices: {sum(map(bool, self.notices.values()))}", f"no notice in the source: {', '.join(sorted(row[0] for row in self.stated)) or 'none'}",
                *self.remarks, *(f"INCOMPLETE {problem}" for problem in self.problems)]

    def write(self, output: Path) -> None:
        fresh = output / ".new"
        if fresh.exists():
            shutil.rmtree(fresh)
        for item, found in self.notices.items():
            for name, data in found.items():
                (fresh / item).mkdir(parents=True, exist_ok=True)
                (fresh / item / name).write_bytes(data)
        rows = [(item, name, str(path.stat().st_size), f"{algorithm}:{checksum}", url, mode, link, part)
                for item, name, path, algorithm, checksum, url, part, mode, link in self.sources]
        for name, columns, lines in (("sources.tsv", COLUMNS, rows), ("build-inputs.tsv", INPUT_COLUMNS, set(self.inputs)), ("stated.tsv", STATED_COLUMNS, self.stated)):
            (fresh / name).write_text("\n".join(("\t".join(columns), *sorted("\t".join(line) for line in lines))) + "\n", "utf-8", newline="\n")
        (self.net.cache / "report.txt").write_text("\n".join(self.report()) + "\n", "utf-8", newline="\n")
        self.bundle([*((name, fresh / name, "100644", "") for name in LISTS),
                     *sorted((f"{entry[0]}/{entry[1]}", entry[2], entry[7], entry[8]) for entry in self.sources)])
        for part in WRITTEN:
            old = output / part
            if old.is_dir():
                shutil.rmtree(old)
            (fresh / part).replace(old)
        fresh.rmdir()

    def bundle(self, entries: list[tuple[str, Path, str, str]]) -> None:
        """The same sources always make the same archives: nothing of this computer and no time is in them. A file is never divided."""
        parts, full = [[]], 0
        for entry in entries:
            size = entry[1].stat().st_size + 10_240   # more than its header and what fills up its last block
            if full + size > ARCHIVE_LIMIT:
                parts.append([])
                full = 0
            full += size
            parts[-1].append(entry)
        for old in self.net.cache.glob(ARCHIVE.format("[0-9]*")):
            old.unlink()
        for number, part in enumerate(parts, 1):
            with tarfile.open(self.net.cache / ARCHIVE.format(number), "w") as archive:
                for name, path, mode, link in part:
                    member = tarfile.TarInfo(name)
                    if link:
                        member.type, member.linkname, member.mode = tarfile.SYMTYPE, link, 0o777
                        archive.addfile(member)
                        continue
                    member.size, member.mode = path.stat().st_size, int(mode[3:], 8)
                    with path.open("rb") as content:
                        archive.addfile(member, content)


# ── Checking what was collected ──────────────────────────────────────────────

def table(data: bytes) -> list[dict[str, str]]:
    head, *lines = data.decode("utf-8").splitlines()
    return [dict(zip(head.split("\t"), line.split("\t"), strict=True)) for line in lines]


def check_files(members: dict, rows: list[dict[str, str]], problems: list[str]) -> dict[str, str]:
    """The archives have exactly what the list says, each file with its checksum and each link with its target. Returns the recipes."""
    recipes, listed = {}, {f"{row['item']}/{row['name']}": row for row in rows}
    problems += [f"not in the archives: {name}" for name in sorted(listed.keys() - members.keys())]
    problems += [f"not in the list: {name}" for name in sorted(members.keys() - listed.keys())]
    for name in sorted(listed.keys() & members.keys()):
        row, (bundle, member), folder = listed[name], members[name], name.rpartition("/")[0]
        algorithm, _, checksum = row["checksum"].partition(":")
        if row["mode"] == "120000":
            target = row["link"]
            if not member.issym() or member.linkname != target or digest("git", target.encode()) != checksum or f"{folder}/{target}" not in members:
                problems.append(f"another link: {name}")
            continue
        state = hashlib.sha1(b"blob %d\0" % member.size, usedforsecurity=False) if algorithm == "git-blob-sha1" else hashlib.new(algorithm)
        content = bundle.extractfile(member) if member.isreg() else None
        while content and (block := content.read(1 << 20)):
            state.update(block)
        if not content or state.hexdigest() != checksum or str(member.size) != row["size"] or member.mode != int(row["mode"][3:], 8):
            problems.append(f"another file: {name}")
        elif name.endswith("/APKBUILD"):
            recipes[folder] = bundle.extractfile(member).read().decode("utf-8")
    return recipes


def check_recipes(recipes: dict[str, str], beside: dict[str, dict], inputs: list[dict[str, str]], problems: list[str]) -> None:
    """Every recipe has the files, patches and scripts that it names, and those of the image also what they are built with. All of it is
    read from the recipes themselves once more."""
    known: dict[str, dict[str, str]] = {}
    for row in inputs:
        known.setdefault(row["recipe"], {})[row["input"]] = row["item"]
        if row["item"] not in recipes:
            problems.append(f"{row['recipe']} is built with {row['input']}, and its recipe {row['item']} is not there")
    for item, text in recipes.items():
        problems += [f"{item} installs {script}, which is not there" for script in install_scripts(text, beside[item])]
        try:
            for checksum, name in sums(text):
                if name not in beside[item]:
                    problems.append(f"{item} needs {name}, which is not there")
                elif beside[item][name]["checksum"] != f"sha512:{checksum}" and not beside[item][name]["checksum"].startswith("git-blob-sha1:"):
                    problems.append(f"{item} needs another {name}")
        except Refused as error:
            problems.append(f"{item}: {error}")
        if not item.startswith("build/"):
            problems += [f"{item} is built with {name}, which is not listed" for name in build_inputs(text) if name not in known.get(item, {})]
    if not any(recipe.startswith("*/") and {"abuild", "gcc", "make"} <= names.keys() for recipe, names in known.items()):
        problems.append("the tools that every recipe is built with are not listed")
    needed = {row["item"] for row in inputs}
    problems += [f"nothing needs {item}" for item in sorted(beside) if item.startswith("build/") and item not in needed]


def check_image(facts: list[dict[str, str]], beside: dict[str, dict], problems: list[str]) -> None:
    """The sources are those of exactly the packages in this inventory."""
    wanted = {f"gcc/{version}" for version, _ in LIBGCC} | {"cpython"}
    for row in facts:
        item, copyleft = f"{row['kind']}/{row['name']}", COPYLEFT.search(row["license"])
        if row["kind"] == "alpine":
            commit, origin = re.fullmatch(r"\S+/tree/([0-9a-f]{40}) \((\S+)\)", row["source"]).groups()
            item = f"alpine/{origin}"
            if f"/{commit}/" not in beside.get(item, {}).get("APKBUILD", {}).get("address", ""):
                problems.append(f"{row['name']} {row['version']} is not from the recipe that is here")
        elif row["kind"] == "python":
            if row["name"].replace("-", "_") not in CRATES and not copyleft:
                continue   # its license asks for the notice only, and the image has that
            if not any(f"-{row['version']}." in name for name in beside.get(item, ())):
                problems.append(f"the source of {row['name']} {row['version']} is not there")
        elif row["kind"] == "base":
            item = "cpython"
            if [f"{each['address']} {each['checksum']}" for each in beside.get(item, {}).values()] != [row["source"]]:
                problems.append(f"the source of Python {row['version']} is not there")
        else:
            if copyleft:
                problems.append(f"the license of {row['name']} asks for its source, and nothing here collects that")
            continue
        wanted.add(item)
    here = {item for item in beside if not item.startswith(("build/", "rust/"))}
    problems += [f"not there: {item}" for item in sorted(wanted - here)] + [f"not of this image: {item}" for item in sorted(here - wanted)]


def check_archives(archives: list[Path], inventory: Path | None, licenses: Path | None) -> dict:
    problems, members, opened = [], {}, [tarfile.open(archive) for archive in archives]
    for bundle in opened:
        for member in bundle:
            if member.name in members:
                problems.append(f"twice: {member.name}")
            members[member.name] = (bundle, member)
    if missing := [name for name in LISTS if name not in members]:
        for bundle in opened:
            bundle.close()
        raise SystemExit(f"{', '.join(missing)} is not there: these are other archives, or not all of them.")
    lists = {name: bundle.extractfile(member).read() for name in LISTS for bundle, member in [members.pop(name)]}
    rows, inputs = table(lists["sources.tsv"]), table(lists["build-inputs.tsv"])
    beside: dict[str, dict[str, dict]] = {}
    for row in rows:
        beside.setdefault(row["item"], {})[row["name"]] = row
    recipes = check_files(members, rows, problems)
    check_recipes(recipes, beside, inputs, problems)
    if inventory:
        check_image(table(inventory.read_bytes()), beside, problems)
    if licenses:
        problems += [f"{name} in {licenses} is another one" for name in LISTS if not (licenses / name).is_file() or (licenses / name).read_bytes() != lists[name]]
    about = []
    for bundle, archive in zip(opened, archives):
        bundle.close()
        with archive.open("rb") as content:
            about.append({"name": archive.name, "size": archive.stat().st_size, "sha256": hashlib.file_digest(content, "sha256").hexdigest()})
    links = {f"{row['item']}/{row['name']}": row["link"] for row in rows if row["link"]}
    return {"archives": about, "files": len(rows) - len(links), "links": links, "recipes": len(recipes), "only_for_building": sum(item.startswith("build/") for item in beside),
            "build_inputs": len(inputs), "compared_with_the_image": bool(inventory and licenses), "problems": problems}


def collect(inventory: Path, cache: Path, output: Path) -> int:
    rows = table(inventory.read_bytes())
    release = next(row["version"] for row in rows if row["name"] == "alpine-release")
    collection = Collection(Net(cache), ".".join(release.split(".")[:2]))
    recipes: dict[str, str] = {}
    for row in (row for row in rows if row["kind"] == "alpine"):
        commit, origin = re.fullmatch(r"\S+/tree/([0-9a-f]{40}) \((\S+)\)", row["source"]).groups()
        if recipes.setdefault(origin, commit) != commit:
            raise SystemExit(f"{origin} has two commits")
    for origin, commit in sorted(recipes.items()):
        collection.attempt(f"alpine/{origin}", collection.recipe, f"alpine/{origin}", origin, commit)
    for row in (row for row in rows if row["kind"] == "python" and (row["name"].replace("-", "_") in CRATES or COPYLEFT.search(row["license"]))):
        collection.attempt(f"python/{row['name']}", collection.python, row["name"], row["version"])
    for version, branch in LIBGCC:
        item = f"gcc/{version}"
        collection.attempt(item, *((collection.older_gcc, item, version, branch) if branch else (collection.gnu_gcc, item, version)))
    address, checksum = next(row for row in rows if row["kind"] == "base")["source"].split(" sha256:")
    collection.attempt("cpython", collection.cpython, address, checksum)
    collection.build_recipes()
    print("\n".join(collection.report()))
    if collection.problems:
        print("Nothing was written. Verified files stay in the cache.")
        return 1
    collection.write(output)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inventory", type=Path, nargs="?")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "licenses")
    parser.add_argument("--check", type=Path, nargs="+", metavar="ARCHIVE", help="only check these archives, which are all of one collection")
    parser.add_argument("--inventory", type=Path, dest="of_image", metavar="INVENTORY", help="with --check: the list of the image that they go with")
    parser.add_argument("--licenses", type=Path, help="with --check: the folder of notices that is in that image")
    options = parser.parse_args()
    if options.check:
        result = check_archives(options.check, options.of_image, options.licenses)
        print(json.dumps(result, indent=2))
        return 1 if result["problems"] else 0
    if not options.inventory or not options.cache:
        parser.error("an inventory and --cache are needed")
    mark = options.cache / MARK
    if options.cache.exists() and any(options.cache.iterdir()) and not mark.is_file():
        parser.error(f"{options.cache} has other files")
    options.cache.mkdir(parents=True, exist_ok=True)
    mark.touch()
    return collect(options.inventory, options.cache, options.output)


if __name__ == "__main__":
    sys.exit(main())
