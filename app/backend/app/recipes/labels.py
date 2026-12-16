"""Categories and tags.

They are one vocabulary for the household. A label that only personal patterns and waiting
imports use so far is the exception: nobody but the people they belong to hears of it, not even
by a number.
"""
from fastapi import HTTPException

from app.recipes.visibility import in_library, private_owner, private_to

KINDS = {"category": ("categories", "recipe_categories", "category_id"), "tag": ("tags", "recipe_tags", "tag_id")}
# Its one parameter is the person's id.
_KNOWN = ("(NOT EXISTS (SELECT 1 FROM label_owners o WHERE o.kind='{kind}' AND o.name=x.name) "
          "OR EXISTS (SELECT 1 FROM label_owners o WHERE o.kind='{kind}' AND o.name=x.name AND o.user_id=?))")


def listed(conn, kind: str, user: dict, assigned_only: bool = False) -> list[dict]:
    """The labels this person knows, with the number of patterns they can see."""
    table, links, column = KINDS[kind]
    rows = conn.execute(
        f"SELECT x.name, COUNT(l.recipe_id) AS usage_count FROM {table} x LEFT JOIN {links} l ON l.{column}=x.id AND {in_library('l.recipe_id')} "
        f"WHERE {_KNOWN.format(kind=kind)} GROUP BY x.id, x.name ORDER BY x.name", (user["id"], user["id"])).fetchall()
    return [dict(row) for row in rows if row["usage_count"] or not assigned_only]


def _is_private(conn, kind: str, name: str) -> bool:
    return conn.execute("SELECT 1 FROM label_owners WHERE kind=? AND name=?", (kind, name)).fetchone() is not None


def add(conn, kind: str, name: str, owner_id: str | None = None) -> int:
    """The label's id. owner_id: for a personal pattern. Then a label that the household does not know stays unknown to it."""
    table = KINDS[kind][0]
    known = conn.execute(f"SELECT id FROM {table} WHERE name=?", (name,)).fetchone()
    if not known:
        conn.execute(f"INSERT INTO {table} (name) VALUES (?)", (name,))
        known = conn.execute(f"SELECT id FROM {table} WHERE name=?", (name,)).fetchone()
        private = owner_id is not None
    else:
        private = _is_private(conn, kind, name)
    if private and owner_id is not None:
        conn.execute("INSERT OR IGNORE INTO label_owners VALUES (?,?,?)", (kind, name, owner_id))
    elif private:
        conn.execute("DELETE FROM label_owners WHERE kind=? AND name=?", (kind, name))   # from now on the household's
    return known["id"]


def attach(conn, recipe_id: str, categories: str, tags: str) -> None:
    """Both are names with commas between them. Labels that the pattern has stay."""
    belongs_to = private_to(conn, recipe_id)
    for kind, names in (("category", categories), ("tag", tags)):
        _, links, column = KINDS[kind]
        for name in [name.strip() for name in names.split(",") if name.strip()]:
            conn.execute(f"INSERT OR IGNORE INTO {links} (recipe_id, {column}) VALUES (?,?)", (recipe_id, add(conn, kind, name, belongs_to)))


def delete(conn, kind: str, name: str, user: dict) -> tuple[list[str], int, bool]:
    """Take a label off every pattern this person can see. Returns the changed patterns, how many of them this person
    can see, and whether the label was the household's.

    Personal patterns and waiting imports of other people keep it. It is then a label that only they know."""
    table, links, column = KINDS[kind]
    row = conn.execute(f"SELECT x.id FROM {table} x WHERE x.name=? AND {_KNOWN.format(kind=kind)}", (name, user["id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"{kind.title()} not found")
    shared = not _is_private(conn, kind, name)
    # An owner is a person who still has an account. Old databases can have imports of people who left; nobody misses a label there.
    found = conn.execute(f"SELECT l.recipe_id, (SELECT u.id FROM users u WHERE u.id={private_owner('l.recipe_id')}) AS owner, "
                         f"{in_library('l.recipe_id')} AS seen FROM {links} l WHERE l.{column}=?", (user["id"], row["id"])).fetchall()
    # The person's own waiting imports lose it as well, but are not counted: they are not in the library yet.
    changed = [link["recipe_id"] for link in found if link["owner"] in (None, user["id"])]
    conn.executemany(f"DELETE FROM {links} WHERE {column}=? AND recipe_id=?", [(row["id"], recipe_id) for recipe_id in changed])
    conn.execute("DELETE FROM label_owners WHERE kind=? AND name=? AND user_id=?", (kind, name, user["id"]))
    conn.execute(f"INSERT OR IGNORE INTO label_owners SELECT DISTINCT ?, ?, u.id FROM {links} l JOIN users u ON u.id={private_owner('l.recipe_id')} "
                 f"WHERE l.{column}=?", (kind, name, row["id"]))
    if not _is_private(conn, kind, name):
        conn.execute(f"DELETE FROM {table} WHERE id=?", (row["id"],))
    return sorted(changed), sum(link["seen"] for link in found), shared


def forget(conn, user_id: str) -> None:
    """With an account go the labels that nobody else knew. Its personal patterns are gone before."""
    for kind, (table, _, _) in KINDS.items():
        names = [row[0] for row in conn.execute("SELECT name FROM label_owners WHERE kind=? AND user_id=?", (kind, user_id))]
        conn.execute("DELETE FROM label_owners WHERE kind=? AND user_id=?", (kind, user_id))
        conn.executemany(f"DELETE FROM {table} WHERE name=?", [(name,) for name in names if not _is_private(conn, kind, name)])
