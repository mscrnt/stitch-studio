"""ST-181: what a link to this Stitch Studio shows where it is pasted, such as on Facebook or Discord (Open Graph and
Twitter cards). Those sites read the page without signing in, so they are told what a guest may see and nothing more.

Every page names the app, with its description and its picture. A link to one Community pattern (/community/patterns/<id>)
also tells its title, its summary and its cover, but only while guests may see Community and only for a pattern that is
offered now; otherwise it is told what every page tells. Pictures need a whole address: it is this server as an
administrator stated it for links in messages or for Ravelry, never the name a request claims. Without one, no picture
and no address are named.
"""
import html
import re
from urllib.parse import quote

from starlette.exceptions import HTTPException

from app.access import policy
from app.community import catalog
from app.core.mail import SettingsProblem, validate_origin

PATTERNS = "/community/patterns/"
DESCRIPTION = "Private crochet pattern and project studio"   # as in the app's manifest (core/branding.py)
LONGEST = 300
_SPACE = re.compile(r"\s+")


def origin(conn) -> str:
    """This server as people reach it: the address for links in messages or the one stated for Ravelry. Empty: none."""
    from app.mail import post
    stated = [post.effective(conn)[0].get("mail_origin")]
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='ravelry_oauth_settings'").fetchone():
        row = conn.execute("SELECT origin FROM ravelry_oauth_settings WHERE singleton=1").fetchone()
        stated.append(row["origin"] if row else "")
    valid = []
    for text in stated:
        try:
            valid.append(validate_origin(text))
        except SettingsProblem:
            continue
    # One that the internet can reach first: an address at home (http://) helps only those at home.
    return next((item for item in valid if item.startswith("https://")), valid[0] if valid else "")


def _short(text: object) -> str:
    text = _SPACE.sub(" ", str(text or "")).strip()
    return text if len(text) <= LONGEST else text[:LONGEST - 1].rstrip() + "…"


def _offered(conn, entry_id: str) -> dict | None:
    """What a guest would be shown of the pattern in a list, or None when a guest would be shown nothing."""
    if not entry_id or not policy.guests_see_community(conn):
        return None
    try:
        return catalog.public(catalog.offered_version(conn, entry_id), full=False, conn=conn)
    except HTTPException:
        return None


def tags(conn, path: str, branding: dict) -> list[tuple[str, str, str]]:
    """(attribute, name, value) of each <meta> for the page at `path`."""
    name, address = branding["title"], origin(conn)
    title, description, picture, alt, kind, card = name, DESCRIPTION, branding["icon_url"], name, "website", "summary"
    shown = _offered(conn, path[len(PATTERNS):]) if path.startswith(PATTERNS) else None
    if shown:
        entry_id = path[len(PATTERNS):]
        title, kind = _short(shown["title"]), "article"
        description = _short(shown["summary"]) or DESCRIPTION
        if shown.get("cover"):
            picture, alt, card = "/api/public/community/covers/" + quote(entry_id, safe="/"), title, "summary_large_image"
    found = [("property", "og:site_name", name), ("property", "og:type", kind), ("property", "og:title", title),
             ("property", "og:description", description), ("name", "description", description), ("name", "twitter:card", card),
             ("name", "twitter:title", title), ("name", "twitter:description", description)]
    if address:
        found += [("property", "og:image", address + picture), ("property", "og:image:alt", alt), ("name", "twitter:image", address + picture)]
        if shown:   # any other page is simply where it was linked to
            found.append(("property", "og:url", address + PATTERNS + quote(path[len(PATTERNS):], safe="/")))
    return found


def page(index: bytes, path: str) -> bytes:
    """index.html with the tags for `path` before </head>. Whatever goes wrong, the page itself is never kept from anybody."""
    from app.core.branding import get_branding_payload
    from app.core.database import database
    try:
        branding = get_branding_payload()
        with database() as conn:
            found = tags(conn, path, branding)
        lines = "".join(f'<meta {kind}="{key}" content="{html.escape(str(value), quote=True)}" />\n' for kind, key, value in found)
    except Exception:   # noqa: BLE001 - a preview is a nicety; the app must open all the same
        return index
    return index.replace(b"</head>", lines.encode("utf-8") + b"</head>", 1)
