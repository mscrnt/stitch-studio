"""Which Stitch Studio this is.

The build writes identity.json beside the backend, from the file VERSION and the source that it was told. No setting and
nothing under /data can change it. What is missing or unreadable is called unknown, and nothing else depends on it.
"""
import json
import re
from pathlib import Path

PRODUCT = "stitch-studio"
# What another program that talks to this server can rely on. It goes up when something that such a program uses is taken
# away or means something else, and has nothing to do with the version of the app.
API_CONTRACT = 1

_BUILT = Path(__file__).resolve().parents[2] / "identity.json"
_VERSION = re.compile(r"(?:(?:0|[1-9][0-9]*)\.){2}(?:0|[1-9][0-9]*)(?:-(?:dev|alpha|beta|rc)\.[1-9][0-9]*)?")


def _checkout(folder: Path) -> str:
    """The version where the app runs from its source folders instead of an image."""
    if folder.parent.name != "app":
        return ""
    try:
        return (folder.parent.parent / "VERSION").read_text("utf-8").removesuffix("\n")
    except (OSError, UnicodeDecodeError):
        return ""


def read(built: Path = _BUILT) -> dict:
    """version, revision and source. Only a full commit is a revision."""
    try:
        said = json.loads(built.read_text("utf-8"))
        version, revision, source = said["version"], said["revision"], said["source"]
    except FileNotFoundError:
        version, revision, source = _checkout(built.parent), None, "unknown"
    except (OSError, ValueError, KeyError, TypeError):
        version, revision, source = "", None, "unknown"
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        version = "unknown"
    if source != "commit" or not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        revision, source = None, "modified" if source == "modified" else "unknown"
    return {"version": version, "revision": revision, "source": source}


IDENTITY = read()


def get_version():
    """For everybody, also before signing in: a client has to know what it talks to. It says nothing about this installation."""
    return {"product": PRODUCT, **IDENTITY, "api": API_CONTRACT}
