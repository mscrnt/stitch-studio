"""A person's own copy of a pattern shared with them, where the share allows it.

The copy is an ordinary private pattern made from the shared version's files, so reading, editing, projects, exports
and backups treat it like any other. Where it comes from, who made it and on which terms is kept with it and does not
change. It stays when the share ends or the source goes: nobody can take back what was copied with permission."""
import json
import uuid

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.community import adoption
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.core.paths import DATA_DIR
from app.projects import revisions
from app.projects.revisions import SOURCE_LOCK, now
from app.projects.service import _fields, _identifier
from app.recipes import details, importing, making
from app.sharing import access
# What of a Community version goes along with a pattern made from it: whose it is and its terms. No catalog ids or dates.
COMMUNITY = ("title", "version", "attribution", "permission", "terms_name", "terms", "tested", "language")
CREDIT = ("designer", "source_name", "source_url")


def community_terms(found: dict | None) -> dict | None:
    return {key: found[key] for key in COMMUNITY if key in found} if found else None


def provenance(conn, recipe_id: str) -> dict | None:
    """Where a copy comes from. Not the source's id: that would be an address into somebody else's library."""
    row = conn.execute("SELECT * FROM pattern_copies WHERE recipe_id=?", (recipe_id,)).fetchone()
    if not row:
        return None
    return {"share_id": row["share_id"], "source_version": row["source_revision"], "title": row["title"], "credit": json.loads(row["credit_json"]),
            "basis": row["basis"], "statement": row["statement"], "rights": access.granted(json.loads(row["rights_json"])),
            # only where publishing was given, with the credit chosen for Community
            **({key: json.loads(row["rights_json"]).get(key) or default for key, default in (("public_credit", ""), ("public_reference", {}))}
               if access.granted(json.loads(row["rights_json"]))["publish"] else {}),
            "community": json.loads(row["community_json"]), "earlier": json.loads(row["earlier_json"]), "copied_at": row["copied_at"]}


def hop(found: dict) -> dict:
    """One step of a copy's history as the next person may see it: by whom, on which terms, and the step before. No ids or dates."""
    credit = found["credit"]
    return {"title": found["title"], "version": found["source_version"], "shared_by": credit.get("shared_by", ""),
            "credit": {key: credit[key] for key in CREDIT if credit.get(key)}, "basis": found["basis"], "statement": found["statement"],
            "rights": {right: bool(found["rights"].get(right)) for right in access.RIGHTS}, "community": found["community"], "earlier": found["earlier"],
            # what its owner allowed Community to show, so that a later step can still be published with exactly that
            **({"public_credit": found["public_credit"], "public_reference": found.get("public_reference") or {}} if found.get("public_credit") else {})}


def inherited(conn, recipe_id: str, basis: str) -> dict | None:
    """What a pattern brings along when it is shared: Community terms, or the whole history of a copy that was shared on."""
    if basis == "community":
        return {"community": community_terms(adoption.provenance(conn, recipe_id))}
    if basis == "shared_copy":
        return {"earlier": hop(provenance(conn, recipe_id))}
    return None


def _answered(conn, user: dict, operation: str, share_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM share_requests WHERE user_id=? AND operation_id=?", (user["id"], operation)).fetchone()
    if not row:
        return None
    if row["purpose"] != "copy" or row["share_id"] != share_id:
        fail(409, "operation_reused", "This request was already used for something else")
    if row["recipe_id"] is None:
        fail(409, "share_copy_deleted", "This copy was added and then deleted. Add it again to get a new one")
    return {"recipe_id": row["recipe_id"], "share_id": share_id, "created": False, **native_revision(conn, row["recipe_id"], "share")}


def native_revision(conn, recipe_id: str, came_from: str) -> dict:
    """The revision of a copy that carries the written pattern it came with, to start a project on: {} if it came without."""
    from app.native import transfers
    from app.charts import passing
    if found := passing.received_revision(conn, recipe_id, came_from):
        return found

    if not transfers.ready(conn):
        return {}
    row = conn.execute("SELECT x.revision_id FROM pattern_revision_native_received x JOIN pattern_revisions r ON r.id=x.revision_id "
                       "WHERE r.recipe_id=? AND x.came_from=? ORDER BY r.number LIMIT 1", (recipe_id, came_from)).fetchone()
    return {"native_revision_id": row["revision_id"]} if row else {}


def copy(share_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: operation_id, made by the client and sent again with every retry."""
    _fields(body, {"operation_id"})
    operation = _identifier(body.get("operation_id"), "operation_id")
    recipe_id = str(uuid.uuid4())
    folder = DATA_DIR / recipe_id
    with SOURCE_LOCK:
        try:
            with database(write=True) as conn:
                if earlier := _answered(conn, current_user, operation, share_id):
                    return earlier
                share = access.received(conn, share_id, current_user)   # and still allowed, now, in this transaction
                if share["kind"] != "pattern" or not access.rights_of(share)["copy"]:
                    fail(409, "share_copy_not_allowed", "This share is for looking at only")
                if living := conn.execute("SELECT c.recipe_id FROM pattern_copies c JOIN recipes r ON r.id=c.recipe_id AND r.deleted_at IS NULL "
                                             "WHERE c.user_id=? AND c.share_id=?", (current_user["id"], share_id)).fetchone():
                    # added in another window. This request is answered, too
                    conn.execute("INSERT INTO share_requests (user_id, operation_id, purpose, share_id, recipe_id) VALUES (?,?,'copy',?,?)",
                                 (current_user["id"], operation, share_id, living["recipe_id"]))
                    return {"recipe_id": living["recipe_id"], "share_id": share_id, "created": False,
                            **native_revision(conn, living["recipe_id"], "share")}
                native = _make(conn, recipe_id, share, current_user)
                conn.execute("INSERT INTO share_requests (user_id, operation_id, purpose, share_id, recipe_id) VALUES (?,?,'copy',?,?)",
                             (current_user["id"], operation, share_id, recipe_id))
                revision_answer = native_revision(conn, recipe_id, 'share')
        except BaseException:
            if folder.exists():
                importing._forget_folder(folder)
            raise
        (folder / importing.NOTE).unlink(missing_ok=True)
    return {"recipe_id": recipe_id, "share_id": share_id, "created": True, **revision_answer}


def _make(conn, recipe_id: str, share, user: dict) -> str | None:
    """The copy with its folder. A note in the folder lets importing.recover() clean up after a server that stopped in here."""
    revision = conn.execute("SELECT * FROM pattern_revisions WHERE id=?", (share["revision_id"],)).fetchone()
    assets, text, stated = making.revision_files(conn, revision)
    making.make(conn, recipe_id, user, title=revision["title"], description=revision["description"], file_type=revision["file_type"],
                assets=assets, text=text, stated=stated, origin="shared")
    stated = details.check(stated)
    came = json.loads(share["inherited_json"]) or {}
    # A remix that was shared brings its lineage; it is kept where a copy keeps the step before.
    earlier = came.get("earlier") or ({"remix": came["remix"]} if came.get("remix") else None)
    community = came.get("community") or (came.get("earlier") or {}).get("community")
    given = access.rights_of(share)
    kept = {right: given[right] for right in access.RIGHTS}
    if given["publish"]:
        kept.update(scope=access.SCOPE, public_credit=access.public_credit(share), public_reference=access.public_reference(share))
    conn.execute("INSERT INTO pattern_copies (recipe_id, user_id, share_id, source_recipe_id, source_revision, title, credit_json, basis, statement, "
                 "rights_json, community_json, earlier_json, copied_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
        recipe_id, user["id"], share["id"], share["recipe_id"], revision["number"], revision["title"],
        json.dumps(_credit(conn, share, stated), ensure_ascii=False, sort_keys=True), share["basis"], share["statement"],
        json.dumps(kept, sort_keys=True),
        json.dumps(community, ensure_ascii=False, sort_keys=True), json.dumps(earlier, ensure_ascii=False, sort_keys=True), now()))
    _log_user_action(conn, user, "personal_pattern_added", recipe_id=recipe_id, recipe_title=revision["title"], metadata={"share": share["id"]})
    # The written pattern the share passes on goes along, as it was passed on: in a revision of the copy of its own.
    passed = access.native_of(conn, share)
    charts = access.charts_of(conn, share)
    if charts:
        from app.charts import passing
        source = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=user['id'])
        return passing.receive(conn, recipe_id, source, passed['transfer_sha256'] if passed else None,
                               [row['transfer_sha256'] for row in charts], 'share', user)['id']
    if passed:
        from app.native import transfers

        source = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=user["id"])
        return transfers.receive(conn, recipe_id, source, passed["transfer_sha256"], "share", user)["id"]
    return None


def _credit(conn, share, stated: dict) -> dict:
    """Who the pattern is by, as stated in the shared version, and who shared it. Earlier steps are in earlier_json."""
    return {"shared_by": access.name_of(conn, share["owner_id"]), **{key: stated[key] for key in CREDIT if stated[key]}}


def forget(conn, recipe_id: str) -> None:
    """A deleted copy can be asked for again with a new request; the old request then says it was deleted."""
    conn.execute("UPDATE share_requests SET recipe_id=NULL WHERE recipe_id=?", (recipe_id,))

