"""What somebody stated about a pattern, and whose favorite it is. Unknown stays empty; nothing is guessed."""
from fastapi import Depends

from app.auth.service import get_current_user
from app.core import outbound
from app.projects.revisions import fail

LIMITS = {"source_name": 200, "source_url": outbound.LONGEST_URL, "designer": 200, "difficulty": 20, "materials": 2000,
          "gauge": 500, "hook_sizes": 200, "dimensions": 500, "terminology": 2}
DIFFICULTIES = ("", "beginner", "easy", "intermediate", "advanced")
TERMINOLOGIES = ("", "us", "uk")
# Names that only mean something inside one network (RFC 6761, 6762, 8375 and common intranet use).
PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".intranet", ".lan", ".home", ".corp", ".private", ".arpa", ".invalid", ".test")


def check(data) -> dict:
    """All fields, with empty text for those not given."""
    if not isinstance(data, dict) or set(data) - set(LIMITS):
        fail(400, "invalid_details", "Unknown pattern details")
    values = {key: data.get(key) or "" for key in LIMITS}
    for key, value in values.items():
        if not isinstance(value, str) or len(value) > LIMITS[key]:
            fail(400, "invalid_details", f"{key} must be text of at most {LIMITS[key]} characters")
        values[key] = value.strip()
    if values["difficulty"] not in DIFFICULTIES or values["terminology"] not in TERMINOLOGIES:
        fail(400, "invalid_details", "Unknown difficulty or terminology")
    if values["source_url"]:
        try:
            outbound.web_address(values["source_url"])
        except outbound.OutboundError:
            fail(400, "invalid_details", "The source address is not a web address")
    return values


def public_address(text: str) -> bool:
    """A source address anybody may follow: http(s), no credentials, a public IP address or a name on the internet. Not a
    computer of one's own network. Nothing is looked up."""
    try:
        host = outbound.web_address(text).host.rstrip(".").lower()
    except outbound.OutboundError:
        return False
    try:
        return outbound.is_public(host)
    except ValueError:   # a name, not an address
        return "." in host and host != "localhost" and not host.endswith(PRIVATE_SUFFIXES)


def read(conn, recipe_id: str) -> dict:
    row = conn.execute("SELECT * FROM pattern_details WHERE recipe_id=?", (recipe_id,)).fetchone()
    return {key: row[key] if row else "" for key in LIMITS}


def stated(conn, recipe_id: str) -> dict:
    return {key: value for key, value in read(conn, recipe_id).items() if value}


def save(conn, recipe_id: str, values: dict) -> None:
    conn.execute("DELETE FROM pattern_details WHERE recipe_id=?", (recipe_id,))
    if any(values.values()):
        conn.execute(f"INSERT INTO pattern_details (recipe_id, {', '.join(LIMITS)}) VALUES (?{',?' * len(LIMITS)})",
                     (recipe_id, *(values[key] for key in LIMITS)))


def set_favorite(recipe_id: str, current_user: dict = Depends(get_current_user)):
    return _favorite(recipe_id, current_user, True)


def clear_favorite(recipe_id: str, current_user: dict = Depends(get_current_user)):
    return _favorite(recipe_id, current_user, False)


def _favorite(recipe_id: str, user: dict, wanted: bool) -> dict:
    from app.projects.service import _require_pattern, database

    with database(write=True) as conn:
        _require_pattern(conn, recipe_id, user)
        conn.execute("INSERT OR IGNORE INTO pattern_favorites VALUES (?,?)" if wanted else
                     "DELETE FROM pattern_favorites WHERE recipe_id=? AND user_id=?", (recipe_id, user["id"]))
    return {"favorite": wanted}
