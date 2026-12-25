"""Sharing one's own things: what the other person will see, sharing it, the list of what one shares, and ending it.

A share never changes. Showing more or less, or a newer version of a pattern, ends it and makes a new one in one step.
What a pattern allows besides looking at it is bounded by where it comes from (rights())."""
import hashlib
import json
import uuid
from contextlib import nullcontext

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.charts import passing as charts
from app.community import adoption
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.inventory import stock
from app.native import transfers
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier, _text
from app.publishing import rights
from app.ravelry import origins
from app.sharing import access, copies, names

SHARE = {"kind", "id", "recipient", "fields", "rights", "basis", "statement", "public_credit", "public_conditions", "native", "charts"}
CREDIT, CONDITIONS = 300, 2000
BASES = ("unknown", "own_work", "permitted")


def _owner(conn, user: dict) -> None:
    access.member_now(conn, user)


def _rights(conn, recipe_id: str, body: dict) -> tuple[str, str, dict]:
    """basis, statement and rights. A Community copy, a shared copy and a remix bring their own terms; nothing widens them.
    Publishing on Community is a right of its own, given only together with remixing and a public credit."""
    asked = body.get("rights") or {}
    if not isinstance(asked, dict) or set(asked) - set(access.RIGHTS) or any(not isinstance(value, bool) for value in asked.values()):
        fail(400, "invalid_request", "rights: copy, derive, republish and publish, each true or false")
    statement = _text(body.get("statement", ""), "statement", 1000).strip()
    credit = _text(body.get("public_credit", ""), "public_credit", CREDIT).strip()
    if asked.get("publish") and not asked.get("derive"):
        fail(400, "share_publish_needs_derive", "Publishing on Community is for remixes: allow remixing too")
    if asked.get("publish") and not credit:
        fail(400, "share_public_credit_needed", "Say how you are to be credited on Community")
    conditions = _text(body.get("public_conditions", ""), "public_conditions", CONDITIONS).strip()
    if adoption.provenance(conn, recipe_id):
        basis, allowed, statement = "community", {"copy"}, ""
    elif held := copies.provenance(conn, recipe_id):
        if not held["rights"]["republish"]:
            fail(409, "share_not_permitted", "This pattern was shared with you without the right to pass it on")
        basis, allowed, statement = "shared_copy", {right for right in access.RIGHTS if held["rights"].get(right)}, ""
    elif remix := rights.remix_of(conn, recipe_id):
        # A remix passes on at most what its sources allowed; who made what is in its lineage, not in a statement.
        basis, allowed, statement = "permitted", {right for right in access.RIGHTS if remix["rights"].get(right)}, ""
    elif origins.of(conn, recipe_id):   # ST-169: imported from the owner's own Ravelry library, for their own use
        fail(409, "share_not_permitted", "Patterns imported from your Ravelry library are for your own use and cannot be shared")
    else:
        basis = body.get("basis", "unknown")
        if basis not in BASES:
            fail(400, "invalid_request", "basis: unknown, own_work or permitted")
        if basis == "permitted" and not statement:
            fail(400, "share_statement_needed", "Say which permission you have")
        allowed = set() if basis == "unknown" else set(access.RIGHTS)
        statement = statement if basis != "unknown" else ""
    if body.get("basis") not in (None, basis):
        fail(409, "share_basis_fixed", "Where this pattern comes from decides its terms", basis=basis)
    if wider := sorted(right for right, wanted in asked.items() if wanted and right not in allowed):
        fail(409, "rights_not_allowed", "These rights cannot be given for this pattern", rights=wider)
    given = {right: bool(asked.get(right)) for right in access.RIGHTS}
    if given["publish"]:
        # What the owner states about where they have it from is theirs and stays private. The conditions of that permission
        # that must go with a published remix are said separately, for Community to show; with a statement, they are needed.
        if statement and not conditions:
            fail(400, "share_public_conditions_needed", "Say which conditions of your permission must go with a published remix")
        given.update(scope=access.SCOPE, public_credit=credit, **({"public_conditions": conditions} if conditions else {}))
    return basis, statement, given


def _fields_of(body: dict) -> list[str]:
    fields = body.get("fields") or []
    if not isinstance(fields, list) or any(field not in access.ITEM_FIELDS for field in fields):
        fail(400, "invalid_request", f"fields: any of {', '.join(access.ITEM_FIELDS)}")
    return sorted(set(fields))


def _prepare(conn, body: dict, user: dict, kind: str, resource: str, recipient_id: str) -> dict:
    """The share as it would be made, with what the other person would see. Only one's own things."""
    access.member_now(conn, user)
    share = {"id": None, "owner_id": user["id"], "recipient_id": recipient_id, "kind": kind, "item_id": None, "recipe_id": None,
             "revision_id": None, "fields_json": "[]", "rights_json": "{}", "basis": "unknown", "statement": "", "inherited_json": "null", "created_at": now()}
    if kind == "item":
        if set(body) & {"rights", "basis", "statement"}:
            fail(400, "invalid_request", "An item has fields, not rights")
        item = stock.lot(conn, user, resource, usable=True)
        if body.get("native") is not None or body.get('charts'):
            fail(400, "invalid_request", "An item has no written pattern")
        share.update(item_id=resource, fields_json=json.dumps(_fields_of(body)))
        return {"share": share, "expected": item["version"], "picked": None, 'chart_picked': []}
    if "fields" in body:
        fail(400, "invalid_request", "A pattern has rights, not fields")
    visibility.require_confirmed(conn, [resource], user)
    basis, statement, given = _rights(conn, resource, body)
    revision = revisions.record(conn, revisions.read_source(conn, resource), user_id=user["id"])
    # A written pattern goes only when chosen, from a revision of exactly today's files (app/native/transfers.py).
    choice = transfers.chosen(body.get('native'))
    picked = (charts.native_selection(conn, resource, revision, choice) if 'charts' in body else transfers.select(conn, resource, revision, choice)) if choice else None
    chart_picked = charts.select(conn, resource, revision, charts.choices(body.get('charts')))
    remix = rights.remix_of(conn, resource)
    came = {"remix": rights.lineage_for_others(remix["lineage"])} if remix else copies.inherited(conn, resource, basis)
    if given["publish"]:   # shown in the preview the owner confirms: exactly this is what Community may show of it
        given["public_reference"] = rights.public_reference(conn, revision, given.pop("public_conditions", ""))
    share.update(recipe_id=resource, revision_id=picked["revision_id"] if picked and not chart_picked else revision, basis=basis, statement=statement,
                 rights_json=json.dumps(given, sort_keys=True), inherited_json=json.dumps(came, ensure_ascii=False, sort_keys=True))
    from app.ocr import readings
    if chart_picked and readings.companion(conn, picked):
        share['revision_id'] = picked['revision_id']
    return {"share": share, "expected": revision, "picked": picked, 'chart_picked': chart_picked}


def _token(conn, made: dict, sha256: str | None, chart_hashes=()) -> str:
    """What the confirmation of a share with a written pattern must match: the version, the written pattern made of it and
    its explanations, the files that go, the rights and terms, and who it goes to."""
    share = made["share"]
    files = sorted([item["role"], item["sha256"], item["size"]] for item in revisions.assets_of(conn, share["revision_id"]) if item["role"] in access.PATTERN_ROLES)
    value = {"revision": made["expected"], "native": transfers.bound(made["picked"], sha256), "files": files, "recipient": share["recipient_id"],
             **{key: share[key] for key in ("rights_json", "basis", "statement", "inherited_json")}}
    if made['chart_picked']:
        value['charts'] = charts.bound(made['chart_picked'], chart_hashes)
    return ('content:' if made['chart_picked'] else 'native:') + hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _kind(body: dict) -> tuple[str, str]:
    kind = body.get("kind")
    if kind not in ("item", "pattern"):
        fail(400, "invalid_request", "kind: item or pattern")
    return kind, _text(body.get("id"), "id", 200, required=True)


def _locked(kind: str):
    """Recording a pattern's version needs the library lock, as everything that stores its files."""
    return SOURCE_LOCK if kind == "pattern" else nullcontext()


def preview(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body as for share(), without operation_id and expect. Answers exactly what the other person would see."""
    _fields(body, SHARE)
    kind, resource = _kind(body)
    with _locked(kind), database(write=True) as conn:   # a version that the pattern has not recorded yet is recorded now
        _owner(conn, current_user)
        to = names.recipient(conn, body.get("recipient"), current_user)
        made = _prepare(conn, body, current_user, kind, resource, to["id"])
        answer = {"recipient": to["name"], "expect": made["expected"], "shown": access.shown(conn, made["share"])}
    native = None
    if made["picked"]:   # made and checked in the limited child, outside the transaction; nothing is kept
        native = transfers.prepared(made["picked"])
        answer["shown"]["native"] = {"schema": transfers.transfer.SCHEMA, "version": 1, "sha256": native["sha256"], "size": native["size"],
                                     "document": native["document"]}
    prepared_charts = charts.prepared(made['chart_picked'])
    if prepared_charts:
        answer['shown']['charts'] = [{**item, 'position': position} for position, item in enumerate(prepared_charts)]
    if native or prepared_charts:
        with _locked(kind), database(write=True) as conn:
            _owner(conn, current_user)
            recipient = names.still_there(conn, to['id'], current_user)
            if recipient['name'] != to['name']:
                fail(409, 'share_changed', 'The sharing name changed. Please preview it again')
            again = _prepare(conn, body, current_user, kind, resource, recipient['id'])
            if made['picked']:
                transfers.same(made['picked'], again['picked'])
            charts.same(made['chart_picked'], again['chart_picked'])
            sha = native['sha256'] if native else None
            hashes = [item['sha256'] for item in prepared_charts]
            if _token(conn, made, sha, hashes) != _token(conn, again, sha, hashes):
                fail(409, 'share_changed', 'This changed while the preview was being prepared. Please preview it again')
            answer['expect'] = _token(conn, again, sha, hashes)
    return answer


def _asked(purpose: str, target: str, kind: str, resource: str, body: dict) -> str:
    """Everything a create or replace request asked for, as it was asked: the same request again gives the same hash, also after
    the recipient chose another name. Malformed values are kept as written, so they only ever match themselves."""
    fields, rights = body.get("fields") or [], body.get("rights") or {}
    statement = body.get("statement", "")
    canonical = {"purpose": purpose, "target": target, "kind": kind, "id": resource,
                 "recipient": str(body.get("recipient", "")).strip().lower() if purpose == "create" else None,
                 "fields": sorted({str(field) for field in fields}) if isinstance(fields, list) else repr(fields),
                 # Publishing came later: a request without it hashes as it always did.
                 "rights": {right: rights.get(right) is True for right in access.RIGHTS if right != "publish" or "publish" in rights}
                 if isinstance(rights, dict) else repr(rights),
                 "basis": body.get("basis"), "statement": statement.strip() if isinstance(statement, str) else repr(statement), "expect": body.get("expect")}
    if "public_credit" in body:
        canonical["public_credit"] = str(body["public_credit"]).strip()
    if "public_conditions" in body:   # came later: a request without it hashes as it always did
        canonical["public_conditions"] = str(body["public_conditions"]).strip()
    if body.get("native") is not None:   # came later still, the same way
        canonical["native"] = body["native"]
    if body.get('charts'):
        canonical['charts'] = body['charts']
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=repr).encode("utf-8")).hexdigest()


def _replayed(conn, user: dict, operation: str, purpose: str, asked: str):
    """The answer to a request that was made already, before anything is looked up or written; or 409 if this operation asked for something else."""
    access.member_now(conn, user)
    row = conn.execute("SELECT * FROM share_requests WHERE user_id=? AND operation_id=?", (user["id"], operation)).fetchone()
    if not row:
        return None
    share = conn.execute("SELECT * FROM shares WHERE id=?", (row["share_id"],)).fetchone()
    if row["purpose"] != purpose or row["request_sha256"] != asked or not share:
        fail(409, "operation_reused", "This request was already used for something else")
    return {"share": _listed(conn, share), "created": False}


def _make(conn, body: dict, user: dict, operation: str, kind: str, resource: str, to: dict, purpose: str, asked: str, replaces=None,
          kept: "transfers.Kept | None" = None) -> dict:
    made = _prepare(conn, body, user, kind, resource, to["id"])
    expected = made["expected"]
    if made["picked"]:   # checked again here, in the transaction that keeps it: the same choice and exactly the bytes prepared
        if kept is None:
            fail(409, "share_changed", "This has changed since you looked at it. Look at it again")
        transfers.same(kept.picked, made["picked"])
        expected = _token(conn, made, kept.sha256, kept.charts.hashes if isinstance(kept, charts.Bundle) else [])
    if made['chart_picked']:
        if not isinstance(kept, charts.Bundle):
            fail(409, 'share_changed', 'Preview these chart choices again')
        charts.same(kept.charts.picked, made['chart_picked'])
        expected = _token(conn, made, kept.sha256, kept.charts.hashes)
    if body.get("expect") != expected:
        fail(409, "share_changed", "This has changed since you looked at it. Look at it again", expect=expected)
    column = "item_id" if kind == "item" else "recipe_id"
    if earlier := conn.execute(f"SELECT id FROM shares WHERE owner_id=? AND recipient_id=? AND {column}=? AND state='active'",
                               (user["id"], to["id"], resource)).fetchone():
        fail(409, "share_exists", "This is already shared with this person. Change that share instead", share_id=earlier["id"])
    share = {**made["share"], "id": str(uuid.uuid4()), "replaces": replaces}
    conn.execute(f"INSERT INTO shares ({', '.join(share)}) VALUES ({','.join('?' * len(share))})", tuple(share.values()))
    if replaces:   # ST-187: the same pattern to the same person, so it stays where they filed it
        conn.execute("UPDATE share_folder_members SET share_id=? WHERE share_id=?", (share["id"], replaces))
    if made["picked"]:
        conn.execute("INSERT INTO share_native (share_id, revision_id, source_revision_id, transfer_sha256, created_at) VALUES (?,?,?,?,?)",
                     (share["id"], made["picked"]["revision_id"], made["picked"]["source_revision_id"], kept.register(conn), now()))
    if made['chart_picked']:
        hashes = kept.charts.register(conn)
        for position, (picked, sha) in enumerate(zip(made['chart_picked'], hashes)):
            conn.execute('INSERT INTO share_charts (share_id,position,selected_revision_id,transfer_sha256,created_at) VALUES (?,?,?,?,?)',
                         (share['id'], position, picked['revision_id'], sha, now()))
    conn.execute("INSERT INTO share_requests (user_id, operation_id, purpose, share_id, request_sha256) VALUES (?,?,?,?,?)",
                 (user["id"], operation, purpose, share["id"], asked))
    _log_user_action(conn, user, "share_created", metadata={"share": share["id"], "kind": kind, **({"native": True} if made["picked"] else {})})
    return {"share": _listed(conn, conn.execute("SELECT * FROM shares WHERE id=?", (share["id"],)).fetchone()), "created": True}


def share(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: operation_id, kind (item or pattern), id, recipient (a sharing name), fields (an item) or rights, basis and
    statement (a pattern), and expect: what preview() answered, the item's version or the pattern version's id."""
    _fields(body, SHARE | {"operation_id", "expect"})
    operation, (kind, resource) = _identifier(body.get("operation_id"), "operation_id"), _kind(body)
    asked = _asked("create", "", kind, resource, body)

    def made(kept=None):
        with _locked(kind), database(write=True) as conn:
            if earlier := _replayed(conn, current_user, operation, "create", asked):
                return earlier
            _owner(conn, current_user)
            to = names.recipient(conn, body.get("recipient"), current_user)
            return _make(conn, body, current_user, operation, kind, resource, to, "create", asked, kept=kept)

    return _with_native(body, kind, resource, current_user, made,
                        lambda conn: _replayed(conn, current_user, operation, "create", asked))


def _with_native(body: dict, kind: str, resource: str, user: dict, made, replayed):
    """Without a written pattern, as always. With one: a request that was answered already is answered the same way first,
    as the pattern is now no matter (replayed(conn), the person's own requests only); otherwise chosen and checked in a
    first transaction, made in the limited child outside any, then kept by made(kept) only if everything is still the
    same; the made file goes otherwise. made() checks the request again, for two first attempts at once."""
    selected_charts = charts.choices(body.get('charts'))
    if kind != "pattern" or (transfers.chosen(body.get("native")) is None and not selected_charts):
        return made()
    with database() as conn:
        if earlier := replayed(conn):
            return earlier
    with _locked(kind), database(write=True) as conn:
        _owner(conn, user)
        recipient = body.get("recipient")
        to = names.recipient(conn, recipient, user) if recipient is not None else {"id": ""}
        prepared = _prepare(conn, body, user, kind, resource, to["id"])
        picked = prepared['picked']
    kept = charts.Bundle(picked, prepared['chart_picked']) if prepared['chart_picked'] else transfers.Kept(picked)
    try:
        return made(kept)
    finally:
        kept.discard()


def replace(share_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body as for share(), without kind, id and recipient: the same thing to the same person, shown as now chosen."""
    _fields(body, {"operation_id", "expect", "fields", "rights", "basis", "statement", "public_credit", "public_conditions", "native", "charts"})
    operation = _identifier(body.get("operation_id"), "operation_id")
    with database() as conn:
        old = _own(conn, share_id, current_user)
    kind, resource = old["kind"], old["item_id"] or old["recipe_id"]
    asked = _asked("replace", share_id, kind, resource, body)
    def made(kept=None):
        with _locked(kind), database(write=True) as conn:
            old = _own(conn, share_id, current_user)
            if earlier := _replayed(conn, current_user, operation, "replace", asked):
                return earlier
            if old["state"] != "active":
                fail(409, "share_ended", "This share has ended. Share it again")
            _owner(conn, current_user)
            to = names.still_there(conn, old["recipient_id"], current_user)
            conn.execute("UPDATE shares SET state='ended', ended_by='replaced', ended_at=? WHERE id=?", (now(), share_id))
            return _make(conn, {**body, "kind": kind, "id": resource}, current_user, operation, kind, resource, to, "replace", asked,
                         replaces=share_id, kept=kept)

    def replayed(conn):
        _own(conn, share_id, current_user)
        return _replayed(conn, current_user, operation, "replace", asked)

    return _with_native(body, kind, resource, current_user, made, replayed)


def _own(conn, share_id: str, user: dict):
    row = conn.execute("SELECT * FROM shares WHERE id=? AND owner_id=?", (share_id, user["id"])).fetchone()
    if not row:
        fail(404, "share_not_found", "Share not found")
    return row


def _listed(conn, share) -> dict:
    """For the owner. Whether the other person can open it right now is not said: that would tell about their account.
    Their name is empty while either has blocked the other (access.name_seen), also for ended shares and answers of retries."""
    if share["kind"] == "item":
        title = (conn.execute("SELECT name FROM inventory_items WHERE id=?", (share["item_id"],)).fetchone() or {"name": ""})["name"]
        what = {"item_id": share["item_id"], "fields": json.loads(share["fields_json"])}
    else:
        revision = conn.execute("SELECT title, number FROM pattern_revisions WHERE id=?", (share["revision_id"],)).fetchone()
        title = revision["title"] if revision else ""
        what = {"recipe_id": share["recipe_id"], "version": revision["number"] if revision else None, "rights": access.rights_of(share),
                "basis": share["basis"], "statement": share["statement"], "native": access.native_of(conn, share) is not None}
        if rows := access.charts_of(conn, share):
            what['charts'] = len(rows)
    # Ended by a block: called so only for the person who blocked. The other side sees it ended by them, as any ending.
    ended_by = share["ended_by"]
    cause = conn.execute("SELECT cause FROM share_endings WHERE share_id=?", (share["id"],)).fetchone()
    if cause and (cause["cause"] == "moderated" or ended_by == "owner"):
        ended_by = cause["cause"]
    return {"id": share["id"], "kind": share["kind"], "title": title, "to": access.name_seen(conn, share["owner_id"], share["recipient_id"]), **what,
            "state": share["state"], "ended_by": ended_by, "created_at": share["created_at"], "ended_at": share["ended_at"],
            "replaces": share["replaces"]}


def mine(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        rows = conn.execute("SELECT * FROM shares WHERE owner_id=? ORDER BY state, created_at DESC, id LIMIT 500", (current_user["id"],)).fetchall()
        return {"shares": [_listed(conn, row) for row in rows]}


def end(share_id: str, current_user: dict = Depends(get_current_user)):
    """Ending what has ended already answers the same."""
    with database(write=True) as conn:
        row = _own(conn, share_id, current_user)
        if row["state"] == "active":
            conn.execute("UPDATE shares SET state='ended', ended_by='owner', ended_at=? WHERE id=?", (now(), share_id))
            _log_user_action(conn, current_user, "share_ended", metadata={"share": share_id})
        return _listed(conn, _own(conn, share_id, current_user))
