"""Categories and tags.

Everybody has their own. The words are stored once, but a person knows only the ones that they
made or put on a pattern (label_owners), and a pattern has only labels of its owner.
"""
from fastapi import HTTPException

from app.core.visibility import in_library, owner

KINDS = {"category": ("categories", "recipe_categories", "category_id"), "tag": ("tags", "recipe_tags", "tag_id")}
# Its one parameter is the person's id.
_KNOWN = "EXISTS (SELECT 1 FROM label_owners o WHERE o.kind='{kind}' AND o.name=x.name AND o.user_id=?)"


def listed(conn, kind: str, user: dict, assigned_only: bool = False) -> list[dict]:
    """The person's labels, with the number of their patterns."""
    table, links, column = KINDS[kind]
    rows = conn.execute(
        f"SELECT x.name, COUNT(l.recipe_id) AS usage_count FROM {table} x LEFT JOIN {links} l ON l.{column}=x.id AND {in_library('l.recipe_id')} "
        f"WHERE {_KNOWN.format(kind=kind)} GROUP BY x.id, x.name ORDER BY x.name", (user["id"], user["id"])).fetchall()
    return [dict(row) for row in rows if row["usage_count"] or not assigned_only]


def add(conn, kind: str, name: str, user_id: str) -> int:
    """The label's id."""
    table = KINDS[kind][0]
    conn.execute(f"INSERT OR IGNORE INTO {table} (name) VALUES (?)", (name,))
    conn.execute("INSERT OR IGNORE INTO label_owners VALUES (?,?,?)", (kind, name, user_id))
    return conn.execute(f"SELECT id FROM {table} WHERE name=?", (name,)).fetchone()["id"]


def attach(conn, recipe_id: str, categories: str, tags: str) -> None:
    """Both are names with commas between them. Labels that the pattern has stay."""
    belongs_to = owner(conn, recipe_id)
    for kind, names in (("category", categories), ("tag", tags)):
        _, links, column = KINDS[kind]
        for name in [name.strip() for name in names.split(",") if name.strip()]:
            conn.execute(f"INSERT OR IGNORE INTO {links} (recipe_id, {column}) VALUES (?,?)", (recipe_id, add(conn, kind, name, belongs_to)))


def _drop_unknown(conn, kind: str, name: str) -> None:
    """A word that nobody knows goes, unless a pattern from before, which nobody sees, still has it."""
    table, links, column = KINDS[kind]
    conn.execute(f"DELETE FROM {table} WHERE name=? AND NOT EXISTS (SELECT 1 FROM label_owners o WHERE o.kind=? AND o.name={table}.name) "
                 f"AND NOT EXISTS (SELECT 1 FROM {links} l WHERE l.{column}={table}.id)", (name, kind))


def delete(conn, kind: str, name: str, user: dict) -> tuple[list[str], int]:
    """Take a label off the person's own patterns. Returns the changed ones, and how many of them are in the library."""
    table, links, column = KINDS[kind]
    row = conn.execute(f"SELECT x.id FROM {table} x WHERE x.name=? AND {_KNOWN.format(kind=kind)}", (name, user["id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"{kind.title()} not found")
    # Imports that wait lose it as well, but are not counted: they are not in the library yet.
    found = conn.execute(f"SELECT l.recipe_id, {in_library('l.recipe_id')} AS seen FROM {links} l JOIN pattern_owners o ON o.recipe_id=l.recipe_id "
                         f"WHERE l.{column}=? AND o.user_id=?", (user["id"], row["id"], user["id"])).fetchall()
    changed = [link["recipe_id"] for link in found]
    conn.executemany(f"DELETE FROM {links} WHERE {column}=? AND recipe_id=?", [(row["id"], recipe_id) for recipe_id in changed])
    conn.execute("DELETE FROM label_owners WHERE kind=? AND name=? AND user_id=?", (kind, name, user["id"]))
    _drop_unknown(conn, kind, name)
    return sorted(changed), sum(link["seen"] for link in found)


def forget(conn, user_id: str) -> None:
    """With an account go the labels that nobody else has. Its patterns are gone before."""
    for kind in KINDS:
        names = [row[0] for row in conn.execute("SELECT name FROM label_owners WHERE kind=? AND user_id=?", (kind, user_id))]
        conn.execute("DELETE FROM label_owners WHERE kind=? AND user_id=?", (kind, user_id))
        for name in names:
            _drop_unknown(conn, kind, name)
