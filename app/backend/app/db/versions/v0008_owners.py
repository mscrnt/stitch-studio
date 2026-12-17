"""Whose everything is. What nobody wrote down stays without an owner and is hidden, never guessed.

Who imported a pattern or recorded a purchase is no proof either: until now everybody did that for the whole household.
The report for the person who runs the server (app.ownership) mentions it as a hint.
"""
import json
import sqlite3
from contextlib import closing

from app.db import upgrade


def _take_back_assumed_projects(conn) -> tuple[int, int]:
    """Version 1 wrote down which projects had nobody and were given to the first administrator. A person who
    has worked on one since is its owner by now; the others go back to nobody."""
    row = conn.execute("SELECT report_json FROM schema_migrations WHERE version=1").fetchone()
    assumed = json.loads(row[0]).get("owner_assumed_by_inherited_rule", []) if row else []
    taken = 0
    for project_id in assumed:
        taken += conn.execute("""UPDATE project_sessions SET user_id=NULL,
            username=CASE WHEN username=(SELECT u.username FROM users u WHERE u.id=user_id) THEN '' ELSE username END   -- any other name is a hint
            WHERE id=? AND version=1 AND counter_revision=0
            AND NOT EXISTS (SELECT 1 FROM project_notes WHERE project_id=project_sessions.id AND revision>0)
            AND NOT EXISTS (SELECT 1 FROM project_positions WHERE project_id=project_sessions.id AND revision>0)
            AND NOT EXISTS (SELECT 1 FROM project_record_ops WHERE project_id=project_sessions.id)
            AND NOT EXISTS (SELECT 1 FROM project_feedback WHERE session_id=project_sessions.id)
            AND NOT EXISTS (SELECT 1 FROM project_material_needs WHERE project_id=project_sessions.id)
            AND NOT EXISTS (SELECT 1 FROM stock_reservations WHERE project_id=project_sessions.id)
            AND NOT EXISTS (SELECT 1 FROM stock_movements WHERE project_id=project_sessions.id)
            AND NOT EXISTS (SELECT 1 FROM project_legacy_state WHERE project_id=project_sessions.id)""", (project_id,)).rowcount
    return taken, len(assumed) - taken


def _take_back_assumed_drawings(conn) -> int:
    """The same for drawings on pages, from before they had owners. The snapshot of that time still knows them."""
    taken = 0
    for path in upgrade.snapshots(1):
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as old:
            columns = {row[1] for row in old.execute("PRAGMA table_info(annotations)")}
            if not columns or "user_id" in columns:
                continue
            for recipe_id, page_key, data, updated in old.execute("SELECT recipe_id, page_key, data, updated FROM annotations").fetchall():
                taken += conn.execute("UPDATE OR IGNORE annotations SET user_id='' WHERE recipe_id=? AND page_key=? AND data=? AND updated=? AND user_id<>''",
                                      (recipe_id, page_key, data, updated)).rowcount
    return taken


def apply(conn, snapshots) -> dict:
    # An import that waits has always been its person's alone.
    conn.execute("""INSERT OR IGNORE INTO pattern_owners SELECT q.recipe_id, q.user_id FROM import_queue q
                    JOIN recipes r ON r.id=q.recipe_id JOIN users u ON u.id=q.user_id WHERE q.status='staged'""")
    # A label is known to the people who use it. What only shared patterns had waits with them.
    for kind, table, links, column in (("category", "categories", "recipe_categories", "category_id"), ("tag", "tags", "recipe_tags", "tag_id")):
        conn.execute(f"""INSERT OR IGNORE INTO label_owners SELECT DISTINCT '{kind}', x.name, o.user_id
                         FROM {table} x JOIN {links} l ON l.{column}=x.id JOIN pattern_owners o ON o.recipe_id=l.recipe_id""")
    # These asked the owner of the ChatGPT account, who does not see other people's patterns any more. They can be asked for again.
    conn.execute("""UPDATE ai_text_jobs SET status='cancelled', progress_stage='cancelled', finished_at=created_at
                    WHERE status='awaiting_approval' AND approved_by=''""")
    projects, worked_on = _take_back_assumed_projects(conn)
    conn.execute("""CREATE TRIGGER project_keeps_its_owner BEFORE UPDATE OF user_id ON project_sessions WHEN OLD.user_id IS NOT NULL AND NEW.user_id IS NOT OLD.user_id
                    BEGIN SELECT RAISE(ABORT, 'a project does not change its owner'); END""")   # only from here on
    drawings = _take_back_assumed_drawings(conn)
    count = lambda sql: conn.execute(f"SELECT COUNT(*) FROM {sql}").fetchone()[0]
    return {
        "waiting_for_an_owner": {
            "patterns": count("recipes WHERE id NOT IN (SELECT recipe_id FROM pattern_owners)"), "yarns": count("yarns"),
            "lots": count("inventory_items"), "shopping": count("shopping_items"), "projects": projects, "drawings": drawings},
        "patterns_with_an_owner": count("pattern_owners"), "assumed_projects_worked_on_since": worked_on,
    }
