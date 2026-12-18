"""Adding products to the catalog from a CSV file that an administrator uploads (ARCHITECTURE.md, ADR-016).

Only uploaded bytes are read: never a path on the server or an address. The file is kept as it came, in the protected store
of files that never change, and read with Python's csv module as UTF-8 (with or without a byte order mark), every cell as
text, so that leading zeros stay. Nothing is detected: the administrator maps each column to a catalog fact and chooses the
unit of each measurement. The preview shows every row with its problems, duplicates and how it relates to the catalog.

Uploading and previewing approve nothing. Confirming names the exact preview (its hash): in one transaction, every row is
checked again against the catalog as it is now, and if any changed, nothing is written and the rows that changed are named.
New products become entries; a row that differs from an approved revision replaces it only when the administrator chose so
for that row, against that revision, so a later correction is never overwritten by an older file. Rows with problems are
left out only when the administrator says so. Each revision records the import and row it came from.

A preview that is not confirmed is forgotten after 24 hours, with the file. A confirmed import keeps the file for 90 days,
then only its counts, dates and the provenance of what it published. A preview belongs to the administrator who made it,
in this library: after a restore, or for anybody else, it cannot be confirmed."""
import csv
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, File, Form, Query, UploadFile

from app.catalog import fields as facts
from app.catalog import service
from app.core import assets, library
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.moderation.review import admin, admin_now
from app.projects import revisions
from app.projects.revisions import now
from app.projects.service import _EVENT_ID, _fields, _identifier, _integer
from app.social import media, shown as ids

MOST_BYTES, MOST_ROWS, MOST_COLUMNS, LONGEST_CELL, MOST_OPEN = 5 * 1024 * 1024, 10_000, 40, 500, 3
PREVIEW_HOURS, KEEP_DAYS, SAMPLE, PAGE = 24, 90, 20, 200
OPEN = ("uploaded", "previewed")
MAPPED = {"barcode", "barcode_type", *facts.FIELDS}
TYPE_NAMES = {"ean13": "ean13", "ean-13": "ean13", "ean8": "ean8", "ean-8": "ean8", "upca": "upca", "upc-a": "upca", "upce": "upce", "upc-e": "upce"}
PROBLEMS = ("invalid", "duplicate")


def _later(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def parse(data: bytes) -> tuple[list[str], list[list[str]]]:
    """The header and the rows, as text. Refuses a file that is not UTF-8 CSV within the limits; a row with another number
    of cells is kept, and its preview says so."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail(400, "catalog_import_encoding", "Save the file as UTF-8 CSV")
    if "\x00" in text:
        fail(400, "catalog_import_unreadable", "This is not a CSV file")
    try:
        table = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as exc:
        fail(400, "catalog_import_unreadable", f"The file cannot be read as CSV: {str(exc)[:100]}")
    if not table or not any(cell.strip() for cell in table[0]):
        fail(400, "catalog_import_empty", "The first row must name the columns")
    header, rows = table[0], table[1:]
    if len(header) > MOST_COLUMNS:
        fail(400, "catalog_import_columns", f"At most {MOST_COLUMNS} columns")
    if len(rows) > MOST_ROWS:
        fail(413, "catalog_import_rows", f"At most {MOST_ROWS} rows")
    if not rows:
        fail(400, "catalog_import_empty", "The file has no rows below its column names")
    for number, row in enumerate(table):
        if len(row) > MOST_COLUMNS or any(len(cell) > LONGEST_CELL for cell in row):
            fail(400, "catalog_import_cell", f"Row {number}: at most {MOST_COLUMNS} cells of at most {LONGEST_CELL} characters", row=number)
    return header, rows


def _import(conn, import_id: str):
    row = conn.execute("SELECT * FROM catalog_imports WHERE id=?", (import_id,)).fetchone()
    if not row:
        fail(404, "catalog_import_not_found", "There is no such import")
    return row


def _yours(conn, user: dict, row) -> None:
    """Only the administrator who uploaded it, in the library it was uploaded to, can go on with a preview."""
    if row["admin_id"] != user["id"] or row["library"] != library.name(conn):
        fail(409, "catalog_import_gone", "This import was made by another administrator or before a restore. Upload the file again")


def _shown(conn, row, sample: bool = False) -> dict:
    answer = {"id": row["id"], "state": row["state"], "version": row["version"], "label": row["label"], "size": row["size"],
              "rows": row["rows"], "columns": json.loads(row["columns_json"]) if row["columns_json"] else None,
              "mapping": json.loads(row["mapping_json"]) if row["mapping_json"] else None, "preview_sha256": row["preview_sha256"],
              "counts": json.loads(row["counts_json"]), "created_at": row["created_at"], "expires_at": row["expires_at"],
              "confirmed_at": row["confirmed_at"], "raw_purge_after": row["raw_purge_after"], "purged": row["purged_at"] is not None}
    if sample and row["upload_sha256"] and row["state"] in OPEN:
        answer["sample"] = parse(revisions.read_asset({"sha256": row["upload_sha256"], "size": row["size"]}))[1][:SAMPLE]
    return answer


def upload(file: UploadFile = File(...), op_id: str = Form(...), current_user: dict = Depends(admin)):
    """A CSV file and op_id. Answers its columns, its number of rows and the first rows. Nothing is approved."""
    op_id = _identifier(op_id, "op_id", _EVENT_ID)
    data = file.file.read(MOST_BYTES + 1)
    if len(data) > MOST_BYTES:
        fail(413, "catalog_import_too_large", f"At most {MOST_BYTES // 1024 ** 2} MB")
    header, rows = parse(data)
    label = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1][:200]
    asked = facts.digest({"sha256": hashlib.sha256(data).hexdigest(), "label": label})
    service.expire()
    with assets.LIBRARY:
        with database() as conn:
            admin_now(conn, current_user)
        sha, size = revisions.store(data)
        try:
            with database(write=True) as conn:
                admin_now(conn, current_user)
                if earlier := service.requested(conn, current_user, op_id, "import_upload", asked):
                    return _shown(conn, _import(conn, earlier["subject_id"]), sample=True)
                if conn.execute(f"SELECT COUNT(*) FROM catalog_imports WHERE state IN {OPEN}").fetchone()[0] >= MOST_OPEN:
                    fail(429, "catalog_import_limit", f"At most {MOST_OPEN} imports can wait for confirmation. Confirm or discard one first")
                import_id, moment = ids.new_id(), now()
                conn.execute("INSERT INTO catalog_imports (id, admin_id, library, state, upload_sha256, size, rows, label, columns_json, version, "
                             "created_at, expires_at) VALUES (?,?,?, 'uploaded', ?,?,?,?,?, 1, ?, ?)",
                             (import_id, current_user["id"], library.name(conn), sha, size, len(rows), label,
                              json.dumps(header, ensure_ascii=False), moment, _later(hours=PREVIEW_HOURS)))
                service.record(conn, current_user, op_id, "import_upload", asked, import_id)
                _log_user_action(conn, current_user, "catalog_import_uploaded", metadata={"import": import_id})
                return _shown(conn, _import(conn, import_id), sample=True)
        finally:
            media.discard([sha])   # only if nothing kept it


def _mapping(body: dict, columns: int) -> tuple[dict, dict, str]:
    mapping, units, kind = body.get("mapping"), body.get("units") or {}, body.get("kind", "")
    if not isinstance(mapping, dict) or set(mapping) - MAPPED:
        fail(400, "catalog_field_not_allowed", "mapping: catalog facts only", fields=sorted(set(mapping or {}) - MAPPED)[:20] if isinstance(mapping, dict) else [])
    for name, column in mapping.items():
        _integer(column, f"mapping.{name}", 0, columns - 1)
    if len(set(mapping.values())) != len(mapping):
        fail(400, "invalid_request", "Each column can be mapped once")
    if "barcode" not in mapping or "name" not in mapping:
        fail(400, "catalog_import_mapping", "Map the barcode and the name")
    if not isinstance(units, dict) or set(units) - set(facts.UNITS) or any(units[name] not in facts.UNITS[name] for name in units):
        fail(400, "invalid_request", "units: a unit for each measurement")
    if missing := [name for name in facts.UNITS if name in mapping and name not in units]:
        fail(400, "catalog_import_unit_needed", "Choose the unit of each measurement column", fields=missing)
    if kind not in ("", *facts.CHOICES["kind"]) or (not kind and "kind" not in mapping):
        fail(400, "catalog_import_mapping", "Map the kind, or choose one for every row")
    return mapping, {name: units[name] for name in units if name in mapping}, kind


def _read_rows(conn, header: list[str], rows: list[list[str]], mapping: dict, units: dict, kind: str) -> list[dict]:
    """Every row as the catalog would take it, with its problems and its relation to the catalog as it is now."""
    read = []
    for number, cells in enumerate(rows, start=1):
        issues = [] if len(cells) == len(header) else [{"field": "", "code": "cells"}]
        value = {name: (cells[column] if column < len(cells) else "") for name, column in mapping.items()}
        raw_type = value.pop("barcode_type", "").strip().lower()
        given_type = TYPE_NAMES.get(raw_type, None if raw_type else "")
        found, problem = facts.reading(value.pop("barcode", "").strip(), given_type) if given_type is not None else (None, "invalid_barcode")
        if not value.get("kind", "").strip():
            value["kind"] = kind
        fields, field_issues = facts.read(value, units)
        issues += field_issues + ([{"field": "barcode", "code": problem}] if problem else [])
        read.append({"row": number, "number": found.number if found else None,
                     "fields": {"barcode": found.digits, "barcode_type": found.type, **fields} if found else None, "issues": issues})
    seen = {}
    for item in read:
        if item["number"]:
            seen.setdefault(item["number"], []).append(item)
    for item in read:
        if item["issues"] or not item["number"]:
            item.update(relation="invalid", entry_id=None, base_revision=None)
        elif len(seen[item["number"]]) > 1:   # every one of them: which is right is the administrator's choice
            item.update(relation="duplicate", entry_id=None, base_revision=None, duplicates=[other["row"] for other in seen[item["number"]] if other is not item])
        else:
            entry = service._by_number(conn, item["number"])
            relation = "new" if entry is None else "archived" if entry["state"] == "archived" else "same" if entry["sha256"] == facts.digest(item["fields"]) else "differs"
            item.update(relation=relation, entry_id=entry["id"] if entry else None, base_revision=entry["revision"] if entry else None)
    return read


def _counts(rows: list[dict]) -> dict:
    counts = {}
    for item in rows:
        counts[item["relation"]] = counts.get(item["relation"], 0) + 1
    return counts


def _row(item) -> dict:
    return {"row": item["row"], "number": item["number"], "fields": json.loads(item["fields_json"]) if item["fields_json"] else None,
            "issues": json.loads(item["issues_json"]), "relation": item["relation"], "entry_id": item["entry_id"],
            "base_revision": item["base_revision"], "outcome": item["outcome"], "revision": item["revision"]}


def preview(import_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: op_id, version, mapping {fact: column number}, units {measurement: unit} and kind (for every row whose kind is
    not mapped). Answers the counts, the hash that confirming names, and the first rows; rows() pages through all."""
    _fields(body, {"op_id", "version", "mapping", "units", "kind"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    version = _integer(body.get("version"), "version", 1, 2**31)
    service.expire()
    with database(write=True) as conn:
        admin_now(conn, current_user)
        found = _import(conn, import_id)
        if not found["columns_json"]:   # expired, discarded or forgotten: its columns went with its file, so no mapping can be read
            _yours(conn, current_user, found)
            fail(409, "catalog_import_closed", "This import was confirmed, discarded or forgotten already", current=_shown(conn, found))
        header = json.loads(found["columns_json"])
        mapping, units, kind = _mapping(body, len(header))
        asked = facts.digest({"import": import_id, "version": version, "mapping": mapping, "units": units, "kind": kind})
        if service.requested(conn, current_user, op_id, "import_preview", asked):
            return {**_shown(conn, found), "rows_shown": [_row(item) for item in _rows(conn, import_id, 0, PAGE)]}
        _yours(conn, current_user, found)
        if found["state"] not in OPEN:
            fail(409, "catalog_import_closed", "This import was confirmed, discarded or forgotten already", current=_shown(conn, found))
        if found["version"] != version:
            fail(409, "stale", "This import changed in the meantime", current=_shown(conn, found))
        header, rows = parse(revisions.read_asset({"sha256": found["upload_sha256"], "size": found["size"]}))
        read = _read_rows(conn, header, rows, mapping, units, kind)
        stored = {"mapping": mapping, "units": units, "kind": kind}
        digest = facts.digest({"upload": found["upload_sha256"], **stored,
                               "rows": [[item["row"], item["number"], item["fields"], item["issues"], item["relation"], item["entry_id"], item["base_revision"]]
                                        for item in read]})
        conn.execute("DELETE FROM catalog_import_rows WHERE import_id=?", (import_id,))
        conn.executemany("INSERT INTO catalog_import_rows (import_id, row, number, fields_json, issues_json, relation, entry_id, base_revision) VALUES (?,?,?,?,?,?,?,?)",
                         [(import_id, item["row"], item["number"], json.dumps(item["fields"], ensure_ascii=False, sort_keys=True) if item["fields"] else None,
                           json.dumps(item["issues"]), item["relation"], item["entry_id"], item["base_revision"]) for item in read])
        conn.execute("UPDATE catalog_imports SET state='previewed', mapping_json=?, preview_sha256=?, counts_json=?, version=version+1 WHERE id=?",
                     (json.dumps(stored, sort_keys=True), digest, json.dumps(_counts(read), sort_keys=True), import_id))
        service.record(conn, current_user, op_id, "import_preview", asked, import_id)
        return {**_shown(conn, _import(conn, import_id)), "rows_shown": [_row(item) for item in _rows(conn, import_id, 0, PAGE)]}


def _rows(conn, import_id: str, offset: int, limit: int, relation: str = "") -> list:
    where, params = "import_id=?", [import_id]
    if relation:
        where += " AND relation=?"
        params.append(relation)
    return conn.execute(f"SELECT * FROM catalog_import_rows WHERE {where} ORDER BY row LIMIT ? OFFSET ?", (*params, limit, offset)).fetchall()


def rows(import_id: str, offset: int = Query(0, ge=0, le=MOST_ROWS), limit: int = Query(PAGE, ge=1, le=PAGE),
         relation: str = Query(""), current_user: dict = Depends(admin)):
    if relation not in ("", "new", "same", "differs", "archived", *PROBLEMS):
        fail(400, "invalid_request", "relation: new, same, differs, archived, invalid or duplicate")
    service.expire()
    with database() as conn:
        admin_now(conn, current_user)
        _import(conn, import_id)
        return {"rows": [_row(item) for item in _rows(conn, import_id, offset, limit, relation)]}


def confirm(import_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: op_id, preview_sha256 (the preview that was looked at), skip_problem_rows (needed when rows have problems) and
    replace: the rows that differ from an approved revision, or name an archived entry, and should become its next revision.
    All of it in one transaction, or nothing."""
    _fields(body, {"op_id", "preview_sha256", "skip_problem_rows", "replace"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    preview_sha = body.get("preview_sha256")
    replace = body.get("replace", [])
    if not isinstance(preview_sha, str) or len(preview_sha) != 64 or not isinstance(body.get("skip_problem_rows", False), bool) \
            or not isinstance(replace, list) or len(replace) > MOST_ROWS or any(isinstance(item, bool) or not isinstance(item, int) for item in replace):
        fail(400, "invalid_request", "preview_sha256, skip_problem_rows true or false, and replace: row numbers")
    skip, replace = body.get("skip_problem_rows", False), set(replace)
    asked = facts.digest({"import": import_id, "preview": preview_sha, "skip": skip, "replace": sorted(replace)})
    service.expire()
    with database(write=True) as conn:
        admin_now(conn, current_user)
        found = _import(conn, import_id)
        if service.requested(conn, current_user, op_id, "import_confirm", asked) or (found["state"] == "confirmed" and found["preview_sha256"] == preview_sha):
            return {**_shown(conn, found), "rows_shown": [_row(item) for item in _rows(conn, import_id, 0, PAGE)]}
        _yours(conn, current_user, found)
        if found["state"] != "previewed":
            fail(409, "catalog_import_closed", "This import cannot be confirmed now. Preview it first", current=_shown(conn, found))
        if found["preview_sha256"] != preview_sha:
            fail(409, "catalog_import_stale", "This is not the preview you looked at. Look at the preview again", current=_shown(conn, found))
        stored = conn.execute("SELECT * FROM catalog_import_rows WHERE import_id=? ORDER BY row", (import_id,)).fetchall()
        problems = [item["row"] for item in stored if item["relation"] in PROBLEMS]
        if problems and not skip:
            fail(409, "catalog_import_problems", "Some rows have problems. Fix the file, or leave those rows out", rows=problems[:200])
        choosable = {item["row"] for item in stored if item["relation"] in ("differs", "archived")}
        if wrong := sorted(replace - choosable):
            fail(400, "catalog_import_replace", "Only rows that differ from the catalog can replace what it says", rows=wrong[:200])
        changed = []
        for item in stored:   # the catalog as it is now, against what the preview showed
            if item["relation"] in PROBLEMS:
                continue
            entry = service._by_number(conn, item["number"])
            if item["relation"] == "new" and entry is not None or item["relation"] != "new" and (
                    entry is None or entry["revision"] != item["base_revision"] or (entry["state"] == "archived") != (item["relation"] == "archived")):
                changed.append(item["row"])
        if changed:
            fail(409, "catalog_import_stale", "The catalog changed since the preview. Look at the preview again", rows=changed[:200])
        outcomes = {}
        for item in stored:
            revision = None
            if item["relation"] in PROBLEMS:
                outcome = "skipped"
            elif item["relation"] == "same":
                outcome = "unchanged"
            elif item["relation"] == "new" or item["row"] in replace:
                _, revision = service.publish(conn, item["entry_id"], item["number"], json.loads(item["fields_json"]),
                                              {"import_id": import_id, "import_row": item["row"]})
                outcome = "published"
            else:
                outcome = "kept"
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
            conn.execute("UPDATE catalog_import_rows SET outcome=?, revision=? WHERE import_id=? AND row=?", (outcome, revision, import_id, item["row"]))
        counts = {**json.loads(found["counts_json"]), "outcomes": outcomes}
        conn.execute("UPDATE catalog_imports SET state='confirmed', confirmed_at=?, expires_at=NULL, raw_purge_after=?, counts_json=?, version=version+1 WHERE id=?",
                     (now(), _later(days=KEEP_DAYS), json.dumps(counts, sort_keys=True), import_id))
        service.record(conn, current_user, op_id, "import_confirm", asked, import_id)
        _log_user_action(conn, current_user, "catalog_import_confirmed", metadata={"import": import_id, **outcomes})
        return {**_shown(conn, _import(conn, import_id)), "rows_shown": [_row(item) for item in _rows(conn, import_id, 0, PAGE)]}


def _forget_open(conn, where: str, params: tuple, state: str) -> list[str]:
    hashes = [row[0] for row in conn.execute(f"SELECT upload_sha256 FROM catalog_imports WHERE state IN {OPEN} AND {where} AND upload_sha256 IS NOT NULL", params)]
    for [import_id] in conn.execute(f"SELECT id FROM catalog_imports WHERE state IN {OPEN} AND {where}", params).fetchall():
        conn.execute("DELETE FROM catalog_import_rows WHERE import_id=?", (import_id,))
        conn.execute("UPDATE catalog_imports SET state=?, upload_sha256=NULL, mapping_json=NULL, columns_json=NULL, label=NULL, preview_sha256=NULL, "
                     "counts_json='{}', expires_at=NULL, purged_at=?, version=version+1 WHERE id=?", (state, now(), import_id))
    return hashes


def discard(import_id: str, current_user: dict = Depends(admin)):
    """Forget an import that was not confirmed, with its file. A confirmed one stays."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            admin_now(conn, current_user)
            found = _import(conn, import_id)
            if found["state"] == "confirmed":
                fail(409, "catalog_import_closed", "A confirmed import stays", current=_shown(conn, found))
            hashes = _forget_open(conn, "id=?", (import_id,), "discarded")
            answer = _shown(conn, _import(conn, import_id))
        media.discard(hashes)
    return answer


def listed(current_user: dict = Depends(admin)):
    service.expire()
    with database() as conn:
        admin_now(conn, current_user)
        return {"imports": [_shown(conn, row) for row in conn.execute("SELECT * FROM catalog_imports ORDER BY created_at DESC, id LIMIT 50")],
                "limits": {"bytes": MOST_BYTES, "rows": MOST_ROWS, "columns": MOST_COLUMNS, "cell": LONGEST_CELL, "open": MOST_OPEN},
                "fields": sorted(MAPPED), "units": {name: sorted(units) for name, units in facts.UNITS.items()}}


def one(import_id: str, current_user: dict = Depends(admin)):
    service.expire()
    with database() as conn:
        admin_now(conn, current_user)
        # A previewed or confirmed import shows its rows again when it is opened later, with what confirming did with each.
        return {**_shown(conn, _import(conn, import_id), sample=True), "rows_shown": [_row(item) for item in _rows(conn, import_id, 0, PAGE)]}


# ── Keeping and forgetting ───────────────────────────────────────────────────

def expired(conn) -> list[str]:
    """In service.expire's transaction: previews after 24 hours, and the file, mapping and row facts of a confirmed import
    after 90 days. Answers file hashes to discard after the commit."""
    moment = now()
    hashes = _forget_open(conn, "expires_at <= ?", (moment,), "expired")
    for row in conn.execute("SELECT id, upload_sha256 FROM catalog_imports WHERE state='confirmed' AND purged_at IS NULL AND raw_purge_after <= ?", (moment,)).fetchall():
        hashes += [row["upload_sha256"]] if row["upload_sha256"] else []
        conn.execute("UPDATE catalog_import_rows SET fields_json=NULL, number=NULL, issues_json='[]' WHERE import_id=?", (row["id"],))
        conn.execute("UPDATE catalog_imports SET upload_sha256=NULL, mapping_json=NULL, columns_json=NULL, label=NULL, purged_at=? WHERE id=?", (moment, row["id"]))
    return hashes


def account_gone(conn, user_id: str) -> list[str]:
    hashes = _forget_open(conn, "admin_id=?", (user_id,), "discarded")
    conn.execute("UPDATE catalog_imports SET admin_id=NULL WHERE admin_id=?", (user_id,))
    return hashes


def forget_open(conn) -> None:
    """In a copy of the data (a backup, or a restored library): no preview waits to be confirmed, and its file does not go along."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_imports'").fetchone():
        _forget_open(conn, "1=1", (), "expired")
