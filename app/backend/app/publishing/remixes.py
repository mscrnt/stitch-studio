"""Remixing: a new private pattern of one's own, made from one exact version that allows it.

The source is a Community version offered now, a pattern shared with the person (live now), or one of their own patterns
that came with the right to remix: a Community copy, a shared copy, or another remix. Whether it may be remixed is read
from the records in this transaction (rights.py), never from the request. The remix is an ordinary pattern with its own
files, revisions, search and projects; the source is not touched, and changes to the source never reach the remix.

Where a remix comes from (pattern_remixes) never changes: the exact version and content it was made from, every credit
and the terms before it, and what the person chose to be credited as and wrote about their changes. Nothing is filled
in from their account. Each request is remembered: asked again it makes nothing, and a remix that was deleted is not
made again."""
import hashlib
import json
import re
import uuid

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.community import catalog
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.core.paths import DATA_DIR
from app.native import transfers
from app.charts import passing as charts
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _EVENT_ID, _fields, _identifier, _integer, _text
from app.publishing import rights
from app.recipes import importing, making
from app.sharing import access

TITLE, CREDIT, CHANGES = 300, 300, 2000
WHY = {"unknown": "Nothing recorded allows remixing this pattern. Patterns you imported or wrote yourself are already yours to edit",
       "community": "This Community pattern does not allow remixes", "shared": "This was shared with you without the right to remix it",
       "shared_copy": "This was shared with you without the right to remix it", "remix": "What this remix was made from does not allow further remixes",
       "ravelry_import": "Patterns imported from your Ravelry library are for your own use and cannot be remixed here"}


def _source(body) -> tuple[str, dict]:
    source = body.get("source")
    if not isinstance(source, dict) or len(source) not in (1, 2):
        fail(400, "invalid_request", "source: {community, version}, {share} or {recipe}")
    if set(source) == {"community", "version"}:
        return "community", {"community": _text(source["community"], "community", 200, required=True),
                             "version": _integer(source["version"], "version", 1, 2**53)}
    if set(source) == {"share"}:
        return "share", {"share": _text(source["share"], "share", 64, required=True)}
    if set(source) == {"recipe"}:
        return "own", {"recipe": _text(source["recipe"], "recipe", 200, required=True)}
    fail(400, "invalid_request", "source: {community, version}, {share} or {recipe}")


def resolve(conn, user: dict, kind: str, source: dict) -> dict:
    if kind == "community":
        return rights.community(conn, source["community"], source["version"])
    if kind == "share":
        return rights.share(conn, user, source["share"])
    return rights.own(conn, user, source["recipe"])


def _materials(conn, kind: str, source: dict, found: dict) -> dict:
    """What the remix starts from: the files and text of exactly that version."""
    if kind == "community":
        version = catalog.version_of(conn, source["community"], source["version"])
        media = [dict(row) for row in conn.execute("SELECT * FROM community_version_media WHERE entry_id=? AND number=? AND role IN ('pdf', 'image') "
                                                   "ORDER BY position", (version["entry_id"], version["number"]))]
        stated = json.loads(version["details_json"])
        if version["instructions"] == "text":
            name = re.sub(r"[^\w .()-]", "_", version["title"]).strip(" .")[:80] or "pattern"
            plain = version["format"] == "plain"
            text = {"content": version["content"], "format": version["format"], "language": version["language"],
                    "filename": f"{name}{'.txt' if plain else '.md'}"}
            return {"file_type": "text", "assets": [], "text": text, "stated": stated, "description": version["summary"]}
        return {"file_type": "pdf" if version["instructions"] == "pdf" else "images", "assets": media, "text": None, "stated": stated,
                "description": version["summary"]}
    revision = found["revision"]
    assets, text, stated = making.revision_files(conn, revision)
    return {"file_type": revision["file_type"], "assets": assets, "text": text, "stated": stated, "description": revision["description"]}


def _answer(conn, recipe_id: str, created: bool) -> dict:
    from app.sharing import copies

    return {"recipe_id": recipe_id, "created": created, "remix": provenance(conn, recipe_id), **copies.native_revision(conn, recipe_id, "remix")}


def _passed(conn, kind: str, source: dict, found: dict) -> str | None:
    """The written pattern that a shared or Community version brings along, as it was passed on; None without one."""
    from app.community import catalog as offered

    if kind == "share":
        return found["native"]["transfer_sha256"] if found.get("native") else None
    if kind == "community":
        return offered.native_sha256(conn, source["community"], source["version"])
    return None


def _charts(conn, kind, source, found):
    if kind == 'share':
        return [row['transfer_sha256'] for row in access.charts_of(conn, {'id': source['share'], 'kind': 'pattern'})]
    if kind == 'community':
        from app.community import catalog
        return [row['transfer_sha256'] for row in catalog.charts_of(conn, source['community'], source['version'])]
    return []


def create(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, source, title, credit (how the person wants to be credited, chosen by them) and changes."""
    _fields(body, {"op_id", "source", "title", "credit", "changes", "native", "charts"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    kind, source = _source(body)
    choice = transfers.chosen(body.get("native"))   # one's own written pattern, chosen explicitly
    chart_choices = charts.choices(body.get('charts'))
    if chart_choices and kind != 'own':
        fail(400, 'invalid_request', 'Choose charts only for a remix of your own pattern')
    if choice and kind != "own":
        fail(400, "invalid_request", "A shared or Community version brings its own written pattern, if it has one")
    title = _text(body.get("title"), "title", TITLE, required=True).strip()
    credit = _text(body.get("credit"), "credit", CREDIT, required=True).strip()
    changes = _text(body.get("changes", ""), "changes", CHANGES).strip()
    if not title or not credit:
        fail(400, "remix_incomplete", "A remix needs a title and the credit you choose")
    asked = hashlib.sha256(json.dumps({"source": source, "title": title, "credit": credit, "changes": changes,
                                       **({"native": body["native"]} if choice else {}),
                                       **({'charts': chart_choices} if chart_choices else {})}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    kept = None
    if choice or chart_choices:   # bounded children outside the transaction
        with database() as conn:   # but a remix that was made already is answered first, whatever its source is now
            access.member_now(conn, current_user)
            if (earlier := _done(conn, current_user, op_id, asked)) is not None:
                return earlier
        with SOURCE_LOCK, database(write=True) as conn:
            access.member_now(conn, current_user)
            found = resolve(conn, current_user, kind, source)
            choose_native = charts.native_selection if 'charts' in body else transfers.select
            picked = choose_native(conn, source["recipe"], found["revision"]["id"], choice) if choice else None
            chart_picked = charts.select(conn, source['recipe'], found['revision']['id'], chart_choices)
        kept = charts.Bundle(picked, chart_picked) if chart_picked else transfers.Kept(picked)
    try:
        return _create(current_user, op_id, kind, source, title, credit, changes, asked, choice, kept, chart_choices, 'charts' in body)
    finally:
        if kept:
            kept.discard()


def _done(conn, user: dict, op_id: str, asked: str) -> dict | None:
    """The answer to a remix request that was made already, the person's own; 409 if it asked for something else or was deleted."""
    done = conn.execute("SELECT * FROM remix_requests WHERE user_id=? AND operation_id=?", (user["id"], op_id)).fetchone()
    if not done:
        return None
    if done["request_sha256"] != asked:
        fail(409, "operation_reused", "This request was already used for another remix")
    if done["recipe_id"] is None:
        fail(409, "remix_deleted", "This remix was made and then deleted. Make a new one to get it again")
    return _answer(conn, done["recipe_id"], created=False)


def _create(current_user: dict, op_id: str, kind: str, source: dict, title: str, credit: str, changes: str, asked: str, choice, kept, chart_choices=None, explicit_set=False):
    recipe_id = str(uuid.uuid4())
    folder = DATA_DIR / recipe_id
    with SOURCE_LOCK:
        try:
            with database(write=True) as conn:
                access.member_now(conn, current_user)   # as it is now, not as it was when the request came in
                if (earlier := _done(conn, current_user, op_id, asked)) is not None:
                    return earlier
                found = resolve(conn, current_user, kind, source)
                if not found["rights"]["derive"]:
                    fail(409, "remix_not_permitted", WHY[found["basis"]], basis=found["basis"])
                lineage = rights.checked({**found["lineage"], "steps": [*found["lineage"]["steps"], {
                    "kind": "remix", "title": title, "by": credit, "changes": changes, "tested": False, "public": True}]})
                depth = found.get("depth", 0) + 1
                if depth > rights.MOST_STEPS:
                    fail(409, "remix_lineage_too_long", f"This pattern has been remixed too often (at most {rights.MOST_STEPS} times in a row)")
                passed, fingerprint = _passed(conn, kind, source, found), found["sha256"]
                chart_hashes = _charts(conn, kind, source, found)
                if choice:
                    choose_native = charts.native_selection if explicit_set else transfers.select
                    picked = choose_native(conn, source["recipe"], found["revision"]["id"], choice)
                    transfers.same(kept.picked, picked)
                    passed = kept.register(conn)
                    fingerprint = transfers.public_fingerprint(picked["source_fingerprint"], passed)
                if chart_choices:
                    chart_picked = charts.select(conn, source['recipe'], found['revision']['id'], chart_choices)
                    charts.same(kept.charts.picked, chart_picked)
                    chart_hashes = kept.charts.register(conn)
                    fingerprint = charts.fingerprint(chart_picked[0]['source_fingerprint'], passed, chart_hashes)
                made = _materials(conn, kind, source, found)
                if choice:
                    from app.ocr import readings
                    if companion := readings.companion(conn, picked):
                        made['assets'] = [*made['assets'], companion]
                making.make(conn, recipe_id, current_user, title=title, description=made["description"], file_type=made["file_type"],
                            assets=made["assets"], text=made["text"], stated=made["stated"], origin="remix")
                if passed or chart_hashes:
                    recorded = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=current_user["id"])
                    charts.receive(conn, recipe_id, recorded, passed, chart_hashes, "remix", current_user)
                ceiling = {right: bool(found["rights"].get(right)) for right in access.RIGHTS}
                conn.execute("INSERT INTO pattern_remixes (recipe_id, user_id, source_kind, source_ref, source_version, source_sha256, rights_json, "
                             "lineage_json, credit, changes, depth, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (recipe_id, current_user["id"], kind, next(iter(source.values())), found["version"], fingerprint,
                              json.dumps(ceiling, sort_keys=True), json.dumps(lineage, ensure_ascii=False, sort_keys=True), credit, changes, depth, now()))
                conn.execute("INSERT INTO remix_requests (user_id, operation_id, request_sha256, recipe_id) VALUES (?,?,?,?)",
                             (current_user["id"], op_id, asked, recipe_id))
                _log_user_action(conn, current_user, "pattern_remixed", recipe_id=recipe_id, recipe_title=title, metadata={"source": kind, "depth": depth})
                answer = _answer(conn, recipe_id, created=True)
        except BaseException:
            if folder.exists():
                importing._forget_folder(folder)
            raise
        (folder / importing.NOTE).unlink(missing_ok=True)
    return answer


def provenance(conn, recipe_id: str) -> dict | None:
    """For the owner of a remix: what it was made from, as the people in its chain see it. No address of the source."""
    found = rights.remix_of(conn, recipe_id)
    if not found:
        return None
    return {"depth": found["depth"], "credit": found["credit"], "changes": found["changes"], "created_at": found["created_at"],
            "source_version": found["source_version"], "source_sha256": found["source_sha256"], "from": found["source_kind"],
            "rights": {right: bool(found["rights"].get(right)) for right in access.RIGHTS}, "lineage": rights.for_owner(found["lineage"])}


def check(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: source. Whether it may be remixed, and what the remix would carry along, before anything is made."""
    _fields(body, {"source"})
    kind, source = _source(body)
    with SOURCE_LOCK, database(write=True) as conn:   # one's own pattern records its version now, as for sharing
        access.member_now(conn, current_user)
        found = resolve(conn, current_user, kind, source)
        return {"allowed": found["rights"]["derive"], "basis": found["basis"], "title": found["title"], "version": found["version"],
                "native": _passed(conn, kind, source, found) is not None,
                "publish": found["rights"]["publish"], "lineage": rights.for_owner(found["lineage"]),
                **({} if found["rights"]["derive"] else {"why": WHY[found["basis"]]})}
