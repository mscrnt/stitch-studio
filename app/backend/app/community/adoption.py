"""A person's own copy of a catalog entry.

The copy is an ordinary pattern with an original, a text and a first revision, so reading,
editing, projects, exports and backups treat it like any other. It belongs to one person
(app/core/visibility.py). Every request to add one is remembered: asked again it makes
nothing, also when the person has deleted the copy in between.
"""
import hashlib
import json
import re
import uuid

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.community import catalog
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.core.paths import DATA_DIR
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier, _integer, _text
from app.recipes import details, importing, originals, search, texts


def add(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: operation_id (made by the client and sent again with every retry), entry_id, and the version the person looked at."""
    _fields(body, {"operation_id", "entry_id", "version"})
    operation = _identifier(body.get("operation_id"), "operation_id")
    entry_id, version = _text(body.get("entry_id"), "entry_id", 200, required=True), _integer(body.get("version"), "version", 1, 2**53)
    recipe_id = str(uuid.uuid4())
    folder = DATA_DIR / recipe_id
    with SOURCE_LOCK:
        try:
            with database(write=True) as conn:
                if earlier := _answered(conn, current_user, operation, entry_id):
                    return earlier
                living = conn.execute("SELECT * FROM community_adoptions WHERE user_id=? AND entry_id=? AND recipe_id IS NOT NULL",
                                      (current_user["id"], entry_id)).fetchone()
                if living:   # added in another window. This request is answered, too
                    conn.execute("INSERT INTO community_requests VALUES (?,?,?)", (current_user["id"], operation, living["id"]))
                    return _answer(living, created=False, conn=conn)
                entry = conn.execute(f"SELECT * FROM community_entries e WHERE e.id=? AND {catalog.OFFERED}", (entry_id,)).fetchone()
                if not entry:
                    fail(404, "community_not_found", "This pattern is not offered any more")
                if entry["published_version"] != version:
                    fail(409, "community_changed", "There is a newer version of this pattern. Look at it first", version=entry["published_version"])
                adoption = _make(conn, recipe_id, catalog.version_of(conn, entry_id, version), current_user)
                conn.execute("INSERT INTO community_requests VALUES (?,?,?)", (current_user["id"], operation, adoption["id"]))
                answer = _answer(adoption, created=True, conn=conn)
        except BaseException:
            if folder.exists():
                importing._forget_folder(folder)
            raise
        (folder / importing.NOTE).unlink(missing_ok=True)
    return answer


def _answered(conn, user: dict, operation: str, entry_id: str) -> dict | None:
    row = conn.execute("SELECT a.* FROM community_requests r JOIN community_adoptions a ON a.id=r.adoption_id WHERE r.user_id=? AND r.operation_id=?",
                       (user["id"], operation)).fetchone()
    if not row:
        return None
    if row["entry_id"] != entry_id:
        fail(409, "operation_reused", "This request was already used for another pattern")
    if row["recipe_id"] is None:
        fail(409, "community_copy_deleted", "This copy was added and then deleted. Add the pattern again to get a new one")
    return _answer(row, created=False, conn=conn)


def _answer(adoption, created: bool, conn=None) -> dict:
    from app.sharing import copies   # it reads adoptions too

    native = copies.native_revision(conn, adoption["recipe_id"], "community") if conn is not None else {}
    return {"recipe_id": adoption["recipe_id"], "entry_id": adoption["entry_id"], "version": adoption["version"], "created": created, **native}


def _make(conn, recipe_id: str, version: dict, user: dict) -> dict:
    """The copy with its folder. A note in the folder lets importing.recover() clean up after a server that stopped in here."""
    if version.get("instructions", "text") != "text":
        # The PDF or the pictures are the pattern: the copy is made from exactly those files of the version.
        from app.recipes import making
        media = [dict(row) for row in conn.execute("SELECT * FROM community_version_media WHERE entry_id=? AND number=? AND role IN ('pdf', 'image') "
                                                   "ORDER BY position", (version["entry_id"], version["number"]))]
        making.make(conn, recipe_id, user, title=version["title"], description=version["summary"],
                    file_type="pdf" if version["instructions"] == "pdf" else "images", assets=media, text=None,
                    stated=json.loads(version["details_json"]), origin="community")
        return _adopted(conn, recipe_id, version, user)
    folder, content = DATA_DIR / recipe_id, version["content"].encode("utf-8")
    sha256, plain = hashlib.sha256(content).hexdigest(), version["format"] == "plain"
    folder.mkdir(parents=True)
    importing._write_note(folder, recipe_id, [sha256])
    conn.execute("INSERT INTO recipes (id, title, description, file_type, created_date, content_hash) VALUES (?,?,?,'text',?,?)",
                 (recipe_id, version["title"], version["summary"], now(), originals.content_hash([sha256])))
    visibility.own_pattern(conn, recipe_id, user)
    name = re.sub(r"[^\w .()-]", "_", version["title"]).strip(" .")[:80] or "pattern"
    originals.add(conn, recipe_id, [{"kind": "text" if plain else "markdown", "filename": f"{name}{'.txt' if plain else '.md'}",
                                     "media_type": "text/plain" if plain else "text/markdown", "data": content}], "community", user_id=user["id"])
    texts.write(conn, recipe_id, version["content"], version["format"], "original", user["username"], version["language"])
    details.save(conn, recipe_id, json.loads(version["details_json"]))
    search.update(conn, recipe_id)
    revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=user["id"])
    return _adopted(conn, recipe_id, version, user)


def _adopted(conn, recipe_id: str, version: dict, user: dict) -> dict:
    # The written pattern published with the version goes along, as it was published, in a revision of the copy of its own.
    passed = catalog.native_sha256(conn, version["entry_id"], version["number"])
    charts = [row['transfer_sha256'] for row in catalog.charts_of(conn, version['entry_id'], version['number'])]
    if passed or charts:
        from app.charts import passing

        recorded = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=user["id"])
        passing.receive(conn, recipe_id, recorded, passed, charts, "community", user)
    adoption = {"id": str(uuid.uuid4()), "user_id": user["id"], "entry_id": version["entry_id"], "version": version["number"],
                "recipe_id": recipe_id, "adopted_at": now()}
    conn.execute(f"INSERT INTO community_adoptions ({', '.join(adoption)}) VALUES ({','.join('?' * len(adoption))})", tuple(adoption.values()))
    _log_user_action(conn, user, "personal_pattern_added", recipe_id=recipe_id, recipe_title=version["title"],
                     metadata={"entry": version["entry_id"], "version": version["number"]})
    return adoption


def provenance(conn, recipe_id: str) -> dict | None:
    """Where a copy comes from and on which terms. It stays the same when the person edits the copy or the entry changes."""
    row = conn.execute("SELECT a.entry_id, a.version, a.adopted_at, v.title, v.attribution, v.permission, v.terms_name, v.terms, v.tested, v.language "
                       "FROM community_adoptions a JOIN community_versions v ON v.entry_id=a.entry_id AND v.number=a.version WHERE a.recipe_id=?",
                       (recipe_id,)).fetchone()
    return {**dict(row), "tested": bool(row["tested"])} if row else None
