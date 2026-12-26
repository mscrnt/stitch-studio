"""The catalog: starter patterns that came with the app, and what administrators add.

Every saved change is a new version, and a version never changes. What everybody sees is the
version that was published last. Nothing here touches the library: a person gets a copy only
by asking for one (adoption.py), and it stays as it is whatever happens to the entry.
"""
import base64
import binascii
import hashlib
import io
import json
import re
import threading
import unicodedata
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote

from fastapi import Body, Depends, Request, Response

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
    """Of everything a version says. Text versions hash as they always did; a version whose instructions are files also
    hashes which files, in which order (version 14); one with a written pattern also the bytes of that (version 20), and
    only then, so that every other version keeps exactly the hash it had."""
    native = [{"native": version["native_sha256"]}] if version.get("native_sha256") else []
    if version.get('chart_sha256s'):
        native.append({'charts': version['chart_sha256s']})
    if version.get("instructions", "text") == "text":
        return hashlib.sha256(json.dumps([*[version[key] for key in CONTENT], *native], ensure_ascii=False).encode()).hexdigest()
    return hashlib.sha256(json.dumps([*[version[key] for key in CONTENT], version["instructions"], version["files_sha256"], *native],
                                     ensure_ascii=False).encode()).hexdigest()


def files_digest(media: list[dict]) -> str:
    return hashlib.sha256(json.dumps([[item["role"], item["sha256"], item["size"], item["media_type"], item["filename"]] for item in media],
                                     ensure_ascii=False).encode()).hexdigest()


def publishing(conn) -> bool:
    """False only for a database from before version 14."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='community_version_rights'").fetchone() is not None


def _add_version(conn, entry_id: str, version: dict, seed_version: int | None = None, user_id: str = "", media: list[dict] | None = None) -> int:
    number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM community_versions WHERE entry_id=?", (entry_id,)).fetchone()[0]
    row = {"entry_id": entry_id, "number": number, "seed_version": seed_version, **{key: version[key] for key in CONTENT},
           "sha256": digest(version), "created_by": user_id, "created_at": now()}
    if version.get("instructions", "text") != "text":
        row.update(instructions=version["instructions"], files_sha256=version["files_sha256"])
    conn.execute(f"INSERT INTO community_versions ({', '.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
    if media:   # a database from before v0014 has no such table, and text versions have no files
        conn.executemany("INSERT INTO community_version_media (entry_id, number, position, role, sha256, size, media_type, filename) VALUES (?,?,?,?,?,?,?,?)",
                         [(entry_id, number, position, item["role"], item["sha256"], item["size"], item["media_type"], item["filename"])
                          for position, item in enumerate(media)])
    if version.get("native_sha256"):   # the written pattern that was reviewed with it (version 20)
        conn.execute("INSERT INTO community_version_native (entry_id, number, transfer_sha256) VALUES (?,?,?)", (entry_id, number, version["native_sha256"]))
    if version.get('chart_sha256s'):
        conn.executemany('INSERT INTO community_version_charts (entry_id,number,position,transfer_sha256) VALUES (?,?,?,?)',
                         [(entry_id, number, position, sha) for position, sha in enumerate(version['chart_sha256s'])])
    return number


def native_sha256(conn, entry_id: str, number: int) -> str | None:
    """The written pattern of one version, as it was published; None without one or before version 20."""
    from app.native import transfers

    if not transfers.ready(conn):
        return None
    row = conn.execute("SELECT transfer_sha256 FROM community_version_native WHERE entry_id=? AND number=?", (entry_id, number)).fetchone()
    return row[0] if row else None


def charts_of(conn, entry_id: str, number: int):
    from app.charts import passing
    return passing.rows(conn, 'community_version_charts', 'c.entry_id=? AND c.number=?', (entry_id, number))


def bind_starter(conn, entry_id: str, number: int) -> bool:
    """Structured rights for a shipped starter, only where the version is exactly as it was shipped, on its bundled terms.
    A version an administrator wrote, or changed, or another pattern with the same name, gets none."""
    version = conn.execute("SELECT * FROM community_versions WHERE entry_id=? AND number=?", (entry_id, number)).fetchone()
    shipped = next((seed for seed in seeds() if seed["id"] == entry_id and seed["seed_version"] == (version["seed_version"] if version else None)), None)
    if not version or not shipped or version["created_by"] != "" or version["sha256"] != digest(shipped) or digest(dict(version)) != version["sha256"]:
        return False
    conn.execute("INSERT OR IGNORE INTO community_version_rights (entry_id, number, derive, publish, basis, recorded_at) VALUES (?,?,1,1,'starter',?)",
                 (entry_id, number, now()))
    return True


def _add_entry(conn, entry_id: str, origin: str, published: int | None) -> None:
    stamp = now()
    conn.execute("INSERT INTO community_entries (id, origin, published_version, created_at, updated_at) VALUES (?,?,?,?,?)",
                 (entry_id, origin, published, stamp, stamp))


def version_of(conn, entry_id: str, number: int) -> dict:
    return dict(conn.execute("SELECT * FROM community_versions WHERE entry_id=? AND number=?", (entry_id, number)).fetchone())


def public(version: dict, full: bool = True, conn=None) -> dict:
    """A version as people read it. Who wrote it is between the administrators. With conn: what it allows, what it was
    remixed from and, in full, its files (version 14)."""
    facts = json.loads(version["details_json"])
    shown = {"version": version["number"], **{key: version[key] for key in ("title", "summary", "craft", "language", "attribution", "terms_name")},
             "tested": bool(version["tested"]), "difficulty": facts["difficulty"], "terminology": facts["terminology"]}
    known = conn is not None and publishing(conn)
    if known:
        allowed = conn.execute("SELECT derive, publish, lineage_json FROM community_version_rights WHERE entry_id=? AND number=?",
                               (version["entry_id"], version["number"])).fetchone()
        steps = json.loads(allowed["lineage_json"]) if allowed else None
        native = native_sha256(conn, version["entry_id"], version["number"])
        if native:
            from app.native import transfers

            shown["native"] = transfers.described(conn, native) if full else True
        else:
            shown["native"] = None if full else False
        if charts := charts_of(conn, version['entry_id'], version['number']):
            from app.charts import passing
            shown['charts'] = [{'position': row['position'], **passing.described(row)} for row in charts] if full else len(charts)
        # ST-179: whether a card can show a picture of it (its first picture, or the first page of its PDF), and the day it was added.
        # ST-193: with the picture's own mark (cover_tag), so that its address changes with it and the browser can keep it.
        first = conn.execute("SELECT sha256 FROM community_version_media WHERE entry_id=? AND number=? AND role IN ('pdf', 'image') "
                             "ORDER BY position LIMIT 1", (version["entry_id"], version["number"])).fetchone()
        shown["cover"] = first is not None
        shown["cover_tag"] = cover_tag(first["sha256"]) if first is not None else None
        entry = conn.execute("SELECT created_at FROM community_entries WHERE id=?", (version["entry_id"],)).fetchone()
        shown["shared"] = (entry["created_at"] if entry else version.get("created_at") or "")[:10]   # when the entry came, not its newest version
        shown.update(instructions=version.get("instructions") or "text", remix_of=bool(steps and steps.get("steps")),
                     allows={"remix": bool(allowed and allowed["derive"]), "publish": bool(allowed and allowed["publish"])})
    if full:
        shown.update(content=version["content"], format=version["format"], details=facts, permission=version["permission"], terms=version["terms"])
        if known:
            from app.publishing import rights   # it reads the catalog too
            shown.update(lineage=rights.public(steps), files=[dict(row) for row in conn.execute(
                "SELECT position, role, size, media_type, filename FROM community_version_media WHERE entry_id=? AND number=? ORDER BY position",
                (version["entry_id"], version["number"]))])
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
                number = _add_version(conn, seed["id"], seed, seed["seed_version"])
                if publishing(conn):
                    bind_starter(conn, seed["id"], number)
                continue
            known = [row["seed_version"] for row in conn.execute("SELECT seed_version FROM community_versions WHERE entry_id=?", (seed["id"],))]
            if seed["seed_version"] <= max(number or 0 for number in known):
                continue
            number = _add_version(conn, seed["id"], seed, seed["seed_version"])
            if publishing(conn):
                bind_starter(conn, seed["id"], number)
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
        return {"entries": [{"id": row["entry_id"], **public(dict(row), full=False, conn=conn), "mine": mine.get(row["entry_id"])} for row in offered(conn)]}


# ST-167: the same catalog a page at a time. The existing GET /api/community answers everything, as before.
PAGE_MOST = 48
FACETS = ("craft", "difficulty", "language", "terminology")
_CURSOR_MOST = 2048


def _fold(text: str) -> str:
    """As the browser folds a search (community/Catalog.tsx): compatibility forms, no marks, lower case."""
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.category(char).startswith("M")).lower()


def _after(value):
    """(the server's own ordering key, entry id) after which a page starts, or None. The key is SQLite's LOWER(title)
    exactly as ORDER BY used it, sent back as it was given: never worked out anew with another lower case."""
    if value is None:
        return None
    try:
        if not isinstance(value, str) or not 0 < len(value) <= _CURSOR_MOST:
            raise ValueError
        found = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8"))
        if not (isinstance(found, list) and len(found) == 2 and all(isinstance(part, str) for part in found)):
            raise ValueError
    except (ValueError, binascii.Error, UnicodeError, RecursionError):
        fail(400, "invalid_request", "after must be a cursor that an earlier page gave")
    return found[0], found[1]


def _cursor(key: str, entry_id: str) -> str:
    return base64.urlsafe_b64encode(json.dumps([key, entry_id], ensure_ascii=True, separators=(",", ":")).encode()).decode().rstrip("=")


def _choice(body: dict) -> dict:
    _fields(body, {"limit", "after", "words", *FACETS})
    limit = body.get("limit", 24)
    if type(limit) is not int or not 1 <= limit <= PAGE_MOST:
        fail(400, "invalid_request", f"limit must be a whole number from 1 to {PAGE_MOST}")
    words = body.get("words", "")
    chosen = {name: body.get(name, "") for name in FACETS}
    if not isinstance(words, str) or len(words) > 200 or any(not isinstance(value, str) or len(value) > 40 for value in chosen.values()):
        fail(400, "invalid_request", "Please check the search and filters")
    return {"limit": limit, "after": _after(body.get("after")), "words": [word for word in _fold(words).split() if word], "chosen": chosen}


def paged(conn, body: dict, shown):
    """One page of what is offered now: filters and words applied by the server, in the catalog's own order
    (LOWER(title), id), from a keyset cursor. Facets and the total count only what is offered, nothing in the queue,
    a draft or an archived entry. `shown(row)` makes each entry of the page as its caller may show it.

    The cursor names the last entry given by its ordering key, so entries added or withdrawn meanwhile neither repeat
    nor push others out. A title edited meanwhile may move an entry across the cursor: it can then be missed or come
    twice in one reading, which the browser also deduplicates by id."""
    choice = _choice(body)
    rows = conn.execute("SELECT v.*, LOWER(v.title) AS sort_key FROM community_entries e JOIN community_versions v "
                        f"ON v.entry_id=e.id AND v.number=e.published_version WHERE {OFFERED} ORDER BY LOWER(v.title), e.id").fetchall()
    facets, matched = {name: set() for name in FACETS}, []
    for row in rows:
        facts = json.loads(row["details_json"])
        values = {"craft": row["craft"], "language": row["language"], "difficulty": facts.get("difficulty") or "", "terminology": facts.get("terminology") or ""}
        for name in FACETS:
            if isinstance(values[name], str) and values[name]:
                facets[name].add(values[name])
        if any(choice["chosen"][name] and values[name] != choice["chosen"][name] for name in FACETS):
            continue
        text = _fold(f'{row["title"]} {row["summary"]} {row["attribution"]}')
        if all(word in text for word in choice["words"]):
            matched.append(row)
    after = choice["after"]
    later = [row for row in matched if after is None or (row["sort_key"], row["entry_id"]) > after]
    page = later[:choice["limit"]]
    return {"entries": [shown(row) for row in page], "total": len(matched),
            "next": _cursor(page[-1]["sort_key"], page[-1]["entry_id"]) if len(later) > len(page) else None,
            "facets": {name: sorted(values) for name, values in facets.items()}}


def browse_page(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """POST, so that the words of a search are in no address (as Ravelry search)."""
    with database() as conn:
        mine = _mine(conn, current_user)
        return paged(conn, body, lambda row: {"id": row["entry_id"], **public(dict(row), full=False, conn=conn), "mine": mine.get(row["entry_id"])})


def contributed_by(conn, entry_id: str, user: dict) -> bool:
    return publishing(conn) and conn.execute("SELECT 1 FROM community_entries WHERE id=? AND contributor_id=?", (entry_id, user["id"])).fetchone() is not None


def preview(entry_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return {"id": entry_id, **public(offered_version(conn, entry_id), conn=conn), "mine": _mine(conn, current_user).get(entry_id),
                "contributed": contributed_by(conn, entry_id, current_user)}


def media_row(conn, entry_id: str, position: str):
    """A file of the version offered now. Asked for anything else, the same answer as for a pattern that is not offered."""
    version = offered_version(conn, entry_id)
    row = position.isdigit() and len(position) <= 3 and conn.execute(
        "SELECT * FROM community_version_media WHERE entry_id=? AND number=? AND position=?", (entry_id, version["number"], int(position))).fetchone()
    if not row:
        fail(404, "community_not_found", "This pattern is not offered")
    return row


def disposition(name: str) -> str:
    """Shown in the browser, under the name it was sent with: plain ASCII for old browsers, and the exact name in UTF-8
    (RFC 6266). A header is Latin-1, so the name is never put in as it is."""
    plain = re.sub(r"[^A-Za-z0-9 ._()-]", "_", name).strip() or "file"
    return f"inline; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"


def answer_file(request: Request, row) -> Response:
    """After every check: the file, or 304 when the browser has exactly this one. Asked again every time."""
    headers = {"ETag": f'"{row["sha256"]}"', "Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    from app.projects import revisions
    return Response(revisions.read_asset({"sha256": row["sha256"], "size": row["size"]}), media_type=row["media_type"],
                    headers={**headers, "Content-Disposition": disposition(row["filename"])})


def native_answer(request: Request, conn, entry_id: str):
    """The written pattern of the version offered now, after the caller's checks; asked for anything else, not offered."""
    from app.native import transfers

    version = offered_version(conn, entry_id)
    sha = native_sha256(conn, entry_id, version["number"])
    row = conn.execute("SELECT sha256, size FROM native_projections WHERE sha256=?", (sha,)).fetchone() if sha else None
    if not row:
        fail(404, "community_not_found", "This pattern is not offered")
    name = re.sub(r"[^\w .()-]", "_", version["title"]).strip(" .")[:80] or "pattern"
    return transfers.answer(request, row["sha256"], row["size"], f"{name}.stitch-native-transfer.json")


def native(entry_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    from app.sharing import access
    with database() as conn:
        access.member_now(conn, current_user)
        return native_answer(request, conn, entry_id)


def chart_answer(request: Request, conn, entry_id: str, chart_position: int, crop=False):
    version = offered_version(conn, entry_id)
    row = next((row for row in charts_of(conn, entry_id, version['number']) if row['position'] == chart_position), None)
    if row is None:
        fail(404, 'community_not_found', 'This pattern is not offered')
    if crop:
        return answer_file(request, {'sha256': row['preview_sha256'], 'size': row['preview_size'], 'media_type': 'image/png', 'filename': 'chart-source.png'})
    from app.native import transfers
    return transfers.answer(request, row['sha256'], row['size'], f'chart-{chart_position + 1}.stitch-chart-transfer.json')


def chart(entry_id: str, chart_position: int, request: Request, current_user: dict = Depends(get_current_user)):
    from app.sharing import access
    with database() as conn:
        access.member_now(conn, current_user)
        return chart_answer(request, conn, entry_id, chart_position)


def chart_preview(entry_id: str, chart_position: int, request: Request, current_user: dict = Depends(get_current_user)):
    from app.sharing import access
    with database() as conn:
        access.member_now(conn, current_user)
        return chart_answer(request, conn, entry_id, chart_position, crop=True)


def file(entry_id: str, position: str, request: Request, current_user: dict = Depends(get_current_user)):
    from app.sharing import access
    with database() as conn:
        access.member_now(conn, current_user)
        row = media_row(conn, entry_id, position)
    return answer_file(request, row)


# ── ST-179: a picture for a card ─────────────────────────────────────────────

COVER_SIDE = 640   # wide enough for a card on a phone at twice its size; JPEG, a few tens of KB
COVERS_KEPT = 96   # made covers kept in memory, the oldest given up first: nothing is written to the data folder
FAILED_KEPT = 256  # files that could not be made into a cover, so that asking again does not make the server try again
_covers: OrderedDict[str, bytes] = OrderedDict()
_failed: OrderedDict[str, bool] = OrderedDict()
_covers_lock = threading.Lock()
_making = threading.BoundedSemaphore(2)   # at most two covers made at once, whoever asks: the other requests stay free


def cover_row(conn, entry_id: str):
    """The first picture or PDF of the version offered now; asked for anything else, the same answer as for a pattern
    that is not offered."""
    version = offered_version(conn, entry_id)
    row = conn.execute("SELECT * FROM community_version_media WHERE entry_id=? AND number=? AND role IN ('pdf', 'image') "
                       "ORDER BY position LIMIT 1", (entry_id, version["number"])).fetchone()
    if not row:
        fail(404, "community_not_found", "This pattern is not offered")
    return row


def _cover_of(row) -> bytes:
    from app.projects import revisions
    data = revisions.read_asset({"sha256": row["sha256"], "size": row["size"]})
    if row["role"] != "pdf":   # read small from the start, with the same limits as any picture brought here
        from app.inventory import pictures
        return pictures.redraw(data, COVER_SIDE)[0]
    from pdf2image import convert_from_bytes
    # The longer side at COVER_SIDE, whatever the page's shape: a strip of a page is never drawn at full length.
    pages = convert_from_bytes(data, first_page=1, last_page=1, size=COVER_SIDE, timeout=30)
    if not pages:
        raise ValueError("no first page")
    picture = pages[0].convert("RGB")
    picture.thumbnail((COVER_SIDE, COVER_SIDE))
    made = io.BytesIO()
    picture.save(made, "JPEG", quality=82, optimize=True)
    return made.getvalue()


def cover_tag(sha256: str) -> str:
    """ST-193: the short mark of a cover's file that its address carries (?v=)."""
    return sha256[:20]


def answer_cover(request: Request, row) -> Response:
    """After every check: the cover, made once per file and kept in memory, or 304 when the browser has it. Asked for
    under its own mark (ST-193), the browser keeps it a day without asking again: another picture has another mark. A
    day, not a year: a pattern taken out of Community, or a change in how covers are drawn, reaches it by the next day."""
    kept = request.query_params.get("v") == cover_tag(row["sha256"])
    headers = {"ETag": f'"cover-{row["sha256"]}"', "Cache-Control": "private, max-age=86400" if kept else "private, no-cache",
               "X-Content-Type-Options": "nosniff"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    with _covers_lock:
        made = _covers.get(row["sha256"])
        if made is not None:
            _covers.move_to_end(row["sha256"])
    if made is None:
        with _covers_lock:
            failed = row["sha256"] in _failed
        if failed:
            fail(404, "community_cover_missing", "This pattern has no picture to show")
        if not _making.acquire(timeout=15):
            fail(429, "community_cover_busy", "Pictures are being made. Please try again in a moment")
        try:
            made = _cover_of(row)
        except Exception:   # a file that cannot be read as a picture: the card stays without one, and it is not tried again
            with _covers_lock:
                _failed[row["sha256"]] = True
                while len(_failed) > FAILED_KEPT:
                    _failed.popitem(last=False)
            fail(404, "community_cover_missing", "This pattern has no picture to show")
        finally:
            _making.release()
        with _covers_lock:
            _covers[row["sha256"]] = made
            while len(_covers) > COVERS_KEPT:
                _covers.popitem(last=False)
    return Response(made, media_type="image/jpeg", headers=headers)


def cover(entry_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    from app.sharing import access
    with database() as conn:
        access.member_now(conn, current_user)
        row = cover_row(conn, entry_id)
    return answer_cover(request, row)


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


def _contributed(conn, entry) -> bool:
    """A member's pattern, also after their account is gone: its versions were reviewed submissions."""
    return publishing(conn) and (entry["contributor_id"] is not None or conn.execute(
        "SELECT 1 FROM community_version_rights WHERE entry_id=? AND basis='contributor'", (entry["id"],)).fetchone() is not None)


def _managed(conn, entry, full: bool = False) -> dict:
    """For administrators. How many people have a copy is not told: copies are personal."""
    state = "archived" if entry["archived_at"] else "published" if entry["published_version"] else "draft"
    contributed = _contributed(conn, entry)
    withdrawn = publishing(conn) and entry["author_withdrawn_at"] is not None
    shown = {"id": entry["id"], "origin": entry["origin"], "state": state, "revision": entry["revision"], "published_version": entry["published_version"],
             "updated_at": entry["updated_at"], "contributed": contributed, "author_withdrawn": withdrawn, **public(_latest(conn, entry["id"]), full, conn)}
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
        if _contributed(conn, entry) or _latest(conn, entry_id).get("instructions", "text") != "text":
            # What a member contributed changes only through a new version they submit and somebody reviews.
            fail(409, "community_contributed", "A member contributed this pattern. Ask them for changes instead of editing it")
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
        if action in ("publish", "restore") and publishing(conn) and entry["author_withdrawn_at"] is not None:
            fail(409, "community_author_withdrawn", "Its contributor stopped offering this pattern. Only a new version they submit offers it again")
        if action == "publish":
            if version != _latest(conn, entry_id)["number"]:
                fail(409, "community_stale", "There is a newer version", current=_managed(conn, entry, True))
            return _changed(conn, admin, "community_published", entry_id, published_version=version, archived_at=None)
        return _changed(conn, admin, f"community_{action}d", entry_id, archived_at=now() if action == "archive" else None)
