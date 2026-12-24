"""Taking patterns and one's own projects along, in forms that other programs can read.

Only the chosen pattern or project is read, and nothing is changed. A project can be exported
by its owner alone, administrators included in "nobody else". The database, accounts, sessions,
settings, stock and other people's projects are never part of an export; the administrator's
backup of everything is a different thing (app/backups).

The package is described in docs/EXPORT_FORMAT.md. Raise VERSION when its meaning changes.
"""
import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends
from fastapi.responses import Response, StreamingResponse

from app.auth.service import get_current_user
from app.community import adoption
from app.sharing import copies
from app.core import visibility
from app.core.paths import DATA_DIR
from app.projects import records, revisions
from app.projects import service as projects
from app.projects.revisions import SOURCE_LOCK, fail
from app.projects.service import database
from app.ravelry import origins
from app.recipes import details, originals, printing, texts
from app.recipes import files as library

SCHEMA, VERSION = "stitch-studio/export", 1
FORMATS = ("original", "text", "markdown", "pdf", "textpdf", "json", "zip")
KINDS = {"application/pdf": "pdf", "text/plain": "text", "text/markdown": "markdown", "text/html": "page"}
EXCLUDED = ["page_pictures", "thumbnails", "drawings_and_bookmarks", "private_pattern_notes", "other_revisions", "other_projects", "stock_and_materials",
            "accounts_and_settings"]
# The few words a generated PDF needs. The screens have their own translations.
WORDS = {
    "en": {"made": "Made by Stitch Studio from the pattern's text. This is not the original document.", "page": "Page {n} of {total}",
           "replaced": "Signs that this document cannot show appear as their Unicode number, for example [U+1F9F6].",
           "designer": "Designer", "source_name": "Source", "source_url": "Address", "difficulty": "Difficulty", "materials": "Materials", "gauge": "Gauge",
           "hook_sizes": "Hook sizes", "dimensions": "Finished size", "terminology": "Crochet terms"},
    "no": {"made": "Laget av Stitch Studio fra oppskriftens tekst. Dette er ikke originaldokumentet.", "page": "Side {n} av {total}",
           "replaced": "Tegn som dette dokumentet ikke kan vise, står som Unicode-nummer, for eksempel [U+1F9F6].",
           "designer": "Designer", "source_name": "Kilde", "source_url": "Adresse", "difficulty": "Vanskelighetsgrad", "materials": "Materialer", "gauge": "Heklefasthet",
           "hook_sizes": "Heklenåler", "dimensions": "Ferdig størrelse", "terminology": "Heklebegreper"},
    "de": {"made": "Von Stitch Studio aus dem Text der Anleitung erstellt. Dies ist nicht das Originaldokument.", "page": "Seite {n} von {total}",
           "replaced": "Zeichen, die dieses Dokument nicht darstellen kann, stehen als Unicode-Nummer da, zum Beispiel [U+1F9F6].",
           "designer": "Design", "source_name": "Quelle", "source_url": "Adresse", "difficulty": "Schwierigkeit", "materials": "Material", "gauge": "Maschenprobe",
           "hook_sizes": "Häkelnadeln", "dimensions": "Fertige Größe", "terminology": "Häkelbegriffe"},
    "fr": {"made": "Créé par Stitch Studio à partir du texte du modèle. Ce n'est pas le document original.", "page": "Page {n} sur {total}",
           "replaced": "Les signes que ce document ne peut pas afficher apparaissent sous leur numéro Unicode, par exemple [U+1F9F6].",
           "designer": "Création", "source_name": "Source", "source_url": "Adresse", "difficulty": "Difficulté", "materials": "Matériel", "gauge": "Échantillon",
           "hook_sizes": "Crochets", "dimensions": "Dimensions finies", "terminology": "Termes de crochet"},
    "es": {"made": "Creado por Stitch Studio a partir del texto del patrón. No es el documento original.", "page": "Página {n} de {total}",
           "replaced": "Los signos que este documento no puede mostrar aparecen con su número Unicode, por ejemplo [U+1F9F6].",
           "designer": "Diseño", "source_name": "Fuente", "source_url": "Dirección", "difficulty": "Dificultad", "materials": "Materiales", "gauge": "Muestra",
           "hook_sizes": "Ganchillos", "dimensions": "Medidas finales", "terminology": "Términos de ganchillo"},
    "hu": {"made": "A Stitch Studio készítette a minta szövegéből. Ez nem az eredeti dokumentum.", "page": "{n}. oldal, összesen {total}",
           "replaced": "Azok a jelek, amelyeket ez a dokumentum nem tud megjeleníteni, Unicode-számukkal szerepelnek, például [U+1F9F6].",
           "designer": "Tervező", "source_name": "Forrás", "source_url": "Cím", "difficulty": "Nehézség", "materials": "Anyagok", "gauge": "Szempróba",
           "hook_sizes": "Horgolótűk", "dimensions": "Kész méret", "terminology": "Horgolási kifejezések"},
}


# ── What is exported ─────────────────────────────────────────────────────────

def pattern(conn, recipe_id: str) -> dict:
    """The pattern as it is today."""
    recipe = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    folder = DATA_DIR / recipe_id
    names = library._source_image_names(folder, recipe["image_order"] or "") if recipe["file_type"] == "images" else []
    return {"id": recipe_id, "title": recipe["title"], "description": recipe["description"], "kind": recipe["file_type"], "revision": None,
            "details": details.read(conn, recipe_id), **_labels(conn, recipe_id), "originals": originals.available(conn, recipe_id),
            "images": [{"filename": name, "media_type": library.IMAGE_TYPES[Path(name).suffix.lower()], "path": folder / name,
                        "sha256": library._file_sha256(folder / name), "size": (folder / name).stat().st_size} for name in names],
            "text": texts.current(conn, recipe_id), "text_state": texts.state(conn, recipe_id), "community": adoption.provenance(conn, recipe_id),
            "shared_copy": copies.provenance(conn, recipe_id), "remix": _remix(conn, recipe_id), "provider_origin": origins.of(conn, recipe_id)}


def _remix(conn, recipe_id: str) -> dict | None:
    if not revisions.publishing(conn):
        return None
    from app.publishing import remixes   # it makes patterns with the services this module exports
    return remixes.provenance(conn, recipe_id)


def revision(conn, recipe_id: str, revision_id: str, user: dict) -> dict:
    """The pattern as one revision recorded it. Its labels are today's, because revisions do not record them.

    A project from the time when patterns were shared can be pinned to a pattern of somebody else. Then the
    revision is all there is: labels, and where the files came from, are that person's business."""
    row = conn.execute("SELECT * FROM pattern_revisions WHERE id=? AND recipe_id=?", (revision_id, recipe_id)).fetchone()
    if not row:
        fail(404, "revision_not_found", "Pattern revision not found")
    assets = [{**item, "path": revisions.blob_path(item["sha256"])} for item in revisions.assets_of(conn, revision_id)]
    role = lambda *names: [item for item in assets if item["role"] in names]
    facts = json.loads(row["facts_json"])
    own = visibility.has_pattern(conn, recipe_id, user)
    arrived = {item["sha256"]: item for item in originals.listed(conn, recipe_id)} if own else {}
    sources = []
    for item in role("source") or role("pdf", "image"):   # revisions from before originals were recorded have the files as found
        known = arrived.get(item["sha256"], {})
        sources.append({**item, "kind": KINDS.get(item["media_type"], "image"), "origin": known.get("origin", "found"),
                        "source_url": known.get("source_url", ""), "added_at": known.get("added_at", "")})
    text, pdf = None, next(iter(role("pdf")), None)
    if saved := role("text"):
        text = {"content": revisions.read_asset(saved[0]).decode("utf-8"), "unreadable": 0, **facts["text"]}
    elif pdf:
        text = texts.extracted(conn, pdf["sha256"])
        if not text and revisions.is_present(pdf) and (found := texts.read_pdf(pdf["path"]))["state"] == "text":
            text = {"content": found["content"], "format": "plain", "origin": "extracted", "language": "", "unreadable": found["unreadable"]}
    native = _native(conn, revision_id)
    native_source = next((item for item in assets if native and item['sha256'] == native['source_file_sha256']
                          and item['role'] in ('pdf', 'image', 'text', 'source')), None)
    return {"id": recipe_id, "title": row["title"], "description": row["description"], "kind": row["file_type"],
            "revision": {key: row[key] for key in ("id", "number", "origin", "captured_at")}, "native": native, 'native_source': native_source,
            "charts": _charts(conn, revision_id),
            "details": {**dict.fromkeys(details.LIMITS, ""), **facts.get("details", {})}, **(_labels(conn, recipe_id) if own else {"categories": [], "tags": []}),
            "originals": sources, "images": role("image"), "text": text, "text_state": text["origin"] if text else "none",
            "community": adoption.provenance(conn, recipe_id) if own else None, "shared_copy": copies.provenance(conn, recipe_id) if own else None,
            "remix": _remix(conn, recipe_id) if own else None, "provider_origin": origins.of(conn, recipe_id) if own else None}


def _native(conn, revision_id: str) -> dict | None:
    """The reviewed written pattern that approval stored beside this revision (since v0018), or None."""
    from app.native import transfers

    row = transfers.native_of(conn, revision_id)
    if not row:
        return None
    # One approved here is exported as it was approved. One passed on to its owner is exported as it was passed on, with
    # nothing about the document it was made from: somebody reviewed that conversion, not the owner of this copy.
    when = {"approved_at": row["approved_at"]} if row["kind"] == "approved" else {"received_at": row["received_at"], "reviewed_before_transfer": True}
    return {"schema": transfers.schema_of(row), "version": row.get('format_version',1), "sha256": row["native_sha256"], "size": row["native_size"], "advisory": row["advisory"],
            "source_revision_number": row["source_number"], "source_file_sha256": row["file_sha256"], **when}


def _charts(conn, revision_id: str) -> list[dict]:
    """The reviewed charts of this revision (since v0021), each exactly as it was approved: one selected region of one file."""
    from app.charts import service as charts

    if not charts.ready(conn):
        return []
    return [{"position": row["position"], "schema": 'stitch-chart-transfer' if row['kind'] == 'received' else "stitch-chart", "version": 1, "sha256": row["chart_sha256"], "size": row["chart_size"],
             "title": row["title"], "scope": "selected_region", "source_file_sha256": row["file_sha256"], "source_media_type": row["media_type"],
             "source_kind": row["source_kind"], "page": row["page"], "source_revision_number": row["source_number"], "advisory": row["advisory"],
             "approved_at": row["approved_at"], 'received_at': row.get('received_at'), "kept_from_earlier_version": bool(row["carried"])}
            for row in charts.charts_of(conn, revision_id)]


def _labels(conn, recipe_id: str) -> dict:
    names = lambda table, link, column: [row[0] for row in conn.execute(
        f"SELECT name FROM {table} JOIN {link} ON {column}=id WHERE recipe_id=? ORDER BY name", (recipe_id,))]
    return {"categories": names("categories", "recipe_categories", "category_id"), "tags": names("tags", "recipe_tags", "tag_id")}


PLACE = ("source", "asset", "page", "page_offset", "zoom", "quote", "native", "chart")


def _own_state(conn, project) -> dict:
    """The owner's progress as the server has it. Changes still waiting on a device are not here yet."""
    position = projects._position(conn, project["id"])
    kept, work = records.state(conn, project["id"]), []
    while page := records.work_from(conn, project["id"], len(work)):
        work += page
    return {
        **{key: project[key] for key in ("id", "name", "status", "started_at", "finished_at", "updated_at")},
        "parts": [{key: item[key] for key in ("name", "done", "done_at")} for item in kept["parts"]],
        "reminders": [{key: item[key] for key in ("note", "due_at", "state", "settled_at")} for item in kept["reminders"]],
        "work": [{key: item[key] for key in ("started_at", "ended_at", "note", "source")} for item in work if not item["removed"]],
        "worked_seconds": kept["worked_seconds"], "photos": kept["photos"],
        # The person's own working steps and bookmarks: places in this revision, never part of the pattern itself.
        "working_steps": [{key: item[key] for key in ("id", "label", "body", *PLACE)} for item in kept["cues"]],
        "bookmarks": [{key: item[key] for key in ("id", "name", *PLACE)} for item in kept["bookmarks"]],
        "counters": [dict(row) for row in conn.execute("SELECT key, label, value FROM project_counters WHERE project_id=? AND hidden=0 "
                                                       "ORDER BY position, key", (project["id"],))],
        "counter_revision": project["counter_revision"], "notes": projects._notes(conn, project["id"]), "reading_position": position}


# ── Files ────────────────────────────────────────────────────────────────────

def safe_name(name: str, longest: int = 120) -> str:
    """A name that any computer accepts and that cannot leave the folder it is unpacked into."""
    path = Path(name.replace("\\", "/").rsplit("/", 1)[-1])
    clean = lambda part: re.sub(r'[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069<>:"/\\|?*]', "_", part)
    suffix = clean(path.suffix)[:12]
    return (clean(path.stem).strip(" .")[:longest] or "pattern") + suffix


def _titled(subject: dict, suffix: str) -> str:
    return safe_name(re.sub(r"[./\\]", "_", subject["title"])) + suffix


def _bytes(item: dict) -> bytes:
    """Recorded files are checked against their hash, so a damaged file is never handed out as the original."""
    if item["path"].is_relative_to(revisions.REVISION_DIR):
        return revisions.read_asset(item)
    return item["path"].read_bytes()


def _headers(name: str, size: int | None = None) -> dict:
    plain = re.sub(r'[^A-Za-z0-9 ._()-]', "_", name)
    headers = {"Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}", "Cache-Control": "private, no-store"}
    return {**headers, "Content-Length": str(size)} if size is not None else headers


def _file(data: bytes, name: str, media_type: str) -> Response:
    # A web page is handed out as a plain file: no browser may open it as a page of this server.
    return Response(data, media_type="application/octet-stream" if media_type == "text/html" else media_type, headers=_headers(name))


def _zip(entries: list[tuple[str, bytes | dict]], name: str) -> StreamingResponse:
    """entries: path in the archive, and bytes or a file to read. Files are read one at a time."""
    output = tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, content in entries:
                stored = not isinstance(content, bytes) and not content["media_type"].startswith("text/")   # pictures and PDFs are packed already
                archive.writestr(path, content if isinstance(content, bytes) else _bytes(content), zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
        size = output.tell()
        output.seek(0)
    except BaseException:
        output.close()
        raise

    def read():
        with output:
            while chunk := output.read(256 * 1024):
                yield chunk
    return StreamingResponse(read(), media_type="application/zip", headers=_headers(name, size))


def _numbered(items: list[dict]) -> list[str]:
    """Names in order. The number keeps the order, and keeps two files of one name apart."""
    digits = max(2, len(str(len(items))))
    return [f"{index:0{digits}d}-{safe_name(item['filename'])}" for index, item in enumerate(items, 1)]


def _terms(community: dict) -> str:
    """Whose a starter pattern is, and what people may do with it."""
    return "\n".join([community["attribution"], community["terms_name"], "", community["terms"].strip(), ""])


# What the person who shared a pattern said about where it comes from. Nobody checked it.
STATED = {"unknown": "origin not stated, for looking at only", "own_work": "the sharer says they made it",
          "permitted": "the sharer says they have permission to share it", "community": "a Community pattern, on its terms",
          "shared_copy": "shared with the sharer before, on the terms below"}


def _carries_terms(content: str | bytes, community: dict) -> bool:
    """Whether the whole attribution is there: whose it is, the name of its terms and the terms themselves. One of them is not enough."""
    parts = [community[key].strip() for key in ("attribution", "terms_name", "terms") if community.get(key, "").strip()]
    return all((part.encode("utf-8") if isinstance(content, bytes) else part) in content for part in parts)


def _community_of(subject: dict) -> dict | None:
    """The Community terms a pattern carries: its own adoption, or what a shared copy brought along."""
    return subject["community"] or (subject.get("shared_copy") or {}).get("community")


def _history(shared: dict) -> list[str]:
    """Every step a shared copy went through, the latest first, each with its sharer, terms and permissions. Nobody checked what sharers declared."""
    lines, step = [], copies.hop(shared)
    while step:
        if set(step) == {"remix"}:   # a remix was shared, and copied: its own chain, oldest first
            from app.publishing import rights
            for item in rights.for_owner(step["remix"]):
                name = {"community": "Community pattern", "shared": "Shared pattern", "remix": "Remix"}.get(item["kind"], item["kind"])
                credit = item.get("by") or item["credit"].get("attribution", "")
                lines.append(f"Before that, {name.lower()}: \u201c{item.get('title', '')}\u201d" + (f" · {credit}" if credit else ""))
                if item.get("terms_name"):
                    lines.append(f"  Terms: {item['terms_name']}")
                if item.get("conditions"):
                    lines.append(f"  Conditions: {item['conditions']}")
            break
        by = " · ".join(value for value in (step["credit"].get("designer", ""), step["credit"].get("source_name", ""), step["credit"].get("source_url", "")) if value)
        allowed = ", ".join(["view", *(right for right in ("copy", "derive", "republish") if step["rights"].get(right))])
        lines.append(f"{'Shared' if not lines else 'Before that, shared'} by {step['shared_by']}: \u201c{step['title']}\u201d, version {step['version']}"
                     + (f" · {by}" if by else ""))
        lines.append(f"  Origin: {STATED.get(step['basis'], step['basis'])}" + (f": \u201c{step['statement']}\u201d" if step["statement"] else ""))
        lines.append(f"  Allowed: {allowed}")
        if (step.get("public_reference") or {}).get("conditions"):
            lines.append(f"  Conditions for a published remix: {step['public_reference']['conditions']}")
        step = step["earlier"]
    return lines


def _remix_terms(subject: dict) -> str:
    """Whose work a remix is made from, every step with its credit and terms, and the terms in full. Nothing is left out."""
    remix = subject.get("remix")
    if not remix:
        return ""
    lines = ["A remix, made in Stitch Studio", f"Remix by: {remix['credit']}", *([f"Changes: {remix['changes']}"] if remix["changes"] else []),
             "Whether what it comes from was tested says nothing about this remix: only making it tests it.", "", "Made from, the earliest first:"]
    full = {}
    for number, step in enumerate(remix["lineage"], 1):
        credit = " · ".join(value for value in step.get("credit", {}).values() if value)
        by = step.get("by") or step.get("shared_by") or ""
        name = {"community": "Community pattern", "shared": "Shared pattern", "remix": "Remix"}.get(step["kind"], step["kind"])
        lines.append(f"{number}. {name} “{step.get('title', '')}”" + (f", version {step['version']}" if step.get("version") else "")
                     + (f" · {credit}" if credit else "") + (f" · by {by}" if by else ""))
        if step.get("terms_name"):
            lines.append(f"   Terms: {step['terms_name']}")
        if step.get("statement"):
            lines.append(f"   Stated: {step['statement']}")
        if step.get("conditions"):
            lines.append(f"   Conditions: {step['conditions']}")
        if step.get("changes"):
            lines.append(f"   Changes: {step['changes']}")
        if step.get("terms"):
            full.setdefault(step["terms"], step.get("terms_name", ""))
    for terms, name in full.items():
        lines += ["", f"--- {name} ---", terms.strip()]
    return "\n".join([*lines, ""])


def _shared_terms(subject: dict) -> str:
    """The sharing history of a copy as a text of its own, for files that go along with the pattern."""
    shared = subject.get("shared_copy")
    return "\n".join(["Shared with you in Stitch Studio", *_history(shared), ""]) if shared else ""


def _with_terms(subject: dict) -> dict:
    """A copy from the Community catalog or from somebody's share does not leave without its terms and history,
    also when somebody took them out of the text."""
    community, text, history, remix = _community_of(subject), subject["text"], _shared_terms(subject), _remix_terms(subject)
    if not text:
        return subject
    parts = [part for part in ((_terms(community) if community and not _carries_terms(text["content"], community) else ""),
                               (history if history and history.strip() not in text["content"] else ""),
                               (remix if remix and remix.strip() not in text["content"] else "")) if part]
    if not parts:
        return subject
    ending = "".join(f"\n\n---\n\n{part if text['format'] == 'plain' else _markdown({'format': 'plain', 'content': part})}" for part in parts)
    return {**subject, "text": {**text, "content": text["content"].rstrip("\n") + ending}}


def originals_answer(subject: dict) -> Response:
    """The files exactly as they came. Terms and a sharing history go beside them, never into them."""
    items = subject["originals"]
    if not items:
        fail(404, "no_originals", "This pattern has no files")
    community, history = _community_of(subject), _shared_terms(subject)
    beside = [*([("terms.txt", _terms(community).encode("utf-8"))] if community and not any(_carries_terms(_bytes(item), community) for item in items) else []),
              *([("shared.txt", history.encode("utf-8"))] if history else []),
              *([("remix.txt", _remix_terms(subject).encode("utf-8"))] if subject.get("remix") else [])]
    if beside:
        return _zip([*zip(_numbered(items), items), *beside], _titled(subject, ".zip"))
    if len(items) == 1:
        return _file(_bytes(items[0]), safe_name(items[0]["filename"]), items[0]["media_type"])
    return _zip(list(zip(_numbered(items), items)), _titled(subject, ".zip"))


def _markdown(text: dict) -> str:
    """The text as Markdown. Plain text gets its marks escaped, so that an asterisk of the pattern stays an asterisk."""
    if text["format"] != "plain":
        return text["content"]
    lines = []
    for line in text["content"].split("\n"):
        line = re.sub(r"([\\`*_\[\]<>|~#])", r"\\\1", line)
        line = re.sub(r"^(\s*)([-+]|\d+(?=[.)]\s))", lambda mark: mark[1] + (f"\\{mark[2]}" if mark[2] in "-+" else mark[2] + "\\"), line)
        lines.append(re.sub(r"^ {4,}|^\t+", lambda space: "\u00a0" * 4 * max(1, space[0].count("\t")) if "\t" in space[0] else "\u00a0" * len(space[0]), line))
    return re.sub(r"(?<=[^\n])\n(?=[^\n])", "  \n", "\n".join(lines))


def _text(subject: dict) -> dict:
    if not subject["text"]:
        fail(409, "text_unavailable", "This pattern has no readable text. A scan stays a picture until somebody types its text.", text_state=subject["text_state"])
    return subject["text"]


def _images_pdf(subject: dict) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        names = []
        for index, item in enumerate(subject["images"], 1):
            names.append(f"{index:03d}{Path(item['filename']).suffix.lower()}")
            (Path(folder) / names[-1]).write_bytes(_bytes(item))
        try:
            return library._convert_images_to_pdf(Path(folder), names).read_bytes()
        except ValueError as exc:
            fail(422, "pdf_pictures", str(exc))


def _text_pdf(subject: dict, language: str) -> bytes:
    text, words = _text(subject), WORDS.get(language, WORDS["en"])
    stated = {**subject["details"], "terminology": subject["details"]["terminology"].upper()}
    about = [f"{words[key]}: {value}" for key, value in stated.items() if value]
    if community := _community_of(subject):
        about.append(f"{community['attribution']} · {community['terms_name']}")
    if shared := subject.get("shared_copy"):
        about.extend(_history(shared))
    if subject.get("remix"):
        about.extend(line for line in _remix_terms(subject).split("\n") if line.strip())
    return printing.pdf_of_text(subject["title"], about, text["content"], text["format"], words)


def _package(subject: dict, project: dict | None, with_files: bool, attached: list | None = None) -> tuple[dict, list]:
    """The manifest, and the files it names when they go into the same archive.

    attached (ST-160): the patterns added to the project, as (link, revision(), place) each. They go in like its own,
    each in attachments/NN/, with the version it is pinned to and the place the person is at in it."""
    entries = []

    def adder(files: list, prefix: str):
        def add(role: str, path: str, item: dict, **more):
            entries.append((prefix + path, item))
            files.append({"role": role, **({"path": prefix + path} if with_files else {}), "filename": item["filename"], "media_type": item["media_type"],
                          "sha256": item["sha256"], "size": item["size"], **more})
        return add

    def pack(subject: dict, prefix: str):
        files = []
        add = adder(files, prefix)
        for name, item in zip(_numbered(subject["originals"]), subject["originals"]):
            add("original", f"originals/{name}", item, **{key: item.get(key, "") for key in ("origin", "source_url", "added_at")})
        unchanged = [item["sha256"] for item in subject["originals"]]
        if [item["sha256"] for item in subject["images"]] != unchanged:   # turned, cropped, reordered or removed since
            for name, item in zip(_numbered(subject["images"]), subject["images"]):
                add("edited_image", f"images/{name}", item)
        text = subject["text"]
        if text and with_files:
            data = text["content"].encode("utf-8")
            add("text", f"text/pattern{texts.SUFFIX[text['format']]}", {"filename": f"pattern{texts.SUFFIX[text['format']]}", "sha256": hashlib.sha256(data).hexdigest(),
                "media_type": "text/plain" if text["format"] == "plain" else "text/markdown", "size": len(data)}, origin=text["origin"])
            entries[-1] = (entries[-1][0], data)
        for role, path, words in (("terms", "terms.txt", _terms(_community_of(subject)) if _community_of(subject) else ""), ("shared_terms", "shared.txt", _shared_terms(subject)),
                                  ("remix_terms", "remix.txt", _remix_terms(subject))):
            if words and with_files:
                data = words.encode("utf-8")
                add(role, path, {"filename": path, "media_type": "text/plain", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
                entries[-1] = (entries[-1][0], data)
        if native := subject.get("native"):   # the written pattern, exactly as it was approved or passed on
            name = "pattern.stitch-native.json" if native["schema"] == "stitch-native" else "pattern.stitch-native-transfer.json"
            add("native", f"native/{name}", {"filename": name, "media_type": "application/json",
                "sha256": native["sha256"], "size": native["size"], "path": revisions.blob_path(native["sha256"])})
            if source := subject.get('native_source'):
                if not any(item['sha256'] == source['sha256'] for item in files):
                    suffix = '.pdf' if source['media_type'] == 'application/pdf' else Path(source['filename']).suffix
                    add('native_source', f'native/source{suffix}', source)
        for chart in subject.get("charts") or []:   # each reviewed chart, exactly as it was approved
            kind = 'stitch-chart-transfer' if chart['schema'] == 'stitch-chart-transfer' else 'stitch-chart'
            name = f"chart-{chart['position'] + 1}.{kind}.json"
            add("chart", f"charts/{name}", {"filename": name, "media_type": "application/json", "sha256": chart["sha256"], "size": chart["size"],
                "path": revisions.blob_path(chart["sha256"])}, source_file_sha256=chart["source_file_sha256"], page=chart["page"])
        return files, text, add

    def described(subject: dict) -> dict:
        return {**{key: subject[key] for key in ("id", "title", "description", "kind", "categories", "tags")},
                "details": {key: value or None for key, value in subject["details"].items()}, "community": subject["community"],
                "shared_copy": subject.get("shared_copy"), **({"remix": subject["remix"]} if subject.get("remix") else {}),
                # ST-169: imported from the owner's own Ravelry library, for their own use (pattern_provider_origins).
                **({"provider_origin": subject["provider_origin"]} if subject.get("provider_origin") else {})}

    def written(subject: dict, text) -> dict:
        return {"state": subject["text_state"], "format": text["format"] if text else None, "unreadable_characters": text["unreadable"] if text else 0,
                "content": text["content"] if text else None}

    files, text, add = pack(subject, "")
    attachments = []
    for number, (link, other, place) in enumerate(attached or [], 1):
        more, more_text, _ = pack(other, f"attachments/{number:02d}/")
        attachments.append({"id": link["id"], "added_at": link["added_at"], "pattern": described(other), "revision": other["revision"],
                            **({"native": other["native"]} if other.get("native") else {}), **({"charts": other["charts"]} if other.get("charts") else {}),
                            "text": written(other, more_text), "files": more, "reading_position": place})
    pictured = project["photos"][::-1] if project else []   # the earliest first
    if project:
        project = {key: value for key, value in project.items() if key != "photos"}
    for number, item in enumerate(pictured, 1):
        name = f"{item['taken_on'] or item['created_at'][:10]}.jpg"
        add("progress_photo", f"photos/{number:03d}-{name}", {"filename": name, "media_type": "image/jpeg", "sha256": item["sha256"], "size": item["size"],
            "path": revisions.blob_path(item["sha256"])}, caption=item["caption"], taken_on=item["taken_on"], added_at=item["created_at"])
    manifest = {
        "schema": SCHEMA, "version": VERSION, "exported_at": revisions.now(),
        "pattern": described(subject),
        "revision": subject["revision"],
        **({"native": subject["native"]} if subject.get("native") else {}),
        **({"charts": subject["charts"]} if subject.get("charts") else {}),
        "text": written(subject, text),
        "files": files, "project": project,
        # ST-160: the patterns added to the project, each pinned. Only in a project's own package, never in a pattern's.
        **({"attachments": attachments} if project is not None else {}),
        "included": [*(["original_files"] if with_files else ["file_descriptions"]), *(["text"] if text else []),
                     *(["approved_written_pattern"] if subject.get("native") else []), *(["approved_charts"] if subject.get("charts") else []), *(["own_project_state_saved_on_the_server", "own_working_steps_and_project_bookmarks"] if project else []),
                     *(["progress_photos" if with_files else "progress_photo_descriptions"] if pictured else []),
                     *(["patterns_added_to_the_project"] if attachments else [])],
        "excluded": [*EXCLUDED, *([] if text else ["text_not_available"]), *([] if project else ["project_state"]),
                     *([] if with_files else ["file_contents"])],
    }
    return manifest, entries


def _answer(subject: dict, wanted: str, language: str, project: dict | None = None, attached: list | None = None) -> Response:
    name = lambda suffix: _titled(subject, suffix)
    if wanted == "original":
        return originals_answer(subject)
    if wanted in ("text", "markdown", "textpdf", "pdf"):
        subject = _with_terms(subject)
    if wanted == "text":
        text = _text(subject)
        return _file(printing.plain_text(text["content"], text["format"]).encode("utf-8"), name(".txt"), "text/plain")
    if wanted == "markdown":
        return _file(_markdown(_text(subject)).encode("utf-8"), name(".md"), "text/markdown")
    if wanted == "textpdf" or (wanted == "pdf" and subject["kind"] == "text"):
        return _file(_text_pdf(subject, language), name(" (Stitch Studio).pdf"), "application/pdf")
    if wanted == "pdf":
        pdf = next((item for item in subject["originals"] if item["kind"] == "pdf"), None)
        if pdf:
            return _file(_bytes(pdf), safe_name(pdf["filename"]), "application/pdf")
        if not subject["images"]:
            fail(404, "no_originals", "This pattern has no files")
        return _file(_images_pdf(subject), name(" (Stitch Studio).pdf"), "application/pdf")
    manifest, entries = _package(subject, project, wanted == "zip", attached)
    data = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    if wanted == "json":
        return _file(data, name(".json"), "application/json")
    return _zip([("manifest.json", data), *entries], name(".zip"))


# ── Routes ───────────────────────────────────────────────────────────────────

def _format(value: str) -> str:
    if value not in FORMATS:
        fail(400, "invalid_request", f"format must be one of {', '.join(FORMATS)}")
    return value


def export_pattern(recipe_id: str, format: str = "original", revision_id: str = "", current_user: dict = Depends(get_current_user)):
    """The person's own pattern as it is now, or as one of its revisions."""
    wanted = _format(format)
    with SOURCE_LOCK, database() as conn:
        projects._require_pattern(conn, recipe_id, current_user)
        subject = revision(conn, recipe_id, revision_id, current_user) if revision_id else pattern(conn, recipe_id)
        return _answer(subject, wanted, current_user.get("language") or "en")


def export_project(project_id: str, format: str = "zip", current_user: dict = Depends(get_current_user)):
    """The owner's project: the revision it is pinned to and, in a package, the progress the server has.

    A package (zip or json) also has every pattern added to it (ST-160). A single file (the original, a PDF or the text)
    is of the project's own pattern only, as before."""
    wanted = _format(format)
    with SOURCE_LOCK, database() as conn:
        project = projects._own(conn, project_id, current_user)
        subject = revision(conn, project["recipe_id"], project["revision_id"], current_user)
        attached = []
        if wanted in ("zip", "json") and revisions._linked(conn):
            from app.projects import linked
            for link in conn.execute("SELECT * FROM project_patterns WHERE project_id=? ORDER BY added_at, id", (project_id,)).fetchall():
                attached.append((link, revision(conn, link["recipe_id"], link["revision_id"], current_user), linked.place(conn, link["id"])))
        return _answer(subject, wanted, current_user.get("language") or "en", _own_state(conn, project), attached)


def list_originals(recipe_id: str, current_user: dict = Depends(get_current_user)):
    with SOURCE_LOCK, database() as conn:
        projects._require_pattern(conn, recipe_id, current_user)
        return {"originals": [{key: item[key] for key in originals.PUBLIC} for item in originals.available(conn, recipe_id)]}


def revision_text(recipe_id: str, revision_id: str, current_user: dict = Depends(get_current_user)):
    """The text a revision recorded, for reading the pattern's history."""
    with database() as conn:
        projects._require_pattern(conn, recipe_id, current_user)
        subject = revision(conn, recipe_id, revision_id, current_user)
    return {"revision": subject["revision"], "title": subject["title"], "text": subject["text"]}
