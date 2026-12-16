"""Make room for the catalog and for patterns that belong to one person. Nobody gets a copy here.

The shipped entries are put in by app/community/catalog.py at every start, so that a later
version of the app can bring more of them without another upgrade.
"""


def apply(conn, snapshots) -> dict:
    count = lambda table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    # Words that only a waiting import uses have always been nobody else's business. From now on that is written down.
    for kind, table, links, column in (("category", "categories", "recipe_categories", "category_id"), ("tag", "tags", "recipe_tags", "tag_id")):
        conn.execute(f"""INSERT INTO label_owners SELECT DISTINCT '{kind}', x.name, q.user_id FROM {table} x JOIN {links} l ON l.{column}=x.id
            JOIN import_queue q ON q.recipe_id=l.recipe_id AND q.status='staged' JOIN users u ON u.id=q.user_id
            WHERE NOT EXISTS (SELECT 1 FROM {links} other WHERE other.{column}=x.id
                              AND other.recipe_id NOT IN (SELECT recipe_id FROM import_queue WHERE status='staged'))""")
    return {"household_patterns_kept": count("recipes"), "originals_kept": count("pattern_originals"), "labels_kept": count("categories") + count("tags"),
            "labels_of_waiting_imports": count("label_owners")}
