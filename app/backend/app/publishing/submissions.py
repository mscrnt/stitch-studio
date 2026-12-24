"""Sending one's own pattern to Community, through a review by an administrator.

Nothing is sent by itself: importing, editing, copying, converting or posting never submits. The member previews exactly
what would be published (preview()) and confirms it. The server then builds the snapshot from one recorded version of the
pattern, in one transaction: its instructions (text, a PDF or pictures), the credit and terms they chose, the lineage and
what others may do with it. Nothing else of the library goes along: no other files as they first came, annotations,
private notes, favourites, labels, projects, photos, stock or account details. The files are references to the store of files that
never change, so the snapshot stays exactly as it was sent, also when the pattern is edited or deleted afterwards.

Administrators see the queue and exactly those snapshots, never the rest of anybody's library. A decision names the
submission version and the round it looked at. Approving publishes exactly that round, once, as a new entry or as the next
version of the contributor's own entry, in the same transaction; it never marks anything as tested. Asking for changes
lets the contributor send a new round; the round that was looked at never changes. An update names the state of the entry
its contributor looked at (its revision): if the entry changed after that (withdrawn by them, archived, or updated by
another submission), approving it is refused, so an older update never undoes a withdrawal or replaces a newer version.
Only a round that the contributor sends after that, confirmed again, offers the entry again.

Closed rounds that were not published keep their content and feedback for 90 days, or until the contributor deletes them;
then only that there was a submission, its requests, outcome and dates stay, so that an old request cannot bring the
content back (retention())."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, Query, Request

from app.access import policy as server_policy
from app.auth.service import get_current_user
from app.community import catalog
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import MAX_IMAGE_BYTES, MAX_PDF_BYTES, MAX_TEXT_BYTES, _log_user_action
from app.moderation.review import admin, admin_now
from app.native import stored as native_stored
from app.native import transfers
from app.charts import passing as charts, stored as chart_stored
from app.projects import revisions
from app.projects.revisions import now
from app.projects.service import _EVENT_ID, _fields, _identifier, _integer, _text
from app.publishing import rights
from app.recipes import details, making
from app.sharing import access
from app.sharing.access import ACTIVE
from app.social import media, shown

DAYS = 90
FEEDBACK, CREDIT, SUMMARY, STATEMENT = 2000, 300, 500, 1000
MOST_PICTURES, MOST_BYTES, MOST_ROUNDS, MOST_OPEN = 80, 200 * 1024 * 1024, 20, 20
CHOICES = {"recipe", "basis", "statement", "credit", "summary", "craft", "language", "terms_name", "terms", "others_may", "target_entry", "native", "charts"}
BASES = ("own_work", "permitted")
PERMISSION = {"own_work": "Submitted by its author as their own work.", "permitted": "Submitted with the permission its contributor states: ",
              "community": "A remix or copy of a Community pattern whose terms allow publishing it here.",
              "shared_copy": "Shared with its contributor with the explicit right to publish it on Community.",
              "remix": "A remix whose sources allow publishing it on Community."}
KEPT = "(r.purged_at IS NULL)"


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _after_days() -> str:
    return (datetime.now(timezone.utc) + timedelta(days=DAYS)).isoformat()


# ── The snapshot ─────────────────────────────────────────────────────────────

def _choices(body: dict) -> dict:
    """What the contributor chooses. Validated alike for the preview, the submission and a new round."""
    others = body.get("others_may") or {}
    if not isinstance(others, dict) or set(others) - {"remix", "publish"} or any(not isinstance(value, bool) for value in others.values()):
        fail(400, "invalid_request", "others_may: remix and publish, each true or false")
    if others.get("publish") and not others.get("remix"):
        fail(400, "invalid_request", "Others can publish remixes only where they may remix")
    if body.get("craft") not in catalog.CRAFTS or body.get("language") not in catalog.LANGUAGES:
        fail(400, "invalid_request", "craft and language are needed")
    return {"recipe": _text(body.get("recipe"), "recipe", 200, required=True),
            "basis": body.get("basis"), "statement": _text(body.get("statement", ""), "statement", STATEMENT).strip(),
            "credit": _text(body.get("credit"), "credit", CREDIT, required=True).strip(),
            "summary": _text(body.get("summary"), "summary", SUMMARY, required=True).strip(),
            "craft": body["craft"], "language": body["language"],
            "terms_name": _text(body.get("terms_name"), "terms_name", catalog.LONGEST["terms_name"], required=True).strip(),
            "terms": _text(body.get("terms"), "terms", catalog.LONGEST["terms"], required=True).strip(),
            "others_may": {"remix": bool(others.get("remix")), "publish": bool(others.get("publish"))},
            "target_entry": _text(body.get("target_entry"), "target_entry", 200) if body.get("target_entry") else None,
            # a written pattern goes only when chosen (version 20); without, everything hashes as it always did
            **({"native": native} if (native := transfers.chosen(body.get("native"))) else {}),
            **({"charts": charts.choices(body["charts"])} if "charts" in body else {})}


def _authority(found: dict, chosen: dict) -> tuple[str, str]:
    """basis and permission statement, from what is recorded; or, for a pattern with nothing recorded, what the person states."""
    if found["basis"] == "ravelry_import":   # ST-169: whatever the person states, an import from Ravelry stays private
        fail(409, "publication_not_permitted", "Patterns imported from your Ravelry library are for your own use. They stay private",
             basis=found["basis"])
    if found["basis"] == "unknown":
        if chosen["basis"] not in BASES:
            fail(409, "publication_basis_needed", "Say whether this is your own work or you have permission to publish it")
        if chosen["basis"] == "permitted" and not chosen["statement"]:
            fail(400, "publication_statement_needed", "Say which permission you have")
        return chosen["basis"], PERMISSION[chosen["basis"]] + (chosen["statement"] if chosen["basis"] == "permitted" else "")
    if chosen["basis"] not in (None, found["basis"]):
        fail(409, "publication_basis_fixed", "Where this pattern comes from decides whether it may be published", basis=found["basis"])
    if not found["rights"]["publish"]:
        fail(409, "publication_not_permitted", "What this pattern comes from does not allow publishing it on Community. It stays private",
             basis=found["basis"])
    return found["basis"], PERMISSION[found["basis"]]


def _credited(lineage: list[dict]) -> None:
    """Every earlier step must be credited publicly; otherwise it stays private."""
    if missing := [step.get("title", "") for step in lineage if not (step.get("by") or step.get("credit"))]:
        fail(409, "publication_credit_missing", "Not every pattern this comes from can be credited publicly. It stays private", titles=missing)


def _target(conn, user: dict, entry_id: str | None):
    """A new version only of an entry this person contributed, as it is now; another's entry is answered as one that does
    not exist."""
    if entry_id is None:
        return None
    entry = conn.execute("SELECT id, revision FROM community_entries WHERE id=? AND contributor_id=?", (entry_id, user["id"])).fetchone()
    if not entry:
        fail(404, "community_not_found", "This pattern is not yours to update")
    return entry


def build(conn, user: dict, chosen: dict, native: dict | None = None, chart_documents: list | None = None) -> dict:
    """The snapshot of the pattern as it is now, from its recorded version. Hold SOURCE_LOCK (its version is recorded).
    With a written pattern chosen: native is what the child made of it ({sha256, size, source_file_sha256}), or None while
    it is being chosen; 'picked' says what the child is to make."""
    found = rights.own(conn, user, chosen["recipe"])
    basis, permission = _authority(found, chosen)
    if found["basis"] != "unknown" and (chosen["others_may"]["remix"] and not found["rights"]["derive"]):
        fail(409, "rights_not_allowed", "Others cannot be allowed to remix what you were not allowed to pass on that way")
    lineage = rights.public(found["lineage"])
    if hidden := rights.unpublished_credit(found["lineage"]):
        fail(409, "publication_credit_private", "A pattern this comes from was shared with you with credit that its owner did not allow "
             "Community to show. It stays private", titles=hidden)
    if unstated := rights.unpublished_terms(found["lineage"]):
        fail(409, "publication_terms_private", "A pattern this comes from was shared under a permission whose conditions its owner did "
             "not give for Community. It stays private", titles=unstated)
    _credited(lineage)
    revision = found["revision"]
    assets_, text, stated = making.revision_files(conn, revision)
    pdfs = [item for item in assets_ if item["role"] == "pdf"]
    pictures = [item for item in assets_ if item["role"] == "image"]
    instructions = "pdf" if pdfs else "images" if pictures else "text"
    if instructions == "text" and not (text and text["content"].strip()):
        fail(409, "publication_no_instructions", "This pattern has no instructions to publish yet")
    media_ = pdfs if instructions == "pdf" else sorted(pictures, key=lambda item: item["position"])
    too_big = (len(pictures) > MOST_PICTURES or any(item["size"] > MAX_PDF_BYTES for item in pdfs)
               or any(item["size"] > MAX_IMAGE_BYTES for item in pictures) or sum(item["size"] for item in media_) > MOST_BYTES
               or (text is not None and len(text["content"].encode("utf-8")) > MAX_TEXT_BYTES))
    if too_big:
        fail(413, "publication_too_large", "This pattern is too large to publish here")
    if any(not revisions.is_present(item) for item in media_):
        fail(410, "publication_file_missing", "A file of this pattern cannot be read. Nothing was sent")
    files = [{"role": item["role"], "sha256": item["sha256"], "size": item["size"], "media_type": item["media_type"], "filename": item["filename"]}
             for item in media_]
    choose_native = charts.native_selection if 'charts' in chosen else transfers.select
    picked = choose_native(conn, chosen["recipe"], revision["id"], chosen["native"]) if chosen.get("native") else None
    from app.ocr import readings
    if companion := readings.companion(conn, picked):
        if sum(item['size'] for item in files) + companion['size'] > MOST_BYTES:
            fail(413, 'publication_too_large', 'The pictures and their native reading source are too large to publish together')
        files.append({key: companion[key] for key in ('role', 'sha256', 'size', 'media_type', 'filename')})
    chart_picked = charts.select(conn, chosen['recipe'], revision['id'], chosen.get('charts', []))
    sent_files = {(item['sha256'], item['size'], item['media_type']) for item in files}
    if instructions == 'text' and text:
        raw = text['content'].encode('utf-8')
        # Text assets have their recorded MIME type, while Community keeps their exact UTF-8 bytes.
        for item in revisions.assets_of(conn, revision['id']):
            if item['role'] in charts.ROLES and item['sha256'] == hashlib.sha256(raw).hexdigest() and item['size'] == len(raw):
                sent_files.add((item['sha256'], item['size'], item['media_type']))
    if any((item['file']['sha256'], item['file']['size'], item['file']['media_type']) not in sent_files for item in chart_picked):
        fail(409, 'chart_source_not_passed', 'A selected chart needs a source file that is not being published with this pattern')
    if picked:   # only together with the very file it was read from, among those that are published
        sent = {hashlib.sha256(content.encode("utf-8")).hexdigest() for content in [text["content"]] if text} if instructions == "text" \
            else {item["sha256"] for item in files}
        if picked["file_sha256"] not in sent:
            fail(409, "native_source_not_passed", "This written pattern was read from a file that is not published with this pattern. "
                 "It can only go together with that file")
    content, form = (text["content"], {"legacy": "gfm-v1"}.get(text["format"], text["format"])) if text else (chosen["summary"], "plain")
    version = {"title": revision["title"] or "", "summary": chosen["summary"], "content": content, "format": form if form in ("plain", "gfm-v1") else "plain",
               "craft": chosen["craft"], "language": chosen["language"], "details_json": json.dumps(details.check(stated), ensure_ascii=False, sort_keys=True),
               "tested": 0, "attribution": chosen["credit"], "permission": permission, "terms_name": chosen["terms_name"], "terms": chosen["terms"],
               "instructions": instructions, "files_sha256": catalog.files_digest(files) if instructions != "text" else None,
               **({"native_sha256": native["sha256"]} if native else {}),
               **({'chart_sha256s': [item['sha256'] for item in chart_documents]} if chart_documents else {})}
    if not version["title"]:
        fail(409, "publication_no_title", "Give the pattern a title first")
    if rights.private_address(lineage, json.loads(version["details_json"])):
        fail(409, "publication_reference_private", "A source address is not a public web address. Change it in the pattern's details first")
    others = chosen["others_may"]
    if found["basis"] != "unknown":   # never more than its sources allowed
        others = {"remix": others["remix"] and found["rights"]["derive"], "publish": others["publish"] and found["rights"]["publish"]}
    target = _target(conn, user, chosen["target_entry"])
    snapshot = {"version": version, "files": files, "lineage": lineage, "others_may": others, "basis": basis,
                "target_entry": target["id"] if target else None, **({"target_revision": target["revision"]} if target else {}),
                **({"native": native} if native else {}), **({'charts': chart_documents} if chart_documents else {})}
    if rights.private_ids(conn, {"lineage": lineage, "version": {key: value for key, value in version.items() if key != "content"}}):
        fail(409, "publication_private_reference", "Its credit or details name something of this library. Remove that first")
    # What the preview answered, and what sending has to match: the pattern's version and, for an update, the entry's state.
    expect = revision["id"] + (f"@{target['revision']}" if target else "")
    if chart_picked:
        expect += '#content:' + _hash({'native': transfers.bound(picked, native['sha256'] if native else None) if picked else None,
                                      'charts': charts.bound(chart_picked, [item['sha256'] for item in chart_documents] if chart_documents else [None] * len(chart_picked)),
                                      'snapshot': _hash(snapshot)})
    elif picked:   # and exactly the written pattern made for it, with the files, explanations, terms and audience it was looked at with
        expect += "#native:" + _hash({"native": transfers.bound(picked, native["sha256"] if native else None), "snapshot": _hash(snapshot)})
    return {"snapshot": snapshot, "revision_id": revision["id"], "basis": basis, "sha256": _hash(snapshot), "expect": expect, "picked": picked, 'chart_picked': chart_picked}


def _described(kept: "transfers.Kept") -> dict:
    if isinstance(kept, charts.Bundle):
        kept = kept.native
    return {"sha256": kept.sha256, "size": kept.size, "source_file_sha256": kept.said["file_sha256"]}


def _with_native(user: dict, chosen: dict, made, purpose: str, op_id: str, asked: str):
    """Without a written pattern, as always. With one: a request that was answered already is answered the same way first
    (also after the pattern changed or went, or as deleted), by a full member, their own requests only; otherwise chosen in
    a first transaction, made in the limited child outside any, and sent by made(kept) only if everything is still the
    same; the made file goes otherwise. made() checks the request again, for two first attempts at once."""
    if not chosen.get("native") and not chosen.get('charts'):
        return made(None)
    with database() as conn:
        access.member_now(conn, user)
        if earlier := _requested(conn, user, op_id, purpose, asked):
            return {"submission": earlier, "created": False}
    with assets.LIBRARY, database(write=True) as conn:
        access.member_now(conn, user)
        selection = build(conn, user, chosen)
    kept = charts.Bundle(selection['picked'], selection['chart_picked']) if selection['chart_picked'] else transfers.Kept(selection['picked'])
    try:
        return made(kept)
    finally:
        kept.discard()


def _built(conn, user: dict, chosen: dict, kept) -> dict:
    """build() in the transaction that sends: with exactly the written pattern that was made, if one was chosen."""
    made = build(conn, user, chosen, _described(kept) if kept and kept.picked else None,
                 [charts.descriptor(item) for item in kept.charts.said] if isinstance(kept, charts.Bundle) else None)
    if made["picked"]:
        transfers.same(kept.picked, made["picked"])
        made["native"] = kept
    if made['chart_picked']:
        charts.same(kept.charts.picked, made['chart_picked'])
        made['charts'] = kept.charts
    return made


def _audience(conn) -> dict:
    """Who would see it once approved; neither setting publishes anything that is waiting."""
    return {"members": True, "guests": server_policy.guests_see_community(conn)}


def _shown(snapshot: dict, files: list | None = None) -> dict:
    version = snapshot["version"]
    return {**{key: version[key] for key in ("title", "summary", "content", "format", "craft", "language", "attribution", "permission",
                                             "terms_name", "terms", "instructions")},
            "details": json.loads(version["details_json"]), "lineage": snapshot["lineage"], "others_may": snapshot["others_may"],
            "basis": snapshot["basis"], "target_entry": snapshot["target_entry"],
            "files": files if files is not None else [{"position": position, **{key: item[key] for key in ("role", "size", "media_type", "filename")}}
                                                       for position, item in enumerate(snapshot["files"])],
            "native": snapshot.get("native"), **({'charts': snapshot['charts']} if snapshot.get('charts') else {})}


# ── For the contributor ──────────────────────────────────────────────────────

def preview(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: the choices. Answers exactly what would be sent, and who would see it once approved. Nothing is sent."""
    _fields(body, CHOICES)
    chosen = _choices(body)
    with assets.LIBRARY, database(write=True) as conn:   # the pattern's version is recorded now, as for sharing
        access.member_now(conn, current_user)
        made = build(conn, current_user, chosen)
        answer = {"shown": _shown(made["snapshot"]), "expect": made["expect"], "audience": _audience(conn)}
    if made["picked"] or made['chart_picked']:   # bounded children, outside the transaction; nothing is kept
        native = transfers.prepared(made["picked"]) if made['picked'] else None
        chart_documents = charts.prepared(made['chart_picked'])
        with assets.LIBRARY, database(write=True) as conn:
            access.member_now(conn, current_user)
            again = build(conn, current_user, chosen, {"sha256": native["sha256"], "size": native["size"], "source_file_sha256": made["picked"]["file_sha256"]} if native else None,
                          [{key: value for key, value in item.items() if key != 'document'} for item in chart_documents])
            if native:
                transfers.same(made["picked"], again["picked"])
            charts.same(made['chart_picked'], again['chart_picked'])
            answer = {"shown": _shown(again["snapshot"]), "expect": again["expect"], "audience": _audience(conn)}
        if native:
            answer["shown"]["native"] = {**answer["shown"]["native"], "document": native["document"]}
        if chart_documents:
            answer['shown']['charts'] = chart_documents
    return answer


def _requested(conn, user: dict, op_id: str, purpose: str, asked: str):
    row = conn.execute("SELECT * FROM publish_requests WHERE user_id=? AND operation_id=?", (user["id"], op_id)).fetchone()
    if not row:
        return None
    if row["purpose"] != purpose or row["request_sha256"] != asked:
        fail(409, "operation_reused", "This request was already used for something else")
    found = conn.execute("SELECT * FROM community_submissions WHERE id=?", (row["submission_id"],)).fetchone()
    if not found or found["purged_at"] is not None:
        fail(409, "submission_purged", "What this request sent was deleted. Send it again as a new submission")
    return _mine(conn, found)


def _active(conn, user_id: str | None) -> bool:
    return bool(user_id) and conn.execute(f"SELECT 1 FROM users u WHERE u.id=? AND {ACTIVE}", (user_id,)).fetchone() is not None


def _add_round(conn, submission_id: str, number: int, made: dict) -> None:
    if made.get("native"):   # registered first: the round refers to it
        made["native"].register(conn)
    conn.execute("INSERT INTO submission_rounds (submission_id, number, revision_id, basis, snapshot_json, content_sha256, created_at) VALUES (?,?,?,?,?,?,?)",
                 (submission_id, number, made["revision_id"], made["basis"], json.dumps(made["snapshot"], ensure_ascii=False, sort_keys=True),
                  made["sha256"], now()))
    conn.executemany("INSERT INTO submission_media (submission_id, round, position, role, sha256, size, media_type, filename) VALUES (?,?,?,?,?,?,?,?)",
                     [(submission_id, number, position, item["role"], item["sha256"], item["size"], item["media_type"], item["filename"])
                      for position, item in enumerate(made["snapshot"]["files"])])
    if made.get("native"):
        conn.execute("INSERT INTO submission_round_native (submission_id, number, transfer_sha256) VALUES (?,?,?)",
                     (submission_id, number, made["native"].sha256))
    if made.get('charts'):
        hashes = made['charts'].register(conn)
        conn.executemany('INSERT INTO submission_round_charts (submission_id,number,position,transfer_sha256) VALUES (?,?,?,?)',
                         [(submission_id, number, position, sha) for position, sha in enumerate(hashes)])


def submit(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, expect (the version the preview answered), confirm (true: the person states the rights they assert) and the choices."""
    _fields(body, {"op_id", "expect", "confirm", *CHOICES})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    if body.get("confirm") is not True:
        fail(400, "publication_confirm_needed", "Confirm that you may publish this, on the terms you chose")
    chosen = _choices(body)
    asked = _hash({"chosen": chosen, "expect": body.get("expect")})
    return _with_native(current_user, chosen, lambda kept: _submit(current_user, op_id, chosen, asked, body, kept), "submit", op_id, asked)


def _submit(current_user: dict, op_id: str, chosen: dict, asked: str, body: dict, kept):
    with assets.LIBRARY, database(write=True) as conn:
        access.member_now(conn, current_user)
        if earlier := _requested(conn, current_user, op_id, "submit", asked):
            return {"submission": earlier, "created": False}
        open_now = conn.execute("SELECT COUNT(*) FROM community_submissions WHERE user_id=? AND state IN ('pending', 'changes_requested')",
                                (current_user["id"],)).fetchone()[0]
        if open_now >= MOST_OPEN:
            fail(429, "submission_limit", f"You can have {MOST_OPEN} submissions waiting at a time")
        made = _built(conn, current_user, chosen, kept)
        if made["expect"] != body.get("expect"):
            fail(409, "publication_changed", "The pattern changed since the preview. Look at it again", expect=made["expect"])
        submission_id, moment = shown.new_id(), now()
        conn.execute("INSERT INTO community_submissions (id, user_id, recipe_id, target_entry_id, state, created_at, updated_at) VALUES (?,?,?,?,'pending',?,?)",
                     (submission_id, current_user["id"], chosen["recipe"], made["snapshot"]["target_entry"], moment, moment))
        _add_round(conn, submission_id, 1, made)
        conn.execute("INSERT INTO publish_requests VALUES (?,?,?,?,?)", (current_user["id"], op_id, "submit", asked, submission_id))
        _log_user_action(conn, current_user, "publication_submitted", metadata={"submission": submission_id})
        return {"submission": _mine(conn, conn.execute("SELECT * FROM community_submissions WHERE id=?", (submission_id,)).fetchone()), "created": True}


def _own(conn, user: dict, submission_id: str):
    row = conn.execute("SELECT * FROM community_submissions WHERE id=? AND user_id=?", (submission_id, user["id"])).fetchone()
    if not row:
        fail(404, "submission_not_found", "There is no such submission of yours")
    return row


def _round(conn, submission_id: str, number: int):
    return conn.execute("SELECT * FROM submission_rounds WHERE submission_id=? AND number=?", (submission_id, number)).fetchone()


def _mine(conn, row) -> dict:
    """What a contributor sees of their own submission: its state, the feedback meant for them, and the rounds still kept."""
    rounds = conn.execute("SELECT * FROM submission_rounds WHERE submission_id=? ORDER BY number", (row["id"],)).fetchall()
    latest = rounds[-1] if rounds else None
    title = json.loads(latest["snapshot_json"])["version"]["title"] if latest and latest["snapshot_json"] else ""
    return {"id": row["id"], "state": row["state"], "round": row["round"], "version": row["version"], "title": title,
            "created_at": row["created_at"], "updated_at": row["updated_at"], "closed_at": row["closed_at"], "purge_after": row["purge_after"],
            "purged": row["purged_at"] is not None, "entry_id": row["entry_id"], "entry_version": row["entry_version"],
            "update_of": row["target_entry_id"], "has_pattern": row["recipe_id"] is not None, "recipe_id": row["recipe_id"],
            "rounds": [{"number": item["number"], "outcome": item["outcome"], "feedback": item["feedback"], "created_at": item["created_at"],
                        "decided_at": item["decided_at"], "kept": item["purged_at"] is None} for item in rounds]}


def mine(current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        rows = conn.execute("SELECT * FROM community_submissions WHERE user_id=? ORDER BY updated_at DESC, id LIMIT 200", (current_user["id"],)).fetchall()
        return {"submissions": [_mine(conn, row) for row in rows], "days": DAYS}


def mine_one(submission_id: str, current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        row = _own(conn, current_user, submission_id)
        latest = _round(conn, submission_id, row["round"])
        return {**_mine(conn, row), "shown": _shown(json.loads(latest["snapshot_json"])) if latest and latest["snapshot_json"] else None}


def _file(conn, submission_id: str, number: str, position: str):
    row = number.isdigit() and position.isdigit() and len(number) <= 2 and len(position) <= 3 and conn.execute(
        "SELECT m.* FROM submission_media m JOIN submission_rounds r ON r.submission_id=m.submission_id AND r.number=m.round "
        f"WHERE m.submission_id=? AND m.round=? AND m.position=? AND {KEPT}", (submission_id, int(number), int(position))).fetchone()
    if not row:
        fail(404, "submission_not_found", "There is no such file")
    return row


def mine_file(submission_id: str, number: str, position: str, request: Request, current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        _own(conn, current_user, submission_id)
        row = _file(conn, submission_id, number, position)
    return _answer_file(row)


def _native_row(conn, submission_id: str, number: str):
    """The written pattern sent in one round that is still kept."""
    row = number.isdigit() and len(number) <= 2 and native_stored.passing_on(conn) and conn.execute(
        "SELECT n.transfer_sha256 AS sha256, p.size FROM submission_round_native n JOIN native_projections p ON p.sha256=n.transfer_sha256 "
        f"JOIN submission_rounds r ON r.submission_id=n.submission_id AND r.number=n.number WHERE n.submission_id=? AND n.number=? AND {KEPT}",
        (submission_id, int(number))).fetchone()
    if not row:
        fail(404, "submission_not_found", "There is no such file")
    return row


def mine_native(submission_id: str, number: str, request: Request, current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        _own(conn, current_user, submission_id)
        row = _native_row(conn, submission_id, number)
    return transfers.answer(request, row["sha256"], row["size"], "pattern.stitch-native-transfer.json")


def review_native(submission_id: str, number: str, request: Request, current_user: dict = Depends(admin)):
    """For curators: exactly the written pattern that was sent in that round, nothing the contributor kept for themself."""
    expire()
    with database() as conn:
        admin_now(conn, current_user)   # before anything about the address is answered
        _any(conn, submission_id)
        row = _native_row(conn, submission_id, number)
    return transfers.answer(request, row["sha256"], row["size"], "pattern.stitch-native-transfer.json")


def _answer_file(row):
    from fastapi.responses import Response
    data = revisions.read_asset({"sha256": row["sha256"], "size": row["size"]})
    return Response(data, media_type=row["media_type"], headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                                                  "Content-Disposition": catalog.disposition(row["filename"])})


def _chart_row(conn, submission_id, number, chart_position, crop=False):
    if not number.isdigit() or len(number) > 2:
        fail(404, 'submission_not_found', 'There is no such file')
    kept = conn.execute(f'SELECT 1 FROM submission_rounds r WHERE submission_id=? AND number=? AND {KEPT}', (submission_id, int(number))).fetchone()
    rows = charts.rows(conn, 'submission_round_charts', 'c.submission_id=? AND c.number=?', (submission_id, int(number))) if kept else []
    row = next((row for row in rows if row['position'] == chart_position), None)
    if row is None:
        fail(404, 'submission_not_found', 'There is no such file')
    return {'sha256': row['preview_sha256'] if crop else row['sha256'], 'size': row['preview_size'] if crop else row['size'],
            'media_type': 'image/png' if crop else 'application/json', 'filename': 'chart-source.png' if crop else 'chart.stitch-chart-transfer.json'}


def mine_chart(submission_id: str, number: str, chart_position: int, current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        _own(conn, current_user, submission_id)
        return _answer_file(_chart_row(conn, submission_id, number, chart_position))


def review_chart(submission_id: str, number: str, chart_position: int, current_user: dict = Depends(admin)):
    expire()
    with database() as conn:
        admin_now(conn, current_user)
        _any(conn, submission_id)
        return _answer_file(_chart_row(conn, submission_id, number, chart_position))


def mine_chart_preview(submission_id: str, number: str, chart_position: int, current_user: dict = Depends(get_current_user)):
    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        _own(conn, current_user, submission_id)
        return _answer_file(_chart_row(conn, submission_id, number, chart_position, crop=True))


def review_chart_preview(submission_id: str, number: str, chart_position: int, current_user: dict = Depends(admin)):
    expire()
    with database() as conn:
        admin_now(conn, current_user)
        _any(conn, submission_id)
        return _answer_file(_chart_row(conn, submission_id, number, chart_position, crop=True))


def resubmit(submission_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, version (of the submission), expect, confirm and the choices, for the same pattern. A new round to review."""
    _fields(body, {"op_id", "version", "expect", "confirm", *CHOICES})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    version = _integer(body.get("version"), "version", 1, 2**53)
    if body.get("confirm") is not True:
        fail(400, "publication_confirm_needed", "Confirm that you may publish this, on the terms you chose")
    chosen = _choices(body)
    asked = _hash({"submission": submission_id, "chosen": chosen, "expect": body.get("expect"), "version": version})
    return _with_native(current_user, chosen, lambda kept: _resubmit(current_user, submission_id, op_id, version, chosen, asked, body, kept),
                        "resubmit", op_id, asked)


def _resubmit(current_user: dict, submission_id: str, op_id: str, version: int, chosen: dict, asked: str, body: dict, kept):
    with assets.LIBRARY, database(write=True) as conn:
        access.member_now(conn, current_user)
        if earlier := _requested(conn, current_user, op_id, "resubmit", asked):
            return {"submission": earlier, "created": False}
        row = _own(conn, current_user, submission_id)
        if row["version"] != version:
            fail(409, "stale", "This submission changed in the meantime", current=_mine(conn, row))
        if row["state"] != "changes_requested":
            fail(409, "submission_not_open", "Only a submission that was sent back for changes can be sent again", current=_mine(conn, row))
        if row["recipe_id"] is None or row["recipe_id"] != chosen["recipe"]:
            fail(409, "submission_pattern_gone", "Send the same pattern again, or make a new submission")
        if row["round"] >= MOST_ROUNDS:
            fail(409, "submission_rounds", f"A submission can be sent at most {MOST_ROUNDS} times. Make a new one")
        if (chosen["target_entry"] or None) != row["target_entry_id"]:
            fail(409, "invalid_request", "A new round updates the same entry as before")
        made = _built(conn, current_user, chosen, kept)
        if made["expect"] != body.get("expect"):
            fail(409, "publication_changed", "The pattern changed since the preview. Look at it again", expect=made["expect"])
        number = row["round"] + 1
        _add_round(conn, submission_id, number, made)
        conn.execute("UPDATE community_submissions SET state='pending', round=?, version=version+1, updated_at=? WHERE id=?", (number, now(), submission_id))
        conn.execute("INSERT INTO publish_requests VALUES (?,?,?,?,?)", (current_user["id"], op_id, "resubmit", asked, submission_id))
        _log_user_action(conn, current_user, "publication_resubmitted", metadata={"submission": submission_id, "round": number})
        return {"submission": _mine(conn, _own(conn, current_user, submission_id)), "created": True}


def _close(conn, submission_id: str, state: str, number: int, outcome: str) -> None:
    moment = now()
    conn.execute("UPDATE community_submissions SET state=?, version=version+1, updated_at=?, closed_at=?, purge_after=? WHERE id=?",
                 (state, moment, moment, _after_days(), submission_id))
    conn.execute("UPDATE submission_rounds SET outcome=COALESCE(outcome, ?), decided_at=COALESCE(decided_at, ?) WHERE submission_id=? AND number=?",
                 (outcome, moment, submission_id, number))


def withdraw(submission_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: version. Withdrawing what was withdrawn already answers the same."""
    _fields(body, {"version"})
    version = _integer(body.get("version"), "version", 1, 2**53)
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        row = _own(conn, current_user, submission_id)
        if row["state"] == "withdrawn":
            return {"submission": _mine(conn, row)}
        if row["state"] not in ("pending", "changes_requested"):
            fail(409, "submission_not_open", "This submission was decided already", current=_mine(conn, row))
        if row["version"] != version:
            fail(409, "stale", "This submission changed in the meantime", current=_mine(conn, row))
        _close(conn, submission_id, "withdrawn", row["round"], "withdrawn")
        _log_user_action(conn, current_user, "publication_withdrawn", metadata={"submission": submission_id})
        return {"submission": _mine(conn, _own(conn, current_user, submission_id))}


def forget(submission_id: str, current_user: dict = Depends(get_current_user)):
    """Delete the content of a closed submission now, before its 90 days. What was published stays published."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            access.member_now(conn, current_user)
            row = _own(conn, current_user, submission_id)
            if row["state"] in ("pending", "changes_requested"):
                fail(409, "submission_not_closed", "Withdraw it first")
            hashes = purge(conn, [submission_id])
        media.discard(hashes)
    with database() as conn:
        return {"submission": _mine(conn, _own(conn, current_user, submission_id))}


def withdraw_entry(entry_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: confirm. One's own published entry is no longer offered here: new readers and new copies stop at once. Copies
    people already added stay theirs, with the credit and terms they came with. Only a new version that this person submits
    offers it again."""
    _fields(body, {"confirm"})
    if body.get("confirm") is not True:
        fail(400, "invalid_request", "confirm must be true")
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        entry = conn.execute("SELECT * FROM community_entries WHERE id=? AND contributor_id=?", (entry_id, current_user["id"])).fetchone()
        if not entry:
            fail(404, "community_not_found", "This pattern is not yours to withdraw")
        if entry["author_withdrawn_at"] is None:
            moment = now()
            conn.execute("UPDATE community_entries SET author_withdrawn_at=?, archived_at=COALESCE(archived_at, ?), revision=revision+1, updated_at=? WHERE id=?",
                         (moment, moment, moment, entry_id))
            _log_user_action(conn, current_user, "community_entry_withdrawn", metadata={"entry": entry_id})
        return {"entry_id": entry_id, "withdrawn": True}


def entries_mine(current_user: dict = Depends(get_current_user)):
    """The entries this person contributed, offered or not."""
    with database() as conn:
        access.member_now(conn, current_user)
        rows = conn.execute("SELECT e.*, v.title FROM community_entries e JOIN community_versions v ON v.entry_id=e.id AND v.number="
                            "(SELECT MAX(number) FROM community_versions WHERE entry_id=e.id) WHERE e.contributor_id=? ORDER BY e.updated_at DESC",
                            (current_user["id"],)).fetchall()
        return {"entries": [{"id": row["id"], "title": row["title"], "published_version": row["published_version"],
                             "offered": row["published_version"] is not None and row["archived_at"] is None,
                             "withdrawn": row["author_withdrawn_at"] is not None} for row in rows]}


# ── For administrators ───────────────────────────────────────────────────────

def _reviewed(conn, row, full: bool = False) -> dict:
    """For administrators: the submission and its current round, never who sent it beyond what they chose as credit."""
    latest = _round(conn, row["id"], row["round"])
    snapshot = json.loads(latest["snapshot_json"]) if latest and latest["snapshot_json"] else None
    shown_ = {"id": row["id"], "state": row["state"], "round": row["round"], "version": row["version"], "created_at": row["created_at"],
              "updated_at": row["updated_at"], "title": snapshot["version"]["title"] if snapshot else "", "update_of": row["target_entry_id"],
              "contributor_active": _active(conn, row["user_id"]), "entry_id": row["entry_id"], "purged": row["purged_at"] is not None,
              "target_current": _target_current(conn, row, snapshot)}
    if full:
        shown_["shown"] = _shown(snapshot) if snapshot else None
        shown_["content_sha256"] = latest["content_sha256"] if latest else None
        shown_["earlier"] = [{"number": item["number"], "outcome": item["outcome"], "feedback": item["feedback"], "decided_at": item["decided_at"]}
                             for item in conn.execute("SELECT * FROM submission_rounds WHERE submission_id=? AND number<? ORDER BY number",
                                                      (row["id"], row["round"]))]
    return shown_


def _target_current(conn, row, snapshot: dict | None) -> bool | None:
    """For an update: whether the entry is still exactly as its contributor saw it when they sent this round."""
    if not row["target_entry_id"] or not snapshot:
        return None
    entry = conn.execute("SELECT revision FROM community_entries WHERE id=? AND contributor_id IS ?", (row["target_entry_id"], row["user_id"])).fetchone()
    return bool(entry) and entry["revision"] == snapshot.get("target_revision")


def queue(state: str = Query("pending"), current_user: dict = Depends(admin)):
    if state not in ("pending", "changes_requested", "closed"):
        fail(400, "invalid_request", "state is pending, changes_requested or closed")
    expire()
    with database() as conn:
        admin_now(conn, current_user)
        where = "state IN ('rejected', 'withdrawn', 'approved')" if state == "closed" else "state=?"
        rows = conn.execute(f"SELECT * FROM community_submissions WHERE {where} ORDER BY updated_at{' DESC' if state == 'closed' else ''}, id LIMIT 200",
                            () if state == "closed" else (state,)).fetchall()
        return {"submissions": [_reviewed(conn, row) for row in rows], "days": DAYS}


def _any(conn, submission_id: str):
    row = conn.execute("SELECT * FROM community_submissions WHERE id=?", (submission_id,)).fetchone()
    if not row:
        fail(404, "submission_not_found", "There is no such submission")
    return row


def detail(submission_id: str, current_user: dict = Depends(admin)):
    expire()
    with database() as conn:
        admin_now(conn, current_user)
        return _reviewed(conn, _any(conn, submission_id), full=True)


def review_file(submission_id: str, number: str, position: str, current_user: dict = Depends(admin)):
    expire()
    with database() as conn:
        admin_now(conn, current_user)   # before anything about the address is answered
        _any(conn, submission_id)
        row = _file(conn, submission_id, number, position)
    return _answer_file(row)


def _publish(conn, curator: dict, row, snapshot: dict) -> tuple[str, int]:
    """Exactly the reviewed round, once: a new entry, or the next version of the contributor's own entry."""
    version, files = dict(snapshot["version"]), snapshot["files"]
    target = row["target_entry_id"]
    if target:
        entry = conn.execute("SELECT * FROM community_entries WHERE id=? AND contributor_id=?", (target, row["user_id"])).fetchone()
        if not entry:
            fail(409, "submission_target_gone", "The entry this would update is not the contributor's any more")
        if entry["revision"] != snapshot.get("target_revision"):   # never refreshed: the contributor has to send it again
            fail(409, "submission_target_changed", "The entry this updates changed after it was sent: withdrawn, archived or updated. "
                 "Ask its contributor to send it again", withdrawn=entry["author_withdrawn_at"] is not None)
        entry_id = target
    else:
        if conn.execute("SELECT COUNT(*) FROM community_entries").fetchone()[0] >= catalog.MOST_ENTRIES:
            fail(409, "community_full", f"The catalog can have at most {catalog.MOST_ENTRIES} entries")
        entry_id = f"local/{shown.new_id()}"
        stamp = now()
        conn.execute("INSERT INTO community_entries (id, origin, published_version, created_at, updated_at, contributor_id) VALUES (?, 'curated', NULL, ?, ?, ?)",
                     (entry_id, stamp, stamp, row["user_id"]))
    number = catalog._add_version(conn, entry_id, version, user_id=curator["id"], media=files)
    if catalog._latest(conn, entry_id)["sha256"] != catalog.digest(version):
        fail(409, "community_stale", "The entry changed while this was approved")
    others = snapshot["others_may"]
    conn.execute("INSERT INTO community_version_rights (entry_id, number, derive, publish, basis, lineage_json, recorded_at) VALUES (?,?,?,?, 'contributor', ?, ?)",
                 (entry_id, number, int(others["remix"]), int(others["remix"] and others["publish"]),
                  json.dumps(_stored_lineage(snapshot["lineage"]), ensure_ascii=False, sort_keys=True), now()))
    # A new version that the contributor sent offers the entry again, also after they withdrew it: that is their consent,
    # given after the withdrawal (the revision checked above).
    conn.execute("UPDATE community_entries SET published_version=?, archived_at=NULL, author_withdrawn_at=NULL, revision=revision+1, updated_at=? WHERE id=?",
                 (number, now(), entry_id))
    return entry_id, number


def _stored_lineage(public_steps: list[dict]) -> dict:
    """The public lineage kept with a version, in the form rights.py reads (terms by their hash)."""
    lineage = rights.empty()
    for step in public_steps:
        kept = {key: value for key, value in step.items() if key != "terms"}
        if step.get("terms"):
            kept["terms"] = rights._terms(lineage, step["terms"])
        if step.get("kind") == "shared":   # only its public projection: what its owner allowed Community to show
            kept = {"kind": "shared", "public_credit": step.get("by", ""), "public_reference": {
                "title": step.get("title", ""), **step.get("credit", {}), **({"conditions": step["conditions"]} if step.get("conditions") else {})},
                    "tested": False, "public": False}
        lineage["steps"].append(kept)
    return lineage


def _still_allowed(conn, row, latest) -> None:
    """The authority recorded for this round, read again: a remix or copy keeps the terms it was made with, but a pattern that
    has since become something else (or a recorded right that is not there) does not publish."""
    if latest["basis"] in BASES or row["recipe_id"] is None:
        return   # what the contributor stated with this round; or a pattern deleted since, whose recorded snapshot stands
    remix = rights.remix_of(conn, row["recipe_id"])
    if latest["basis"] == "remix":
        allowed = bool(remix and remix["rights"].get("publish"))
    elif latest["basis"] == "shared_copy":
        held = conn.execute("SELECT rights_json FROM pattern_copies WHERE recipe_id=?", (row["recipe_id"],)).fetchone()
        allowed = bool(held and rights.access.granted(json.loads(held["rights_json"]))["publish"])
    else:
        adopted = conn.execute("SELECT entry_id, version FROM community_adoptions WHERE recipe_id=?", (row["recipe_id"],)).fetchone()
        allowed = bool(adopted and rights.version_rights(conn, adopted["entry_id"], adopted["version"])["publish"])
    if not allowed:
        fail(409, "publication_not_permitted", "What this pattern comes from does not allow publishing it on Community")


def decide(submission_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: version and round (what was looked at), action (approve, request_changes or reject) and feedback for the contributor."""
    _fields(body, {"version", "round", "action", "feedback"})
    version, number = _integer(body.get("version"), "version", 1, 2**53), _integer(body.get("round"), "round", 1, MOST_ROUNDS)
    action = body.get("action")
    if action not in ("approve", "request_changes", "reject"):
        fail(400, "invalid_request", "action is approve, request_changes or reject")
    feedback = _text(body.get("feedback", ""), "feedback", FEEDBACK).strip() or None
    if action != "approve" and not feedback:
        fail(400, "submission_feedback_needed", "Tell the contributor why")
    outcome = {"approve": "approved", "request_changes": "changes_requested", "reject": "rejected"}[action]
    with database(write=True) as conn:
        admin_now(conn, current_user)
        row = _any(conn, submission_id)
        latest = _round(conn, submission_id, row["round"])
        if row["round"] == number and latest and latest["outcome"] == outcome and (latest["feedback"] or None) == feedback:
            return _reviewed(conn, row, full=True)   # decided so already; the answer got lost
        if row["version"] != version or row["round"] != number:
            fail(409, "stale", "This submission changed in the meantime", current=_reviewed(conn, row, full=True))
        if row["state"] != "pending":
            fail(409, "submission_not_open", "This submission is not waiting for a decision", current=_reviewed(conn, row, full=True))
        if latest["snapshot_json"] is None:
            fail(409, "submission_purged", "This submission's content was deleted")
        moment = now()
        if action == "approve":
            if not _active(conn, row["user_id"]):
                fail(409, "submission_contributor_inactive", "Its contributor's account is not active. It cannot be published")
            _still_allowed(conn, row, latest)
            entry_id, entry_version = _publish(conn, current_user, row, json.loads(latest["snapshot_json"]))
            conn.execute("UPDATE community_submissions SET state='approved', entry_id=?, entry_version=?, version=version+1, updated_at=?, closed_at=?, "
                         "purge_after=? WHERE id=?", (entry_id, entry_version, moment, moment, _after_days(), submission_id))
        elif action == "reject":
            conn.execute("UPDATE community_submissions SET state='rejected', version=version+1, updated_at=?, closed_at=?, purge_after=? WHERE id=?",
                         (moment, moment, _after_days(), submission_id))
        else:
            conn.execute("UPDATE community_submissions SET state='changes_requested', version=version+1, updated_at=? WHERE id=?", (moment, submission_id))
        conn.execute("UPDATE submission_rounds SET outcome=?, feedback=?, decided_by=?, decided_at=? WHERE submission_id=? AND number=?",
                     (outcome, feedback, current_user["id"], moment, submission_id, number))
        _log_user_action(conn, current_user, "community_submission_decided", metadata={"submission": submission_id, "outcome": outcome})
        return _reviewed(conn, _any(conn, submission_id), full=True)


# ── Keeping and forgetting ───────────────────────────────────────────────────

def purge(conn, submission_ids: list[str]) -> list[str]:
    """Forget the content of these closed submissions, in this transaction: snapshots, feedback, files and who decided.
    What stays: that they existed, their requests, outcome and dates, and whatever was published. Discard the answered
    hashes after the commit."""
    hashes = []
    for submission_id in submission_ids:
        hashes += [row[0] for row in conn.execute("SELECT sha256 FROM submission_media WHERE submission_id=?", (submission_id,))]
        conn.execute("DELETE FROM submission_media WHERE submission_id=?", (submission_id,))
        conn.execute("UPDATE submission_rounds SET snapshot_json=NULL, feedback=NULL, decided_by=NULL, revision_id=NULL, purged_at=? "
                     "WHERE submission_id=? AND purged_at IS NULL", (now(), submission_id))
        conn.execute("UPDATE community_submissions SET recipe_id=NULL, purged_at=?, updated_at=? WHERE id=? AND purged_at IS NULL "
                     "AND state IN ('rejected', 'withdrawn', 'approved')", (now(), now(), submission_id))
        if native_stored.passing_on(conn):   # the written patterns sent with it go with the snapshots
            conn.execute("DELETE FROM submission_round_native WHERE submission_id=? AND number IN "
                         "(SELECT number FROM submission_rounds WHERE submission_id=? AND purged_at IS NOT NULL)", (submission_id, submission_id))
        if chart_stored.passing_on(conn):
            conn.execute('DELETE FROM submission_round_charts WHERE submission_id=? AND number IN '
                         '(SELECT number FROM submission_rounds WHERE submission_id=? AND purged_at IS NOT NULL)', (submission_id, submission_id))
    hashes += native_stored.sweep(conn)   # and what nothing else uses any more
    hashes += chart_stored.sweep(conn)
    return sorted(set(hashes))


def expire() -> int:
    """Purge every closed submission whose time is up. At the start (also after a restore) and before every read."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            if not revisions.publishing(conn):
                return 0
            due = [row[0] for row in conn.execute("SELECT id FROM community_submissions WHERE purged_at IS NULL AND purge_after <= ?", (now(),))]
            hashes = purge(conn, due)
        media.discard(hashes)
    return len(due)


def account_gone(conn, user_id: str) -> list[str]:
    """Before an account is deleted: what waits for review is withdrawn and forgotten at once; its published entries stay
    with the credit chosen for them, and nobody can update them any more. Answers hashes to discard after the commit."""
    if not revisions.publishing(conn):
        return []
    waiting = conn.execute("SELECT id, round FROM community_submissions WHERE user_id=? AND state IN ('pending', 'changes_requested')", (user_id,)).fetchall()
    for row in waiting:
        _close(conn, row["id"], "withdrawn", row["round"], "withdrawn")
    closed = [row[0] for row in conn.execute("SELECT id FROM community_submissions WHERE user_id=? AND purged_at IS NULL", (user_id,))]
    return purge(conn, closed)


def export(current_user: dict = Depends(get_current_user)):
    """One's own remixes, submissions and contributed entries, as a file to keep. Feedback meant for the person is in it;
    who decided is not, nor anything of other people's private patterns beyond the credit that came with a remix."""
    from fastapi.responses import Response
    from app.publishing import remixes

    expire()
    with database() as conn:
        access.member_now(conn, current_user)
        made = [row[0] for row in conn.execute("SELECT x.recipe_id FROM pattern_remixes x JOIN pattern_owners o ON o.recipe_id=x.recipe_id "
                                                "WHERE x.user_id=? ORDER BY x.created_at", (current_user["id"],))]
        sent = []
        for row in conn.execute("SELECT * FROM community_submissions WHERE user_id=? ORDER BY created_at", (current_user["id"],)).fetchall():
            item = _mine(conn, row)
            item["rounds"] = [{**step, "sent": _shown(json.loads(kept["snapshot_json"])) if kept and kept["snapshot_json"] else None}
                              for step in item["rounds"] for kept in [_round(conn, row["id"], step["number"])]]
            sent.append(item)
        data = {"schema": "stitch-studio-publishing", "version": 1, "exported_at": now(),
                "remixes": [{"recipe_id": recipe_id, **remixes.provenance(conn, recipe_id)} for recipe_id in made],
                "submissions": sent, "entries": entries_mine(current_user)["entries"]}
    return Response(json.dumps(data, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="community-submissions.json"', "Cache-Control": "no-store"})
