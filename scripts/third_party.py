"""Collects the notices and the sources of the software inside the image.

    python scripts/third_party.py INVENTORY --cache DIR [--output licenses]
    python scripts/third_party.py --check DIR/corresponding-source.tar

INVENTORY is /licenses/inventory.tsv of the image: build it, run this, and build it again, so that the notices are in it.
When Alpine's versions have moved in between, scripts/check_package.py says so, and this has to run again. Every file comes from one of the HOSTS, over HTTPS, without
sign-in, one at a time, and is accepted only with the checksum that its distributor recorded. Nothing that was
downloaded is run or unpacked to disk: build recipes are read as text, archives in memory. The cache is a folder of its
own outside the repository. It keeps verified files, so that another run only asks for the rest, and gets report.txt and
corresponding-source.tar, the sources that go with the image if it is passed on. In the output only alpine, gcc, rust and
sources.tsv are replaced, and only when every item is complete.

A recipe is its whole folder in Git, or it is incomplete. A link in it is kept as a link: its target is text that is
verified like any other file, and nothing follows it. --check compares the archive with the list inside it, again
without unpacking it.
"""
import argparse
import hashlib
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

HOSTS = {"gitlab.alpinelinux.org", "distfiles.alpinelinux.org", "pypi.org", "files.pythonhosted.org", "static.crates.io", "ftp.gnu.org", "www.python.org"}
GITLAB = "https://gitlab.alpinelinux.org"
PROJECT = f"{GITLAB}/api/v4/projects/alpine%2Faports/repository"
DISTFILES = "https://distfiles.alpinelinux.org/distfiles"
MARK, ARCHIVE = "stitch-studio-third-party-cache", "corresponding-source.tar"
# Of sources.tsv. `mode` is the one in Git, 120000 for a link, and `link` is where that leads. `in_archive`: goes with the image.
COLUMNS = ("item", "name", "size", "checksum", "address", "mode", "link", "in_archive")
FILE_LIMIT, TOTAL_LIMIT, TIME_LIMIT, NOTICE_LIMIT = 300_000_000, 2_000_000_000, 3600, 1_000_000
SAFE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._+@-]*")
NOTICE = re.compile(r"(?i)(un)?(licen[cs]e|copying|copyright|notice|authors)\d*([-_.].*)?")
# Where a source keeps its terms under another name or in another folder.
ELSEWHERE = {
    "freetype": r"docs/(FTL|GPLv2)\.TXT", "libjpeg-turbo": r"README\.ijg", "nss": r"nss/(COPYING|trademarks\.txt)", "nspr": r"nspr/LICENSE",
    "util-linux": r"(Documentation/licenses/[^/]+|lib[a-z0-9]+/COPYING)", "e2fsprogs": r"lib/(et|uuid)/(COPYING|copyright|NOTICE)[^/]*",
    "krb5": r"(src/)?NOTICE|doc/notice\.rst", "libpng": r"LICENSES/[^/]+", "gettext": r"gettext-runtime/(intl/)?COPYING[^/]*", "busybox": r"archival/libarchive/bz/LICENSE",
}
CRATES = ("bcrypt", "cryptography", "pydantic_core", "watchfiles")   # with Rust compiled into them, and a copy of libgcc_s
COPYLEFT = re.compile(r"\b[AL]?GPL|\bMPL")
# The copies of libgcc_s: GCC version, and the Alpine release that had it. Without a release it is from the GNU project itself.
LIBGCC = (("13.2.1_git20240309", "3.20"), ("14.2.0", "3.21"), ("12.4.0", ""))
# GNU publishes no list of checksums for this one, only a signature. It was good on 2026-12-16 (gpgv, with ftp.gnu.org/gnu/gnu-keyring.gpg),
# from the key D3A9 3CAD 751C 2AF4 F8C7 AD51 6C35 B993 09B5 FA62, which gcc.gnu.org/mirrors.html names for releases.
GNU_SHA512 = {"12.4.0": "5bd29402cad2deb5d9388d0236c7146414d77e5b8d5f1c6c941c7a1f47691c3389f08656d5f6e8e2d6717bf2c81f018d326f632fb468f42925b40bd217fc4853"}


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
                if error.code < 500 or attempt == 2:
                    raise Refused(f"{error.code} for {url}") from None
            except OSError as error:
                if attempt == 2:
                    raise Refused(f"{error} for {url}") from None
            time.sleep(5 * (attempt + 1))

    def verified(self, urls: list[str], algorithm: str, expected: str) -> tuple[Path, str]:
        """The file with this checksum, from the cache or the first address that has it. `git` is the checksum of a Git blob."""
        if not re.fullmatch(r"[0-9a-f]{40,128}", expected):
            raise Refused(f"no usable checksum for {urls[0]}")
        target = self.cache / f"{algorithm}-{expected}"
        origin = self.cache / f"{algorithm}-{expected}.url"
        if target.is_file() and origin.is_file() and digest(algorithm, target.read_bytes()) == expected:
            return target, origin.read_text("utf-8")
        problems = []
        for url in urls:
            try:
                data = self.read(url)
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


def notices(path: Path, extra="") -> dict[str, bytes]:
    found = {}
    for name, size, read in files_of(path):
        if size <= NOTICE_LIMIT and (("/" not in name and NOTICE.fullmatch(name)) or (extra and re.fullmatch(extra, name))):
            flat = name.replace("/", "-")
            if SAFE.fullmatch(flat):
                found[flat] = read()
    return found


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
        self.sources: list[tuple] = []
        self.problems: list[str] = []
        self.remarks: list[str] = []

    def add(self, item: str, name: str, path: Path, algorithm: str, checksum: str, url: str, bundle: bool, mode="100644", link="") -> None:
        self.sources.append((item, name, path, algorithm, checksum, url, bundle, mode, link))

    def recipe(self, item: str, origin: str, ref: str, bundle: bool, version="", release="") -> dict[str, bytes]:
        """One Alpine recipe with everything beside it, its archives, and the notices in them."""
        safe(origin), safe(ref)
        for area in ("main", "community"):
            query = urllib.parse.urlencode({"path": f"{area}/{origin}", "ref": ref, "per_page": 100})
            try:
                listing = json.loads(self.net.read(f"{PROJECT}/tree?{query}", 5_000_000))
            except Refused as error:
                if "404" in str(error):
                    continue
                raise
            if listing:
                break
        else:
            raise Refused(f"no recipe {origin} at {ref}")
        if len(listing) >= 100:
            raise Refused(f"the folder of {origin} may have more entries than the answer")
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
            self.add(item, name, path, "git-blob-sha1", entry["id"], f"{GITLAB}/alpine/aports/-/blob/{ref}/{area}/{origin}/{name}", bundle, entry["mode"], link)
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
            path, url = self.net.verified(urls, "sha512", checksum)
            self.add(item, name, path, "sha512", checksum, url, bundle)
            found.update(notices(path, ELSEWHERE.get(origin, "")))
        for name, path in beside.items():
            if NOTICE.fullmatch(name):
                found.setdefault(name, path.read_bytes())
        return found

    def older_gcc(self, item: str, version: str, release: str) -> dict[str, bytes]:
        query = urllib.parse.urlencode({"path": "main/gcc", "ref_name": f"{release}-stable", "per_page": 1})
        commit = json.loads(self.net.read(f"{PROJECT}/commits?{query}", 1_000_000))[0]["id"]
        self.remarks.append(f"{item}: newest recipe of Alpine {release}, commit {commit}")
        return self.recipe(item, "gcc", commit, True, version, release)

    def gnu_gcc(self, item: str, version: str) -> dict[str, bytes]:
        base, name = f"https://ftp.gnu.org/gnu/gcc/gcc-{version}", f"gcc-{version}.tar.xz"
        path, url = self.net.verified([f"{base}/{name}"], "sha512", GNU_SHA512[version])
        self.add(item, name, path, "sha512", GNU_SHA512[version], url, True)
        signature = self.net.read(f"{base}/{name}.sig", 100_000)
        checksum = digest("sha256", signature)
        target = self.net.cache / f"sha256-{checksum}"
        target.write_bytes(signature)
        self.add(item, f"{name}.sig", target, "sha256", checksum, f"{base}/{name}.sig", True)
        self.remarks.append(f"{item}: the checksum is the one in this script, of the file whose signature was checked")
        return notices(path)

    def crates(self, name: str, version: str) -> None:
        facts = json.loads(self.net.read(f"https://pypi.org/pypi/{urllib.parse.quote(safe(name))}/{safe(version)}/json", 20_000_000))
        source = next((item for item in facts["urls"] if item["packagetype"] == "sdist"), None)
        if source is None:
            raise Refused(f"{name} {version} has no source archive")
        path, url = self.net.verified([source["url"]], "sha256", source["digests"]["sha256"])
        self.add(f"python/{name}", safe(source["filename"]), path, "sha256", source["digests"]["sha256"], url, False)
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
                self.add(f"rust/{key}", f"{key}.crate", file, "sha256", crate["checksum"], address, False)
                self.notices[f"rust/{key}"] = notices(file)

    def cpython(self, address: str, checksum: str) -> None:
        path, url = self.net.verified([address], "sha256", checksum)
        self.add("cpython", safe(address.rsplit("/", 1)[1]), path, "sha256", checksum, url, False)

    def attempt(self, item: str, work, *arguments) -> None:
        print(f"{item} ...", end=" ", flush=True)
        before = len(self.problems)
        try:
            found = work(*arguments)
            if found is not None:
                self.notices[item] = found
                print(f"{len(found)} notices", end=" ")
        except (Refused, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile, EOFError) as error:
            self.problems.append(f"{item}: {error}")
        print("INCOMPLETE" if len(self.problems) > before else "ok", f"({self.net.total / 1e6:.0f} MB)", flush=True)

    def report(self) -> list[str]:
        files = {entry[2] for entry in self.sources}
        without = sorted(item for item, found in self.notices.items() if not found)
        return [f"downloaded now: {self.net.total} bytes", f"source files: {len(files)}, {sum(path.stat().st_size for path in files)} bytes",
                f"items with notices: {len(self.notices) - len(without)}", f"no notice in the source: {', '.join(without) or 'none'}",
                *self.remarks, *(f"INCOMPLETE {problem}" for problem in self.problems)]

    def write(self, output: Path) -> None:
        fresh = output / ".new"
        if fresh.exists():
            shutil.rmtree(fresh)
        for item, found in self.notices.items():
            for name, data in found.items():
                (fresh / item).mkdir(parents=True, exist_ok=True)
                (fresh / item / name).write_bytes(data)
        lines = sorted("\t".join((item, name, str(path.stat().st_size), f"{algorithm}:{checksum}", url, mode, link, "yes" if bundled else "no"))
                       for item, name, path, algorithm, checksum, url, bundled, mode, link in self.sources)
        (fresh / "sources.tsv").write_text("\n".join(("\t".join(COLUMNS), *lines)) + "\n", "utf-8", newline="\n")
        (self.net.cache / "report.txt").write_text("\n".join(self.report()) + "\n", "utf-8", newline="\n")
        # The same sources always make the same archive: nothing of this computer and no time is in it.
        with tarfile.open(self.net.cache / ARCHIVE, "w") as bundle:
            for name, path, mode, link in [("sources.tsv", fresh / "sources.tsv", "100644", ""), *sorted(
                    (f"{entry[0]}/{entry[1]}", entry[2], entry[7], entry[8]) for entry in self.sources if entry[6])]:
                member = tarfile.TarInfo(name)
                if link:
                    member.type, member.linkname, member.mode = tarfile.SYMTYPE, link, 0o777
                    bundle.addfile(member)
                    continue
                member.size, member.mode = path.stat().st_size, int(mode[3:], 8)
                with path.open("rb") as content:
                    bundle.addfile(member, content)
        for part in ("alpine", "gcc", "rust", "sources.tsv"):
            old = output / part
            if old.is_dir():
                shutil.rmtree(old)
            (fresh / part).replace(old)
        fresh.rmdir()


def check_archive(archive: Path) -> dict:
    """The archive has exactly what its own list says, each file with its checksum, each link with its target, and every recipe its scripts."""
    problems, links, total = [], {}, 0
    with tarfile.open(archive) as bundle:
        members = {member.name: member for member in bundle}
        head, *lines = bundle.extractfile(members.pop("sources.tsv")).read().decode("utf-8").splitlines()
        listed = {f"{row['item']}/{row['name']}": row for row in (dict(zip(head.split("\t"), line.split("\t"))) for line in lines) if row["in_archive"] == "yes"}
        problems += [f"not in the archive: {name}" for name in listed.keys() - members.keys()] + [f"not in the list: {name}" for name in members.keys() - listed.keys()]
        for name in sorted(listed.keys() & members.keys()):
            row, member, (folder, _, _) = listed[name], members[name], name.rpartition("/")
            algorithm, _, checksum = row["checksum"].partition(":")
            if row["mode"] == "120000":
                target = row["link"]
                if not member.issym() or member.linkname != target or digest("git", target.encode()) != checksum or f"{folder}/{target}" not in members:
                    problems.append(f"another link: {name}")
                links[name] = target
                continue
            state = hashlib.sha1(b"blob %d\0" % member.size, usedforsecurity=False) if algorithm == "git-blob-sha1" else hashlib.new(algorithm)
            content = bundle.extractfile(member) if member.isreg() else None
            while content and (block := content.read(1 << 20)):
                state.update(block)
            total += member.size
            if not content or state.hexdigest() != checksum or str(member.size) != row["size"] or member.mode != int(row["mode"][3:], 8):
                problems.append(f"another file: {name}")
            if name.endswith("/APKBUILD"):
                beside = {other.rpartition("/")[2] for other in members if other.rpartition("/")[0] == folder}
                problems += [f"{name} installs {script}, which is not there" for script in install_scripts(bundle.extractfile(member).read().decode("utf-8"), beside)]
    with archive.open("rb") as content:
        checksum = hashlib.file_digest(content, "sha256").hexdigest()
    return {"archive": archive.name, "size": archive.stat().st_size, "sha256": checksum, "files": len(listed) - len(links), "bytes": total, "links": links,
            "listed_but_not_in_it": len(lines) - len(listed), "problems": problems}


def collect(inventory: Path, cache: Path, output: Path) -> int:
    rows = [line.split("\t") for line in inventory.read_text("utf-8").splitlines()[1:]]
    release = next(row[2] for row in rows if row[1] == "alpine-release")
    collection = Collection(Net(cache), ".".join(release.split(".")[:2]))
    recipes: dict[str, tuple[str, set]] = {}
    for _, _, _, terms, source, _ in (row for row in rows if row[0] == "alpine"):
        commit, origin = re.fullmatch(r"\S+/tree/([0-9a-f]{40}) \((\S+)\)", source).groups()
        if recipes.setdefault(origin, (commit, set()))[0] != commit:
            raise SystemExit(f"{origin} has two commits")
        recipes[origin][1].add(terms)
    for origin, (commit, terms) in sorted(recipes.items()):
        collection.attempt(f"alpine/{origin}", collection.recipe, f"alpine/{origin}", origin, commit, any(map(COPYLEFT.search, terms)))
    for _, name, version, *_ in (row for row in rows if row[0] == "python" and row[1].replace("-", "_") in CRATES):
        collection.attempt(f"python/{name}", collection.crates, name, version)
    for version, branch in LIBGCC:
        item = f"gcc/{version}"
        collection.attempt(item, *((collection.older_gcc, item, version, branch) if branch else (collection.gnu_gcc, item, version)))
    address, checksum = next(row for row in rows if row[0] == "base")[4].split(" sha256:")
    collection.attempt("cpython", collection.cpython, address, checksum)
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
    parser.add_argument("--check", type=Path, metavar="ARCHIVE", help="only compare an archive with its own list")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "licenses")
    options = parser.parse_args()
    if options.check:
        result = check_archive(options.check)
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
