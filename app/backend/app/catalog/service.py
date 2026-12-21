"""The shared barcode catalog: approved product descriptions that every member can look up by barcode, and the private,
reviewed suggestions that change it (ARCHITECTURE.md, ADR-016, ADR-027).

A catalog starts empty. Nothing in it comes from anybody's stash: a person suggests a product on purpose, sees exactly the
facts that go along and that reviewing administrators can read them, and confirms; an administrator approves exactly the
round they looked at, against the revision they expected. Adding a lot is never a suggestion, and nothing here changes stock.

What waits is seen only by its author and by administrators: not in lookups, counts, errors or exports of anybody else. An
approved description says nothing of who proposed or approved it. A later revision never changes a lot that was saved with
an earlier one. Archiving an entry only stops suggesting it.

Every request that changes something carries its own id: the same id again answers what it did, and an id used for something
else is refused. Those records stay when what they made is purged, so sending one again cannot bring it back.

Rejected and withdrawn suggestions, rounds that a newer one replaced, and the proposal behind an approval keep their facts
and feedback for 90 days, or until the author deletes them; deleting an account forgets its suggestions at once. Approved
revisions stay, detached from anybody."""
import json
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, Query
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.catalog import fields as facts
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.moderation.review import admin, admin_now
from app.projects.revisions import now
from app.projects.service import _EVENT_ID, _fields, _identifier, _integer, _text
from app.sharing import access
from app.sharing.access import ACTIVE
from app.social import media, shown as ids

DAYS = 90
MOST_OPEN, MOST_ROUNDS, FEEDBACK = 20, 20, 2000
OPEN = ("pending",)
_ENTRY_ID = _EVENT_ID


def product_picture(product_id: str, data: dict = Body(...), user: dict = Depends(get_current_user)):
    """Copy an approved product image into the caller's private, ordinary lot-photo draft."""
    from app.core import outbound
    from app.inventory import pictures, products
    _fields(data, {'revision'})
    version = _integer(data.get('revision'), 'revision', 1, 2**53)
    def address(conn):
        access.member_now(conn, user)
        row = _current(conn, product_id)
        if row is None or row['state'] != 'active':
            fail(404, 'catalog_entry_not_found', 'This product is no longer available')
        if row['revision'] != version:
            fail(409, 'catalog_changed', 'The product details changed. Look up the barcode again')
        value = json.loads(row['fields_json']).get('image_url', '')
        if not value:
            fail(404, 'picture_not_found', 'This product has no photo')
        return value
    with database() as conn:
        url = address(conn)
        if conn.execute("SELECT COUNT(*) FROM product_drafts WHERE user_id=? AND created_at>?", (user['id'], (datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat())).fetchone()[0] >= products.PER_MINUTE:
            fail(429, 'too_many', 'Please wait a moment before adding another picture')
    try:
        fetched = products.fetch(url, products.PICTURE_TYPES, pictures.MAX_BYTES)
        if fetched.status != 200:
            fail(422, 'picture_unavailable', 'The product photo could not be copied')
    except outbound.OutboundError:
        fail(422, 'picture_unavailable', 'The product photo could not be copied')
    try:
        name=pictures.store(fetched.body)
    except ValueError:
        fail(422,'picture_unavailable','The product photo could not be read')
    with database(write=True) as conn:
        if address(conn) != url:
            fail(409, 'catalog_changed', 'The product details changed. Look up the barcode again')
        products._add_draft(conn,user,names={'':name})
    return {'picture':name}


def ready(conn) -> bool:
    """False only for a database from before v0016."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_entries'").fetchone() is not None


def _after(days: int = DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


# ── Requests by their own id ─────────────────────────────────────────────────

def requested(conn, user: dict, op_id: str, purpose: str, asked: str):
    """The earlier request with this id, if it asked exactly this; refused if it asked something else."""
    row = conn.execute("SELECT * FROM catalog_requests WHERE user_id=? AND operation_id=?", (user["id"], op_id)).fetchone()
    if row and (row["purpose"] != purpose or row["request_sha256"] != asked):
        fail(409, "operation_reused", "This request was already used for something else")
    return row


def record(conn, user: dict, op_id: str, purpose: str, asked: str, subject: str) -> None:
    conn.execute("INSERT INTO catalog_requests (user_id, operation_id, purpose, request_sha256, subject_id, created_at) VALUES (?,?,?,?,?,?)",
                 (user["id"], op_id, purpose, asked, subject, now()))


# ── Approved entries ─────────────────────────────────────────────────────────

def _current(conn, entry_id: str):
    return conn.execute("SELECT e.*, r.fields_json, r.sha256 FROM catalog_entries e JOIN catalog_revisions r ON r.entry_id=e.id AND r.revision=e.revision "
                        "WHERE e.id=?", (entry_id,)).fetchone()


def _by_number(conn, number: str):
    return conn.execute("SELECT e.*, r.fields_json, r.sha256 FROM catalog_entries e JOIN catalog_revisions r ON r.entry_id=e.id AND r.revision=e.revision "
                        "WHERE e.number=?", (number,)).fetchone()


def _member_view(entry) -> dict:
    return {**facts.shown(entry, entry["fields_json"]), "archived": entry["state"] == "archived"}


def publish(conn, entry_id: str | None, number: str, fields: dict, origin: dict) -> tuple[str, int]:
    """A new entry with revision 1, or the next revision of `entry_id`. origin: submission_id, or import_id and import_row."""
    moment = now()
    if entry_id is None:
        entry_id, revision = ids.new_id(), 1
        conn.execute("INSERT INTO catalog_entries (id, number, state, revision, created_at, updated_at) VALUES (?,?, 'active', 1, ?, ?)",
                     (entry_id, number, moment, moment))
    else:
        revision = conn.execute("SELECT revision FROM catalog_entries WHERE id=?", (entry_id,)).fetchone()[0] + 1
        conn.execute("UPDATE catalog_entries SET revision=?, updated_at=? WHERE id=?", (revision, moment, entry_id))
    conn.execute("INSERT INTO catalog_revisions (entry_id, revision, fields_json, sha256, approved_at, origin, submission_id, import_id, import_row) "
                 "VALUES (?,?,?,?,?,?,?,?,?)",
                 (entry_id, revision, json.dumps(fields, ensure_ascii=False, sort_keys=True), facts.digest(fields), moment,
                  "submission" if origin.get("submission_id") else "import", origin.get("submission_id"), origin.get("import_id"), origin.get("import_row")))
    return entry_id, revision


def lookup(conn, user: dict, found: list) -> dict:
    """For a barcode that was read: the approved description of each reading's product that is offered, and the person's
    own suggestions for it that wait. Nobody else's lots or suggestions are read. Empty for an account that is not a full
    member now, and for a database without a catalog."""
    if not ready(conn) or not conn.execute(f"SELECT 1 FROM users u WHERE u.id=? AND {ACTIVE}", (user["id"],)).fetchone():
        return {"references": [], "mine": []}
    references, mine = [], []
    for reading in found:
        entry = _by_number(conn, reading.number)
        if entry and entry["state"] == "active":
            fields = json.loads(entry["fields_json"])
            references.append({"reading": reading.type, **facts.shown(entry, entry["fields_json"]), "lot": facts.for_lot(fields)})
        for row in conn.execute("SELECT * FROM catalog_submissions WHERE user_id=? AND number=? AND state='pending'", (user["id"], reading.number)):
            mine.append({"reading": reading.type, **_mine(conn, row)})
    return {"references": references, "mine": mine}


# ── For the person who suggests ──────────────────────────────────────────────

def _round(conn, submission_id: str, number: int):
    return conn.execute("SELECT * FROM catalog_rounds WHERE submission_id=? AND number=?", (submission_id, number)).fetchone()


def _gone(row) -> bool:
    """A closed suggestion whose facts are deleted, or are due to be: due counts as deleted, also before expire() ran."""
    return row["purged_at"] is not None or (row["state"] != "pending" and row["purge_after"] is not None and row["purge_after"] <= now())


def _kept(row, item) -> bool:
    """Whether a round's facts and feedback may still be shown. A round that a newer one replaced is due after 90 days,
    and every round of a closed suggestion when the suggestion is due. Every answer that shows a round asks this."""
    return not _gone(row) and item["purged_at"] is None and not (item["purge_after"] is not None and item["purge_after"] <= now())


def _mine(conn, row, with_facts: bool = True) -> dict:
    """What the author sees of their suggestion: its state, the feedback meant for them and every round still kept."""
    rounds = conn.execute("SELECT * FROM catalog_rounds WHERE submission_id=? ORDER BY number", (row["id"],)).fetchall()
    latest = rounds[-1] if rounds else None
    proposed = json.loads(latest["fields_json"]) if latest is not None and latest["fields_json"] and _kept(row, latest) else None
    entry = conn.execute("SELECT revision, state FROM catalog_entries WHERE id=?", (row["entry_id"],)).fetchone() if row["entry_id"] else None
    return {"id": row["id"], "kind": row["kind"], "state": row["state"], "round": row["round"], "version": row["version"],
            "entry_id": row["entry_id"], "base_revision": row["base_revision"], "published_revision": row["published_revision"],
            "entry_revision": entry["revision"] if entry else None,
            "stale": bool(row["state"] == "pending" and row["kind"] == "correction" and entry and entry["revision"] != row["base_revision"]),
            "name": proposed["name"] if proposed else "", "barcode": proposed["barcode"] if proposed else "",
            "barcode_type": proposed["barcode_type"] if proposed else "",
            "created_at": row["created_at"], "updated_at": row["updated_at"], "closed_at": row["closed_at"], "purge_after": row["purge_after"],
            "purged": _gone(row), **({"fields": proposed} if with_facts else {}),
            "rounds": [{"number": item["number"], "outcome": item["outcome"], "feedback": item["feedback"] if _kept(row, item) else None,
                        "created_at": item["created_at"], "decided_at": item["decided_at"], "kept": _kept(row, item),
                        **({"fields": json.loads(item["fields_json"]) if item["fields_json"] and _kept(row, item) else None} if with_facts else {})}
                       for item in rounds]}


def _own(conn, user: dict, submission_id: str):
    row = conn.execute("SELECT * FROM catalog_submissions WHERE id=? AND user_id=?", (submission_id, user["id"])).fetchone()
    if not row:
        fail(404, "catalog_submission_not_found", "There is no such suggestion of yours")
    return row


def _again(conn, user: dict, earlier) -> dict:
    """The answer to a request that was made already: what it made, as it is now; never made again once it was deleted."""
    row = conn.execute("SELECT * FROM catalog_submissions WHERE id=? AND user_id=?", (earlier["subject_id"], user["id"])).fetchone()
    if not row or _gone(row):
        fail(409, "catalog_submission_purged", "What this request sent was deleted. Suggest it again as a new suggestion")
    return {"submission": _mine(conn, row), "created": False}


def _add_round(conn, submission_id: str, number: int, fields: dict, base: int | None) -> None:
    conn.execute("INSERT INTO catalog_rounds (submission_id, number, fields_json, sha256, base_revision, created_at) VALUES (?,?,?,?,?,?)",
                 (submission_id, number, json.dumps(fields, ensure_ascii=False, sort_keys=True), facts.digest(fields), base, now()))


def _confirmed(body: dict) -> None:
    if body.get("confirm") is not True:
        fail(400, "catalog_confirm_needed", "Confirm that you want to suggest exactly these details, and that reviewing administrators can read them")


def _same_as_current(entry, fields: dict) -> bool:
    return entry is not None and entry["sha256"] == facts.digest(fields)


SUBMIT = {"op_id", "kind", "barcode", "barcode_type", "entry_id", "base_revision", "fields", "confirm"}


def submit(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, kind (new or correction), barcode and barcode_type as printed, fields (catalog facts only), confirm, and
    for a correction entry_id and base_revision: the approved revision it corrects."""
    _fields(body, SUBMIT)
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    _confirmed(body)
    kind = body.get("kind")
    if kind not in ("new", "correction"):
        fail(400, "invalid_request", "kind is new or correction")
    number, proposed = facts.check(body.get("fields"), body.get("barcode"), body.get("barcode_type"))
    entry_id = _identifier(body.get("entry_id"), "entry_id", _ENTRY_ID) if kind == "correction" else None
    base = _integer(body.get("base_revision"), "base_revision", 1, 2**31) if kind == "correction" else None
    if kind == "new" and (body.get("entry_id") is not None or body.get("base_revision") is not None):
        fail(400, "invalid_request", "A new product names no entry")
    asked = facts.digest({"kind": kind, "number": number, "fields": proposed, "entry": entry_id, "base": base})
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if earlier := requested(conn, current_user, op_id, "submit", asked):
            return _again(conn, current_user, earlier)
        if conn.execute("SELECT COUNT(*) FROM catalog_submissions WHERE user_id=? AND state='pending'", (current_user["id"],)).fetchone()[0] >= MOST_OPEN:
            fail(429, "catalog_submission_limit", f"You can have {MOST_OPEN} suggestions waiting at a time")
        if waiting := conn.execute("SELECT * FROM catalog_submissions WHERE user_id=? AND number=? AND state='pending'", (current_user["id"], number)).fetchone():
            fail(409, "catalog_submission_open", "You already suggested this product. Change that suggestion instead", submission=_mine(conn, waiting))
        entry = _by_number(conn, number)
        if kind == "new" and entry:
            fail(409, "catalog_exists", "This product is in the catalog already. Suggest a correction instead", current=_member_view(entry))
        if kind == "correction":
            if not entry or entry["id"] != entry_id:
                fail(404, "catalog_not_found", "There is no such product in the catalog")
            if entry["revision"] != base:
                fail(409, "catalog_stale", "The product's details changed since you looked. Look at them again", current=_member_view(entry))
            if _same_as_current(entry, proposed):
                fail(409, "catalog_unchanged", "These are the details the catalog has already")
        submission_id, moment = ids.new_id(), now()
        conn.execute("INSERT INTO catalog_submissions (id, user_id, kind, number, entry_id, base_revision, state, version, round, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?, 'pending', 1, 1, ?, ?)", (submission_id, current_user["id"], kind, number, entry_id, base, moment, moment))
        _add_round(conn, submission_id, 1, proposed, base)
        record(conn, current_user, op_id, "submit", asked, submission_id)
        _log_user_action(conn, current_user, "catalog_suggested", metadata={"submission": submission_id})
        return {"submission": _mine(conn, _own(conn, current_user, submission_id)), "created": True}


def edit(suggestion_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, version (of the suggestion), barcode and barcode_type (the same product), fields, confirm, and for a
    correction the base_revision it now corrects. A new round: the earlier one is replaced, and any review of it is stale."""
    submission_id = suggestion_id
    _fields(body, {"op_id", "version", "barcode", "barcode_type", "base_revision", "fields", "confirm"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    version = _integer(body.get("version"), "version", 1, 2**53)
    _confirmed(body)
    number, proposed = facts.check(body.get("fields"), body.get("barcode"), body.get("barcode_type"))
    base = _integer(body.get("base_revision"), "base_revision", 1, 2**31) if body.get("base_revision") is not None else None
    asked = facts.digest({"submission": submission_id, "version": version, "number": number, "fields": proposed, "base": base})
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if earlier := requested(conn, current_user, op_id, "edit", asked):
            return _again(conn, current_user, earlier)
        row = _own(conn, current_user, submission_id)
        if row["version"] != version:
            fail(409, "stale", "This suggestion changed in the meantime", current=_mine(conn, row))
        if row["state"] != "pending":
            fail(409, "catalog_submission_not_open", "This suggestion was decided or withdrawn already", current=_mine(conn, row))
        if number != row["number"]:
            fail(400, "catalog_other_product", "A suggestion stays about the same barcode. Make a new suggestion for another product")
        if row["round"] >= MOST_ROUNDS:
            fail(409, "catalog_submission_rounds", f"A suggestion can be changed at most {MOST_ROUNDS - 1} times. Make a new one")
        entry = _by_number(conn, number)
        if row["kind"] == "new":
            if base is not None:
                fail(400, "invalid_request", "A new product names no revision")
            if entry:
                fail(409, "catalog_exists", "This product was added to the catalog meanwhile. Withdraw this and suggest a correction",
                     current=_member_view(entry))
        else:
            if base is None:
                fail(400, "invalid_request", "base_revision: the revision this corrects")
            if entry["revision"] != base:
                fail(409, "catalog_stale", "The product's details changed since you looked. Look at them again", current=_member_view(entry))
            if _same_as_current(entry, proposed):
                fail(409, "catalog_unchanged", "These are the details the catalog has already")
        moment, number_ = now(), row["round"] + 1
        conn.execute("UPDATE catalog_rounds SET outcome='superseded', decided_at=?, purge_after=? WHERE submission_id=? AND number=?",
                     (moment, _after(), submission_id, row["round"]))
        _add_round(conn, submission_id, number_, proposed, base)
        conn.execute("UPDATE catalog_submissions SET round=?, base_revision=?, version=version+1, updated_at=? WHERE id=?",
                     (number_, base, moment, submission_id))
        record(conn, current_user, op_id, "edit", asked, submission_id)
        _log_user_action(conn, current_user, "catalog_suggestion_changed", metadata={"submission": submission_id, "round": number_})
        return {"submission": _mine(conn, _own(conn, current_user, submission_id)), "created": True}


def _close(conn, submission_id: str, state: str, number: int, outcome: str) -> None:
    moment = now()
    conn.execute("UPDATE catalog_submissions SET state=?, version=version+1, updated_at=?, closed_at=?, purge_after=? WHERE id=?",
                 (state, moment, moment, _after(), submission_id))
    conn.execute("UPDATE catalog_rounds SET outcome=COALESCE(outcome, ?), decided_at=COALESCE(decided_at, ?), purge_after=COALESCE(purge_after, ?) "
                 "WHERE submission_id=? AND number=?", (outcome, moment, _after(), submission_id, number))


def withdraw(suggestion_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id and version. Withdrawing what was withdrawn already answers the same."""
    submission_id = suggestion_id
    _fields(body, {"op_id", "version"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    version = _integer(body.get("version"), "version", 1, 2**53)
    asked = facts.digest({"submission": submission_id, "version": version})
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        if earlier := requested(conn, current_user, op_id, "withdraw", asked):
            return _again(conn, current_user, earlier)
        row = _own(conn, current_user, submission_id)
        if row["state"] == "withdrawn":
            return {"submission": _mine(conn, row)}
        if row["state"] != "pending":
            fail(409, "catalog_submission_not_open", "This suggestion was decided already", current=_mine(conn, row))
        if row["version"] != version:
            fail(409, "stale", "This suggestion changed in the meantime", current=_mine(conn, row))
        _close(conn, submission_id, "withdrawn", row["round"], "withdrawn")
        record(conn, current_user, op_id, "withdraw", asked, submission_id)
        _log_user_action(conn, current_user, "catalog_suggestion_withdrawn", metadata={"submission": submission_id})
        return {"submission": _mine(conn, _own(conn, current_user, submission_id))}


def forget(suggestion_id: str, current_user: dict = Depends(get_current_user)):
    """Delete the facts and feedback of a closed suggestion now, before its 90 days. An approved revision stays."""
    submission_id = suggestion_id
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        row = _own(conn, current_user, submission_id)
        if row["state"] in OPEN:
            fail(409, "catalog_submission_not_closed", "Withdraw it first")
        purge(conn, [submission_id])
        return {"submission": _mine(conn, _own(conn, current_user, submission_id))}


def mine(current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        rows = conn.execute("SELECT * FROM catalog_submissions WHERE user_id=? ORDER BY state<>'pending', updated_at DESC, id LIMIT 200",
                            (current_user["id"],)).fetchall()
        return {"submissions": [_mine(conn, row) for row in rows], "days": DAYS}


def entry_for_member(product_id: str, current_user: dict = Depends(get_current_user)):
    """One approved, offered entry: the description a correction starts from. Shared by every member, like Community."""
    entry_id = product_id
    with database() as conn:
        access.member_now(conn, current_user)
        entry = _current(conn, entry_id) if ready(conn) else None
        if not entry or entry["state"] != "active":
            fail(404, "catalog_not_found", "There is no such product in the catalog")
        return _member_view(entry)


def export(current_user: dict = Depends(get_current_user)):
    """One's own suggestions, with every round and the feedback still kept. Nothing of the catalog or of anybody else."""
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        rows = conn.execute("SELECT * FROM catalog_submissions WHERE user_id=? ORDER BY created_at, id", (current_user["id"],)).fetchall()
        data = {"schema": "stitch-studio-catalog-suggestions", "version": 1, "exported_at": now(), "days": DAYS,
                "suggestions": [_mine(conn, row) for row in rows]}
    return Response(json.dumps(data, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="product-suggestions.json"', "Cache-Control": "no-store"})


# ── For administrators ───────────────────────────────────────────────────────

def _active(conn, user_id: str | None) -> bool:
    return bool(user_id) and conn.execute(f"SELECT 1 FROM users u WHERE u.id=? AND {ACTIVE}", (user_id,)).fetchone() is not None


def _reviewed(conn, row, full: bool = False) -> dict:
    """For administrators: the suggestion, never who sent it; with `full` the proposal and the approved revision it changes."""
    latest = _round(conn, row["id"], row["round"])
    proposed = json.loads(latest["fields_json"]) if latest is not None and latest["fields_json"] and _kept(row, latest) else None
    entry = _current(conn, row["entry_id"]) if row["entry_id"] else _by_number(conn, row["number"])
    answer = {"id": row["id"], "kind": row["kind"], "state": row["state"], "round": row["round"], "version": row["version"],
              "number": row["number"], "entry_id": row["entry_id"], "base_revision": row["base_revision"],
              "published_revision": row["published_revision"], "created_at": row["created_at"], "updated_at": row["updated_at"],
              "name": proposed["name"] if proposed else "", "barcode": proposed["barcode"] if proposed else "",
              "contributor_active": _active(conn, row["user_id"]), "purged": _gone(row),
              "current_revision": entry["revision"] if entry else None,
              "stale": row["state"] == "pending" and ((row["kind"] == "new" and entry is not None)
                                                     or (row["kind"] == "correction" and entry is not None and entry["revision"] != row["base_revision"]))}
    if full:
        answer["fields"] = proposed
        answer["current"] = {**json.loads(entry["fields_json"]), "revision": entry["revision"], "archived": entry["state"] == "archived"} if entry else None
        answer["earlier"] = [{"number": item["number"], "outcome": item["outcome"], "feedback": item["feedback"] if _kept(row, item) else None,
                              "decided_at": item["decided_at"]}
                             for item in conn.execute("SELECT * FROM catalog_rounds WHERE submission_id=? AND number<? ORDER BY number", (row["id"], row["round"]))]
    return answer


def queue(state: str = Query("pending"), current_user: dict = Depends(admin)):
    if state not in ("pending", "closed"):
        fail(400, "invalid_request", "state is pending or closed")
    expire()
    with database() as conn:
        admin_now(conn, current_user)
        where = "state<>'pending' AND purged_at IS NULL" if state == "closed" else "state='pending'"
        rows = conn.execute(f"SELECT * FROM catalog_submissions WHERE {where} ORDER BY updated_at{' DESC' if state == 'closed' else ''}, id LIMIT 200").fetchall()
        return {"submissions": [_reviewed(conn, row) for row in rows], "days": DAYS}


def _any(conn, submission_id: str):
    row = conn.execute("SELECT * FROM catalog_submissions WHERE id=?", (submission_id,)).fetchone()
    if not row:
        fail(404, "catalog_submission_not_found", "There is no such suggestion")
    return row


def detail(submission_id: str, current_user: dict = Depends(admin)):
    expire()
    with database() as conn:
        admin_now(conn, current_user)
        return _reviewed(conn, _any(conn, submission_id), full=True)


def decide(submission_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: op_id, version and round (what was looked at), expect_revision (the approved revision it was compared with;
    0 for a new product), action (approve or reject) and feedback for the author (needed to reject)."""
    _fields(body, {"op_id", "version", "round", "expect_revision", "action", "feedback"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    version, number = _integer(body.get("version"), "version", 1, 2**53), _integer(body.get("round"), "round", 1, MOST_ROUNDS)
    expect = _integer(body.get("expect_revision"), "expect_revision", 0, 2**31)
    action = body.get("action")
    if action not in ("approve", "reject"):
        fail(400, "invalid_request", "action is approve or reject")
    feedback = _text(body.get("feedback", ""), "feedback", FEEDBACK).strip() or None
    if action == "reject" and not feedback:
        fail(400, "catalog_feedback_needed", "Tell the author why")
    asked = facts.digest({"submission": submission_id, "version": version, "round": number, "expect": expect, "action": action, "feedback": feedback})
    with database(write=True) as conn:
        admin_now(conn, current_user)
        if requested(conn, current_user, op_id, "decide", asked):
            return _reviewed(conn, _any(conn, submission_id), full=True)
        row = _any(conn, submission_id)
        if row["state"] != "pending":
            fail(409, "catalog_submission_not_open", "This suggestion is not waiting for a decision", current=_reviewed(conn, row, full=True))
        if row["version"] != version or row["round"] != number:
            fail(409, "stale", "This suggestion changed in the meantime", current=_reviewed(conn, row, full=True))
        latest = _round(conn, submission_id, number)
        if latest["fields_json"] is None:
            fail(409, "catalog_submission_purged", "This suggestion's details were deleted")
        moment, revision = now(), None
        if action == "approve":
            if not _active(conn, row["user_id"]):
                fail(409, "catalog_author_inactive", "Its author's account is not active. It cannot be approved")
            entry = _by_number(conn, row["number"])
            if row["kind"] == "new":
                if entry is not None or expect != 0:
                    fail(409, "catalog_stale", "This product was added to the catalog meanwhile", current=_reviewed(conn, row, full=True))
                entry_id = None
            else:
                if entry is None or entry["id"] != row["entry_id"] or not entry["revision"] == latest["base_revision"] == expect:
                    fail(409, "catalog_stale", "The approved details changed since this was suggested. Ask the author to look again",
                         current=_reviewed(conn, row, full=True))
                entry_id = entry["id"]
            entry_id, revision = publish(conn, entry_id, row["number"], json.loads(latest["fields_json"]), {"submission_id": submission_id})
            conn.execute("UPDATE catalog_submissions SET entry_id=? WHERE id=?", (entry_id, submission_id))
        state = "approved" if action == "approve" else "rejected"
        conn.execute("UPDATE catalog_submissions SET state=?, published_revision=?, version=version+1, updated_at=?, closed_at=?, purge_after=? WHERE id=?",
                     (state, revision, moment, moment, _after(), submission_id))
        conn.execute("UPDATE catalog_rounds SET outcome=?, feedback=?, decided_by=?, decided_at=?, purge_after=? WHERE submission_id=? AND number=?",
                     (state, feedback, current_user["id"], moment, _after(), submission_id, number))
        record(conn, current_user, op_id, "decide", asked, submission_id)
        _log_user_action(conn, current_user, "catalog_suggestion_decided", metadata={"submission": submission_id, "outcome": state})
        return _reviewed(conn, _any(conn, submission_id), full=True)


def _admin_entry(conn, entry, history: bool = False) -> dict:
    answer = {"id": entry["id"], "number": entry["number"], "state": entry["state"], "revision": entry["revision"],
              "created_at": entry["created_at"], "updated_at": entry["updated_at"], "archived_at": entry["archived_at"],
              "fields": json.loads(entry["fields_json"])}
    if history:
        answer["revisions"] = [{"revision": item["revision"], "fields": json.loads(item["fields_json"]), "approved_at": item["approved_at"],
                                "origin": item["origin"], "import_id": item["import_id"], "import_row": item["import_row"]}
                               for item in conn.execute("SELECT * FROM catalog_revisions WHERE entry_id=? ORDER BY revision DESC", (entry["id"],))]
    return answer


def entries(q: str = "", state: str = "", current_user: dict = Depends(admin)):
    if state not in ("", "active", "archived"):
        fail(400, "invalid_request", "state is active or archived")
    with database() as conn:
        admin_now(conn, current_user)
        where, params = ["1=1"], []
        if state:
            where.append("e.state=?")
            params.append(state)
        for word in q[:200].split()[:10]:
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(e.number LIKE ? ESCAPE '\\' OR json_extract(r.fields_json, '$.barcode') LIKE ? ESCAPE '\\' "
                         "OR json_extract(r.fields_json, '$.name') LIKE ? ESCAPE '\\' OR json_extract(r.fields_json, '$.brand') LIKE ? ESCAPE '\\')")
            params += [like] * 4
        rows = conn.execute("SELECT e.*, r.fields_json FROM catalog_entries e JOIN catalog_revisions r ON r.entry_id=e.id AND r.revision=e.revision "
                            f"WHERE {' AND '.join(where)} ORDER BY e.updated_at DESC, e.id LIMIT 100", params).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0]
        return {"entries": [_admin_entry(conn, row) for row in rows], "total": total}


def entry_detail(entry_id: str, current_user: dict = Depends(admin)):
    with database() as conn:
        admin_now(conn, current_user)
        entry = _current(conn, entry_id)
        if not entry:
            fail(404, "catalog_not_found", "There is no such product in the catalog")
        return _admin_entry(conn, entry, history=True)


def _offer(entry_id: str, body: dict, current_user: dict, state: str) -> dict:
    _fields(body, {"op_id", "revision"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    revision = _integer(body.get("revision"), "revision", 1, 2**31)
    asked = facts.digest({"entry": entry_id, "revision": revision, "state": state})
    with database(write=True) as conn:
        admin_now(conn, current_user)
        entry = _current(conn, entry_id)
        if not entry:
            fail(404, "catalog_not_found", "There is no such product in the catalog")
        if requested(conn, current_user, op_id, "archive", asked) or entry["state"] == state:
            return _admin_entry(conn, entry, history=True)
        if entry["revision"] != revision:
            fail(409, "catalog_stale", "This product changed in the meantime", current=_admin_entry(conn, entry, history=True))
        moment = now()
        conn.execute("UPDATE catalog_entries SET state=?, archived_at=?, updated_at=? WHERE id=?",
                     (state, moment if state == "archived" else None, moment, entry_id))
        record(conn, current_user, op_id, "archive", asked, entry_id)
        _log_user_action(conn, current_user, "catalog_entry_" + state, metadata={"entry": entry_id})
        return _admin_entry(conn, _current(conn, entry_id), history=True)


def archive(entry_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: op_id and revision. No longer suggested; lots saved with it keep what they have."""
    return _offer(entry_id, body, current_user, "archived")


def restore(entry_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: op_id and revision. Suggested again."""
    return _offer(entry_id, body, current_user, "active")


# ── Keeping and forgetting ───────────────────────────────────────────────────

def purge(conn, submission_ids: list[str]) -> None:
    """Forget the facts and feedback of these closed suggestions, and who decided, in this transaction. What stays: that
    they existed, their requests, states and dates, and an approved revision."""
    moment = now()
    for submission_id in submission_ids:
        conn.execute("UPDATE catalog_rounds SET fields_json=NULL, feedback=NULL, decided_by=NULL, purged_at=? WHERE submission_id=? AND purged_at IS NULL",
                     (moment, submission_id))
        conn.execute("UPDATE catalog_submissions SET purged_at=?, updated_at=? WHERE id=? AND purged_at IS NULL AND state<>'pending'",
                     (moment, moment, submission_id))


def expire() -> int:
    """Forget what is due: closed suggestions after 90 days, rounds that a newer one replaced, and imports (imports.expire).
    At the start (also after a restore) and before every read of something private."""
    from app.catalog import imports

    with assets.LIBRARY:
        with database(write=True) as conn:
            if not ready(conn):
                return 0
            moment = now()
            conn.execute("UPDATE catalog_rounds SET fields_json=NULL, feedback=NULL, decided_by=NULL, purged_at=? "
                         "WHERE purged_at IS NULL AND outcome='superseded' AND purge_after <= ?", (moment, moment))
            due = [row[0] for row in conn.execute("SELECT id FROM catalog_submissions WHERE purged_at IS NULL AND state<>'pending' AND purge_after <= ?", (moment,))]
            purge(conn, due)
            hashes = imports.expired(conn)
        media.discard(hashes)
    return len(due)


def account_gone(conn, user_id: str) -> list[str]:
    """Before an account is deleted, in its transaction: what waits is withdrawn, and every suggestion of theirs is forgotten
    at once and no longer theirs; their own requests go, so nobody can send them again. Revisions they proposed or approved
    stay, naming nobody. Their open import previews are discarded. Answers file hashes to discard after the commit."""
    if not ready(conn):
        return []
    from app.catalog import imports

    for row in conn.execute("SELECT id, round FROM catalog_submissions WHERE user_id=? AND state='pending'", (user_id,)).fetchall():
        _close(conn, row["id"], "withdrawn", row["round"], "withdrawn")
    purge(conn, [row[0] for row in conn.execute("SELECT id FROM catalog_submissions WHERE user_id=?", (user_id,))])
    conn.execute("UPDATE catalog_submissions SET user_id=NULL WHERE user_id=?", (user_id,))
    conn.execute("UPDATE catalog_rounds SET decided_by=NULL WHERE decided_by=?", (user_id,))
    conn.execute("DELETE FROM catalog_requests WHERE user_id=?", (user_id,))
    return imports.account_gone(conn, user_id)
