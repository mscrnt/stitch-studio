"""Saying whose the records are that nobody is known to own.

Until version 8 a household shared its patterns and stock, and nothing said whose they were.
Those records are kept, but no account sees them. These two commands are for the person who
runs the server, because nobody in the app may look through what is perhaps somebody else's.

The report names ids and counts, no titles. (Ids of older patterns were made from their
titles.) The assignment does exactly what a mapping file says, or nothing at all.
"""
import json
import sqlite3
import sys
import uuid
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.core.paths import DB_PATH
from app.db import upgrade

REST = "rest"
_STAGED = "SELECT recipe_id FROM import_queue WHERE status='staged'"
# Where the owner of each kind of record is. A pattern that was deleted is only kept for the projects that are pinned to it.
KINDS = {
    "patterns": "SELECT r.id, o.user_id FROM recipes r LEFT JOIN pattern_owners o ON o.recipe_id=r.id WHERE r.deleted_at IS NULL",
    "yarns": "SELECT id, owner_id FROM yarns",
    "lots": "SELECT id, owner_id FROM inventory_items",
    "shopping": "SELECT id, owner_id FROM shopping_items",
    "projects": "SELECT id, user_id FROM project_sessions",
}
# Records that can only have one owner together, and how to part them. A project may well be pinned to somebody else's pattern.
TIES = {
    "lot_of_a_yarn": (
        "SELECT 'lots', id, 'yarns', yarn_id FROM inventory_items WHERE yarn_id IS NOT NULL "
        "UNION SELECT 'lots', i.id, 'yarns', c.yarn_id FROM inventory_items i JOIN yarn_colours c ON c.id=i.yarn_colour_id",
        "UPDATE inventory_items SET yarn_id=NULL, yarn_colour_id=NULL WHERE id=?1 AND ?2<>''"),
    "yarn_of_a_project": (
        "SELECT 'projects', id, 'yarns', yarn_id FROM project_sessions WHERE yarn_id IS NOT NULL",
        "UPDATE project_sessions SET yarn_id=NULL, yarn_colour_id=NULL WHERE id=?1 AND ?2<>''"),
    "held_for_a_project": (
        "SELECT 'projects', project_id, 'lots', item_id FROM stock_reservations",
        "DELETE FROM stock_reservations WHERE project_id=?1 AND item_id=?2"),
    "needed_by_a_project": (
        "SELECT DISTINCT 'projects', project_id, 'lots', item_id FROM project_material_needs WHERE item_id IS NOT NULL",
        "UPDATE project_material_needs SET item_id=NULL, version=version+1 WHERE project_id=?1 AND item_id=?2"),
    "lot_on_the_shopping_list": (
        "SELECT 'shopping', id, 'lots', item_id FROM shopping_items WHERE item_id IS NOT NULL",
        "UPDATE shopping_items SET item_id=NULL, version=version+1 WHERE id=?1 AND ?2<>''"),
    "shopping_for_a_project": (
        "SELECT 'shopping', id, 'projects', project_id FROM shopping_items WHERE project_id IS NOT NULL",
        "UPDATE shopping_items SET project_id=NULL, version=version+1 WHERE id=?1 AND ?2<>''"),
    "received_from_the_shopping_list": (
        "SELECT DISTINCT 'shopping', r.shopping_id, 'lots', m.item_id FROM shopping_receipts r JOIN stock_movements m ON m.id=r.movement_id",
        "DELETE FROM shopping_receipts WHERE shopping_id=?1 AND movement_id IN (SELECT id FROM stock_movements WHERE item_id=?2)"),
}


class Refused(Exception):
    """An expected reason that the operator can act on."""


@contextmanager
def _database():
    """One transaction that nobody else can write into. It is undone unless the caller commits."""
    if not DB_PATH.is_file():
        raise Refused(f"Database not found at {DB_PATH}.")
    with closing(sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            try:
                known = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            except sqlite3.OperationalError:
                known = 0
            if known != len(upgrade.available()):
                raise Refused("This database is from another version. Start this version of the app once, then try again.")
            yield conn
        finally:
            if conn.in_transaction:
                conn.rollback()


def _owners(conn) -> dict[str, dict]:
    return {kind: {row[0]: row[1] for row in conn.execute(query)} for kind, query in KINDS.items()}


def _waiting(owners: dict) -> dict[str, int]:
    return {kind: sum(owner is None for owner in found.values()) for kind, found in owners.items()}


def waiting(conn) -> bool:
    """Whether anything has no owner. All that the app itself may say."""
    return any(_waiting(_owners(conn)).values())


# ── The report ───────────────────────────────────────────────────────────────

def _hints(conn) -> dict[str, dict[str, set]]:
    """What the old records say about who had to do with each of them. Nobody is taken for the owner because of it."""
    names = {row["username"]: row["id"] for row in conn.execute("SELECT id, username FROM users")}
    found: dict[str, dict[str, set]] = {kind: {} for kind in KINDS}
    for kind, query in (
            ("patterns", "SELECT recipe_id, user_id FROM import_queue WHERE user_id<>''"), ("patterns", "SELECT recipe_id, added_by FROM pattern_originals WHERE added_by<>''"),
            ("patterns", "SELECT recipe_id, user_id FROM project_sessions WHERE user_id IS NOT NULL"), ("lots", "SELECT item_id, actor_id FROM stock_movements WHERE actor_id IS NOT NULL")):
        for record, person in conn.execute(query):
            found[kind].setdefault(record, set()).add(person)
    for kind, query in (("shopping", "SELECT id, added_by FROM shopping_items"), ("projects", "SELECT id, username FROM project_sessions WHERE user_id IS NULL")):
        for record, name in conn.execute(query):
            if name in names:
                found[kind].setdefault(record, set()).add(names[name])
    return found


def report(conn) -> dict:
    owners, hints = _owners(conn), _hints(conn)
    staged = {row[0] for row in conn.execute(_STAGED)}
    # Records that are tied to each other go to one account, so they are shown together.
    open_ones = {(kind, record) for kind in KINDS if kind != "patterns" for record, owner in owners[kind].items() if owner is None}
    group = {node: {node} for node in open_ones}
    tied: dict[tuple, set] = {}
    for query, _ in TIES.values():
        for kind, record, other_kind, other in conn.execute(query).fetchall():
            ends = [(kind, record), (other_kind, other)]
            for node, against in (ends, ends[::-1]):
                if node in open_ones and against not in open_ones and (owner := owners[against[0]].get(against[1])):
                    tied.setdefault(node, set()).add(owner)
            if all(node in open_ones for node in ends) and group[ends[0]] is not group[ends[1]]:
                joined = group[ends[0]] | group[ends[1]]
                group.update(dict.fromkeys(joined, joined))
    groups = []
    for nodes in {id(nodes): nodes for nodes in group.values()}.values():
        groups.append({**{kind: sorted(record for found, record in nodes if found == kind) for kind in KINDS if kind != "patterns"},
                       "tied_to_accounts": sorted(set().union(*(tied.get(node, ()) for node in nodes))),
                       "entries_by_accounts": sorted(set().union(*(hints[kind].get(record, ()) for kind, record in nodes)))})
    groups.sort(key=lambda item: json.dumps(item))
    return {
        "waiting": _waiting(owners),
        "patterns": [{"id": record, "import_not_confirmed": record in staged, "known_to_accounts": sorted(hints["patterns"].get(record, ()))}
                     for record, owner in sorted(owners["patterns"].items()) if owner is None],
        "stash": groups,
        "accounts": [{"id": row["id"], "administrator": bool(row["is_admin"]), "active": row["disabled_at"] is None and row["admission"] == "active"}
                     for row in conn.execute("SELECT * FROM users ORDER BY created_date, id")],
    }


# ── The assignment ───────────────────────────────────────────────────────────

def _read(mapping, accounts: dict[str, sqlite3.Row], owners: dict) -> dict[str, dict[str, list[str]]]:
    """account id -> kind -> record ids. Anything unclear is refused, because it is about who may read what."""
    if not isinstance(mapping, dict) or set(mapping) - {"assign", "separate"} or not isinstance(mapping.get("assign"), dict) or not mapping["assign"]:
        raise Refused('The mapping is a JSON object with "assign" and optionally "separate".')
    if not isinstance(mapping.get("separate", False), bool):
        raise Refused('"separate" is true or false.')
    wanted, rest, taken = {}, {}, {kind: set() for kind in KINDS}
    for name, lists in mapping["assign"].items():
        person = accounts.get(name)
        if person is None:
            raise Refused(f"There is no account {name!r}.")
        if person["disabled_at"] is not None:
            raise Refused(f"The account {name!r} is turned off.")
        if person["admission"] != "active":
            raise Refused(f"The account {name!r} was not approved.")
        if person["id"] in wanted:
            raise Refused(f"The account {name!r} is in the mapping twice, by its name and by its id.")
        lists = dict.fromkeys(KINDS, REST) if lists == REST else lists
        if not isinstance(lists, dict) or not lists or set(lists) - set(KINDS):
            raise Refused(f"For {name!r} the mapping needs lists of {', '.join(KINDS)}, or \"{REST}\".")
        wanted[person["id"]] = {}
        for kind, records in lists.items():
            if records == REST:
                if kind in rest:
                    raise Refused(f'Only one account can have the "{REST}" of the {kind}.')
                rest[kind] = person["id"]
                continue
            if not isinstance(records, list) or not all(isinstance(record, str) for record in records):
                raise Refused(f'The {kind} for {name!r} are a list of ids, or "{REST}".')
            for record in records:
                if record not in owners[kind]:
                    raise Refused(f"There is no record {record!r} among the {kind}.")
                if owners[kind][record] is not None:
                    raise Refused(f"{record!r} among the {kind} already has an owner. Owners never change.")
                if record in taken[kind]:
                    raise Refused(f"{record!r} among the {kind} is in the mapping twice.")
                taken[kind].add(record)
            wanted[person["id"]][kind] = list(records)
    for kind, person in rest.items():
        wanted[person][kind] = [record for record, owner in owners[kind].items() if owner is None and record not in taken[kind]]
    return wanted


def _give(conn, person: sqlite3.Row, kind: str, records: list[str]) -> None:
    each = [(person["id"], record) for record in records]
    if kind == "patterns":
        conn.executemany("INSERT INTO pattern_owners (user_id, recipe_id) VALUES (?,?)", each)
        conn.executemany("UPDATE import_queue SET user_id=? WHERE recipe_id=? AND status='staged'", each)
        conn.executemany("UPDATE OR IGNORE annotations SET user_id=? WHERE recipe_id=? AND user_id=''", each)   # drawn before drawings had owners
        for label, table, links, column in (("category", "categories", "recipe_categories", "category_id"), ("tag", "tags", "recipe_tags", "tag_id")):
            conn.executemany(f"INSERT OR IGNORE INTO label_owners SELECT '{label}', x.name, ? FROM {table} x JOIN {links} l ON l.{column}=x.id WHERE l.recipe_id=?", each)
    elif kind == "projects":
        conn.executemany("UPDATE project_sessions SET user_id=?, username=? WHERE id=? AND user_id IS NULL", [(person["id"], person["username"], record) for record in records])
    else:
        table = {"yarns": "yarns", "lots": "inventory_items", "shopping": "shopping_items"}[kind]
        conn.executemany(f"UPDATE {table} SET owner_id=? WHERE id=? AND owner_id IS NULL", each)


def _ledger(conn) -> list:
    """What no assignment may change."""
    return [tuple(conn.execute(query).fetchone()) for query in (
        "SELECT COUNT(*), COALESCE(SUM(delta), 0), MAX(seq) FROM stock_movements", "SELECT COUNT(*) FROM stock_operations", "SELECT SUM(on_hand) FROM stock_balances",
        "SELECT COUNT(*), COUNT(DISTINCT revision_id) FROM project_sessions", "SELECT COUNT(*) FROM pattern_revisions", "SELECT COUNT(*) FROM recipes",
        "SELECT COUNT(*) FROM yarns", "SELECT COUNT(*) FROM inventory_items", "SELECT COUNT(*) FROM shopping_items")]


def _check(conn, before: list) -> None:
    if _ledger(conn) != before or conn.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("The records do not add up any more")
    if conn.execute("""SELECT 1 FROM stock_balances b WHERE b.on_hand<>(SELECT COALESCE(SUM(delta), 0) FROM stock_movements m WHERE m.item_id=b.item_id)
                       OR b.reserved<>(SELECT COALESCE(SUM(quantity), 0) FROM stock_reservations r WHERE r.item_id=b.item_id)""").fetchone():
        raise RuntimeError("The stock does not add up any more")


def assign(conn, mapping, apply: bool = False) -> dict:
    """Give the records their owners. It is tried as a whole first. Nothing is kept unless apply is true, and then a snapshot is taken before."""
    accounts = {}
    for row in conn.execute("SELECT * FROM users").fetchall():
        accounts[row["id"]] = row
    for row in list(accounts.values()):
        if accounts.setdefault(row["username"], row)["id"] != row["id"]:
            raise Refused("An account has the id of another one as its name. Use ids.")
    wanted = _read(mapping, accounts, _owners(conn))
    if not any(records for lists in wanted.values() for records in lists.values()):
        raise Refused("The mapping gives nobody anything.")
    conn.execute("SAVEPOINT trial")
    result = _carry_out(conn, accounts, wanted, mapping.get("separate", False))
    if not apply:
        return {"applied": False, **result}
    conn.execute("ROLLBACK TO trial")
    snapshot = upgrade.take_snapshot("before-ownership")
    result = _carry_out(conn, accounts, wanted, mapping.get("separate", False))
    totals = Counter()
    for lists in wanted.values():
        totals.update({kind: len(records) for kind, records in lists.items()})
    conn.execute("INSERT INTO user_action_log (id, user_id, username, action, recipe_id, recipe_title, metadata_json, created_at) VALUES (?,NULL,'','ownership_assigned',NULL,'',?,?)",
                 (str(uuid.uuid4()), json.dumps({"method": "container_cli", **totals}, sort_keys=True), datetime.now(timezone.utc).replace(tzinfo=None).isoformat()))
    conn.commit()
    return {"applied": True, **result, "snapshot": snapshot.name}


def _carry_out(conn, accounts: dict, wanted: dict, separate: bool) -> dict:
    before = _ledger(conn)
    for person, lists in wanted.items():
        for kind, records in lists.items():
            _give(conn, accounts[person], kind, records)
    owners, parted = _owners(conn), Counter()
    touched = {(kind, record) for lists in wanted.values() for kind, records in lists.items() for record in records}
    for name, (query, part) in TIES.items():
        for kind, record, other_kind, other in conn.execute(query).fetchall():
            ends = [(kind, record), (other_kind, other)]
            if not touched & set(ends):
                continue
            first, second = (owners[one][key] for one, key in ends)
            if first == second:
                continue
            if None in (first, second):
                raise Refused(f"{record!r} ({kind}) and {other!r} ({other_kind}) belong together, and only one of them gets an owner. Put both into the mapping.")
            if not separate:
                raise Refused(f"{record!r} ({kind}) and {other!r} ({other_kind}) belong together, but would have different owners. Give both to one account, "
                              'or add "separate": true to take such links apart.')
            conn.execute(part, (record, other))
            parted[name] += 1
    _check(conn, before)
    return {"assigned": {person: {kind: len(records) for kind, records in lists.items() if records} for person, lists in wanted.items()},
            "separated": dict(parted), "still_waiting": _waiting(owners)}


def command(args) -> int:
    """ownership-report and assign-ownership of app/cli.py."""
    try:
        mapping = None
        if args.command == "assign-ownership":
            try:
                mapping = json.loads(sys.stdin.read() if str(args.mapping) == "-" else Path(args.mapping).read_text(encoding="utf-8-sig"), object_pairs_hook=_no_repeats)
            except (OSError, ValueError, RecursionError) as exc:
                raise Refused(f"The mapping cannot be read: {exc}") from exc
        with _database() as conn:
            result = report(conn) if mapping is None else assign(conn, mapping, args.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if mapping is not None and not args.apply:
            print("This was only a trial and nothing was changed. Add --apply to do it.", file=sys.stderr)
        return 0
    except (Refused, upgrade.UpgradeError, sqlite3.Error, OSError, RuntimeError) as exc:
        print(f"Error: {exc} Nothing was changed.", file=sys.stderr)
        return 1


def _no_repeats(pairs: list) -> dict:
    """JSON lets a name stand twice and then forgets the first. Here that would be somebody's records."""
    if len({name for name, _ in pairs}) != len(pairs):
        raise ValueError("a name is in it twice")
    return dict(pairs)


def remind() -> None:
    """At startup, for whoever reads the log of the server."""
    with closing(sqlite3.connect(DB_PATH)) as conn:
        counts = {kind: number for kind, number in _waiting(_owners(conn)).items() if number}
    if counts:
        print(f"Records from before version 8 have no owner, and no account sees them: {json.dumps(counts)}. "
              "On the server, 'python -m app.cli ownership-report' lists them.", file=sys.stderr)
