"""Gives an image that was built, tested and published for a commit the name of its version. It builds nothing and changes no bytes.

    python scripts/release.py --version 0.1.0-rc.1 --commit COMMIT --digest sha256:DIGEST --kind prerelease|final [--publish]

Only .github/workflows/release.yml runs this with --publish, and only when somebody starts it. Without --publish it only looks.
It refuses unless all of this is true:

    - the kind fits the version: X.Y.Z is final, and everything with a suffix is a prerelease
    - the commit is on main, and all its files say this version (scripts/version.py)
    - the run of .github/workflows/image.yml that built the image has succeeded
    - the release of that commit is public, has all sources, lists and checks, and every file has its checksum
    - the checks passed for this commit and this version
    - the registry has exactly this image under this digest and under its commit, and it names the commit and the version
    - the version is not the name of anything else yet, as a Git tag, as a container tag, as a release or as the draft of one

Then it makes the Git tag vVERSION, the container tag VERSION with the same manifest, and the release, and looks at all names again before
each step. A name is never moved. Run again with the same values, it adds what is missing and leaves the rest. A draft is gone on with only
if it is the one that this script began for the same image. Anything else is left as it is, for a person to look at. An answer that does
not come counts as a refusal. GitHub shows drafts only to a token that may write, so without one they are not looked at.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import version as versions

REPOSITORY = "mscrnt/stitch-studio"
WORKFLOW = ".github/workflows/image.yml"
FILES = {"SHA256SUMS", "build-inputs.tsv", "checks.json", "image.json", "inventory.tsv", "notices.tar.gz", "sources.tsv", "stated.tsv"}
SOURCES = re.compile(r"corresponding-source-[0-9]+\.tar")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
MANIFESTS = "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json"
RECORD = "release.json"


class Refused(Exception):
    pass


def need(condition, problem: str) -> None:
    if not condition:
        raise Refused(problem)


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Files are on other servers, which must not get our token. What changes something is never sent anywhere else."""

    def redirect_request(self, request, *args):
        if request.get_method() != "GET":
            return None
        new = super().redirect_request(request, *args)
        if new and urllib.parse.urlsplit(new.full_url)[:2] != urllib.parse.urlsplit(request.full_url)[:2]:
            for name in [name for name in new.headers if name.lower() == "authorization"]:
                del new.headers[name]
        return new


class Web:
    """Asks GitHub and the registry. "Not there" is an answer. No answer is not."""

    def __init__(self, token: str, actor: str, github="https://api.github.com", uploads="https://uploads.github.com", registry="https://ghcr.io", wait=time.sleep):
        self.token, self.actor, self.github_at, self.uploads_at, self.registry_at, self.wait = token, actor, github, uploads, registry, wait
        self.opener, self.pulling = urllib.request.build_opener(_Redirect), {}

    def call(self, method: str, url: str, headers: dict, body: bytes | None = None) -> tuple[int, bytes]:
        where = f"{method} {url.split('?')[0]}"
        for turn in range(3 if method == "GET" else 1):   # what changes something is never sent twice
            if turn:
                self.wait(5)
            try:
                with self.opener.open(urllib.request.Request(url, body, headers, method=method), timeout=60) as answer:
                    return answer.status, answer.read()
            except urllib.error.HTTPError as error:
                if error.code < 500:
                    return error.code, error.read()
                problem = f"{where}: {error.code}"
            except (OSError, ValueError) as error:
                problem = f"{where}: {error}"
        raise Refused(f"No usable answer, so nothing is known: {problem}")

    def headers(self, accept="application/vnd.github+json", **more) -> dict:
        return {"Accept": accept, "Authorization": f"Bearer {self.token}", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "stitch-studio-release", **more}

    def github(self, path: str, method="GET", data=None, accept="application/vnd.github+json"):
        """Parsed JSON, or bytes if another kind was asked for. None: GitHub says that it does not exist. `path` is always inside of our repository."""
        body, more = (None, {}) if data is None else (json.dumps(data).encode(), {"Content-Type": "application/json"})
        status, content = self.call(method, f"{self.github_at}/repos/{REPOSITORY}/{path}", self.headers(accept, **more), body)
        if status == 404 and method == "GET":
            return None
        need(200 <= status < 300, f"GitHub answers {status} to {method} {path}: {content[:300].decode('utf-8', 'replace')}")
        return json.loads(content or b"null") if "json" in accept and "raw" not in accept else content

    def upload(self, release: dict, name: str, data: bytes) -> None:
        """GitHub takes files at another address, and says which with each release. Our token goes there only if it is exactly the one that belongs to it."""
        place = f"{self.uploads_at}/repos/{REPOSITORY}/releases/{release['id']}/assets"
        need(release.get("upload_url") in (place, place + "{?name,label}"), f"GitHub wants the files of release {release['id']} at {release.get('upload_url')!r}, not at {place}. Nothing was sent there")
        status, content = self.call("POST", f"{place}?{urllib.parse.urlencode({'name': name})}", self.headers(**{"Content-Type": "application/octet-stream"}), data)
        need(status == 201, f"GitHub answers {status} to the upload of {name}: {content[:300].decode('utf-8', 'replace')}")

    def registry(self, path: str, method="GET", body=None, kind=MANIFESTS) -> bytes | None:
        scope = "pull" if method == "GET" else "pull,push"
        if scope not in self.pulling:
            login = base64.b64encode(f"{self.actor}:{self.token}".encode()).decode()
            status, content = self.call("GET", f"{self.registry_at}/token?service=ghcr.io&scope=repository:{REPOSITORY}:{scope}", {"Authorization": f"Basic {login}"})
            need(status == 200, f"The registry does not let us {scope}: {status}")
            self.pulling[scope] = json.loads(content)["token"]
        headers = {"Authorization": f"Bearer {self.pulling[scope]}", "Accept" if body is None else "Content-Type": kind}
        status, content = self.call(method, f"{self.registry_at}/v2/{REPOSITORY}/{path}", headers, body)
        if status == 404 and method == "GET":
            return None
        need(200 <= status < 300, f"The registry answers {status} to {method} {path}: {content[:300].decode('utf-8', 'replace')}")
        return content


class Release:
    def __init__(self, web: Web, version: str, commit: str, digest: str, kind: str):
        self.web, self.version, self.commit, self.digest, self.kind, self.tag = web, version, commit, digest, kind, f"v{version}"

    # ── What has to be true ──

    def check(self) -> dict:
        """What will be published, if nothing is wrong."""
        need(versions.VERSION.fullmatch(self.version), f"{self.version!r} is not a version like 0.2.0 or 0.2.0-rc.1")
        need(versions.COMMIT.fullmatch(self.commit), f"{self.commit!r} is not a full commit")
        need(DIGEST.fullmatch(self.digest), f"{self.digest!r} is not a digest")
        fitting = versions.kind_of(self.version)
        need(self.kind == fitting, f"{self.version} is a {fitting} version and cannot be published as {self.kind}. "
                                   "The name of a tested image never changes: another kind needs another version, build and test.")
        self.check_commit()
        image = self.check_sources()
        self.check_run(image["run"])
        self.manifest = self.check_image(image["config"])
        self.record = {"version": self.version, "kind": self.kind, "commit": self.commit, "digest": self.digest, "config": image["config"],
                       "pull": f"ghcr.io/{REPOSITORY}@{self.digest}", "sources": f"https://github.com/{REPOSITORY}/releases/tag/image-{self.commit}"}
        return {**self.record, "there_already": self.check_names()}

    def check_commit(self) -> None:
        compared = self.web.github(f"compare/{self.commit}...main")
        need(compared and compared["status"] in ("ahead", "identical") and compared["merge_base_commit"]["sha"] == self.commit, f"{self.commit} is not on main")

        def read(name):
            content = self.web.github(f"contents/{name}?ref={self.commit}", accept="application/vnd.github.raw+json")
            if content is None:
                raise FileNotFoundError(f"{self.commit} has no file {name}")
            return content

        try:
            problems = versions.problems_of(read) or [f"{self.commit} is {found}, not {self.version}" for found in [versions.stated(read)] if found != self.version]
        except FileNotFoundError as problem:
            problems = [str(problem)]
        need(not problems, "; ".join(problems))

    def check_sources(self) -> dict:
        """The release that .github/workflows/image.yml made for the commit. Returns its image.json."""
        name = f"image-{self.commit}"
        release = self.web.github(f"releases/tags/{name}")
        need(release and not release["draft"], f"The sources of this commit are not published: there is no release {name}")
        assets = {item["name"]: item for page in self.pages(f"releases/{release['id']}/assets") for item in page}
        unfinished = sorted(FILES - set(assets)) + [item["name"] for item in assets.values() if item["state"] != "uploaded" or not item["size"]]
        need(not unfinished and any(map(SOURCES.fullmatch, assets)), f"{name} is not complete: {', '.join(unfinished) or 'it has no sources'}")

        def content(file):
            data = self.web.github(f"releases/assets/{assets[file]['id']}", accept="application/octet-stream")
            need(data is not None and sha256(data) == assets[file]["digest"], f"{file} of {name} did not arrive as it was published")
            return data

        listed = dict(reversed(line.split("  ", 1)) for line in content("SHA256SUMS").decode("utf-8").splitlines())
        found = {file: item["digest"].removeprefix("sha256:") for file, item in assets.items() if file not in ("SHA256SUMS", "image.json")}
        need(found == listed, f"{name} has other files than its SHA256SUMS: {', '.join(sorted(file for file in found.keys() | listed.keys() if found.get(file) != listed.get(file)))}")

        image = json.loads(content("image.json"))
        for key, expected in {"version": self.version, "commit": self.commit, "digest": self.digest, "tag": f"sha-{self.commit}", "platform": "linux/amd64",
                              "pull": f"ghcr.io/{REPOSITORY}@{self.digest}"}.items():
            need(image.get(key) == expected, f"image.json of {name} has {key} {image.get(key)!r}, not {expected!r}")
        checks = json.loads(content("checks.json"))
        need(checks.get("result") == "PASS", f"The checks of this image ended with {checks.get('result')!r}")
        identity = checks.get("image", {}).get("found", {}).get("identity")
        need(identity == {"version": self.version, "revision": self.commit, "source": "commit"}, f"The checks were about another image: {identity}")
        return image

    def check_run(self, address: str) -> None:
        found = re.fullmatch(rf"https://github\.com/{re.escape(REPOSITORY)}/actions/runs/([0-9]+)", str(address))
        run = self.web.github(f"actions/runs/{found[1]}") if found else None
        need(run, f"The run that built the image is not there: {address}")
        facts = {"head_sha": self.commit, "head_branch": "main", "status": "completed", "conclusion": "success", "path": WORKFLOW}
        for key, expected in facts.items():
            said = run.get(key) if key != "path" else str(run.get(key)).split("@")[0]
            need(said == expected, f"The run that built the image has {key} {said!r}, not {expected!r}")

    def check_image(self, config: str) -> bytes:
        manifest = self.web.registry(f"manifests/{self.digest}")
        need(manifest is not None, f"The registry does not have {self.digest}")
        need(sha256(manifest) == self.digest, "The registry sent something else than what was asked for")
        named = json.loads(manifest)
        need(named.get("config", {}).get("digest") == config, f"{self.digest} has another configuration than the image that was tested")
        need(self.web.registry(f"manifests/sha-{self.commit}") == manifest, f"The tag sha-{self.commit} leads to another image")
        content = self.web.registry(f"blobs/{config}", kind="*/*")
        need(content is not None and sha256(content) == config, "The configuration of the image is not there")
        about = json.loads(content)
        labels = about.get("config", {}).get("Labels") or {}
        for key, expected in {"version": self.version, "revision": self.commit, "source": f"https://github.com/{REPOSITORY}"}.items():
            said = labels.get(f"org.opencontainers.image.{key}")
            need(said == expected, f"The image says its {key} is {said!r}, not {expected!r}")
        need((about.get("os"), about.get("architecture")) == ("linux", "amd64"), "The image is for another platform")
        return manifest

    # ── Names ──

    def pages(self, path: str):
        for page in range(1, 100):
            items = self.web.github(f"{path}?per_page=100&page={page}")
            need(items is not None, f"GitHub does not have {path}")
            yield items
            if len(items) < 100:
                return

    def git_tag(self) -> str | None:
        """The commit that has this name."""
        found = self.web.github(f"git/ref/tags/{self.tag}")
        for _ in range(5):
            if found is None or found["object"]["type"] != "tag":   # a tag with a message of its own leads to the next object
                return found and found["object"]["sha"]
            found = self.web.github(f"git/tags/{found['object']['sha']}")
        raise Refused(f"The Git tag {self.tag} leads nowhere")

    def drafts(self) -> list[dict]:
        return [item for page in self.pages("releases") for item in page if item["tag_name"] == self.tag and item["draft"]]

    def files(self, release: dict) -> list[dict]:
        return [item for page in self.pages(f"releases/{release['id']}/assets") for item in page]

    def recorded(self, files: list[dict]) -> bytes | None:
        found = [item for item in files if item["name"] == RECORD and item["state"] == "uploaded"]
        return self.web.github(f"releases/assets/{found[0]['id']}", accept="application/octet-stream") if len(found) == 1 else None

    @property
    def record_text(self) -> bytes:
        return json.dumps(self.record, indent=1).encode() + b"\n"

    def check_release(self, release: dict) -> None:
        need(not release["draft"] and release["prerelease"] == (self.kind == "prerelease") and self.recorded(self.files(release)) == self.record_text,
             f"There is already another release {self.tag}. A version is never given to something else")

    @property
    def described(self) -> dict:
        """What this script says about the release when it makes it. The text has the commit and the digest."""
        return {"tag_name": self.tag, "target_commitish": self.commit, "name": f"Stitch Studio {self.version}", "body": self.notes(), "prerelease": self.kind == "prerelease"}

    def check_draft(self, draft: dict) -> list[dict]:
        """It is the one that this script began for this image, and nobody added anything. Returns its files: none, or only the record."""
        plain = lambda value: value.replace("\r\n", "\n").strip() if isinstance(value, str) else value
        # The tag is there before the draft, and then GitHub does not use the target and may say the default branch. The text names the commit in any case.
        others = [key for key, value in self.described.items() if plain(draft.get(key)) != plain(value) and (key, draft.get(key)) != ("target_commitish", "main")]
        files = self.files(draft)
        # GitHub leaves an empty file in the state "starter" when an upload breaks off.
        good = not files or len(files) == 1 and files[0]["name"] == RECORD and (files[0]["state"] == "starter" and not files[0]["size"] or self.recorded(files) == self.record_text)
        need(draft["draft"] and not others and good, f"There is a draft of {self.tag} (release {draft['id']}) that was not begun for this image, or was changed since: "
             f"{', '.join(others) or 'its files'}. It was left as it is. Look at it on GitHub")
        return files

    def check_names(self) -> list[str]:
        """Which of the names are there and already mean this. Nothing is changed here."""
        there = []
        if (tag := self.git_tag()) is not None:
            need(tag == self.commit, f"The Git tag {self.tag} is already there for commit {tag}. A version is never given to something else")
            there.append("git_tag")
        if (manifest := self.web.registry(f"manifests/{self.version}")) is not None:
            need(manifest == self.manifest, f"The container tag {self.version} already leads to {sha256(manifest)}. A version is never given to something else")
            there.append("container_tag")
        if (release := self.web.github(f"releases/tags/{self.tag}")) is not None:
            self.check_release(release)
            there.append("release")
        drafts = [item for item in self.drafts() if not release or item["id"] != release["id"]]   # the list can be a moment behind
        need(len(drafts) + bool(release) < 2, f"There is more than one release or draft of {self.tag}: {', '.join(str(item['id']) for item in drafts)}. Nobody can say which is meant, so all were left as they are")
        if drafts:
            need(there == ["git_tag", "container_tag"], f"There is a draft of {self.tag} (release {drafts[0]['id']}), but this script makes both tags first. It was left as it is")
            self.check_draft(drafts[0])
            there.append("draft")
        return there

    # ── Publishing ──

    def publish(self) -> dict:
        there = self.check()["there_already"]
        if "git_tag" not in there:   # GitHub makes it or says that it exists, and cannot do both
            status, content = self.web.call("POST", f"{self.web.github_at}/repos/{REPOSITORY}/git/refs", self.web.headers(**{"Content-Type": "application/json"}),
                                            json.dumps({"ref": f"refs/tags/{self.tag}", "sha": self.commit}).encode())
            need(status in (201, 422), f"GitHub does not make the tag {self.tag}: {status} {content[:300].decode('utf-8', 'replace')}")
            need(self.git_tag() == self.commit, f"The Git tag {self.tag} does not lead to {self.commit}")
        if "container_tag" not in self.check_names():
            self.web.registry(f"manifests/{self.version}", "PUT", self.manifest, json.loads(self.manifest)["mediaType"])
        need(self.web.registry(f"manifests/{self.version}") == self.manifest, f"The container tag {self.version} does not lead to the tested image")
        if "release" not in self.check_names():
            self.publish_release(begun="git_tag" in there)
        self.check_release(self.web.github(f"releases/tags/{self.tag}") or {"draft": True})
        return {**self.record, "there_already": there}

    def patiently(self, look, turns=5):
        """GitHub's lists can be a moment behind."""
        for turn in range(turns):
            if turn:
                self.web.wait(3)
            if found := look():
                return found
        return None

    def publish_release(self, begun: bool) -> None:
        there = self.patiently(lambda: [name for name in self.check_names() if name in ("draft", "release")], 5 if begun else 1)   # somebody was here before
        if there == ["release"]:
            return
        draft = self.drafts()[0] if there else self.web.github("releases", "POST", {**self.described, "draft": True})
        number = draft["id"]

        def look() -> tuple[dict, list[dict]]:
            """The draft as it is now, asked for by its number."""
            now = self.web.github(f"releases/{number}")
            need(now, f"The draft of {self.tag} (release {number}) is gone")
            return now, self.check_draft(now)

        draft, files = look()
        if files and files[0]["state"] == "starter":
            self.web.github(f"releases/assets/{files[0]['id']}", "DELETE")   # the empty rest of our own upload
            files = []
        if not files:
            self.web.upload(draft, RECORD, self.record_text)
        need(self.patiently(lambda: (files := look()[1]) and files[0]["state"] == "uploaded"), f"{RECORD} did not arrive in release {number}")
        need(self.patiently(lambda: self.check_names()[-1:] == ["draft"]), f"GitHub does not list the draft of {self.tag} (release {number})")   # no second one, and both tags are still right
        look()
        # GitHub takes the tag away from a release that is changed without naming it.
        self.web.github(f"releases/{number}", "PATCH", {"tag_name": self.tag, "draft": False, "prerelease": self.kind == "prerelease", "make_latest": "true" if self.kind == "final" else "false"})

    def notes(self) -> str:
        first = "" if self.kind == "final" else "**For trying it out. This is not a finished release.**\n\n"
        return (f"{first}`{self.record['pull']}`\n\nThis is the image that was built and tested for commit {self.commit}. It was not built again.\n"
                f"Its sources, notices, contents and checks are in [image-{self.commit[:12]}]({self.record['sources']}). What changed is in CHANGELOG.md.\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--version", "--commit", "--digest"):
        parser.add_argument(name, required=True)
    parser.add_argument("--kind", choices=("prerelease", "final"), required=True)
    parser.add_argument("--publish", action="store_true")
    options = parser.parse_args()
    release = Release(Web(os.environ["GH_TOKEN"], os.environ["GITHUB_ACTOR"]), options.version, options.commit, options.digest, options.kind)
    try:
        done = release.publish() if options.publish else release.check()
    except Refused as problem:
        print(f"::error::{problem}" if os.environ.get("GITHUB_ACTIONS") else f"Refused: {problem}", file=sys.stderr)
        return 1
    print(json.dumps({"published": options.publish, **done}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
