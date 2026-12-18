"""A new private pattern made from stored files: a copy of a shared version, a remix, or a copy of a Community version
whose instructions are files.

The new pattern is ordinary: its files are recorded as originals, its text and details are written, it is found by search
and gets its first revision, so reading, editing, projects, exports and backups treat it like any other. The caller holds
SOURCE_LOCK and the transaction, says where it comes from, and cleans up the folder if anything fails."""
import json
import re
import uuid

from app.core import visibility
from app.core.paths import DATA_DIR
from app.projects import revisions
from app.projects.revisions import now
from app.recipes import details, importing, originals, search, texts
from app.recipes import files as library


def picture_name(asset: dict, taken: set[str]) -> str:
    name = asset["filename"] if re.fullmatch(r"[\w .()-]{1,120}\.(?:jpe?g|png|webp)", asset["filename"], re.I) else f"image-{asset['position'] + 1:03d}.jpg"
    while name.lower() in taken or name == "thumbnail.jpg":
        name = f"{uuid.uuid4().hex[:8]}-{name}"
    taken.add(name.lower())
    return name


def make(conn, recipe_id: str, user: dict, *, title: str, description: str, file_type: str, assets: list[dict], text: dict | None,
         stated: dict, origin: str) -> None:
    """assets: stored files with role 'pdf' or 'image' (filename, media_type, sha256, size, position). text: content, format,
    language, and whether it is the pattern itself (file_type 'text') or only written beside the files."""
    folder = DATA_DIR / recipe_id
    folder.mkdir(parents=True)
    importing._write_note(folder, recipe_id, [asset["sha256"] for asset in assets])
    incoming, pictures, taken = [], [], set()
    for asset in sorted(assets, key=lambda item: (item["role"], item["position"])):
        data = revisions.read_asset(asset)
        if asset["role"] == "pdf":
            (folder / "recipe.pdf").write_bytes(data)
            incoming.append({"kind": "pdf", "filename": asset["filename"], "media_type": "application/pdf", "data": data, "stored_as": "recipe.pdf"})
        else:
            name = picture_name(asset, taken)
            (folder / name).write_bytes(data)
            pictures.append(name)
            incoming.append({"kind": "image", "filename": asset["filename"], "media_type": asset["media_type"], "data": data, "stored_as": name})
    if text is not None and file_type == "text":
        plain = text["format"] == "plain"
        incoming.append({"kind": "text" if plain else "markdown", "filename": text["filename"],
                         "media_type": "text/plain" if plain else "text/markdown", "data": text["content"].encode("utf-8")})
    thumbnail = library._generate_thumbnail(folder, file_type) if file_type in ("pdf", "images") else ""
    conn.execute("INSERT INTO recipes (id, title, description, file_type, thumbnail_path, created_date, content_hash, image_order) VALUES (?,?,?,?,?,?,?,?)",
                 (recipe_id, title, description, file_type, thumbnail, now(), "", json.dumps(pictures) if pictures else ""))
    visibility.own_pattern(conn, recipe_id, user)
    recorded = originals.add(conn, recipe_id, incoming, origin, user_id=user["id"])
    conn.execute("UPDATE recipes SET content_hash=? WHERE id=?", (originals.content_hash([item["sha256"] for item in recorded]), recipe_id))
    for item in recorded:
        if item["kind"] == "pdf" and not conn.execute("SELECT 1 FROM pdf_facts WHERE sha256=?", (item["sha256"],)).fetchone():
            texts.remember_pdf(conn, item["sha256"], texts.read_pdf(folder / "recipe.pdf"))
    if text is not None:
        texts.write(conn, recipe_id, text["content"], text["format"] or "plain", "original", user["username"], text.get("language", ""))
    details.save(conn, recipe_id, details.check(stated))
    search.update(conn, recipe_id)
    revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=user["id"])


def revision_files(conn, revision) -> tuple[list[dict], dict | None, dict]:
    """The files, text and stated details of one recorded version, as make() takes them. Pages and thumbnails are drawn
    from the files again; the files as they first came ('source') are not part of a version that is passed on."""
    facts = json.loads(revision["facts_json"] or "{}")
    assets, text = [], None
    for asset in revisions.assets_of(conn, revision["id"]):
        if asset["role"] in ("pdf", "image"):
            assets.append(asset)
        elif asset["role"] == "text":
            about = facts.get("text", {})
            text = {"content": revisions.read_asset(asset).decode("utf-8"), "format": about.get("format") or "plain",
                    "language": about.get("language", ""), "filename": asset["filename"]}
    return assets, text, facts.get("details", {})
