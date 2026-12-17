"""The version of Stitch Studio. The file VERSION is the only place to change it.

    python scripts/version.py check [--new]   # every copy of it is the same; exits 1 if not
    python scripts/version.py sync            # writes the copies after VERSION was changed
    python scripts/version.py source          # what a build of this folder may call its source

A version is X.Y.Z, or X.Y.Z-dev.N, -alpha.N, -beta.N or -rc.N before that. Copies are in the package file and lock file of
the frontend and in the Dockerfile. The versions of the database, of exports and backups and of the API are something else.

--new also refuses a version whose tag already belongs to another commit: one name never stands for two things.

"source" prints the commit only if nothing differs from it, also no file that Git ignores and .dockerignore lets into a build. Otherwise it prints "modified", and "unknown" where Git cannot say:

    docker build --build-arg SOURCE_REVISION=$(python scripts/version.py source) -t stitch-studio:local .
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = "VERSION"
VERSION = re.compile(r"(?:(?:0|[1-9][0-9]*)\.){2}(?:0|[1-9][0-9]*)(?:-(?:dev|alpha|beta|rc)\.[1-9][0-9]*)?")
COMMIT = re.compile(r"[0-9a-f]{40}")
PACKAGE = '"name": "knitting-library",\n{0}"version": "'   # the name is that of the project this one is based on
# file: what stands before each copy in it
COPIES = {
    "app/frontend/package.json": ["{\n  " + PACKAGE.format("  ")],
    "app/frontend/package-lock.json": ["{\n  " + PACKAGE.format("  "), '"packages": {\n    "": {\n      ' + PACKAGE.format("      ")],
    "Dockerfile": ["\nARG PRODUCT_VERSION="],
}


def kind_of(version: str) -> str:
    return "prerelease" if "-" in version else "final"


def stated(read) -> str:
    """The version in VERSION: one line and nothing else."""
    text = read(FILE).decode("utf-8", "replace")
    if not text.endswith("\n") or not VERSION.fullmatch(text[:-1]):
        raise ValueError(f"{FILE} has {text[:80]!r}, which is not one version like 0.2.0 or 0.2.0-rc.1 and a line break")
    return text[:-1]


def copies(text: str, before: str) -> list[tuple[int, int]]:
    """Where the versions are that stand after this text."""
    return [(found.end(), re.compile(r'[^"\s]*').match(text, found.end()).end()) for found in re.finditer(re.escape(before), text)]


def problems_of(read) -> list[str]:
    """`read` gives the bytes of a file, from this folder or from any commit."""
    try:
        version = stated(read)
    except (ValueError, OSError) as problem:
        return [str(problem)]
    problems = []
    for name, places in COPIES.items():
        text = read(name).decode("utf-8")
        for before in places:
            found = [text[start:end] for start, end in copies(text, before)]
            if found != [version]:
                problems.append(f"{name} says {', '.join(found) or 'nothing'}, and {FILE} says {version}")
    return problems


def sync(root: Path) -> list[str]:
    version, changed = stated(lambda name: (root / name).read_bytes()), {}
    for name, places in COPIES.items():
        text = old = (root / name).read_bytes().decode("utf-8")
        for before in places:
            found = copies(text, before)
            if len(found) != 1:
                raise SystemExit(f"{name} has {len(found)} places for the version where one was expected. Nothing was changed.")
            text = text[:found[0][0]] + version + text[found[0][1]:]
        if text != old:
            changed[name] = text
    for name, text in changed.items():
        (root / name).write_bytes(text.encode("utf-8"))
    return list(changed)


def ask_git(root: Path, *question) -> str | None:
    """Only asks. None: there is no Git here, or it has no answer."""
    try:
        done = subprocess.run(["git", "-C", str(root), *question], capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def admitted(rules: str):
    """Says of a path whether Docker sends it to a build with this .dockerignore: the last line that fits it or a folder above it decides."""
    patterns = []
    for line in rules.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            left_out, line = not line.startswith("!"), line.removeprefix("!").strip().strip("/")
            if re.search(r"[\[\]\\]|\*\*[^/]|[^/]\*\*|(?:^|/)\.{1,2}(?:/|$)", line):
                raise ValueError(f".dockerignore has {line!r}, which this script does not understand")
            wanted = re.escape(line).replace(r"\*\*/", "(?:.*/)?").replace(r"/\*\*", "/.*").replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
            patterns.append((left_out, re.compile(wanted + "(?:/.*)?", re.S)))

    def sent(path: str) -> bool:
        return not next((left_out for left_out, pattern in reversed(patterns) if pattern.fullmatch(path)), False)
    return sent


def source(root: Path) -> str:
    top = ask_git(root, "rev-parse", "--show-toplevel")
    if top is None or Path(top).resolve() != root.resolve():
        return "unknown"
    commit, changed = ask_git(root, "rev-parse", "HEAD"), ask_git(root, "status", "--porcelain", "--untracked-files=all")
    # A file that Git ignores can still go into a build, and only .dockerignore knows.
    ignored = ask_git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard")
    if changed is None or ignored is None or not COMMIT.fullmatch(commit or ""):
        return "unknown"
    try:
        sent = admitted((root / ".dockerignore").read_text("utf-8"))
    except (OSError, ValueError) as problem:
        print(f"Nobody can say what goes into a build: {problem}", file=sys.stderr)
        return "unknown"
    return "modified" if changed or any(map(sent, filter(None, ignored.split("\0")))) else commit


def reused(root: Path, version: str) -> list[str]:
    named = ask_git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/v{version}^{{commit}}")
    if named and named != ask_git(root, "rev-parse", "HEAD"):
        return [f"{version} is already the name of commit {named}. Change {FILE} and run: python scripts/version.py sync"]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("check", "sync", "source"))
    parser.add_argument("--new", action="store_true")
    options = parser.parse_args()

    def read(name):
        return (ROOT / name).read_bytes()

    if options.what == "source":
        print(source(ROOT))
        return 0
    if options.what == "sync":
        print("Changed: " + (", ".join(sync(ROOT)) or "nothing"), file=sys.stderr)
    problems = problems_of(read)
    if options.new and not problems:
        problems = reused(ROOT, stated(read))
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(stated(read))
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
