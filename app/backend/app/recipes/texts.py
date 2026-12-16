"""The readable text of a pattern, and where it comes from.

Saved text is the pattern's own text: from a text file, pasted, taken from a website,
typed, or made by the optional AI. Extracted text is what a PDF contains besides its
pictures of letters; it is read from the file and never saved as if somebody wrote it.
A scan has neither until somebody types it: there is no text recognition here.
"""
import json
import re
import sqlite3
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from app.core.paths import DATA_DIR
from app.projects import revisions

SUFFIX = {"plain": ".txt", "gfm-v1": ".md", "legacy": ".md"}
ORIGINS = {"original": "original", "website": "website", "manual": "edited"}
MAX_CONTENT = 4_000_000
MAX_PDF_PAGES, SECONDS = 500, 30
# Fonts every PDF reader is expected to have. Those in this image draw them correctly.
STANDARD = re.compile(r"^(Helvetica|Arial(MT|Narrow|-Black)?|Times(-Roman)?|TimesNewRoman(PS)?(MT)?|Courier(New)?(PS)?(MT)?|Symbol(MT)?|ZapfDingbats)"
                      r"([,-].*)?$", re.I)


def saved(conn, recipe_id: str) -> dict | None:
    row = conn.execute("SELECT content_markdown, format_version, provider, language FROM recipe_text_versions WHERE recipe_id=?",
                       (recipe_id,)).fetchone()
    if not row or not row["content_markdown"].strip():
        return None
    return {"content": row["content_markdown"], "format": row["format_version"] if row["format_version"] in SUFFIX else "legacy",
            "origin": ORIGINS.get(row["provider"], "generated"), "language": row["language"], "unreadable": 0}


def extracted(conn, sha256: str) -> dict | None:
    row = conn.execute("SELECT content, unreadable FROM pdf_facts WHERE sha256=? AND state='text'", (sha256,)).fetchone()
    return {"content": row["content"], "format": "plain", "origin": "extracted", "language": "", "unreadable": row["unreadable"]} if row else None


def current(conn, recipe_id: str) -> dict | None:
    """What people read, search and export as the text of this pattern today."""
    row = conn.execute("SELECT pdf_sha256 FROM pattern_search WHERE recipe_id=?", (recipe_id,)).fetchone()
    return saved(conn, recipe_id) or (extracted(conn, row["pdf_sha256"]) if row and row["pdf_sha256"] else None)


def state(conn, recipe_id: str) -> str:
    """original, website, edited, generated or extracted; otherwise pending, failed, or none for a scan."""
    row = conn.execute("""SELECT v.provider, s.pending, f.state FROM recipes r
        LEFT JOIN recipe_text_versions v ON v.recipe_id=r.id AND TRIM(v.content_markdown, ' \n\t')<>''
        LEFT JOIN pattern_search s ON s.recipe_id=r.id LEFT JOIN pdf_facts f ON f.sha256=s.pdf_sha256
        WHERE r.id=?""", (recipe_id,)).fetchone()
    if not row:
        return "none"
    if row["provider"] is not None:
        return ORIGINS.get(row["provider"], "generated")
    return "pending" if row["pending"] else {"text": "extracted", "failed": "failed"}.get(row["state"], "none")


def write(conn, recipe_id: str, content: str, format_version: str, provider: str, username: str, language: str = "", fingerprint: str = "") -> None:
    stamp = revisions.now()
    conn.execute(
        "INSERT INTO recipe_text_versions (recipe_id, content_markdown, status, language, provider, source_fingerprint, generated_by, "
        "created_at, updated_at, format_version) VALUES (?,?,'ready',?,?,?,?,?,?,?) "
        "ON CONFLICT(recipe_id) DO UPDATE SET content_markdown=excluded.content_markdown, status='ready', language=excluded.language, "
        "provider=excluded.provider, source_fingerprint=excluded.source_fingerprint, generated_by=excluded.generated_by, "
        "updated_at=excluded.updated_at, format_version=excluded.format_version",
        (recipe_id, content, language, provider, fingerprint, username, stamp, stamp, format_version))


# ── Text that somebody sends ─────────────────────────────────────────────────

def decode(data: bytes) -> str:
    """Text of a file, with one kind of line end. Raises ValueError for anything that is not UTF-8 text."""
    text = data.decode("utf-8-sig")
    if re.search(r"[\x00-\x08\x0e-\x1f]", text):
        raise ValueError("Not a text file")
    return text.replace("\r\n", "\n").replace("\r", "\n")


# ── Text inside a PDF ────────────────────────────────────────────────────────

def _run(*command: str) -> bytes:
    with tempfile.TemporaryFile() as output:
        subprocess.run(command, stdout=output, stderr=subprocess.DEVNULL, timeout=SECONDS, check=True)
        output.seek(0)
        return output.read(MAX_CONTENT)


def read_pdf(path: Path) -> dict:
    """Pages, text and missing fonts of a PDF. Never raises for a bad file."""
    facts = {"state": "failed", "pages": 0, "content": "", "unreadable": 0, "fonts": []}
    try:
        facts["pages"] = int(re.search(rb"^Pages:\s+(\d+)", _run("pdfinfo", str(path)), re.M)[1])
        raw = _run("pdftotext", "-enc", "UTF-8", "-eol", "unix", "-l", str(MAX_PDF_PAGES), str(path), "-").decode("utf-8", "replace")
        kept = []
        for char in raw.replace("\f", "\n\n"):
            kind = unicodedata.category(char)
            if char in "\n\t" or kind[0] != "C" or kind == "Cf":
                kept.append(char)
            elif kind == "Co":   # a letter only this PDF's own font knows
                kept.append("�")
        content = re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip()
        if any(char.isalnum() for char in content):
            facts.update(state="text", content=content + "\n", unreadable=content.count("�"))
        else:
            facts["state"] = "none"
        for line in _run("pdffonts", "-l", str(MAX_PDF_PAGES), str(path)).decode("utf-8", "replace").splitlines()[2:]:
            if re.search(r"\sno +(?:yes|no) +(?:yes|no) ", line):   # the columns: emb sub uni object
                facts["fonts"].append(re.sub(r"^[A-Z]{6}\+", "", line[:36].strip())[:100])
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        pass
    facts["fonts"] = sorted(set(facts["fonts"]))[:50]
    return facts


def remember_pdf(conn, sha256: str, facts: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO pdf_facts VALUES (?,?,?,?,?,?,?)", (
        sha256, facts["state"], facts["pages"], facts["content"], facts["unreadable"], json.dumps(facts["fonts"]), revisions.now()))


def missing_fonts(conn, sha256: str) -> list[str]:
    """Fonts the PDF expects the reader to have and this server does not, so that its pages may look different."""
    row = conn.execute("SELECT fonts_json FROM pdf_facts WHERE sha256=?", (sha256,)).fetchone()
    return [name for name in json.loads(row["fonts_json"]) if not STANDARD.match(name)] if row else []


def uses_dingbats(conn, sha256: str) -> bool:
    row = conn.execute("SELECT fonts_json FROM pdf_facts WHERE sha256=?", (sha256,)).fetchone()
    return bool(row) and any(name.startswith("ZapfDingbats") for name in json.loads(row["fonts_json"]))


# ── Changing the text ────────────────────────────────────────────────────────

def keep_revision(recipe_id: str, user: dict) -> str | None:
    """Record the pattern as it is now, so that no version of its text is lost. Returns the revision, if it has any files."""
    from app.projects.service import database

    with revisions.SOURCE_LOCK, database(write=True) as conn:
        if not conn.execute("SELECT 1 FROM recipes WHERE id=?", (recipe_id,)).fetchone():
            return None
        source = revisions.read_source(conn, recipe_id)
        return revisions.record(conn, source, user_id=user["id"]) if source["assets"] else None
