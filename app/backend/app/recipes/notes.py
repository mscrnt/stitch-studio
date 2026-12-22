"""What one person wrote down for themselves about one pattern (ST-157).

A pattern needs no project for this. The notes sit beside the pattern while it is read: errata, a link to a
technique, a reminder of what to do differently next time. They are not the pattern's description, which belongs
to the pattern and goes wherever the pattern goes.

Theirs alone. The route lives on the library router, so visibility.only_visible already answers for a pattern that
this person does not have as it answers for one that does not exist, administrators included; require_confirmed says
the same again inside the transaction, and an import that still waits is refused until it is confirmed. The support
view (docs/ADMIN_PREVIEW.md) reads these notes exactly as it reads a project's: only with the explicit, logged and
short-lived grant that an administrator must open for one account, and never with an ordinary request. Nothing
carries notes outward: shares and Community are built from revision assets, and the pattern export names them as
left out (recipes/exporting.py). The person's own download has them (app/social/exports.py), and a backup of the
library holds them like every other private word in it.

A change is made on the version that the person saw: saving the same text again answers with what is there, and a
version from before a change somewhere else is refused with 409 "stale" and that newer version, so no text is lost.
Gone with the account (admin/accounts.py) and with the pattern (projects/revisions.py); the row has the pattern and
the account as foreign keys besides, so nothing of it outlives either.
"""
from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core import visibility
from app.core.database import database
from app.core.errors import fail
from app.projects.revisions import now
from app.projects.service import MAX_NOTES, _fields, _integer, _text
from app.sharing import access

BLANK = {"body": "", "revision": 0, "updated_at": ""}


def _read(conn, recipe_id: str, user_id: str) -> dict:
    row = conn.execute("SELECT body, revision, updated_at FROM pattern_notes WHERE recipe_id=? AND user_id=?",
                       (recipe_id, user_id)).fetchone()
    return {"recipe_id": recipe_id, **(dict(row) if row else BLANK)}


def get_notes(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """What this person has written about this pattern. Nothing written yet is an empty note at version 0."""
    with database() as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        return _read(conn, recipe_id, current_user["id"])


def save_notes(recipe_id: str, data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    """Body: base_revision (0 the first time) and body. 409 "stale" comes with the version that is there now."""
    _fields(data, {"base_revision", "body"})
    base = _integer(data.get("base_revision", 0), "base_revision", 0, 2**53)
    body = _text(data.get("body"), "body", MAX_NOTES)
    with database(write=True) as conn:
        access.member_now(conn, current_user)
        visibility.require_confirmed(conn, [recipe_id], current_user)
        current = _read(conn, recipe_id, current_user["id"])
        if current["body"] == body:
            return current   # already saved, for example by a retry whose answer was lost
        if base != current["revision"]:
            fail(409, "stale", "These notes were changed somewhere else", current=current)
        conn.execute("INSERT INTO pattern_notes (recipe_id, user_id, body, revision, updated_at) VALUES (?,?,?,?,?) "
                     "ON CONFLICT (recipe_id, user_id) DO UPDATE SET body=excluded.body, revision=excluded.revision, "
                     "updated_at=excluded.updated_at",
                     (recipe_id, current_user["id"], body, current["revision"] + 1, now()))
        return _read(conn, recipe_id, current_user["id"])


def of_person(conn, user_id: str) -> list[dict]:
    """Their notes by pattern name, for their own download. Only patterns they still have, and only notes with words."""
    return [{"pattern": row["title"], "body": row["body"], "updated_at": row["updated_at"]}
            for row in conn.execute(
                "SELECT r.title, n.body, n.updated_at FROM pattern_notes n JOIN recipes r ON r.id=n.recipe_id "
                "JOIN pattern_owners o ON o.recipe_id=n.recipe_id AND o.user_id=n.user_id "
                "WHERE n.user_id=? AND n.body<>'' ORDER BY r.title, n.recipe_id", (user_id,))]
