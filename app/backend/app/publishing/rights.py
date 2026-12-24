"""What a person may do with a pattern besides reading it, from where it comes from: the one answer for the library,
sharing and Community.

Reading, adding a copy, remixing (derive) and publishing a remix on Community are different permissions. They come only
from records: the structured rights of a Community version, the rights of a share as it was given, or what a copy or a
remix kept of those when it was made. A title, a credit, a licence name, a file format or an import never grant any.
Nothing here takes a source, a parent or rights from the request: the caller names the thing, and this module reads what
is recorded about it, in the caller's transaction. Rights never widen along a chain: a remix allows at most what its
source allowed.

A lineage is the chain of steps a pattern went through, oldest first, each with its credit and terms. Terms are kept once
by their hash. Steps of a private share also name who shared it (`by`) and keep the private title and credit of what was
shared; that is for the people in the chain. The public projection (public()) shows of such a step only what its owner
allowed Community to show when they gave the right to publish: the credit they chose, the title and credit of that version
as their preview showed it, and the conditions of their permission that go with a published remix (public_reference()).
What they stated about their permission stays with the people in the chain. A private credit, or a stated permission
whose conditions were not given for Community, is never dropped to publish: publication is refused (unpublished_credit(),
unpublished_terms())."""
import hashlib
import json
import re

from app.community import adoption, catalog
from app.core import visibility
from app.core.errors import fail
from app.projects import revisions
from app.ravelry import origins
from app.recipes import details
from app.sharing import access, copies

NONE = {right: False for right in access.RIGHTS}
MOST_STEPS = 16
MOST_LINEAGE = 256 * 1024   # characters of the lineage as JSON
CREDIT_FIELDS = ("designer", "source_name", "source_url")


# ── Lineage ──────────────────────────────────────────────────────────────────

def empty() -> dict:
    return {"steps": [], "terms": {}}


def _terms(lineage: dict, text: str) -> str:
    if not text:
        return ""
    key = hashlib.sha256(text.encode("utf-8")).hexdigest()
    lineage["terms"][key] = text
    return key


def _copy(lineage: dict | None) -> dict:
    found = json.loads(json.dumps(lineage or empty()))
    found.setdefault("steps", [])
    found.setdefault("terms", {})
    return found


def checked(lineage: dict) -> dict:
    """Refused, never cut short: credit that a step requires is never dropped to fit."""
    if len(lineage["steps"]) > MOST_STEPS or len(json.dumps(lineage, ensure_ascii=False)) > MOST_LINEAGE:
        fail(409, "remix_lineage_too_long", f"This pattern has been remixed too often to keep every credit (at most {MOST_STEPS} steps)")
    return lineage


def community_step(lineage: dict, version: dict) -> dict:
    facts = json.loads(version["details_json"])
    return {"kind": "community", "title": version["title"], "version": version["number"],
            "credit": {"attribution": version["attribution"], **{key: facts[key] for key in CREDIT_FIELDS if facts.get(key)}},
            "terms_name": version["terms_name"], "terms": _terms(lineage, version["terms"]), "statement": version["permission"],
            "tested": bool(version["tested"]), "public": True}


def _from_community_terms(lineage: dict, found: dict) -> dict:
    """A Community step as an earlier copy or share kept it (copies.COMMUNITY): no ids, and no details beyond the credit."""
    return {"kind": "community", "title": found.get("title", ""), "version": found.get("version"), "credit": {"attribution": found.get("attribution", "")},
            "terms_name": found.get("terms_name", ""), "terms": _terms(lineage, found.get("terms", "")), "statement": found.get("permission", ""),
            "tested": bool(found.get("tested")), "public": True}


def _from_hop(lineage: dict, hop: dict | None) -> None:
    """The history a share or a copy kept (copies.hop), oldest first, into the lineage."""
    if not hop:
        return
    if "remix" in hop and len(hop) == 1:   # a shared remix, kept by a copy of it
        _join(lineage, hop["remix"])
        return
    _from_hop(lineage, hop.get("earlier"))
    if hop.get("community") and not (hop.get("earlier") or {}).get("community"):
        lineage["steps"].append(_from_community_terms(lineage, hop["community"]))
    lineage["steps"].append({"kind": "shared", "title": hop.get("title", ""), "version": hop.get("version"), "credit": dict(hop.get("credit") or {}),
                             "basis": hop.get("basis", ""), "statement": hop.get("statement", ""), "by": hop.get("shared_by", ""),
                             "public_credit": hop.get("public_credit", ""), "public_reference": dict(hop.get("public_reference") or {}), "public": False})


def _join(lineage: dict, other: dict | None) -> None:
    for step in (other or {}).get("steps", []):
        step = dict(step)
        if step.get("terms"):
            step["terms"] = _terms(lineage, (other.get("terms") or {}).get(step["terms"], ""))
        lineage["steps"].append(step)


def _inherited(lineage: dict, came: dict | None) -> None:
    """What a share brought along (shares.inherited_json)."""
    if not came:
        return
    if came.get("remix"):
        _join(lineage, came["remix"])
    elif came.get("earlier"):
        _from_hop(lineage, came["earlier"])
    elif came.get("community"):
        lineage["steps"].append(_from_community_terms(lineage, came["community"]))


def lineage_for_others(lineage: dict) -> dict:
    """What goes along when the owner shares a remix privately: everything, as the people in the chain see it."""
    return _copy(lineage)


def readable(hop: dict | None) -> dict | None:
    """A kept history as people read it: where a shared remix came in, its steps as for_owner() shows them, never as stored."""
    if not hop:
        return hop
    if set(hop) == {"remix"}:
        return {"remix": for_owner(hop["remix"])}
    return {**hop, "earlier": readable(hop["earlier"])} if hop.get("earlier") else hop


def inherited_shown(inherited: dict | None) -> dict | None:
    """What a share brought along, readable: a shared remix's lineage, and the history of a copy shared on."""
    if not inherited:
        return inherited
    shown = dict(inherited)
    if "remix" in shown:
        shown["remix"] = for_owner(shown["remix"])
    if shown.get("earlier"):
        shown["earlier"] = readable(shown["earlier"])
    return shown


def _shared_publicly(step: dict) -> dict:
    """A private share's step as Community shows it: only what its owner allowed when they gave the right to publish."""
    allowed = step.get("public_reference") or {}
    return {"kind": "shared", "title": allowed.get("title", ""), "credit": {key: allowed[key] for key in CREDIT_FIELDS if allowed.get(key)},
            "by": step.get("public_credit", ""), "tested": False, **({"conditions": allowed["conditions"]} if allowed.get("conditions") else {})}


def public(lineage: dict | None, private: bool = False) -> list[dict]:
    """The chain as Community readers see it: titles, credit, terms and changes. Never who shared a private step, never
    its private title, credit or statement, never an address into anybody's library. private: as the people in the chain
    see it (for_owner())."""
    found = _copy(lineage)
    shown = []
    for step in found["steps"]:
        if step["kind"] == "shared" and not private:
            shown.append(_shared_publicly(step))
            continue
        item = {key: step.get(key) for key in ("kind", "title", "terms_name", "statement", "changes") if step.get(key)}
        item["credit"] = {key: value for key, value in (step.get("credit") or {}).items() if value}
        if step["kind"] == "shared" and not (item.get("title") or item["credit"]):   # kept by Community: only its public projection
            public_ = _shared_publicly(step)
            item.update(title=public_["title"], credit=public_["credit"])
        if step["kind"] == "shared" and (step.get("public_reference") or {}).get("conditions"):
            item["conditions"] = step["public_reference"]["conditions"]
        if step["kind"] == "community" and step.get("version"):
            item["version"] = step["version"]
        if step["kind"] == "remix":
            item["by"] = step.get("by", "")
        if step["kind"] == "shared":
            item["by"] = step.get("public_credit", "")
        if step.get("terms"):
            item["terms"] = found["terms"].get(step["terms"], "")
        item["tested"] = bool(step.get("tested"))
        shown.append(item)
    return shown


def for_owner(lineage: dict | None) -> list[dict]:
    """The chain as the owner of a remix sees it: as public(), with who shared private steps with them."""
    found = _copy(lineage)
    shown = public(found, private=True)
    for item, step in zip(shown, found["steps"]):
        if step["kind"] == "shared" and step.get("by"):
            item["shared_by"] = step["by"]
    return shown


def unpublished_credit(lineage: dict | None) -> list[str]:
    """The titles of private shared steps with a credit that their owner did not allow Community to show."""
    return [step.get("title", "") for step in _copy(lineage)["steps"] if step["kind"] == "shared" and any(
        value and (step.get("public_reference") or {}).get(key) != value for key, value in (step.get("credit") or {}).items())]


def unpublished_terms(lineage: dict | None) -> list[str]:
    """The titles of private shared steps whose owner stated a permission without giving its conditions for Community.
    Nobody can tell from the outside whether such a statement holds conditions, so none is assumed away."""
    return [step.get("title", "") for step in _copy(lineage)["steps"] if step["kind"] == "shared" and step.get("statement")
            and not (step.get("public_reference") or {}).get("conditions")]


def private_address(lineage: list[dict], stated: dict) -> bool:
    """Whether a source address of a public lineage or of the stated details is not one that anybody may follow."""
    addresses = [step["credit"].get("source_url") for step in lineage] + [stated.get("source_url")]
    return any(address and not details.public_address(address) for address in addresses)


TOKEN = re.compile(r"[A-Za-z0-9_-]{16,}")


def private_ids(conn, value) -> bool:
    """Whether this names a pattern, share, account or submission of this library, which is never shown in public."""
    found = set(TOKEN.findall(json.dumps(value, ensure_ascii=False)))
    for table in ("recipes", "shares", "users", "community_submissions"):
        for start in range(0, len(found), 500):
            part = sorted(found)[start:start + 500]
            if part and conn.execute(f"SELECT 1 FROM {table} WHERE id IN ({','.join('?' * len(part))}) LIMIT 1", part).fetchone():
                return True
    return False


# ── Sources ──────────────────────────────────────────────────────────────────

def version_rights(conn, entry_id: str, number: int) -> dict:
    row = conn.execute("SELECT * FROM community_version_rights WHERE entry_id=? AND number=?", (entry_id, number)).fetchone()
    if not row:
        return {"derive": False, "publish": False, "lineage": None, "basis": None}
    return {"derive": bool(row["derive"]), "publish": bool(row["publish"]), "lineage": json.loads(row["lineage_json"]), "basis": row["basis"]}


def _community(conn, version: dict) -> dict:
    granted = version_rights(conn, version["entry_id"], version["number"])
    lineage = _copy(granted["lineage"])
    lineage["steps"].append(community_step(lineage, version))
    return {"basis": "community", "rights": {**NONE, "copy": True, "derive": granted["derive"], "publish": granted["publish"]},
            "lineage": lineage, "title": version["title"], "version": version["number"], "sha256": version["sha256"]}


def community(conn, entry_id: str, number: int) -> dict:
    """A version offered now, and only the one offered: a draft, an archived entry, an older version and a name that does
    not exist get the same answer."""
    version = catalog.offered_version(conn, entry_id)
    if version["number"] != number:
        fail(409, "community_changed", "There is a newer version of this pattern. Look at it first", version=version["number"])
    return _community(conn, version)


def _fingerprint(revision) -> str:
    value = revision["fingerprint"]
    return value if len(value) == 64 else hashlib.sha256(value.encode()).hexdigest()


def public_reference(conn, revision_id: str, conditions: str = "") -> dict:
    """What Community may show of a version shared with the right to publish: its title and credit, and the conditions of
    the owner's permission that they gave for it, exactly as the owner's preview shows them. A source address that only
    works inside one network cannot be shown: the right is refused."""
    revision = conn.execute("SELECT title, facts_json FROM pattern_revisions WHERE id=?", (revision_id,)).fetchone()
    facts = json.loads(revision["facts_json"] or "{}").get("details", {})
    reference = {"title": revision["title"] or "", **{key: facts[key] for key in CREDIT_FIELDS if facts.get(key)},
                 **({"conditions": conditions} if conditions else {})}
    if reference.get("source_url") and not details.public_address(reference["source_url"]):
        fail(409, "share_reference_private", "Its source address is not a public web address, so Community could not show it. "
             "Change the address in the pattern's details, or do not allow publishing")
    return reference


def share(conn, user: dict, share_id: str) -> dict:
    """A pattern shared with `user`, live now: not ended, not between people who blocked each other, both accounts on."""
    found = access.received(conn, share_id, user)
    if found["kind"] != "pattern":
        fail(404, "share_not_found", "Nothing is shared with you under this address")
    revision = conn.execute("SELECT * FROM pattern_revisions WHERE id=?", (found["revision_id"],)).fetchone()
    facts = json.loads(revision["facts_json"] or "{}").get("details", {})
    lineage = empty()
    _inherited(lineage, json.loads(found["inherited_json"]))
    lineage["steps"].append({"kind": "shared", "title": revision["title"], "version": revision["number"],
                             "credit": {key: facts[key] for key in CREDIT_FIELDS if facts.get(key)}, "basis": found["basis"],
                             "statement": found["statement"], "by": access.name_seen(conn, user["id"], found["owner_id"]),
                             "public_credit": access.public_credit(found), "public_reference": access.public_reference(found), "public": False})
    rights = access.rights_of(found)
    return {"basis": "shared", "rights": {right: rights[right] for right in access.RIGHTS}, "lineage": lineage, "title": revision["title"],
            "version": revision["number"], "sha256": shared_fingerprint(conn, found, revision), "revision": revision,
            "native": access.native_of(conn, found)}


def shared_fingerprint(conn, share, revision) -> str:
    """What a shared version is known by. With a written pattern, by its files and the bytes passed on: never by the
    fingerprint of the revision it was made from, which includes the owner's private approval (app/native/transfers.py)."""
    if chart_rows := access.charts_of(conn, share):
        from app.charts import passing
        passed = access.native_of(conn, share)
        source = conn.execute('SELECT fingerprint FROM pattern_revisions WHERE id=?', (passed['source_revision_id'],)).fetchone() if passed else revision
        return passing.fingerprint(_fingerprint(source), passed['transfer_sha256'] if passed else None, [row['transfer_sha256'] for row in chart_rows])
    if passed := access.native_of(conn, share):
        from app.native import transfers

        source = conn.execute("SELECT fingerprint FROM pattern_revisions WHERE id=?", (passed["source_revision_id"],)).fetchone()
        return transfers.public_fingerprint(transfers.outward(source), passed["transfer_sha256"])
    return _fingerprint(revision)


def remix_of(conn, recipe_id: str) -> dict | None:
    if not revisions.publishing(conn):   # a database from before v0014
        return None
    row = conn.execute("SELECT * FROM pattern_remixes WHERE recipe_id=?", (recipe_id,)).fetchone()
    if not row:
        return None
    return {**dict(row), "rights": json.loads(row["rights_json"]), "lineage": json.loads(row["lineage_json"])}


def own(conn, user: dict, recipe_id: str) -> dict:
    """One's own pattern, as it is now: what it allows comes from where it came from, recorded when it was added.
    A pattern with nothing recorded ('unknown': imported, written, from before) allows nothing until its owner states,
    when submitting it, that it is their own work or that they have permission."""
    visibility.require_confirmed(conn, [recipe_id], user)
    revision_id = revisions.record(conn, revisions.read_source(conn, recipe_id), user_id=user["id"])
    revision = conn.execute("SELECT * FROM pattern_revisions WHERE id=?", (revision_id,)).fetchone()
    common = {"title": revision["title"], "version": revision["number"], "sha256": _fingerprint(revision), "revision": revision}
    if found := adoption.provenance(conn, recipe_id):
        # What was added from Community keeps the rights of the version it was added from, also once that is not offered.
        version = catalog.version_of(conn, found["entry_id"], found["version"])
        made = _community(conn, version)
        return {**made, **common, "basis": "community"}
    if held := copies.provenance(conn, recipe_id):
        lineage = empty()
        hop = copies.hop(held)
        hop["public_credit"], hop["public_reference"] = held.get("public_credit", ""), held.get("public_reference") or {}
        _from_hop(lineage, hop)
        return {**common, "basis": "shared_copy", "rights": {right: held["rights"][right] for right in access.RIGHTS}, "lineage": lineage}
    if remix := remix_of(conn, recipe_id):
        return {**common, "basis": "remix", "rights": {**NONE, **remix["rights"]}, "lineage": _copy(remix["lineage"]), "depth": remix["depth"]}
    if origins.of(conn, recipe_id):
        # ST-169: imported from the owner's own Ravelry library, for their own use. Importing grants nothing more, and no
        # statement of the owner's can: it is never shared, remixed or published from here.
        return {**common, "basis": origins.RESTRICTED, "rights": dict(NONE), "lineage": empty()}
    return {**common, "basis": "unknown", "rights": dict(NONE), "lineage": empty()}
