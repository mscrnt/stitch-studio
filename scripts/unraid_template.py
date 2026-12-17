"""Makes the copy of templates/stitch-studio.xml that an Unraid server uses: one exact image, a port and a folder of that server.

    python scripts/unraid_template.py --image ghcr.io/mscrnt/stitch-studio@sha256:DIGEST --port PORT --output my-stitch-studio.xml
                                      [--data FOLDER] [--trusted-proxies ADDRESS] [--taken FILE]
    python scripts/unraid_template.py --check my-stitch-studio.xml

An image is named by its digest, because a tag can lead to another image tomorrow. FILE is what this prints on the server, and
a port in it is refused:

    ss -Htln; docker ps --format "{{.Ports}}"

The copy differs from the template in these values only. --check says so again for a file that is already on the server. Both
only read and write files.
"""
import argparse
import ipaddress
import re
import shlex
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "templates/stitch-studio.xml"
IMAGE = re.compile(r"ghcr\.io/mscrnt/stitch-studio@sha256:[0-9a-f]{64}")
SAFETY = ("--user=99:100", "--read-only", "--tmpfs=/tmp:size=1g,mode=1777,noexec,nosuid,nodev", "--cap-drop=ALL",
          "--security-opt=no-new-privileges:true", "--restart=unless-stopped", "--stop-timeout=20")


def setting(tree, target: str) -> ET.Element:
    return next(config for config in tree.iter("Config") if config.get("Target") == target)


def values(tree) -> dict[str, str]:
    return {"image": tree.findtext("Repository") or "", "port": setting(tree, "8080").text or "", "data": setting(tree, "/data").text or "",
            "trusted_proxies": setting(tree, "TRUSTED_PROXIES").text or ""}


def fill(tree, image: str, port: str, data: str, trusted_proxies: str) -> None:
    tree.find("Repository").text = image
    for target, value in (("8080", port), ("/data", data), ("TRUSTED_PROXIES", trusted_proxies)):
        setting(tree, target).text = value or None


def problems_of(found: dict[str, str], taken=frozenset()) -> list[str]:
    problems = []
    if not IMAGE.fullmatch(found["image"]):
        problems.append(f"{found['image']!r} is not ghcr.io/mscrnt/stitch-studio with a digest")
    if not re.fullmatch(r"[1-9]\d{3,4}", found["port"]) or not 1024 <= int(found["port"]) <= 65535:
        problems.append(f"{found['port']!r} is not a port from 1024 to 65535")
    elif int(found["port"]) in taken:
        problems.append(f"port {found['port']} is taken on the server")
    if not re.fullmatch(r"/mnt/[A-Za-z0-9._-]+/appdata/[A-Za-z0-9._-]+", found["data"]) or ".." in found["data"]:
        problems.append(f"{found['data']!r} is not a folder of its own in appdata")
    for address in filter(None, map(str.strip, found["trusted_proxies"].split(","))):
        try:
            if ipaddress.ip_network(address).num_addresses > 256:
                problems.append(f"{address} trusts too many addresses")
        except ValueError:
            problems.append(f"{address!r} is not an address")
    return problems


def ports_of(listing: str) -> set[int]:
    """What something listens on (the fourth column of ss) and what Docker passes on, which can be a range (0.0.0.0:6881-6889->...)."""
    found = {int(match[1]) for line in listing.splitlines() if line.startswith("LISTEN") and (match := re.search(r":(\d+)$", line.split()[3]))}
    if not found:
        raise SystemExit("There is no listening port in that list. It has to begin with the output of: ss -Htln")
    for first, last in re.findall(r":(\d+)(?:-(\d+))?->", listing):
        found.update(range(int(first), int(last or first) + 1))
    return found


def check(path: Path, taken=frozenset()) -> list[str]:
    """The file is the template of this repository with other values, and nothing else."""
    tree, expected = ET.parse(path), ET.parse(TEMPLATE)
    found = values(tree)
    fill(expected, found["image"], found["port"], found["data"], found["trusted_proxies"])
    problems = problems_of(found, taken)
    if ET.canonicalize(ET.tostring(tree.getroot(), "unicode"), strip_text=True) != ET.canonicalize(ET.tostring(expected.getroot(), "unicode"), strip_text=True):
        problems.append("something else than the image, the port, the folder and the trusted proxies differs from the template")
    if tuple(shlex.split(tree.findtext("ExtraParams") or "")) != SAFETY or tree.findtext("Privileged") != "false" or tree.findtext("Network") != "bridge":
        problems.append("the rights of the container are not the ones that were tested")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", type=Path, metavar="FILE")
    parser.add_argument("--image")
    parser.add_argument("--port")
    parser.add_argument("--data", default="/mnt/user/appdata/stitch-studio")
    parser.add_argument("--trusted-proxies", default="")
    parser.add_argument("--taken", type=Path, metavar="FILE")
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    if not options.check and not (options.image and options.port and options.output):
        parser.error("--image, --port and --output are needed")
    taken = ports_of(options.taken.read_text("utf-8")) if options.taken else frozenset()
    file = options.check or options.output
    if not options.check:
        wanted = {"image": options.image, "port": options.port, "data": options.data, "trusted_proxies": options.trusted_proxies}
        if problems := problems_of(wanted, taken):
            raise SystemExit("\n".join(problems))
        tree = ET.parse(TEMPLATE)
        fill(tree, **wanted)
        file.write_bytes(ET.tostring(tree.getroot(), "utf-8", xml_declaration=True) + b"\n")
    if problems := check(file, taken):
        raise SystemExit("\n".join(problems))
    print(f"{file}: " + ", ".join(f"{key} {value or 'none'}" for key, value in values(ET.parse(file)).items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
