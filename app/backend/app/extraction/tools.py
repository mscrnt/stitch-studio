"""The installed Poppler programs, run with a list of arguments (never a shell), a time limit, a limit on what they may
print, and a way to stop them. They run only inside the extraction process (child.py): they inherit its memory, CPU and
file-size limits and belong to its process group, so stopping that process stops them too. A PDF can contain links;
nothing here follows them."""
import math
import os
import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from app.extraction.manifest import MOST_TOOL_OUTPUT, SECONDS_PER_RUN

_NS = "{http://www.w3.org/1999/xhtml}"
_NOT_XML = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class Stopped(Exception):
    """code: timeout, output_too_large, unreadable_pdf, cancelled."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def run(argv: list[str], stop, deadline: float, most: int | None = None) -> bytes:
    """What the program printed. stop(): True when the extraction was cancelled or its pattern went away."""
    most = most or MOST_TOOL_OUTPUT
    if time.monotonic() > deadline:
        raise Stopped("timeout")
    with tempfile.TemporaryFile() as out:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, close_fds=True,
                                 env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8", "OMP_THREAD_LIMIT": "1"})
        ends = min(deadline, time.monotonic() + SECONDS_PER_RUN)
        try:
            while child.poll() is None:
                if stop():
                    raise Stopped("cancelled")
                if time.monotonic() > ends:
                    raise Stopped("timeout")
                if os.fstat(out.fileno()).st_size > most:
                    raise Stopped("output_too_large")
                time.sleep(0.05)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        if child.returncode != 0:
            raise Stopped("unreadable_pdf")
        if os.fstat(out.fileno()).st_size > most:
            raise Stopped("output_too_large")
        out.seek(0)
        return out.read()


_version: str | None = None


def poppler_version() -> str:
    global _version
    if _version is None:
        try:
            answer = subprocess.run(["pdftotext", "-v"], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
            found = re.search(rb"version\s+([0-9][0-9.]*)", answer.stderr + answer.stdout)
            _version = found.group(1).decode() if found else "unknown"
        except (OSError, subprocess.SubprocessError):
            _version = "unknown"
    return _version


def page_count(path: Path, stop, deadline: float) -> int:
    found = re.search(rb"^Pages:\s+(\d+)\s*$", run(["pdfinfo", str(path)], stop, deadline, 1024 * 1024), re.M)
    if not found:
        raise Stopped("unreadable_pdf")
    return int(found.group(1))


def images_per_page(path: Path, first: int, last: int, stop, deadline: float) -> dict[int, int]:
    """How many pictures each page draws, from pdfimages -list. Drawings made of lines are not counted."""
    found: dict[int, int] = {}
    listing = run(["pdfimages", "-list", "-f", str(first), "-l", str(last), str(path)], stop, deadline)
    for row in listing.decode("utf-8", "replace").splitlines()[2:]:
        parts = row.split()
        if parts and parts[0].isdigit():
            found[int(parts[0])] = found.get(int(parts[0]), 0) + 1
    return found


def words(path: Path, first: int, last: int, stop, deadline: float) -> list[dict]:
    """Pages first..last: width, height and the tool's lines of words, in the tool's order. Boxes in points from the top left
    of the displayed page. A word that reaches beyond the page is clipped to it, and the page says so."""
    data = run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", "-f", str(first), "-l", str(last), str(path), "-"], stop, deadline)
    try:
        root = ET.fromstring(_NOT_XML.sub("�".encode(), data))
    except ET.ParseError:
        raise Stopped("unreadable_pdf")
    pages = []
    for number, page in enumerate(root.iter(f"{_NS}page"), start=first):
        width, height = float(page.get("width")), float(page.get("height"))
        if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
            raise Stopped("unreadable_pdf")
        lines, clipped, index = [], False, 0
        for line in page.iter(f"{_NS}line"):
            found = []
            for word in line.iter(f"{_NS}word"):
                text = (word.text or "").strip()
                if not text:
                    continue
                box = [float(word.get(key)) for key in ("xMin", "yMin", "xMax", "yMax")]
                if not all(math.isfinite(v) for v in box):
                    raise Stopped("unreadable_pdf")
                inside = [min(max(box[0], 0.0), width), min(max(box[1], 0.0), height), min(max(box[2], 0.0), width), min(max(box[3], 0.0), height)]
                inside[2], inside[3] = max(inside[2], inside[0]), max(inside[3], inside[1])
                clipped |= inside != box
                index += 1
                found.append({"id": f"p{number}w{index}", "text": text, "bbox": [round(v, 2) for v in inside]})
            if found:
                lines.append(found)
        pages.append({"number": number, "width": round(width, 2), "height": round(height, 2), "lines": lines, "clipped": clipped})
    if len(pages) != last - first + 1:
        raise Stopped("unreadable_pdf")
    return pages
