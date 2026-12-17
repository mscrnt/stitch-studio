"""What the log files of the server tell an administrator inside the app.

The files are for whoever runs the server. Addresses, errors and old lines in them can name what
belongs to other people: patterns, pictures, labels, search words. So nothing is searched for and
taken out. Instead a line is taken apart, and only what is known to be about the server is put
together again: the route of a request as this app defines it, the server's own sentences, and
of an error its type and the places in the code. For everything else there is a note that it exists.
"""
import re
from collections import deque
from pathlib import Path
from urllib.parse import unquote

from app.core.redaction import redact_credentials

READ_AT_MOST = 20_000   # lines from the end of a file
HIDDEN = "not shown here, because it can name somebody's things"

_HEAD = re.compile(r"((?:\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:\s+|$))?(?:(?:TRACE|DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL):?(?:\s+|$))?)(.*)", re.S)
_REQUEST = re.compile(r"((?:[0-9A-Fa-f.:\[\]]+|testclient:\d+)?) ?- \"([A-Z]+) (.*) HTTP/([\d.]+)\" (\d{3})(?: [A-Z].{0,40})?")
_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
_SIGN_IN = re.compile(r"AUTH_(?:OK|FAIL)\s+ip=[\w.:%\[\]-]+(?: user=.{1,80}?)?(?: reason=[a-z0-9_]+)?")
# What uvicorn says about itself.
_SENTENCES = re.compile("|".join((
    r"(?:Started|Finished) (?:server|parent) process \[\d+\]", r"Waiting for application (?:startup|shutdown)\.", r"Application (?:startup|shutdown) (?:complete|failed\. Exiting)\.",
    r"Uvicorn running on https?://[\w.:\[\]]+ \(Press CTRL\+C to quit\)", r"Shutting down", r"Waiting for (?:connections to close|background tasks to complete)\. \(CTRL\+C to force quit\)",
    r"Cancel \d+ running task\(s\), timeout graceful shutdown exceeded", r"Maximum request limit of \d+ exceeded\. Terminating process\.",
    r"\[Errno \d+\] error while attempting to bind on address \('[\w.:]+', \d+\): [a-z ]+", r"Exception in (?:ASGI application|'lifespan' protocol)", r"ASGI 'lifespan' protocol appears unsupported\.",
    r"ASGI callable returned without (?:starting|completing) response\.", r"Invalid HTTP request received\.", r"Unsupported upgrade request\.", r"Exceeded concurrency limit\.")))
_TRACEBACK = re.compile(r"(?:Exception Group )?Traceback \(most recent call last\):")
_BETWEEN = re.compile(r"(?:During handling of the above exception, another exception occurred|The above exception was the direct cause of the following exception):")
_REPEATED = re.compile(r"\[Previous line repeated \d+ more times?\]")
_CODE = f"(?:/app/|/usr/local/lib/python[0-9.]+/|{re.escape(Path(__file__).resolve().parents[2].as_posix())}/)"
_PLACE = re.compile(rf"File \"(?:{_CODE}[\w./+-]+\.py|<(?:frozen )?[\w.]+>)\", line \d+(?:, in [\w.<>]+)?")
_ERROR = re.compile(r"((?:[A-Za-z_]\w*\.)*[A-Z_]\w*)(:.*| \(.*)?", re.S)


class _Reader:
    def __init__(self, routes):
        self.routes = [(route.path_regex, getattr(route, "path_format", None) or route.path, getattr(route, "methods", None) or ()) for route in routes if hasattr(route, "path_regex")]
        self.known: dict[tuple[str, str], str] = {}
        self.shown: list[str] = []
        self.hidden = 0
        self.depth = None   # inside a traceback: how far its places are indented. -1: not known yet

    def address(self, method: str, target: str) -> str:
        """The route with the names of its parts, in place of what was in them."""
        path, asked, _ = target.partition("?")
        if (method, path) not in self.known:
            name = unquote(path)
            fitting = [(method in methods, form) for regex, form, methods in self.routes if regex.match(name)]
            self.known[method, path] = next((form for right, form in fitting if right), fitting[0][1] if fitting else
                                            "/" if name == "/" else "/api/..." if name.startswith("/api/") else "/...")
        return self.known[method, path] + ("?..." if asked else "")

    def record(self, text: str) -> str | None:
        """What was said in a new line of the log, if it can be shown."""
        if request := _REQUEST.fullmatch(text):
            who, method, target, version, status = request.groups()
            return f'{who} - "{method if method in _METHODS else "..."} {self.address(method, target)} HTTP/{version}" {status}'
        return text if _SENTENCES.fullmatch(text) or _SIGN_IN.fullmatch(text) else None

    def continued(self, line: str) -> str | None:
        """A line of an error report. "" for a line of code, which is in the file that was named before."""
        text = line.lstrip(" |+-")
        indent = len(line) - len(text)
        if _TRACEBACK.fullmatch(text):
            self.depth = -1
            return line[:indent] + text
        if _BETWEEN.fullmatch(text):
            return line[:indent] + text
        if self.depth is None:
            return None
        if _REPEATED.fullmatch(text):
            return line[:indent] + text
        if _PLACE.fullmatch(text):
            self.depth = indent
            return line[:indent] + text
        if self.depth < 0:
            return None
        if indent > self.depth:
            return ""
        error, self.depth = _ERROR.fullmatch(text), None   # the end of it. Whatever follows is a message of several lines
        return line[:indent] + error[1] + (f": ({HIDDEN})" if error[2] else "") if error else None

    def skip(self) -> None:
        if self.hidden:
            self.shown.append(f"  ({self.hidden} {'line' if self.hidden == 1 else 'lines'} {HIDDEN})")
            self.hidden = 0

    def read(self, lines) -> list[str]:
        for line in lines:
            line = redact_credentials(line.rstrip())
            if not line:
                continue
            head, text = _HEAD.fullmatch(line).groups()
            if head:
                self.skip()
                self.depth = None
                said = self.record(text) if text else ""
                self.shown.append((head + (f"({HIDDEN})" if said is None else said)).rstrip())
            elif (said := self.record(line) or self.continued(line)) is None:
                self.hidden += 1
            elif said:
                self.skip()
                self.shown.append(said)
        self.skip()
        return self.shown


def read(path: Path, routes) -> list[str]:
    with open(path, encoding="utf-8", errors="replace") as file:
        return _Reader(routes).read(deque(file, READ_AT_MOST))
