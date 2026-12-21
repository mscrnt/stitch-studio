"""Puts the archive beside this file into the cache of scripts/third_party.py. Temporary, for the release 0.1.0 only.

    python3 -I .github/release-inputs/seed.py --cache DIR

Alpine's distfiles do not have apk-tools-v3.0.14.tar.gz yet, and the address in its recipe refuses GitHub's runners. The
archive here was read from that address. It is accepted only with the name and the recipe's checksum that UPSTREAM in
scripts/third_party.py binds to that address, and the cache keeps that address as where it is from, as if the collector
had read it there. Another file here, or a changed archive, stops this before the cache is touched, and a file that the
cache already has with that checksum stays as it is. The collector checks every file of its cache once more.

Remove this folder, its step in .github/workflows/image.yml and the entry of UPSTREAM once Alpine's distfiles have it.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
import third_party  # noqa: E402

KEPT = {"README.md", "seed.py"}


def seed(cache: Path, inputs: Path = HERE) -> list[str]:
    """What happened to each archive. Nothing is written unless every archive here is the one that its recipe names."""
    wanted = {name: (checksum, url) for (name, checksum), url in third_party.UPSTREAM.items()}
    found = {path.name for path in inputs.iterdir() if path.is_file()} - KEPT
    if found != set(wanted):
        raise SystemExit(f"{inputs} should have {sorted(wanted)}, and has {sorted(found)}")
    archives = {}
    for name, (checksum, url) in wanted.items():
        data = (inputs / name).read_bytes()
        limit = third_party.VERIFIED_LIMITS.get(("sha512", checksum), third_party.FILE_LIMIT)
        if len(data) > limit or third_party.digest("sha512", data) != checksum:
            raise SystemExit(f"{name} here is not the archive that its recipe names")
        archives[name] = data, checksum, url
    mark = cache / third_party.MARK
    if cache.exists() and any(cache.iterdir()) and not mark.is_file():
        raise SystemExit(f"{cache} has other files")
    cache.mkdir(parents=True, exist_ok=True)
    mark.touch()
    said = []
    for name, (data, checksum, url) in archives.items():
        target, origin = cache / f"sha512-{checksum}", cache / f"sha512-{checksum}.url"
        if target.is_file() and origin.is_file() and third_party.digest("sha512", target.read_bytes()) == checksum:
            said.append(f"{name}: the cache has it already, from {origin.read_text('utf-8')}")
            continue
        target.write_bytes(data)
        origin.write_text(url, "utf-8")
        said.append(f"{name}: from {url}")
    return said


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, required=True)
    for line in seed(parser.parse_args().cache):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
