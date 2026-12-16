"""Reading what strangers made: safe JSON, also from files; plain text of their pages, and whether a site refused us."""
import html
import json
import re
import unicodedata

DEEPEST = 100
# A string that does not end goes on to the end of the text, so every character is looked at once.
_JSON_MARKS = re.compile(r'"(?:[^"\\]++|\\.)*+"?|[\[\]{}]', re.S)
BLOCKED = (401, 403, 405, 407, 429, 503)
BLOCK_TITLES = ("robot check", "captcha", "access denied", "access to this page", "are you a human", "just a moment", "attention required",
                "pardon our interruption")
BLOCK_MARKS = (b"validatecaptcha", b"px-captcha", b"captcha-delivery.com", b"cf-chl")


def load_json(source, strict: bool = False):
    """JSON from a stranger. Python's own reader can crash the whole server on thousands of nested lists, so that is ruled out before it starts."""
    source, depth = source.decode("utf-8") if isinstance(source, bytes) else source, 0
    for mark in _JSON_MARKS.finditer(source):
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(mark[0], 0)
        if depth > DEEPEST:
            raise ValueError("Nested too deeply")
    return json.loads(source, strict=strict)


def text(value, limit: int = 200) -> str:
    """Plain text of a value. Markup, control characters and invisible direction marks are left out."""
    for _ in range(3):
        if isinstance(value, list):
            value = value[0] if value else ""
        elif isinstance(value, dict):
            value = value.get("name") or value.get("@value") or value.get("value") or ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return ""
    plain = re.sub(r"<[^<>]{0,1000}>", " ", html.unescape(value[:20_000]))
    plain = "".join(char if unicodedata.category(char)[0] != "C" else " " if char in "\t\r\n" else "" for char in plain)
    return " ".join(plain.split())[:limit].strip()


def stopped(title: str, body: bytes) -> bool:
    """The answer is a check for robots instead of the page."""
    return any(words in title.lower() for words in BLOCK_TITLES) or any(mark in body[:300_000].lower() for mark in BLOCK_MARKS)


def refused(status: int) -> str:
    return "blocked" if status in BLOCKED else "missing" if status in (404, 410) else "unavailable"
