"""The catalog: starter patterns that came with the app, and what administrators add.

Every saved change is a new version, and a version never changes. What everybody sees is the
version that was published last. Nothing here touches the library: a person gets a copy only
by asking for one (adoption.py), and it stays as it is whatever happens to the entry.
"""
import hashlib
import json
import re
from pathlib import Path

from fastapi import Body, Depends

from app.auth.service import get_current_user, require_admin
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import MAX_TEXT_BYTES, _log_user_action
from app.projects.revisions import now
from app.projects.service import _fields, _identifier, _integer, _text
from app.recipes import details

SEEDS = Path(__file__).with_name("seeds")
CRAFTS = ("crochet", "knitting", "other")
LANGUAGES = ("en", "no", "de", "fr", "es", "hu")
FORMATS = {"plain": "plain", "markdown": "gfm-v1"}
LONGEST = {"title": 300, "summary": 500, "attribution": 300, "permission": 1000, "terms_name": 200, "terms": 20_000, "content": MAX_TEXT_BYTES}
CONTENT = ("title", "summary", "content", "format", "craft", "language", "details_json", "tested", "attribution", "permission", "terms_name", "terms")
WRITTEN = {"format", "craft", "language", "tested", "details", *LONGEST}
MOST_ENTRIES = 1000
OFFERED = "e.published_version IS NOT NULL AND e.archived_at IS NULL"


# ── Versions ─────────────────────────────────────────────────────────────────

def digest(version: dict) -> str:
    return hashlib.sha256(json.dumps([version[key] for key in CONTENT], ensure_ascii=False).encode()).hexdigest()


def _add_version(conn, entry_id: str, version: dict, seed_version: int | None = None, user_id: str = "") -> int:
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM community_versions WHERE entry_id=?", (entry_id,)).fetchone()[0]
    row = {"entry_id": entry_id, "number": number, "seed_version": seed_version, **{key: version[key] for key in CONTENT},
           "sha256": digest(version), "created_by": user_id, "created_at": now()}
    conn.execute(f"INSERT INTO community_versions ({', '.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    return number


def _add_entry(conn, entry_id: str, origin: str, published: int | None) -> None:
    stamp = now()
    conn.execute("INSERT INTO community_entries (id, origin, published_version, created_at, updated_at) VALUES (?,?,?,?,?)",
                 (entry_id, origin, published, stamp, stamp))


def version_of(conn, entry_id: str, number: int) -> dict:
    return dict(conn.execute("SELECT * FROM community_versions WHERE entry_id=? AND number=?", (entry_id, number)).fetchone())


def public(version: dict, full: bool = True) -> dict:
    """A version as people read it. Who wrote it is between the administrators."""
    facts = json.loads(version["details_json"])
    shown = {"version": version["number"], **{key: version[key] for key in ("title", "summary", "craft", "language", "attribution", "terms_name")},
             "tested": bool(version["tested"]), "difficulty": facts["difficulty"], "terminology": facts["terminology"]}
    if full:
        shown.update(content=version["content"], format=version["format"], details=facts, permission=version["permission"], terms=version["terms"])
    return shown


# ── What came with the app ───────────────────────────────────────────────────

def seeds() -> list[dict]:
    """The shipped entries, read from their files."""
    manifest = json.loads((SEEDS / "manifest.json").read_text(encoding="utf-8"))
    common = {key: manifest[key] for key in ("craft", "language", "attribution", "permission", "terms_name")}
    terms = (SEEDS / manifest["terms_file"]).read_text(encoding="utf-8")
    found = []
    for entry in manifest["entries"]:
        stated = details.check({**manifest["details"], **entry["details"]})
        found.append({**common, "id": entry["id"], "seed_version": entry["version"], "title": entry["title"], "summary": entry["summary"],
                      "content": (SEEDS / entry["file"]).read_text(encoding="utf-8"), "format": "gfm-v1", "tested": int(entry["tested"]),
                      "details_json": json.dumps(stated, ensure_ascii=False, sort_keys=True), "terms": terms})
    return found


def reconcile() -> None:
    """At startup: add what this library has never seen. Whatever is there stays, with the state somebody gave it.

    A newer shipped version goes out by itself only where every version so far came with the app and the entry is
    still offered. Otherwise it waits for an administrator."""
    with database(write=True) as conn:
        for seed in seeds():
            entry = conn.execute("SELECT * FROM community_entries WHERE id=?", (seed["id"],)).fetchone()
            if not entry:
                _add_entry(conn, seed["id"], "shipped", 1)
                _add_version(conn, seed["id"], seed, seed["seed_version"])
                continue
            known = [row["seed_version"] for row in conn.execute("SELECT seed_version FROM community_versions WHERE entry_id=?", (seed["id"],))]
            if seed["seed_version"] <= max(number or 0 for number in known):
                continue
            number = _add_version(conn, seed["id"], seed, seed["seed_version"])
            goes_out = entry["archived_at"] is None and all(known)
            conn.execute("UPDATE community_entries SET published_version=?, revision=revision+1, updated_at=? WHERE id=?",
                         (number if goes_out else entry["published_version"], now(), seed["id"]))


# ── Looking around ───────────────────────────────────────────────────────────

def _mine(conn, user: dict) -> dict:
    return {row["entry_id"]: {"recipe_id": row["recipe_id"], "version": row["version"]} for row in conn.execute(
        "SELECT entry_id, recipe_id, version FROM community_adoptions WHERE user_id=? AND recipe_id IS NOT NULL", (user["id"],))}


def offered(conn) -> list:
    return conn.execute("SELECT v.* FROM community_entries e JOIN community_versions v ON v.entry_id=e.id AND v.number=e.published_version "
                        f"WHERE {OFFERED} ORDER BY LOWER(v.title), e.id").fetchall()


def offered_version(conn, entry_id: str) -> dict:
    """What is offered under this name. A draft, an archived entry and one that never was get the same answer."""
    entry = conn.execute(f"SELECT * FROM community_entries e WHERE e.id=? AND {OFFERED}", (entry_id,)).fetchone()
    if not entry:
        fail(404, "community_not_found", "This pattern is not offered")
    return version_of(conn, entry_id, entry["published_version"])


def browse(current_user: dict = Depends(get_current_user)):
    """Everything that is offered now, and which of it this person has already."""
    with database() as conn:
        mine = _mine(conn, current_user)
        return {"entries": [{"id": row["entry_id"], **public(dict(row), full=False), "mine": mine.get(row["entry_id"])} for row in offered(conn)]}


def preview(entry_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return {"id": entry_id, **public(offered_version(conn, entry_id)), "mine": _mine(conn, current_user).get(entry_id)}


# ── Looking after it ─────────────────────────────────────────────────────────

def _checked(body: dict) -> dict:
    """What an administrator states about a pattern. Whose it is and on which terms it is offered is never left open."""
    missing = [key for key in LONGEST if not isinstance(body.get(key), str) or not body[key].strip()]
    if missing:
        fail(400, "community_incomplete", f"{', '.join(missing)} must not be empty", fields=missing)
    words = {key: _text(body[key], key, longest).replace("\r\n", "\n").replace("\r", "\n") for key, longest in LONGEST.items()}
    if len(words["content"].encode("utf-8", "replace")) > MAX_TEXT_BYTES:
        fail(413, "text_too_large", "The text is too long (max 1 MB)")
    if any(re.search(r"[\x00-\x08\x0b-\x1f\ud800-\udfff]", value) for value in words.values()):
        fail(400, "unreadable_text", "There are characters in it that are not text")
    if body.get("format") not in FORMATS or body.get("craft") not in CRAFTS or body.get("language") not in LANGUAGES or not isinstance(body.get("tested"), bool):
        fail(400, "invalid_request", "Unknown format, craft or language, or tested is neither true nor false")
    words = {key: value if key == "content" else value.strip() for key, value in words.items()}
    return {**words, "format": FORMATS[body["format"]], "craft": body["craft"], "language": body["language"], "tested": int(body["tested"]),
            "details_json": json.dumps(details.check(body.get("details") or {}), ensure_ascii=False, sort_keys=True)}


def _latest(conn, entry_id: str) -> dict:
    return dict(conn.execute("SELECT * FROM community_versions WHERE entry_id=? ORDER BY number DESC LIMIT 1", (entry_id,)).fetchone())


def _managed(conn, entry, full: bool = False) -> dict:
    """For administrators. How many people have a copy is not told: copies are personal."""
    state = "archived" if entry["archived_at"] else "published" if entry["published_version"] else "draft"
    shown = {"id": entry["id"], "origin": entry["origin"], "state": state, "revision": entry["revision"], "published_version": entry["published_version"],
             "updated_at": entry["updated_at"], **public(_latest(conn, entry["id"]), full)}
    if full:
        shown["versions"] = [dict(row) for row in conn.execute(
            "SELECT v.number, v.seed_version, v.title, v.created_at, COALESCE(u.username, '') AS created_by FROM community_versions v "
            "LEFT JOIN users u ON u.id=v.created_by WHERE v.entry_id=? ORDER BY v.number DESC", (entry["id"],))]
    return shown


def _entry(conn, entry_id: str):
    entry = conn.execute("SELECT * FROM community_entries WHERE id=?", (entry_id,)).fetchone()
    if not entry:
        fail(404, "community_not_found", "There is no such entry")
    return entry


def _still(conn, entry, revision: int) -> None:
    if revision != entry["revision"]:
        fail(409, "community_stale", "Another administrator changed this entry in the meantime", current=_managed(conn, entry, True))


def _changed(conn, admin: dict, action: str, entry_id: str, **columns) -> dict:
    columns["updated_at"] = now()
    conn.execute(f"UPDATE community_entries SET {', '.join(f'{key}=?' for key in columns)}, revision=revision+1 WHERE id=?", (*columns.values(), entry_id))
    latest = _latest(conn, entry_id)
    _log_user_action(conn, admin, action, metadata={"entry": entry_id, "title": latest["title"], "version": latest["number"]})
    return _managed(conn, _entry(conn, entry_id), True)


def manage(admin: dict = Depends(require_admin)):
    with database() as conn:
        return {"entries": [_managed(conn, entry) for entry in conn.execute("SELECT * FROM community_entries ORDER BY updated_at DESC, id").fetchall()]}


def manage_one(entry_id: str, admin: dict = Depends(require_admin)):
    with database() as conn:
        return _managed(conn, _entry(conn, entry_id), True)


def create(body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: key (made by the client, so that a repeated request makes one entry) and the content. The new entry is a draft."""
    _fields(body, {"key", *WRITTEN})
    entry_id, version = f"local/{_identifier(body.get('key'), 'key')}", _checked(body)
    with database(write=True) as conn:
        if entry := conn.execute("SELECT * FROM community_entries WHERE id=?", (entry_id,)).fetchone():
            if version_of(conn, entry_id, 1)["sha256"] != digest(version):
                fail(409, "operation_reused", "This request was already used for another entry")
            return _managed(conn, entry, True)
        if conn.execute("SELECT COUNT(*) FROM community_entries").fetchone()[0] >= MOST_ENTRIES:
            fail(409, "community_full", f"The catalog can have at most {MOST_ENTRIES} entries")
        _add_entry(conn, entry_id, "curated", None)
        _add_version(conn, entry_id, version, user_id=admin["id"])
        _log_user_action(conn, admin, "community_created", metadata={"entry": entry_id, "title": version["title"], "version": 1})
        return _managed(conn, _entry(conn, entry_id), True)


def edit(entry_id: str, body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: revision (of the entry that was edited) and the whole content. Saves a new version; what is published stays as it is."""
    _fields(body, {"revision", *WRITTEN})
    revision, version = _integer(body.get("revision"), "revision", 1, 2**53), _checked(body)
    with database(write=True) as conn:
        entry = _entry(conn, entry_id)
        if _latest(conn, entry_id)["sha256"] == digest(version):   # nothing to save, or saved already and the answer got lost
            return _managed(conn, entry, True)
        _still(conn, entry, revision)
        _add_version(conn, entry_id, version, user_id=admin["id"])
        return _changed(conn, admin, "community_edited", entry_id)


def set_state(entry_id: str, body: dict = Body(...), admin: dict = Depends(require_admin)):
    """Body: revision, action ("publish", "archive" or "restore") and, to publish, the version that was looked at."""
    _fields(body, {"revision", "action", "version"})
    revision, action = _integer(body.get("revision"), "revision", 1, 2**53), body.get("action")
    if action not in ("publish", "archive", "restore"):
        fail(400, "invalid_request", "action must be publish, archive or restore")
    version = _integer(body.get("version"), "version", 1, 2**53) if action == "publish" else None
    with database(write=True) as conn:
        entry = _entry(conn, entry_id)
        archived = entry["archived_at"] is not None
        if {"publish": entry["published_version"] == version and not archived, "archive": archived, "restore": not archived}[action]:
            return _managed(conn, entry, True)   # it is so already
        _still(conn, entry, revision)
        if action == "publish":
            if version != _latest(conn, entry_id)["number"]:
                fail(409, "community_stale", "There is a newer version", current=_managed(conn, entry, True))
            return _changed(conn, admin, "community_published", entry_id, published_version=version, archived_at=None)
        return _changed(conn, admin, f"community_{action}d", entry_id, archived_at=now() if action == "archive" else None)
