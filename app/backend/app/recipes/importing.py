"""Bringing patterns into the library.

Everything is checked first and then waits in the import queue of the person who brought
it: files, pasted text and web pages alike. Nobody sees a pattern in the library before
that person has confirmed it, and giving up removes every trace.

A pattern's folder has a note in it while it is being made or renamed. recover() uses the
note at startup to finish or undo what a stopped server left behind.
"""
import io
import json
import re
import shutil
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import unquote, urlsplit

from anyio import from_thread
from fastapi import BackgroundTasks, Body, Depends, File, Form, Request, UploadFile

from app.auth.service import get_current_user
from app.core import outbound, webdata
from app.core.foundation import MAX_IMAGE_BYTES, MAX_PDF_BYTES, MAX_TEXT_BYTES, _log_user_action, _validate_file_magic
from app.core.paths import DATA_DIR
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, fail
from app.projects.service import _fields, _text, database
from app.recipes import details, originals, search, texts, webpage
from app.recipes import files as library
from app.recipes.repository import _get_recipe_full, _save_cats_tags, _unique_recipe_dir

NOTE = ".import.json"
TEXT_TYPES = {".txt": ("text", "text/plain"), ".md": ("markdown", "text/markdown"), ".markdown": ("markdown", "text/markdown")}
MAX_TITLE = 300
MAX_IMAGE_PIXELS = 100_000_000
WEB_TYPES = {"text/html": 5 * 1024 * 1024, "application/xhtml+xml": 5 * 1024 * 1024, "application/pdf": MAX_PDF_BYTES,
             "image/jpeg": MAX_IMAGE_BYTES, "image/png": MAX_IMAGE_BYTES, "image/webp": MAX_IMAGE_BYTES,
             "text/plain": MAX_TEXT_BYTES, "text/markdown": MAX_TEXT_BYTES}
WEB_SUFFIX = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "text/plain": ".txt", "text/markdown": ".md"}
WEB_SECONDS = 60
PER_MINUTE = 10
_slots = threading.BoundedSemaphore(2)
_asked: dict[str, deque] = defaultdict(deque)


# ── Checking ─────────────────────────────────────────────────────────────────

def _check_image(data: bytes, name: str) -> None:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError
            image.verify()
    except Exception:
        fail(400, "unreadable_file", f"This picture cannot be read: {name}", file=name)


def check(files: list[tuple[str, bytes]]) -> tuple[str, list[dict]]:
    """The kind of pattern these files make, and the files with their working names. Nothing is stored yet.

    One pattern is one PDF, one text, or any number of pictures. Anything else is refused as a
    whole, so that no file of somebody's is left out without a word.
    """
    if not files:
        fail(400, "no_files", "Choose at least one file")
    incoming, taken, total = [], set(), 0
    for name, data in files:
        name = Path((name or "").replace("\\", "/")).name[:200] or "file"
        suffix = Path(name).suffix.lower()
        total += len(data)
        if suffix in TEXT_TYPES:
            kind, media_type = TEXT_TYPES[suffix]
            limit = MAX_TEXT_BYTES
        elif suffix == ".pdf" or suffix in library.IMAGE_TYPES:
            kind, media_type = ("pdf", "application/pdf") if suffix == ".pdf" else ("image", library.IMAGE_TYPES[suffix])
            limit = MAX_PDF_BYTES if kind == "pdf" else MAX_IMAGE_BYTES
        else:
            fail(400, "unsupported_file", f"This kind of file is not supported: {name}", file=name)
        if len(data) > limit:
            fail(413, "file_too_large", f"File too large: {name}", file=name, limit=limit)
        if kind in ("text", "markdown"):
            try:
                if not texts.decode(data).strip():
                    raise ValueError
            except ValueError:
                fail(400, "unreadable_text", f"This file is empty or not UTF-8 text: {name}", file=name)
        elif not _validate_file_magic(data, suffix):
            fail(400, "unreadable_file", f"File content does not match extension: {name}", file=name)
        elif kind == "image":
            _check_image(data, name)
        incoming.append({"kind": kind, "filename": name, "media_type": media_type, "data": data,
                         "stored_as": "recipe.pdf" if kind == "pdf" else library.safe_file_name(name, taken) if kind == "image" else ""})
    kinds = {"text" if item["kind"] == "markdown" else item["kind"] for item in incoming}
    if len(kinds) > 1 or (kinds != {"image"} and len(incoming) > 1):
        fail(400, "one_pattern", "One pattern is one PDF, one text file, or several pictures. Add the others as patterns of their own.")
    if len(incoming) > library.MAX_ADD_IMAGE_FILES or total > library.MAX_ADD_IMAGE_TOTAL_BYTES:
        fail(413, "too_many_files", f"A pattern can have at most {library.MAX_ADD_IMAGE_FILES} pictures and 200 MB")
    return {"pdf": "pdf", "image": "images", "text": "text"}[kinds.pop()], incoming


# ── Waiting for confirmation ─────────────────────────────────────────────────

def _write_note(folder: Path, recipe_id: str, hashes: list[str]) -> None:
    (folder / NOTE).write_text(json.dumps({"id": recipe_id, "files": hashes}), encoding="utf-8")


def stage(user: dict, file_type: str, incoming: list[dict], title: str, *, origin: str = "upload", group_name: str = "",
          source_url: str = "", text: str = "", stated: dict | None = None) -> str:
    """Make a pattern that only `user` sees, in the import queue. Either all of it exists afterwards or nothing."""
    import hashlib

    recipe_id = str(uuid.uuid4())
    folder = DATA_DIR / recipe_id
    facts = None
    try:
        folder.mkdir(parents=True)
        _write_note(folder, recipe_id, [hashlib.sha256(item["data"]).hexdigest() for item in incoming])
        for item in incoming:
            if item["stored_as"]:
                (folder / item["stored_as"]).write_bytes(item["data"])
        if file_type == "pdf":
            facts = texts.read_pdf(folder / "recipe.pdf")
            if not facts["pages"]:
                fail(400, "unreadable_file", "This PDF cannot be opened. It may be damaged or need a password.", file=incoming[0]["filename"])
        thumbnail = library._generate_thumbnail(folder, file_type) if file_type != "text" else ""
        with SOURCE_LOCK, database(write=True) as conn:
            names = [item["stored_as"] for item in incoming] if file_type == "images" else []
            conn.execute("INSERT INTO recipes (id, title, description, file_type, thumbnail_path, created_date, content_hash, image_order) "
                         "VALUES (?,?,'',?,?,?,?,?)", (recipe_id, title[:MAX_TITLE], file_type, thumbnail, revisions.now(), "", json.dumps(names) if names else ""))
            recorded = originals.add(conn, recipe_id, incoming, origin, source_url, user["id"])
            conn.execute("UPDATE recipes SET content_hash=? WHERE id=?", (originals.content_hash([item["sha256"] for item in recorded]), recipe_id))
            if file_type == "text":
                plain = incoming[0]["kind"] != "markdown"
                texts.write(conn, recipe_id, text or texts.decode(incoming[0]["data"]), "plain" if plain else "gfm-v1",
                            "website" if incoming[0]["kind"] == "page" else "original", user["username"], user.get("language") or "")
            if facts:
                texts.remember_pdf(conn, recorded[0]["sha256"], facts)
            if stated:
                details.save(conn, recipe_id, details.check(stated))
            search.update(conn, recipe_id)
            conn.execute("INSERT INTO import_queue (recipe_id, group_name, status, user_id) VALUES (?,?,'staged',?)",
                         (recipe_id, group_name or title, user["id"]))
    except BaseException:
        _forget_folder(folder)
        raise
    (folder / NOTE).unlink(missing_ok=True)
    return recipe_id


def _forget_folder(folder: Path) -> None:
    """Remove an unfinished pattern's folder, and the stored files that only it wanted."""
    try:
        hashes = json.loads((folder / NOTE).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        hashes = []
    with SOURCE_LOCK, database(write=True) as conn:
        revisions.discard_unused(conn, [item for item in hashes if isinstance(item, str) and re.fullmatch(r"[0-9a-f]{64}", item)])
    shutil.rmtree(folder, ignore_errors=True)


def _staged(conn, recipe_id: str, user: dict) -> dict:
    """The person's own waiting import. Those from before imports had an owner belong to whoever opens them."""
    row = conn.execute("SELECT r.*, q.group_name FROM import_queue q JOIN recipes r ON r.id=q.recipe_id "
                       "WHERE q.recipe_id=? AND q.status='staged' AND q.user_id IN (?, '')", (recipe_id, user["id"])).fetchone()
    if not row:
        fail(404, "import_not_found", "This import is no longer waiting")
    return dict(row)


def private_until_confirmed(request: Request) -> None:
    """For every route about one pattern: somebody else's waiting import does not exist, administrators included."""
    recipe_id = request.path_params.get("recipe_id")
    if not recipe_id or request.url.path.startswith("/api/import/"):   # those find only the person's own anyway
        return
    with database() as conn:
        row = conn.execute("SELECT user_id FROM import_queue WHERE recipe_id=? AND status='staged' AND user_id<>''", (recipe_id,)).fetchone()
    if row and get_current_user(request)["id"] != row["user_id"]:
        fail(404, "pattern_not_found", "Pattern not found")


def require_confirmed(conn, recipe_ids: list[str], user: dict) -> None:
    """For patterns that a request names in its body. Call this before the first change, with all of them.

    Somebody else's waiting import gets the answer of a pattern that does not exist. The person's own
    is refused as well: it can be changed where it waits, and belongs to the household once confirmed.
    """
    gone, waiting = [], []
    for recipe_id in recipe_ids:
        row = conn.execute("SELECT q.user_id AS importer FROM recipes r LEFT JOIN import_queue q ON q.recipe_id=r.id AND q.status='staged' "
                           "WHERE r.id=?", (recipe_id,)).fetchone()
        if not row or row["importer"] not in (None, "", user["id"]):
            gone.append(recipe_id)
        elif row["importer"] is not None:
            waiting.append(recipe_id)
    if gone:
        fail(404, "pattern_not_found", "Pattern not found", recipe_ids=gone)
    if waiting:
        fail(409, "pattern_not_ready", "Finish importing this pattern first", recipe_ids=waiting)


_PROPOSALS = {
    "hook_sizes": r"(?:crochet )?hook(?: sizes?)?", "gauge": r"gauge|tension", "designer": r"designer|designed by|design by|pattern by",
    "materials": r"materials?|yarn|supplies", "dimensions": r"finished (?:size|measurements)|dimensions|measurements", "difficulty": r"difficulty|skill level|level",
}


def propose(content: str) -> dict:
    """Details the text states on a line of their own, such as "Hook size: 4 mm". Only suggestions for a person to look at."""
    found = {}
    for line in content[:200_000].splitlines():
        line = re.sub(r"[*_#•]", "", line).strip()
        for key, label in _PROPOSALS.items():
            if key not in found and len(line) <= 400 and (match := re.fullmatch(rf"(?:{label})\s*:\s*(\S.*)", line, re.I)):
                value = match[1].strip()
                if key == "difficulty":
                    value = value.lower().rstrip(".") if value.lower().rstrip(".") in details.DIFFICULTIES else ""
                if value:
                    found[key] = value[:details.LIMITS[key]]
    terms = {name.lower() for name in re.findall(r"\b(US|UK) (?:crochet )?(?:terms|terminology)\b", content[:200_000], re.I)}
    if len(terms) == 1:
        found["terminology"] = terms.pop()
    return found


def _page_facts(item: dict) -> dict | None:
    """What the person should know about a web page besides its text. Read again from the page, so it is there after an interruption too."""
    try:
        page = webpage.read(revisions.blob_path(item["sha256"]).read_bytes(), item["source_url"])
    except OSError:
        return None
    return {"pictures": page["pictures"], "crochet": page["crochet"]} if page["outcome"] == "text" else None


def _waiting(conn, recipe_id: str, user: dict) -> dict:
    staged = _staged(conn, recipe_id, user)
    text = texts.current(conn, recipe_id)
    proposed = {**(propose(text["content"]) if text else {}), **details.stated(conn, recipe_id)}
    arrived = originals.listed(conn, recipe_id)
    sha256 = next((item["sha256"] for item in arrived if item["kind"] == "pdf"), "")
    return {"recipe_id": recipe_id, "group_name": staged["group_name"], "recipe": _get_recipe_full(recipe_id, conn),
            "pdf_pages": [path.name for path in library._discover_pdf_pages(DATA_DIR / recipe_id)],
            "text": text, "text_state": texts.state(conn, recipe_id), "proposed": {**details.read(conn, recipe_id), **proposed},
            "missing_fonts": texts.missing_fonts(conn, sha256),
            "page": next((_page_facts(item) for item in arrived if item["kind"] == "page"), None),
            "originals": [{key: item[key] for key in originals.PUBLIC} for item in arrived]}


def _answer(recipe_id: str, user: dict, **more) -> dict:
    with database() as conn:
        return {**_waiting(conn, recipe_id, user), **more}


async def _received(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    """The uploads, reading no more of each than the largest kind may have."""
    received, total = [], 0
    for upload in files:
        data = await upload.read(MAX_PDF_BYTES + 1)
        total += len(data)
        if total > library.MAX_ADD_IMAGE_TOTAL_BYTES + MAX_PDF_BYTES:
            fail(413, "too_many_files", "These files are too large together")
        received.append((upload.filename or "", data))
    return received


def _title_of(name: str) -> str:
    return (Path(name).stem if Path(name).suffix.lower() in {".pdf", *TEXT_TYPES, *library.IMAGE_TYPES} else name).strip()[:MAX_TITLE] or "Pattern"


async def upload_group(group_name: str = Form(...), files: list[UploadFile] = File(...), current_user: dict = Depends(get_current_user)):
    """One pattern's files. The answer is what the person looks at before confirming."""
    import asyncio

    received = await _received(files)

    def work():
        file_type, incoming = check(received)
        recipe_id = stage(current_user, file_type, incoming, _title_of(group_name), group_name=group_name[:MAX_TITLE])
        if file_type == "pdf":
            library._convert_pdf_to_pages(DATA_DIR / recipe_id)
        return _answer(recipe_id, current_user)
    return await asyncio.to_thread(work)


def paste_text(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: text, title, format ("plain" or "markdown"). What was pasted is the original."""
    _fields(body, {"text", "title", "format"})
    pasted = _text(body.get("text"), "text", MAX_TEXT_BYTES, required=True)
    title = _text(body.get("title", ""), "title", MAX_TITLE).strip()
    suffix = {"plain": ".txt", "markdown": ".md"}.get(body.get("format", "plain"))
    if not suffix:
        fail(400, "invalid_request", "format must be plain or markdown")
    title = title or next(line.strip(" #*") for line in pasted.splitlines() if line.strip())[:80] or "Pattern"
    name = f"{re.sub(r'[^\w .()-]', '_', title).strip(' .')[:80] or 'pattern'}{suffix}"
    file_type, incoming = check([(name, pasted.encode("utf-8", "replace"))])
    return _answer(stage(current_user, file_type, incoming, title, origin="paste"), current_user)


# ── Reading an address ───────────────────────────────────────────────────────

def read_link(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: url. outcome "staged" with the import to look through, or why there is nothing to import."""
    _fields(body, {"url"})
    asked = _text(body.get("url"), "url", outbound.LONGEST_URL, required=True).strip()
    times, moment = _asked[current_user["id"]], time.monotonic()
    while times and times[0] < moment - 60:
        times.popleft()
    if len(times) >= PER_MINUTE:
        fail(429, "too_many", "Too many pages in one minute. Wait a moment.")
    times.append(moment)
    if not _slots.acquire(timeout=5):
        fail(429, "too_many", "Other pages are being read. Try again in a moment.")
    try:
        answer = from_thread.run(outbound.fetch, asked, tuple(WEB_TYPES), WEB_TYPES, WEB_SECONDS)
        if answer.status != 200:
            return {"outcome": webdata.refused(answer.status)}
        return _import_answer(answer, asked, current_user)
    except outbound.OutboundError as exc:
        if exc.code in ("invalid_url", "not_allowed"):
            fail(400, exc.code, str(exc) if exc.code == "invalid_url" else "This address is not allowed")
        return {"outcome": {"wrong_type": "unsupported", "too_large": "too_large"}.get(exc.code, "unavailable")}
    finally:
        _slots.release()


def _import_answer(answer: outbound.Answer, asked: str, user: dict) -> dict:
    site = (urlsplit(answer.url).hostname or "").removeprefix("www.")
    if answer.type not in WEB_SUFFIX:
        page = webpage.read(answer.body, answer.url, answer.charset)
        if page["outcome"] != "text":
            return {"outcome": page["outcome"]}
        title = page["title"] or site
        incoming = [{"kind": "page", "filename": "page.html", "media_type": "text/html", "data": answer.body, "stored_as": ""}]
        stated = {**page["details"], "source_url": asked}
        recipe_id = stage(user, "text", incoming, title, origin="website", source_url=answer.url, text=page["content"], stated=stated)
        return _answer(recipe_id, user, outcome="staged")
    suffix = WEB_SUFFIX[answer.type]
    name = Path(unquote(urlsplit(answer.url).path)).name
    if Path(name).suffix.lower() != suffix and not (suffix == ".jpg" and Path(name).suffix.lower() == ".jpeg"):
        name = f"{name or 'pattern'}{suffix}"
    if suffix == ".txt" and Path(name.removesuffix(".txt")).suffix.lower() in (".md", ".markdown"):
        name = name.removesuffix(".txt")   # servers often call Markdown plain text
    body = answer.body
    if suffix in (".txt", ".md") and answer.charset and answer.charset.lower().replace("_", "-") not in ("utf-8", "utf8", "us-ascii"):
        return {"outcome": "unsupported"}
    try:
        file_type, incoming = check([(name, body)])
    except Exception as exc:
        if getattr(exc, "status_code", 0) == 400:
            return {"outcome": "unsupported"}
        raise
    recipe_id = stage(user, file_type, incoming, _title_of(name), origin="website", source_url=answer.url,
                      stated={"source_name": site, "source_url": asked})
    if file_type == "pdf":
        library._convert_pdf_to_pages(DATA_DIR / recipe_id)
    return _answer(recipe_id, user, outcome="staged")


# ── The queue ────────────────────────────────────────────────────────────────

def queue(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        items = [_waiting(conn, row["recipe_id"], current_user) for row in conn.execute(
            "SELECT q.recipe_id FROM import_queue q JOIN recipes r ON r.id=q.recipe_id WHERE q.status='staged' AND q.user_id IN (?, '') "
            "ORDER BY q.rowid", (current_user["id"],)).fetchall()]
    return {"items": items, "count": len(items)}


def _duplicates(conn, recipe_id: str, content_hash: str, title: str, address: str = "") -> dict:
    """Patterns in the library with the same files, the same source address or the same name."""
    visible = "id<>? AND id NOT IN (SELECT recipe_id FROM import_queue WHERE status='staged')"
    rows = lambda where, *values: [dict(row) for row in conn.execute(f"SELECT id, title FROM recipes WHERE {visible} AND {where}", (recipe_id, *values))]
    return {"content_duplicates": rows("content_hash<>'' AND content_hash=?", content_hash),
            "source_duplicates": rows("id IN (SELECT recipe_id FROM pattern_details WHERE source_url=?)", address) if address else [],
            "title_duplicates": rows("LOWER(title)=LOWER(?)", title.strip()) if title.strip() else []}


async def check_duplicate(files: list[UploadFile] = File(...), title: str = Form(""), current_user: dict = Depends(get_current_user)):
    """The same question for files that have not been sent for good."""
    import hashlib

    received = await _received(files)
    with database() as conn:
        return _duplicates(conn, "", originals.content_hash([hashlib.sha256(data).hexdigest() for _, data in received]), title)


def staged_duplicates(recipe_id: str, title: str = "", current_user: dict = Depends(get_current_user)):
    with database() as conn:
        staged = _staged(conn, recipe_id, current_user)
        return _duplicates(conn, recipe_id, staged["content_hash"], title, details.read(conn, recipe_id)["source_url"])


def confirm(recipe_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Put a waiting import into the library. Its content becomes revision 1.

    Body: title, description, categories, tags, details and, for a text pattern, text as the person left it."""
    _fields(body, {"title", "description", "categories", "tags", "details", "text", "group_name"})
    title = _text(body.get("title", ""), "title", MAX_TITLE)
    if not title.strip():
        fail(400, "title_missing", "Title is required")
    description = _text(body.get("description") or "", "description", 100_000)
    categories, tags = (_text(body.get(key) or "", key, 10_000) for key in ("categories", "tags"))
    stated = details.check(body.get("details") or {})
    edited = None if body.get("text") is None else _text(body["text"], "text", MAX_TEXT_BYTES, required=True)
    return {"status": "confirmed", "recipe_id": _publish(recipe_id, title.strip(), description, categories, tags, stated, edited, current_user)}


def _publish(recipe_id: str, title: str, description: str, categories: str, tags: str, stated: dict, edited: str | None, user: dict) -> str:
    with SOURCE_LOCK:
        old = DATA_DIR / recipe_id
        moved = None
        try:
            with database(write=True) as conn:
                _staged(conn, recipe_id, user)
                final, new = _unique_recipe_dir(title)
                while conn.execute("SELECT 1 FROM recipes WHERE id=?", (final,)).fetchone():   # its folder is gone, but the pattern is not
                    final, new = _unique_recipe_dir(f"{title} {uuid.uuid4().hex[:4]}")
                for table in ("recipe_categories", "recipe_tags"):
                    conn.execute(f"DELETE FROM {table} WHERE recipe_id=?", (recipe_id,))
                conn.execute("UPDATE recipes SET id=?, title=?, description=? WHERE id=?", (final, title, description, recipe_id))
                for table in ("annotations", "recipe_text_versions"):
                    conn.execute(f"UPDATE {table} SET recipe_id=? WHERE recipe_id=?", (final, recipe_id))
                conn.execute("DELETE FROM import_queue WHERE recipe_id=?", (final,))   # a deleted pattern may have had this id
                conn.execute("UPDATE import_queue SET recipe_id=?, status='done' WHERE recipe_id=?", (final, recipe_id))
                _save_cats_tags(conn, final, categories, tags)
                details.save(conn, final, stated)
                _write_note(old, recipe_id, [])
                old.rename(new)
                moved = new
                # The first revision has the text as it arrived. What the person changed in it while confirming is the next one.
                revisions.record(conn, revisions.read_source(conn, final), user_id=user["id"])
                before = texts.saved(conn, final)
                if edited is not None and before and edited.replace("\r\n", "\n") != before["content"]:
                    texts.write(conn, final, edited.replace("\r\n", "\n"), before["format"], "manual", user["username"], before["language"])
                    revisions.record(conn, revisions.read_source(conn, final), user_id=user["id"])
                search.update(conn, final)
                _log_user_action(conn, user, "recipe_added", recipe_id=final, recipe_title=title, metadata={})
        except BaseException:
            if moved:
                moved.rename(old)
                (old / NOTE).unlink(missing_ok=True)
            raise
        (new / NOTE).unlink(missing_ok=True)
        return final


def discard(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """Give up a waiting import: the pattern, its folder and its stored files."""
    with SOURCE_LOCK:
        with database(write=True) as conn:
            _staged(conn, recipe_id, current_user)
            _remove_rows(conn, recipe_id)
            hashes = revisions.delete_revisions(conn, recipe_id)
            conn.execute("DELETE FROM recipes WHERE id=?", (recipe_id,))
            conn.execute("UPDATE import_queue SET status='discarded' WHERE recipe_id=?", (recipe_id,))
        with database(write=True) as conn:
            revisions.discard_unused(conn, hashes)
        shutil.rmtree(DATA_DIR / recipe_id, ignore_errors=True)
    return {"status": "discarded", "recipe_id": recipe_id}


def discard_all(user_id: str) -> None:
    with database() as conn:
        waiting = [row[0] for row in conn.execute("SELECT q.recipe_id FROM import_queue q JOIN recipes r ON r.id=q.recipe_id "
                                                  "WHERE q.status='staged' AND q.user_id=?", (user_id,))]
    for recipe_id in waiting:
        discard(recipe_id, {"id": user_id})


def _remove_rows(conn, recipe_id: str) -> None:
    for table in ("recipe_categories", "recipe_tags", "annotations", "recipe_text_versions", "recipe_viewer_progress"):
        conn.execute(f"DELETE FROM {table} WHERE recipe_id=?", (recipe_id,))


async def create_pattern(background_tasks: BackgroundTasks, title: str = Form(...), description: str = Form(""), categories: str = Form(""),
                         tags: str = Form(""), files: list[UploadFile] = File(...), current_user: dict = Depends(get_current_user)):
    """Upload and confirm in one step."""
    import asyncio

    if not title.strip():
        fail(400, "title_missing", "Title is required")
    received = await _received(files)

    def work():
        file_type, incoming = check(received)
        staged = stage(current_user, file_type, incoming, title.strip())
        try:
            return file_type, _publish(staged, title.strip(), description, categories, tags, details.check({}), None, current_user)
        except BaseException:
            discard(staged, current_user)
            raise
    file_type, recipe_id = await asyncio.to_thread(work)
    if file_type == "pdf":
        background_tasks.add_task(library._convert_pdf_to_pages, DATA_DIR / recipe_id)
    with database() as conn:
        return _get_recipe_full(recipe_id, conn, current_user)


# ── After a restart ──────────────────────────────────────────────────────────

def recover() -> None:
    """Finish or undo imports that a stopped server left half done. Startup only.

    The database decides: what it has committed stays, anything else goes. Imports that were
    waiting for confirmation are complete, so they simply keep waiting.
    """
    for note in list(DATA_DIR.glob(f"*/{NOTE}")):
        folder = note.parent
        with database() as conn:
            known = conn.execute("SELECT 1 FROM recipes WHERE id=?", (folder.name,)).fetchone()
            try:
                before = json.loads(note.read_text(encoding="utf-8"))["id"]
            except (OSError, ValueError, KeyError, TypeError):
                before = ""
            waiting = isinstance(before, str) and conn.execute(
                "SELECT 1 FROM recipes r JOIN import_queue q ON q.recipe_id=r.id WHERE r.id=? AND q.status='staged'", (before,)).fetchone()
        if known:
            note.unlink()
        elif waiting and not (DATA_DIR / before).exists():   # renamed for a confirmation that was never committed
            folder.rename(DATA_DIR / before)
            (DATA_DIR / before / NOTE).unlink(missing_ok=True)
        else:
            _forget_folder(folder)
