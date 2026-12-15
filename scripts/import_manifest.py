"""Import the pinned upstream source and keep its provenance manifest honest.

    python scripts/import_manifest.py import <upstream checkout>   # first import only; never overwrites
    python scripts/import_manifest.py refresh                      # re-hash local files after editing them
    python scripts/import_manifest.py check [<upstream checkout>]  # verify; exits 1 on any mismatch

The manifest (docs/upstream/import-manifest.json) records, for every imported
file: the upstream path and Git blob ID, the destination, the SHA-256 of the
upstream bytes and of the local bytes, and whether we modified it. `check`
recomputes the Git blob ID of files marked unmodified, so it proves they are
byte-identical to the pinned commit without needing a checkout.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/upstream/import-manifest.json"
REPOSITORY = "https://github.com/ZeetLex/knitting-library"
COMMIT = "86eb5ee58ceaee98a5e48274c916bf1bead776bb"

# Upstream operational documents whose names conflict with ours.
DOCS = {name: f"docs/upstream/{name}" for name in (
    "README.md", "GUIDE.md", "SECURITY.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md")}
# Not imported, with the reason a reviewer needs.
EXCLUDED = {
    "screenshots/": "upstream marketing screenshots; not used by the application",
    "templates/": "upstream Unraid template; ours is ST-007",
    "ca_profile.xml": "upstream Community Applications publisher profile",
    "icon.svg": "upstream product icon; not referenced by the application",
    "tools/": "optional ChatGPT subscription helper and AI benchmarks; AI is out of ST-001 scope",
    ".gitignore": "merged by hand into the existing .gitignore (upstream ignores AGENTS.md and CHANGELOG.md)",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def git(checkout, *args):
    return subprocess.run(["git", "-C", str(checkout), *args], check=True, capture_output=True).stdout


def destination(path):
    if path in DOCS:
        return DOCS[path]
    return f"docs/upstream/{path}" if path.startswith("docs/") else path


def is_excluded(path):
    return any(path == rule or (rule.endswith("/") and path.startswith(rule)) for rule in EXCLUDED)


def upstream_files(checkout):
    """(path, blob id, bytes) from the pinned commit itself, not the working tree."""
    for entry in git(checkout, "ls-tree", "-r", "-z", COMMIT).decode("utf-8").split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            blob = meta.split()[2]
            yield path, blob, git(checkout, "cat-file", "blob", blob)


def write(files):
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    body = {"source": {"repository": REPOSITORY, "commit": COMMIT, "license": "MIT", "license_file": "LICENSE"},
            "excluded": [{"path": path, "reason": reason} for path, reason in EXCLUDED.items()],
            "summary": {"imported": len(files),
                        "modified": sum(entry["status"] == "modified" for entry in files),
                        "removed": sum(entry["status"] == "removed" for entry in files)},
            "files": files}
    MANIFEST.write_bytes((json.dumps(body, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return body["summary"]


def describe(entry):
    path = ROOT / entry["destination"]
    if not path.is_file():
        return {**entry, "local_sha256": None, "status": "removed"}
    local = sha256(path.read_bytes())
    return {**entry, "local_sha256": local,
            "status": "unmodified" if local == entry["source_sha256"] else "modified"}


def do_import(checkout):
    selected = [item for item in upstream_files(checkout) if not is_excluded(item[0])]
    conflicts = [destination(path) for path, _, _ in selected if (ROOT / destination(path)).exists()]
    if conflicts:
        sys.exit("refusing to overwrite existing files: " + ", ".join(conflicts))
    files = []
    for path, blob, data in selected:
        target = ROOT / destination(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        files.append(describe({"source": path, "blob": blob, "destination": destination(path),
                               "source_sha256": sha256(data)}))
    print(write(files))


def do_refresh():
    print(write([describe(entry) for entry in json.loads(MANIFEST.read_text("utf-8"))["files"]]))


def do_check(checkout=None):
    manifest = json.loads(MANIFEST.read_text("utf-8"))
    problems = []
    for entry in manifest["files"]:
        if describe(entry) != entry:
            problems.append(f"{entry['destination']}: changed since the manifest was refreshed")
        elif entry["status"] == "unmodified" and blob_id((ROOT / entry["destination"]).read_bytes()) != entry["blob"]:
            problems.append(f"{entry['destination']}: does not match upstream blob {entry['blob']}")
    if checkout:
        expected = {path: (blob, sha256(data)) for path, blob, data in upstream_files(checkout) if not is_excluded(path)}
        recorded = {entry["source"]: (entry["blob"], entry["source_sha256"]) for entry in manifest["files"]}
        problems += [f"{path}: manifest disagrees with commit {COMMIT}"
                     for path in sorted(expected.keys() | recorded.keys()) if expected.get(path) != recorded.get(path)]
    print("\n".join(problems) or f"OK {manifest['summary']}" + (" against upstream checkout" if checkout else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    command, *arguments = sys.argv[1:] or [""]
    if command == "import" and len(arguments) == 1:
        do_import(arguments[0])
    elif command == "refresh" and not arguments:
        do_refresh()
    elif command == "check" and len(arguments) <= 1:
        sys.exit(do_check(*arguments))
    else:
        sys.exit(__doc__)
